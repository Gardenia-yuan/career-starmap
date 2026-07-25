"""Parse PDF, DOCX and text resumes with the production skill matcher.

The parser keeps raw resume text in memory only.  Its return value contains a
structured profile and short, PII-redacted evidence snippets; callers decide
whether and how long to persist that result.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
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

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_DOCX_UNCOMPRESSED_BYTES = 30 * 1024 * 1024
MAX_PDF_PAGES = 50
MAX_TEXT_CHARS = 200_000
SUPPORTED_SUFFIXES = {".txt", ".md", ".pdf", ".docx"}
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
    source_type: Literal["text", "txt", "md", "pdf", "docx"]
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
            raise ResumeParseError("仅支持PDF、DOCX、TXT和Markdown简历")
        parser_name: DocumentParserName = "builtin"
        parser_version: str | None = None
        parser_status: DocumentParserStatus = "builtin"
        parser_warnings: list[str] = []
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
