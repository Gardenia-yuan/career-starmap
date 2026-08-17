"""Parse PDF, DOCX and text resumes with the production skill matcher.

The parser keeps raw resume text in memory only.  Its return value contains a
structured profile and short, PII-redacted evidence snippets; callers decide
whether and how long to persist that result.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
import zipfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal
from xml.etree import ElementTree

from src.common.dictionary_paths import dictionary_paths, resolve_version
from src.preprocessing.prepare_cross_year_data import SkillMatcher
from src.resume.extractors import (
    DocumentExtractionError,
    DocumentExtractor,
)
from src.resume.json_import import parse_json_bytes, validate_json_object
from src.resume.source_alignment import evaluate_resume_source

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_DOCX_UNCOMPRESSED_BYTES = 30 * 1024 * 1024
MAX_PDF_PAGES = 50
MAX_TEXT_CHARS = 200_000
MAX_SHORT_TEXT_CHARS = 300
MAX_SKILL_NAME_CHARS = 200
MAX_EVIDENCE_CHARS = 2_000
MAX_JSON_COLLECTION_ITEMS = 500
SUPPORTED_SUFFIXES = {".txt", ".md", ".pdf", ".docx", ".json"}
DocumentParserName = Literal["builtin", "mineru"]
DocumentParserStatus = Literal["builtin", "enhanced", "fallback"]

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")
ID_RE = re.compile(r"(?<!\d)\d{17}[0-9Xx](?!\d)")

LEVEL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("expert", re.compile(r"精通|专家级|深入掌握|expert", re.IGNORECASE)),
    ("proficient", re.compile(r"熟练掌握|熟练使用|proficient", re.IGNORECASE)),
    ("familiar", re.compile(r"熟悉|familiar", re.IGNORECASE)),
    ("basic", re.compile(r"了解|接触过|入门|basic", re.IGNORECASE)),
)

EDUCATION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("博士", re.compile(r"博士|Ph\.?D", re.IGNORECASE)),
    ("硕士", re.compile(r"硕士|研究生|Master", re.IGNORECASE)),
    ("本科", re.compile(r"本科|学士|Bachelor", re.IGNORECASE)),
    ("大专", re.compile(r"大专|专科|Associate", re.IGNORECASE)),
    ("高中", re.compile(r"高中|中专")),
)

MONTH_NUMBERS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}
ISO_DATE_PATTERN = r"(?:19|20)\d{2}[-/.年](?:1[0-2]|0?[1-9])月?"
NAMED_DATE_PATTERN = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?)\s+(?:19|20)\d{2}"
)
YEAR_DATE_PATTERN = r"(?:19|20)\d{2}"
CURRENT_DATE_PATTERN = r"(?:Present|Current|至今|现在)"
DATE_VALUE_PATTERN = (
    rf"(?:{ISO_DATE_PATTERN}|{NAMED_DATE_PATTERN}|{YEAR_DATE_PATTERN})"
)
DATE_TOKEN_RE = re.compile(
    r"(?P<iso>(?P<iso_year>(?:19|20)\d{2})[-/.年](?P<iso_month>1[0-2]|0?[1-9])月?)"
    r"|(?P<named>(?P<named_month>Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|"
    r"Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|"
    r"Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(?P<named_year>(?:19|20)\d{2}))"
    r"|(?P<present>Present|Current|至今|现在)"
    r"|(?P<year>(?:19|20)\d{2})",
    flags=re.IGNORECASE,
)
DATE_RANGE_RE = re.compile(
    rf"\s*(?P<start>{DATE_VALUE_PATTERN})\s*"
    rf"(?:"
    rf"(?:-|\u2013|\u2014|\bto\b)\s*"
    rf"(?P<end>{DATE_VALUE_PATTERN}|{CURRENT_DATE_PATTERN})"
    rf"|至\s*(?P<zh_end>{DATE_VALUE_PATTERN}|Present|Current|今|现在)"
    rf")\s*",
    flags=re.IGNORECASE,
)


class ResumeParseError(ValueError):
    """A safe, user-facing error for unsupported or malformed files."""


class ResumeServiceUnavailable(ResumeParseError):
    """A required document parsing dependency is unavailable."""


def _redact_pii(value: str) -> str:
    value = EMAIL_RE.sub("[邮箱已脱敏]", value)
    value = PHONE_RE.sub("[手机号已脱敏]", value)
    value = ID_RE.sub("[证件号已脱敏]", value)
    return value.strip()


@dataclass(frozen=True)
class ResumeSkill:
    skill_id: str
    name: str
    category: str | None
    layer: str | None
    level: Literal["unknown", "basic", "familiar", "proficient", "expert"]
    confidence: float
    evidence: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ResumeProfile:
    schema_version: Literal["1.1"]
    profile_id: str
    source_type: Literal["text", "txt", "md", "pdf", "docx", "json"]
    dictionary_version: str
    skills: list[ResumeSkill]
    education_level: str | None
    experience_years: float | None
    parse_confidence: float
    document_parser: DocumentParserName
    document_parser_version: str | None
    document_parser_status: DocumentParserStatus
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["skills"] = [skill.to_dict() for skill in self.skills]
        return result


class ResumeParser:
    def __init__(
        self,
        *,
        dictionary_version: str = "production",
        skill_dictionary_path: str | Path | None = None,
        document_extractor: DocumentExtractor | None = None,
        document_extractor_required: bool = False,
    ) -> None:
        self.dictionary_version = resolve_version(dictionary_version)
        skill_path = (
            Path(skill_dictionary_path)
            if skill_dictionary_path is not None
            else dictionary_paths(dictionary_version)["skill"]
        )
        skill_data = json.loads(skill_path.read_text(encoding="utf-8"))
        self.matcher = SkillMatcher(skill_data)
        self.document_extractor = document_extractor
        self.document_extractor_required = document_extractor_required

    @property
    def document_parser_name(self) -> str:
        if self.document_extractor is None:
            return "builtin"
        return self.document_extractor.name

    def parse_path(self, path: str | Path) -> ResumeProfile:
        source = Path(path)
        if not source.is_file():
            raise ResumeParseError(f"简历文件不存在：{source}")
        return self.parse_bytes(source.read_bytes(), filename=source.name)

    def parse_bytes(self, payload: bytes, *, filename: str) -> ResumeProfile:
        if not payload:
            raise ResumeParseError("简历文件为空")
        if len(payload) > MAX_FILE_BYTES:
            raise ResumeParseError("简历文件超过10MB限制")
        suffix = Path(filename).suffix.lower()
        if suffix not in SUPPORTED_SUFFIXES:
            if suffix == ".doc":
                raise ResumeParseError("旧版DOC请先另存为DOCX或PDF")
            raise ResumeParseError("仅支持PDF、DOCX、TXT、Markdown和JSON简历")
        parser_name: DocumentParserName = "builtin"
        parser_version: str | None = None
        parser_status: DocumentParserStatus = "builtin"
        parser_warnings: list[str] = []
        if suffix == ".json":
            try:
                imported = parse_json_bytes(payload)
            except ValueError as exc:
                raise ResumeParseError(str(exc)) from exc
            return self.parse_json(imported)
        if suffix == ".pdf":
            builtin_text = self._extract_pdf(
                payload,
                tolerate_text_extraction_failure=self.document_extractor is not None,
            )
            text, parser_name, parser_version, parser_status, parser_warnings = (
                self._enhance_document_text(
                    payload,
                    filename=filename,
                    builtin_text=builtin_text,
                )
            )
            source_type = "pdf"
        elif suffix == ".docx":
            builtin_text = self._extract_docx(payload)
            text, parser_name, parser_version, parser_status, parser_warnings = (
                self._enhance_document_text(
                    payload,
                    filename=filename,
                    builtin_text=builtin_text,
                )
            )
            source_type = "docx"
        else:
            try:
                text = payload.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise ResumeParseError("文本简历必须使用UTF-8编码") from exc
            source_type = suffix.removeprefix(".")
        return self.parse_text(
            text,
            source_type=source_type,
            document_parser=parser_name,
            document_parser_version=parser_version,
            document_parser_status=parser_status,
            initial_warnings=parser_warnings,
        )

    def parse_json(self, payload: Mapping[str, Any]) -> ResumeProfile:
        """Validate a structured resume object against the current dictionary."""

        if not isinstance(payload, Mapping):
            raise ResumeParseError("JSON 简历根节点必须是对象")
        try:
            validate_json_object(payload)
        except ValueError as exc:
            raise ResumeParseError(str(exc)) from exc
        skills_payload = payload.get("skills", [])
        if not isinstance(skills_payload, list):
            raise ResumeParseError("JSON 简历 skills 必须是数组")
        if len(skills_payload) > 500:
            raise ResumeParseError("JSON 简历技能超过500项限制")

        skills = [self._json_skill(value) for value in skills_payload]
        names = [skill.name.casefold() for skill in skills]
        if len(names) != len(set(names)):
            raise ResumeParseError("JSON 简历包含重复技能")

        self._validate_json_nested_fields(payload)
        education = self._optional_json_text(
            payload,
            "education_level",
            maximum=MAX_SHORT_TEXT_CHARS,
        )
        experience = self._optional_json_number(
            payload,
            "experience_years",
            minimum=0.0,
            maximum=80.0,
        )
        confidence = self._optional_json_number(
            payload,
            "parse_confidence",
            minimum=0.0,
            maximum=1.0,
        )
        if confidence is None:
            confidence = 1.0 if skills else 0.2

        raw_text = payload.get("raw_text")
        if raw_text is not None:
            if not isinstance(raw_text, str) or not raw_text.strip():
                raise ResumeParseError("JSON 简历 raw_text 必须是非空字符串")
            if len(raw_text) > MAX_TEXT_CHARS:
                raise ResumeParseError("JSON 简历 raw_text 超过20万字符限制")
            alignment = evaluate_resume_source(
                {"skills": [skill.to_dict() for skill in skills]},
                raw_text,
            )
            unsupported = alignment["skill_evidence"]["unsupported_skills"]
            if unsupported:
                raise ResumeParseError(
                    "JSON 简历包含原文不支持的技能：" + "、".join(unsupported)
                )

        fingerprint_payload = {
            "skills": [skill.to_dict() for skill in skills],
            "education_level": education,
            "experience_years": experience,
        }
        profile_hash = hashlib.sha256(
            json.dumps(
                fingerprint_payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        warnings: list[str] = []
        if not skills:
            warnings.append("未识别到生产技能词典中的技能")
        if education is None:
            warnings.append("未识别到明确学历")
        if experience is None:
            warnings.append("未识别到明确工作年限")
        return ResumeProfile(
            schema_version="1.1",
            profile_id=f"resume_{profile_hash[:20]}",
            source_type="json",
            dictionary_version=self.dictionary_version,
            skills=skills,
            education_level=education,
            experience_years=experience,
            parse_confidence=round(confidence, 4),
            document_parser="builtin",
            document_parser_version=None,
            document_parser_status="builtin",
            warnings=warnings,
        )

    def _json_skill(self, value: Any) -> ResumeSkill:
        if isinstance(value, str):
            name = value.strip()
            item: Mapping[str, Any] = {}
        elif isinstance(value, Mapping):
            raw_name = value.get("name", value.get("skill"))
            name = raw_name.strip() if isinstance(raw_name, str) else ""
            item = value
        else:
            name = ""
            item = {}
        if not name:
            raise ResumeParseError("JSON 简历技能必须是非空字符串或包含 name 的对象")
        if len(name) > MAX_SKILL_NAME_CHARS:
            raise ResumeParseError(f"JSON 简历技能 name 超过{MAX_SKILL_NAME_CHARS}字符")

        canonical = self._canonical_json_skill(name)
        if canonical is None:
            raise ResumeParseError(f"JSON 简历包含不受支持的技能：{name}")
        definition = self.matcher.definitions[canonical]

        level = item.get("level", "unknown")
        if not isinstance(level, str) or level not in {
            "unknown",
            "basic",
            "familiar",
            "proficient",
            "expert",
        }:
            raise ResumeParseError(f"JSON 简历技能 {name} 的 level 无效")
        confidence = self._bounded_json_number(
            item.get("confidence", 0.82),
            field=f"技能 {name} 的 confidence",
            minimum=0.0,
            maximum=1.0,
        )
        evidence = item.get("evidence", name)
        if not isinstance(evidence, str) or not evidence.strip():
            raise ResumeParseError(f"JSON 简历技能 {name} 的 evidence 必须是非空字符串")
        if len(evidence) > MAX_EVIDENCE_CHARS:
            raise ResumeParseError(
                f"JSON 简历技能 {name} 的 evidence 超过{MAX_EVIDENCE_CHARS}字符"
            )
        return ResumeSkill(
            skill_id=self.matcher.skill_ids[canonical],
            name=canonical,
            category=definition.get("category"),
            layer=definition.get("layer"),
            level=level,
            confidence=round(confidence, 4),
            evidence=_redact_pii(evidence)[:240],
        )

    def _canonical_json_skill(self, name: str) -> str | None:
        normalized = name.casefold()
        alias_candidates = {
            canonical
            for alias, canonical, _ in self.matcher.aliases
            if alias == normalized
        }
        if len(alias_candidates) == 1:
            return alias_candidates.pop()
        case_sensitive_candidates = {
            canonical
            for alias, canonical in self.matcher.case_sensitive_aliases
            if alias == name
        }
        if len(case_sensitive_candidates) == 1:
            return case_sensitive_candidates.pop()
        canonical_candidates = {
            canonical
            for canonical, definition in self.matcher.definitions.items()
            if definition.get("direct_match_enabled", True)
            and canonical.casefold() == normalized
        }
        if len(canonical_candidates) != 1:
            return None
        return canonical_candidates.pop()

    @classmethod
    def _validate_json_nested_fields(cls, payload: Mapping[str, Any]) -> None:
        for field in ("work_experience", "education", "projects"):
            if field not in payload:
                continue
            records = payload[field]
            if not isinstance(records, list):
                raise ResumeParseError(f"JSON 简历 {field} 必须是数组")
            if len(records) > 500:
                raise ResumeParseError(f"JSON 简历 {field} 超过500项限制")
            for index, record in enumerate(records):
                if not isinstance(record, Mapping):
                    raise ResumeParseError(f"JSON 简历 {field}[{index}] 必须是对象")
                cls._validate_json_record(field, index, record)
        if "certifications" in payload:
            certifications = payload["certifications"]
            if (
                not isinstance(certifications, list)
                or len(certifications) > MAX_JSON_COLLECTION_ITEMS
                or any(
                    not isinstance(value, str)
                    or not value.strip()
                    or len(value) > MAX_SHORT_TEXT_CHARS
                    for value in certifications
                )
            ):
                raise ResumeParseError(
                    "JSON 简历 certifications 必须是最多500项、每项最多300字符的非空字符串数组"
                )

    @staticmethod
    def _validate_json_text_list(
        value: Any,
        *,
        field_path: str,
        maximum_item_length: int,
    ) -> None:
        if (
            not isinstance(value, list)
            or len(value) > MAX_JSON_COLLECTION_ITEMS
            or any(
                not isinstance(item, str)
                or len(item) > maximum_item_length
                for item in value
            )
        ):
            raise ResumeParseError(f"JSON 简历 {field_path} 格式无效")

    @classmethod
    def _validate_json_record(
        cls,
        field: str,
        index: int,
        record: Mapping[str, Any],
    ) -> None:
        for key, value in record.items():
            if key in {"description", "technologies"}:
                if isinstance(value, str) and key == "description":
                    if len(value) > MAX_EVIDENCE_CHARS:
                        raise ResumeParseError(
                            f"JSON 简历 {field}[{index}].{key} 超过{MAX_EVIDENCE_CHARS}字符"
                        )
                    continue
                cls._validate_json_text_list(
                    value,
                    field_path=f"{field}[{index}].{key}",
                    maximum_item_length=(
                        MAX_SKILL_NAME_CHARS
                        if key == "technologies"
                        else MAX_EVIDENCE_CHARS
                    ),
                )
            elif value is not None and not isinstance(value, str):
                raise ResumeParseError(
                    f"JSON 简历 {field}[{index}].{key} 格式无效"
                )
            elif isinstance(value, str) and len(value) > MAX_EVIDENCE_CHARS:
                raise ResumeParseError(
                    f"JSON 简历 {field}[{index}].{key} 超过{MAX_EVIDENCE_CHARS}字符"
                )

        start = record.get("start_date")
        end = record.get("end_date")
        if start is not None or end is not None:
            if not isinstance(start, str) or not isinstance(end, str):
                raise ResumeParseError(
                    f"JSON 简历 {field}[{index}] 的日期范围格式无效"
                )
            start_key = cls._date_key(start, allow_present=False)
            end_key = cls._date_key(end, allow_present=True)
            if start_key > end_key:
                raise ResumeParseError(
                    f"JSON 简历 {field}[{index}] 的日期范围前后颠倒"
                )
        years = record.get("years")
        if years is not None:
            if not isinstance(years, str):
                raise ResumeParseError(
                    f"JSON 简历 {field}[{index}].years 必须是字符串"
                )
            date_points = cls._date_points(years)
            if not date_points:
                raise ResumeParseError(
                    f"JSON 简历 {field}[{index}] 的日期格式无效"
                )
            if len(date_points) >= 2 and date_points[0] > date_points[-1]:
                raise ResumeParseError(
                    f"JSON 简历 {field}[{index}] 的日期范围前后颠倒"
                )

    @staticmethod
    def _date_points(value: str) -> list[tuple[int, int]]:
        normalized = value.strip()
        single = DATE_TOKEN_RE.fullmatch(normalized)
        if single and not single.group("present"):
            return [ResumeParser._date_key(normalized, allow_present=False)]
        date_range = DATE_RANGE_RE.fullmatch(normalized)
        if date_range is None:
            return []
        end = date_range.group("end") or date_range.group("zh_end")
        if end == "今":
            end = "至今"
        return [
            ResumeParser._date_key(date_range.group("start"), allow_present=False),
            ResumeParser._date_key(end, allow_present=True),
        ]

    @staticmethod
    def _date_key(value: str, *, allow_present: bool) -> tuple[int, int]:
        normalized = value.strip()
        if allow_present and normalized.casefold() in {
            "present",
            "current",
            "至今",
            "现在",
        }:
            return (9999, 12)
        match = DATE_TOKEN_RE.fullmatch(normalized)
        if not match or match.group("present"):
            raise ResumeParseError("JSON 简历日期格式无效")
        if match.group("iso"):
            return int(match.group("iso_year")), int(match.group("iso_month"))
        if match.group("named"):
            return (
                int(match.group("named_year")),
                MONTH_NUMBERS[match.group("named_month").casefold()],
            )
        return int(match.group("year")), 1

    @staticmethod
    def _optional_json_text(
        payload: Mapping[str, Any],
        field: str,
        *,
        maximum: int,
    ) -> str | None:
        value = payload.get(field)
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ResumeParseError(f"JSON 简历 {field} 必须是非空字符串")
        if len(value.strip()) > maximum:
            raise ResumeParseError(f"JSON 简历 {field} 超过{maximum}字符")
        return value.strip()

    @staticmethod
    def _optional_json_number(
        payload: Mapping[str, Any],
        field: str,
        *,
        minimum: float,
        maximum: float,
    ) -> float | None:
        value = payload.get(field)
        if value is None:
            return None
        return ResumeParser._bounded_json_number(
            value,
            field=field,
            minimum=minimum,
            maximum=maximum,
        )

    @staticmethod
    def _bounded_json_number(
        value: Any,
        *,
        field: str,
        minimum: float,
        maximum: float,
    ) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ResumeParseError(f"JSON 简历 {field} 数值无效")
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ResumeParseError(f"JSON 简历 {field} 数值无效") from exc
        if not math.isfinite(number) or not minimum <= number <= maximum:
            raise ResumeParseError(f"JSON 简历 {field} 数值无效")
        return number

    def _enhance_document_text(
        self,
        payload: bytes,
        *,
        filename: str,
        builtin_text: str,
    ) -> tuple[
        str,
        DocumentParserName,
        str | None,
        DocumentParserStatus,
        list[str],
    ]:
        if self.document_extractor is None:
            return builtin_text, "builtin", None, "builtin", []
        try:
            extracted = self.document_extractor.extract(
                payload,
                filename=filename,
                max_pages=MAX_PDF_PAGES,
            )
            normalized = self._normalize_text(extracted.text)
            if len(normalized) < 3 or len(normalized) > MAX_TEXT_CHARS:
                raise DocumentExtractionError(
                    "enhanced document text is outside accepted bounds"
                )
            if extracted.parser != "mineru":
                raise DocumentExtractionError("unsupported document parser identity")
        except DocumentExtractionError as exc:
            if self.document_extractor_required:
                raise ResumeServiceUnavailable("增强文档解析服务不可用") from exc
            return (
                builtin_text,
                "builtin",
                None,
                "fallback",
                ["增强解析不可用，已回退到内置解析器"],
            )
        return extracted.text, "mineru", extracted.parser_version, "enhanced", []

    def parse_text(
        self,
        text: str,
        *,
        source_type: Literal["text", "txt", "md", "pdf", "docx"] = "text",
        document_parser: DocumentParserName = "builtin",
        document_parser_version: str | None = None,
        document_parser_status: DocumentParserStatus = "builtin",
        initial_warnings: list[str] | None = None,
    ) -> ResumeProfile:
        if (document_parser, document_parser_status) not in {
            ("builtin", "builtin"),
            ("builtin", "fallback"),
            ("mineru", "enhanced"),
        }:
            raise ResumeParseError("文档解析器状态无效")
        normalized = self._normalize_text(text)
        if len(normalized) < 3:
            raise ResumeParseError("未能从简历中提取有效文本")
        if len(normalized) > MAX_TEXT_CHARS:
            raise ResumeParseError("简历正文超过20万字符限制")
        profile_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        matched = self.matcher.match(normalized)
        skills = [self._resume_skill(item, normalized) for item in matched]
        education = self._education(normalized)
        experience = self._experience(normalized)
        warnings = list(initial_warnings or [])
        if not skills:
            warnings.append("未识别到生产技能词典中的技能")
        if education is None:
            warnings.append("未识别到明确学历")
        if experience is None:
            warnings.append("未识别到明确工作年限")
        components = [
            1.0 if skills else 0.2,
            1.0 if education else 0.5,
            1.0 if experience is not None else 0.5,
        ]
        return ResumeProfile(
            schema_version="1.1",
            profile_id=f"resume_{profile_hash[:20]}",
            source_type=source_type,
            dictionary_version=self.dictionary_version,
            skills=skills,
            education_level=education,
            experience_years=experience,
            parse_confidence=round(sum(components) / len(components), 4),
            document_parser=document_parser,
            document_parser_version=document_parser_version,
            document_parser_status=document_parser_status,
            warnings=warnings,
        )

    @staticmethod
    def _normalize_text(text: str) -> str:
        normalized = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text or "")
        return re.sub(r"[ \t]+", " ", normalized).strip()

    @staticmethod
    def _resume_skill(item: dict[str, Any], source: str) -> ResumeSkill:
        raw = str(item.get("raw_skill") or item.get("standard_name") or "")
        match = re.search(re.escape(raw), source, flags=re.IGNORECASE)
        if match:
            context = source[
                max(0, match.start() - 35) : min(len(source), match.end() + 35)
            ]
            # Skill levels only inherit wording from the same clause.  A broad
            # sentence window makes e.g. ``熟练掌握 Python，熟悉 Docker`` mark
            # Docker as proficient as well.
            clause_start = (
                max(
                    source.rfind(delimiter, 0, match.start())
                    for delimiter in ("\n", "。", "！", "？", "；", ";", "，", ",")
                )
                + 1
            )
            following_boundaries = [
                position
                for delimiter in ("\n", "。", "！", "？", "；", ";", "，", ",")
                if (position := source.find(delimiter, match.end())) >= 0
            ]
            clause_end = min(following_boundaries, default=len(source))
            level_context = source[clause_start:clause_end]
            relative_start = match.start() - clause_start
            relative_end = match.end() - clause_start
        else:
            context = str(item.get("evidence") or "")
            level_context = context
            relative_start = 0
            relative_end = len(raw)
        level: Literal["unknown", "basic", "familiar", "proficient", "expert"] = (
            "unknown"
        )
        cues: list[tuple[int, int, str]] = []
        for priority, (candidate, pattern) in enumerate(LEVEL_PATTERNS):
            for cue in pattern.finditer(level_context):
                if cue.end() <= relative_start:
                    distance = relative_start - cue.end()
                elif cue.start() >= relative_end:
                    distance = cue.start() - relative_end
                else:
                    distance = 0
                if distance <= 24:
                    cues.append((distance, priority, candidate))
        if cues:
            level = min(cues)[2]  # type: ignore[assignment]
        return ResumeSkill(
            skill_id=str(item.get("skill_id") or ""),
            name=str(item.get("standard_name") or raw),
            category=item.get("category"),
            layer=item.get("parent_skill"),
            level=level,
            confidence=round(float(item.get("confidence") or 0.0), 4),
            evidence=_redact_pii(str(item.get("evidence") or context))[:240],
        )

    @staticmethod
    def _education(source: str) -> str | None:
        for level, pattern in EDUCATION_PATTERNS:
            if pattern.search(source):
                return level
        return None

    @staticmethod
    def _experience(source: str) -> float | None:
        values = [
            float(value)
            for value in re.findall(
                r"(\d+(?:\.\d+)?)\s*年(?:以上|左右)?[^，。；;\n]{0,24}?经验",
                source,
            )
        ]
        values.extend(
            float(value)
            for value in re.findall(
                r"(\d+(?:\.\d+)?)\s*years?(?:\s+of)?\s+experience",
                source,
                flags=re.IGNORECASE,
            )
        )
        if values:
            return max(values)
        if re.search(r"应届|无工作经验|经验不限", source):
            return 0.0
        return None

    @staticmethod
    def _extract_pdf(
        payload: bytes,
        *,
        tolerate_text_extraction_failure: bool = False,
    ) -> str:
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise ResumeParseError("PDF解析依赖未安装，请安装项目运行依赖") from exc
        try:
            reader = PdfReader(io.BytesIO(payload))
        except Exception as exc:
            raise ResumeParseError("PDF文件无法解析") from exc
        if reader.is_encrypted:
            raise ResumeParseError("暂不支持加密PDF")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise ResumeParseError(f"PDF超过{MAX_PDF_PAGES}页限制")
        try:
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception as exc:
            if tolerate_text_extraction_failure:
                return ""
            raise ResumeParseError("PDF正文无法提取") from exc

    @staticmethod
    def _extract_docx(payload: bytes) -> str:
        try:
            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                total = sum(item.file_size for item in archive.infolist())
                if total > MAX_DOCX_UNCOMPRESSED_BYTES:
                    raise ResumeParseError("DOCX解压后内容超过30MB限制")
                xml_payload = archive.read("word/document.xml")
        except ResumeParseError:
            raise
        except (KeyError, zipfile.BadZipFile) as exc:
            raise ResumeParseError("DOCX文件无法解析") from exc
        if b"<!DOCTYPE" in xml_payload.upper() or b"<!ENTITY" in xml_payload.upper():
            raise ResumeParseError("DOCX正文包含不受支持的XML实体声明")
        try:
            root = ElementTree.fromstring(xml_payload)
        except ElementTree.ParseError as exc:
            raise ResumeParseError("DOCX正文XML损坏") from exc
        namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paragraphs: list[str] = []
        for paragraph in root.iter(f"{namespace}p"):
            text = "".join(node.text or "" for node in paragraph.iter(f"{namespace}t"))
            if text.strip():
                paragraphs.append(text.strip())
        return "\n".join(paragraphs)
