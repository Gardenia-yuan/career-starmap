#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""构建无未来数据的历史词表快照，并归一化2022—2026用于严格遮罩回测。

基础岗位与技能统计只来自2022—2023；2024允许通过通用ASCII技术标识符规则发现
当期OOV词，随后冻结。2025—2026仅使用冻结快照匹配，不参与词表选择。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple


SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parents[1]
DEFAULT_RAW_DIR = ROOT / "data" / "raw"
DEFAULT_OUTPUT = ROOT / "data" / "processed" / "historical_snapshot_2024"

ASCII_TOKEN = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9+#]{1,29}(?:[._/-][A-Za-z0-9+#]{1,20}){0,2})(?![A-Za-z0-9])"
)
TECH_CONTEXT = re.compile(
    r"熟悉|掌握|精通|使用|采用|基于|开发|研发|算法|模型|框架|平台|数据库|中间件|"
    r"工具|技术|编程|部署|运维|测试|经验|能力|系统|架构|服务|接口|组件|引擎|库"
)
STOPWORDS = {
    "and", "or", "the", "to", "of", "in", "for", "with", "on", "is", "are", "as", "at",
    "be", "by", "from", "that", "this", "will", "can", "job", "work", "working", "team", "good",
    "strong", "related", "including", "etc", "more", "than", "year", "years", "experience", "skills",
    "skill", "ability", "responsible", "responsibility", "requirements", "requirement", "preferred",
    "plus", "about", "have", "has", "using", "use", "used", "development", "design", "system",
    "data", "business", "project", "product", "service", "software", "computer", "china", "english",
    "full", "time", "part", "new", "other", "one", "two", "three", "high", "level", "based",
    "web", "app", "api", "ai", "it", "hr", "id", "no", "yes", "day", "month", "manager",
    "engineer", "senior", "junior", "lead", "expert", "office", "word", "excel", "ppt", "div",
    "www", "com", "cn", "http", "https", "macrodatas", "boss", "nice", "ok", "pm", "am",
}
GENERIC_FILE_PATTERN = "人工智能招聘大数据{year}.csv"


def clean_text(value: Any) -> str:
    source = str(value or "")
    source = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", source)
    return re.sub(r"\s+", " ", source).strip()


def iter_year_rows(raw_dir: Path, year: int) -> Iterator[Dict[str, str]]:
    path = raw_dir / GENERIC_FILE_PATTERN.format(year=year)
    if not path.exists():
        raise FileNotFoundError(path)
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            yield {str(key or ""): str(value or "") for key, value in row.items() if key}


def split_keywords(value: Any) -> List[str]:
    source = str(value or "").replace("，", ",").replace("、", ",").replace(";", ",").replace("；", ",")
    return [item.strip() for item in source.split(",") if 2 <= len(item.strip()) <= 20]


def token_is_technical(token: str, source: str, start: int, end: int) -> bool:
    lower = token.lower().strip("._-/")
    if not lower or lower in STOPWORDS or lower.isdigit():
        return False
    if re.fullmatch(r"[PMSLT]\d{1,2}", token, flags=re.IGNORECASE):
        return False
    if lower.startswith(("www.", "http")) or lower.endswith((".com", ".cn", ".net")) or "macrodatas" in lower:
        return False
    if len(lower) < 2 or len(lower) > 30:
        return False
    window = source[max(0, start - 45):min(len(source), end + 45)]
    visually_technical = (
        token.isupper()
        or any(char.isdigit() for char in token)
        or any(char in "+#._/-" for char in token)
        or (any(char.isupper() for char in token[1:]) and any(char.islower() for char in token))
        or (token[:1].isupper() and len(token) <= 15)
    )
    return visually_technical and bool(TECH_CONTEXT.search(window))


def extract_ascii_terms(source: str) -> List[Tuple[str, int, int]]:
    rows = []
    for match in ASCII_TOKEN.finditer(source):
        token = match.group(1).strip("._-/")
        if token_is_technical(token, source, match.start(1), match.end(1)):
            rows.append((token, match.start(1), match.end(1)))
    return rows


def title_key(value: str) -> str:
    source = clean_text(value)
    source = re.sub(r"\([^)]*\)|（[^）]*）|\[[^]]*\]|【[^】]*】", "", source)
    source = re.sub(r"\b(?:MJ|JR|JD|NO|ID)[-_ ]?\d+\b", "", source, flags=re.IGNORECASE)
    source = re.sub(r"^(?:急聘|诚聘|高薪|校招|社招|实习|初级|中级|高级|资深|专家|负责人)[·\s/_-]*", "", source)
    source = re.sub(r"\s+", "", source).strip("-_/·，,；;")
    return source.lower()[:80]


def stable_id(prefix: str, value: str, width: int = 10) -> str:
    digest = hashlib.sha1(value.encode("utf-8")).hexdigest().upper()[:width]
    return f"{prefix}_{digest}"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def finalize_audit(
    raw_dir: Path,
    output_dir: Path,
    training_years: Sequence[int] = (2022, 2023),
    detection_year: int = 2024,
    all_years: Sequence[int] = tuple(range(2022, 2027)),
) -> Dict[str, Any]:
    manifest_path = output_dir / "snapshot_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["source_hashes"] = {
        str(year): sha256_file(raw_dir / GENERIC_FILE_PATTERN.format(year=year))
        for year in all_years
    }
    artifact_names = [
        "skill_snapshot.json",
        "position_snapshot.json",
        "normalized_jds_2022_2026_historical_snapshot.jsonl",
        "normalization_report.json",
    ]
    manifest["artifact_hashes"] = {
        name: sha256_file(output_dir / name)
        for name in artifact_names if (output_dir / name).exists()
    }
    future_years = [year for year in all_years if year > detection_year]
    manifest["audit_statement"] = (
        f"{','.join(map(str, training_years))}用于基础词表与岗位基线；"
        f"{detection_year}仅用于检测时OOV词发现；"
        f"{','.join(map(str, future_years)) or '无未来年份'}不参与词表、岗位基线、IDF、阈值或候选构建。"
    )
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def collect_vocabulary_stats(
    raw_dir: Path,
    years: Sequence[int],
) -> Tuple[Dict[str, Counter[str]], Dict[str, Set[str]], Dict[str, Set[str]], Counter[str], Dict[str, Counter[str]]]:
    variants: Dict[str, Counter[str]] = defaultdict(Counter)
    documents: Dict[str, Set[str]] = defaultdict(set)
    companies: Dict[str, Set[str]] = defaultdict(set)
    keyword_df: Counter[str] = Counter()
    title_variants: Dict[str, Counter[str]] = defaultdict(Counter)
    seen_hashes: Set[str] = set()
    for year in years:
        for row_no, row in enumerate(iter_year_rows(raw_dir, year), start=1):
            company = clean_text(row.get("企业名称"))
            title = clean_text(row.get("招聘岗位"))
            description = clean_text(row.get("职位描述"))
            digest = hashlib.sha1(f"{year}|{company}|{title}|{description}".encode("utf-8")).hexdigest()
            if digest in seen_hashes:
                continue
            seen_hashes.add(digest)
            doc_id = f"{year}:{row_no}:{digest[:12]}"
            local_keys: Set[str] = set()
            for token, _, _ in extract_ascii_terms(description):
                key = token.lower()
                variants[key][token] += 1
                local_keys.add(key)
            for key in local_keys:
                documents[key].add(doc_id)
                if company:
                    companies[key].add(company)
            keyword_df.update(set(split_keywords(row.get("人工智能关键词"))))
            key = title_key(title)
            if key:
                title_variants[key][title] += 1
    return variants, documents, companies, keyword_df, title_variants


def choose_canonical(variant_counts: Counter[str]) -> str:
    return sorted(variant_counts.items(), key=lambda item: (-item[1], -len(item[0]), item[0]))[0][0]


def build_snapshot(
    raw_dir: Path,
    output_dir: Path,
    training_years: Sequence[int] = (2022, 2023),
    detection_year: int = 2024,
) -> Dict[str, Any]:
    train = collect_vocabulary_stats(raw_dir, training_years)
    detection = collect_vocabulary_stats(raw_dir, [detection_year])
    train_variants, train_docs, train_companies, train_keywords, train_titles = train
    det_variants, det_docs, det_companies, det_keywords, _ = detection

    selected: Dict[str, Dict[str, Any]] = {}
    for key, counts in train_variants.items():
        df = len(train_docs[key])
        company_count = len(train_companies[key])
        canonical = choose_canonical(counts)
        simple_title_word = canonical.isalpha() and canonical[:1].isupper() and canonical[1:].islower()
        if df >= 10 and company_count >= 5 and (not simple_title_word or df >= 30):
            selected[key] = {
                "canonical": canonical,
                "aliases": sorted(counts),
                "source": "train_" + "_".join(map(str, training_years)),
                "train_df": df,
                "detection_df": len(det_docs.get(key, set())),
                "company_count": company_count,
            }
    for key, counts in det_variants.items():
        if key in selected:
            selected[key]["aliases"] = sorted(set(selected[key]["aliases"]) | set(counts))
            selected[key]["detection_df"] = len(det_docs[key])
            continue
        df = len(det_docs[key])
        company_count = len(det_companies[key])
        canonical = choose_canonical(counts)
        simple_title_word = canonical.isalpha() and canonical[:1].isupper() and canonical[1:].islower()
        if df >= 10 and company_count >= 5 and (not simple_title_word or df >= 20):
            selected[key] = {
                "canonical": canonical,
                "aliases": sorted(counts),
                "source": f"detection_oov_{detection_year}",
                "train_df": len(train_docs.get(key, set())),
                "detection_df": df,
                "company_count": company_count,
            }

    # 仅做可解释的英文复数归并，例如 Agents -> Agent；不做语义词典扩展。
    for key in list(selected):
        singular = key[:-1] if key.endswith("s") and len(key) > 3 else ""
        if singular and singular in selected:
            target = selected[singular]
            source = selected.pop(key)
            target["aliases"] = sorted(set(target["aliases"]) | set(source["aliases"]))
            target["train_df"] += source["train_df"]
            target["detection_df"] += source["detection_df"]
            target["company_count"] = max(target["company_count"], source["company_count"])

    # 原始“人工智能关键词”是年度输入字段，不来自未来字典；直接作为中文高层技能。
    chinese_keywords = []
    for value in sorted(set(train_keywords) | set(det_keywords)):
        if value.strip().lower() in STOPWORDS:
            continue
        train_df = train_keywords[value]
        detection_df = det_keywords[value]
        if train_df >= 3 or detection_df >= 5:
            chinese_keywords.append({
                "canonical": value,
                "aliases": [value],
                "source": "raw_ai_keyword_column",
                "train_df": train_df,
                "detection_df": detection_df,
            })

    positions = {}
    for key, counts in train_titles.items():
        frequency = sum(counts.values())
        if frequency >= 2:
            positions[key] = {
                "canonical": choose_canonical(counts),
                "aliases": sorted(counts),
                "train_frequency": frequency,
            }

    skill_rows = sorted(selected.values(), key=lambda row: (row["canonical"].lower(), row["canonical"]))
    snapshot = {
        "snapshot_type": "historical_detection_snapshot",
        "training_years": list(training_years),
        "detection_year": detection_year,
        "years": sorted(set(training_years) | {detection_year}),
        "future_years_used": [],
        "future_data_used": False,
        "llm_called": False,
        "skill_method": "generic contextual ASCII identifier mining + raw AI keyword column",
        "position_method": f"{','.join(map(str, training_years))} cleaned exact-title frequency grouping",
        "responsibility_dictionary_used": False,
        "scenario_dictionary_used": False,
        "ascii_skill_count": len(skill_rows),
        "chinese_keyword_count": len(chinese_keywords),
        "position_count": len(positions),
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "skill_snapshot.json").write_text(json.dumps({
        "ascii_skills": skill_rows,
        "chinese_keywords": chinese_keywords,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "position_snapshot.json").write_text(
        json.dumps({"positions": positions}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_dir / "snapshot_manifest.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return snapshot


class SnapshotSkillMatcher:
    def __init__(self, skill_path: Path) -> None:
        data = json.loads(skill_path.read_text(encoding="utf-8"))
        self.alias_lookup: Dict[str, Dict[str, Any]] = {}
        for row in data.get("ascii_skills", []):
            for alias in set(row.get("aliases") or [row["canonical"]]):
                self.alias_lookup.setdefault(alias.lower(), row)
        self.chinese_lookup = {
            row["canonical"].lower(): row for row in data.get("chinese_keywords", [])
        }
        chinese_aliases = sorted(
            (row["canonical"] for row in data.get("chinese_keywords", [])),
            key=lambda value: (-len(value), value),
        )
        self.chinese_pattern = re.compile(
            "|".join(re.escape(value) for value in chinese_aliases), re.IGNORECASE
        ) if chinese_aliases else None

    def match(self, source: str) -> List[Tuple[re.Match[str], Dict[str, Any]]]:
        matches: List[Tuple[re.Match[str], Dict[str, Any]]] = []
        # 用通用标识符正则扫描一次，再O(1)查冻结别名表；避免数千候选组成大正则。
        for match in ASCII_TOKEN.finditer(source):
            row = self.alias_lookup.get(match.group(1).strip("._-/").lower())
            if row:
                matches.append((match, row))
        if self.chinese_pattern:
            for match in self.chinese_pattern.finditer(source):
                row = self.chinese_lookup.get(match.group().lower())
                if row:
                    matches.append((match, row))
        return matches


def normalize_all_years(
    raw_dir: Path,
    output_dir: Path,
    all_years: Sequence[int] = tuple(range(2022, 2027)),
) -> Dict[str, Any]:
    skill_matcher = SnapshotSkillMatcher(output_dir / "skill_snapshot.json")
    position_data = json.loads((output_dir / "position_snapshot.json").read_text(encoding="utf-8"))
    positions = position_data["positions"]
    output_path = output_dir / "normalized_jds_2022_2026_historical_snapshot.jsonl"
    stats: Counter[str] = Counter()
    year_counts: Counter[int] = Counter()
    seen: Set[str] = set()
    with output_path.open("w", encoding="utf-8", newline="\n") as output:
        for year in all_years:
            for row in iter_year_rows(raw_dir, year):
                company = clean_text(row.get("企业名称"))
                raw_title = clean_text(row.get("招聘岗位"))
                description = clean_text(row.get("职位描述"))
                digest = hashlib.sha1(f"{year}|{company}|{raw_title}|{description}".encode("utf-8")).hexdigest().upper()
                stats["source_rows"] += 1
                if digest in seen:
                    stats["exact_duplicates_removed"] += 1
                    continue
                seen.add(digest)
                matched_skills = []
                for match, skill_row in skill_matcher.match(description):
                    canonical = skill_row["canonical"]
                    start = max(0, match.start() - 90)
                    end = min(len(description), match.end() + 90)
                    matched_skills.append({
                        "raw_skill": match.group(),
                        "skill_id": stable_id("HSKILL", canonical),
                        "standard_name": canonical,
                        "category": "historical_open_vocabulary",
                        "parent_skill": "historical_snapshot",
                        "evidence": description[start:end],
                        "confidence": 0.78,
                        "is_pending": False,
                    })
                # 保证同一标准技能只保留一次。
                unique = {}
                for item in matched_skills:
                    unique.setdefault(item["skill_id"], item)
                matched_skills = list(unique.values())
                pkey = title_key(raw_title)
                position = positions.get(pkey)
                pending = position is None
                standard_job_name = position["canonical"] if position else raw_title or "待归一化岗位"
                record = {
                    "jd_id": f"HJD{year}_{digest[:14]}",
                    "year": year,
                    "raw_job_title": raw_title,
                    "company": company or None,
                    "city": clean_text(row.get("工作城市")) or None,
                    "cleaned_description": description,
                    "standard_job_id": stable_id("HJOB", standard_job_name),
                    "standard_job_name": standard_job_name,
                    "job_is_pending": pending,
                    "normalized_skills": matched_skills,
                    "unique_skill_ids": sorted(unique),
                    "unique_skill_names": [item["standard_name"] for item in matched_skills],
                    "normalized_responsibilities": [],
                    "unique_responsibility_ids": [],
                    "unique_responsibility_names": [],
                    "normalized_scenarios": [],
                    "unique_scenario_ids": [],
                    "unique_scenario_names": [],
                    "historical_snapshot": True,
                }
                output.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
                stats["output_rows"] += 1
                stats["skilled_rows"] += bool(matched_skills)
                stats["mapped_job_rows"] += not pending
                year_counts[year] += 1
    report = {
        "output_file": str(output_path.resolve()),
        "year_counts": dict(sorted(year_counts.items())),
        **dict(stats),
        "future_vocabulary_learning": False,
        "llm_called": False,
    }
    (output_dir / "normalization_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="构建2024历史检测快照并归一化2022—2026")
    parser.add_argument("--raw-dir", default=str(DEFAULT_RAW_DIR))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--training-years", nargs="+", type=int, default=[2022, 2023])
    parser.add_argument("--detection-year", type=int, default=2024)
    parser.add_argument("--all-years", nargs="+", type=int, default=list(range(2022, 2027)))
    parser.add_argument("--skip-normalize", action="store_true")
    parser.add_argument("--audit-only", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_dir = Path(args.output_dir)
    if args.audit_only:
        print(json.dumps(finalize_audit(
            Path(args.raw_dir), output_dir, args.training_years, args.detection_year, args.all_years,
        ), ensure_ascii=False, indent=2))
        return
    if max(args.training_years) >= args.detection_year:
        raise ValueError("training-years 必须全部早于 detection-year")
    snapshot = build_snapshot(Path(args.raw_dir), output_dir, args.training_years, args.detection_year)
    result = {"snapshot": snapshot}
    if not args.skip_normalize:
        result["normalization"] = normalize_all_years(Path(args.raw_dir), output_dir, args.all_years)
        result["audit"] = finalize_audit(
            Path(args.raw_dir), output_dir, args.training_years, args.detection_year, args.all_years,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
