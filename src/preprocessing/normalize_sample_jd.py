#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
把 2022-2026 小样本结构化 JD 按归一化字典进行标准化。

输入：
  - 人工智能岗位招聘数据_YYYY小样本_结构化抽取.json
  - 岗位名称归一化字典_2022-2026小样本.json
  - 技能归一化字典_2022-2026小样本.json
  - 职责类别归一化字典_2022-2026小样本.json
  - 应用场景归一化字典_2022-2026小样本.json
  - 学历经验归一化规则与映射_2022-2026小样本.json

输出：
  - normalized_jds_2022_2026.json
  - normalized_jds_2022_2026.jsonl
  - normalized_skill_occurrences.csv
  - normalized_responsibility_occurrences.csv
  - normalized_scenario_occurrences.csv
  - normalized_job_records.csv

用法（在项目根目录执行）：
  .\.venv\Scripts\python.exe src\preprocessing\normalize_sample_jd.py
  .\.venv\Scripts\python.exe src\preprocessing\normalize_sample_jd.py --data-dir data\samples\2022_2026\structured --dict-dir data\dictionaries\sample_2022_2026 --out-dir data\processed\sample_2022_2026
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def dump_json(obj: Any, path: Path) -> None:
    with path.open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def norm_text(x: Any) -> str:
    """用于字典匹配的轻量规范化：去首尾空白、压缩空白、去末尾常见标点。"""
    if x is None:
        return ""
    s = str(x).strip()
    s = re.sub(r"\s+", " ", s)
    s = s.strip("。；;，,、 ")
    return s


def key_text(x: Any) -> str:
    """更强一点的匹配 key：小写、移除空白和常见分隔符。"""
    s = norm_text(x).lower()
    s = re.sub(r"[\s_\-./]+", "", s)
    return s


def first_existing(paths: Iterable[Path]) -> Optional[Path]:
    for p in paths:
        if p.exists():
            return p
    return None


def write_csv(path: Path, rows: List[Dict[str, Any]], fieldnames: List[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})


def as_year(value: Any) -> Optional[int]:
    try:
        return int(value)
    except Exception:
        return None


class DictionaryMatcher:
    def __init__(self, dict_dir: Path):
        self.data_dir = dict_dir
        self.job_dict = load_json(dict_dir / "岗位名称归一化字典_2022-2026小样本.json")
        self.skill_dict = load_json(dict_dir / "技能归一化字典_2022-2026小样本.json")
        self.resp_dict = load_json(dict_dir / "职责类别归一化字典_2022-2026小样本.json")
        self.scene_dict = load_json(dict_dir / "应用场景归一化字典_2022-2026小样本.json")
        self.edu_exp_dict = load_json(dict_dir / "学历经验归一化规则与映射_2022-2026小样本.json")

        self.job_by_id = {x["standard_job_id"]: x for x in self.job_dict.get("job_dictionary", [])}
        self.skill_by_id = {x["skill_id"]: x for x in self.skill_dict.get("skill_dictionary", [])}
        self.resp_by_id = {x["responsibility_id"]: x for x in self.resp_dict.get("responsibility_taxonomy", [])}
        self.scene_by_id = {x["scenario_id"]: x for x in self.scene_dict.get("scenario_dictionary", [])}

        self.job_map = self._build_job_map()
        self.skill_map = self._build_skill_map()
        self.resp_map = self._build_resp_map()
        self.scene_map_by_jd, self.scene_map_global = self._build_scene_map()
        self.education_by_jd = {x.get("jd_id"): x for x in self.edu_exp_dict.get("education_mappings", [])}
        self.experience_by_jd = {x.get("jd_id"): x for x in self.edu_exp_dict.get("experience_mappings", [])}

    def _build_job_map(self) -> Dict[str, Dict[str, Any]]:
        m: Dict[str, Dict[str, Any]] = {}
        for row in self.job_dict.get("raw_job_mappings", []):
            raw = row.get("raw_name")
            sid = row.get("standard_job_id")
            if not raw or not sid:
                continue
            std = self.job_by_id.get(sid, {})
            payload = {
                "standard_job_id": sid,
                "standard_name": row.get("standard_name") or std.get("standard_name"),
                "job_family": std.get("job_family"),
                "confidence": row.get("confidence", std.get("confidence")),
            }
            m[norm_text(raw)] = payload
            m[key_text(raw)] = payload
        for std in self.job_dict.get("job_dictionary", []):
            for alias in std.get("aliases", []):
                payload = {
                    "standard_job_id": std.get("standard_job_id"),
                    "standard_name": std.get("standard_name"),
                    "job_family": std.get("job_family"),
                    "confidence": std.get("confidence"),
                }
                m.setdefault(norm_text(alias), payload)
                m.setdefault(key_text(alias), payload)
        return m

    def _build_skill_map(self) -> Dict[str, Dict[str, Any]]:
        m: Dict[str, Dict[str, Any]] = {}
        for row in self.skill_dict.get("raw_skill_mappings", []):
            raw = row.get("raw_skill") or row.get("raw_name")
            sid = row.get("skill_id")
            if not raw or not sid:
                continue
            std = self.skill_by_id.get(sid, {})
            payload = {
                "skill_id": sid,
                "standard_name": row.get("standard_name") or std.get("standard_name"),
                "category": std.get("category"),
                "parent_skill": std.get("parent_skill"),
                "confidence": row.get("confidence", std.get("confidence")),
            }
            m[norm_text(raw)] = payload
            m[key_text(raw)] = payload
        for std in self.skill_dict.get("skill_dictionary", []):
            for alias in std.get("aliases", []):
                payload = {
                    "skill_id": std.get("skill_id"),
                    "standard_name": std.get("standard_name"),
                    "category": std.get("category"),
                    "parent_skill": std.get("parent_skill"),
                    "confidence": std.get("confidence"),
                }
                m.setdefault(norm_text(alias), payload)
                m.setdefault(key_text(alias), payload)
        return m

    def _build_resp_map(self) -> Dict[str, Dict[str, Any]]:
        m: Dict[str, Dict[str, Any]] = {}
        for row in self.resp_dict.get("mappings", []):
            raw = row.get("raw_responsibility")
            rid = row.get("responsibility_id")
            if not raw or not rid:
                continue
            std = self.resp_by_id.get(rid, {})
            payload = {
                "responsibility_id": rid,
                "standard_name": std.get("standard_name"),
                "confidence": row.get("confidence"),
            }
            m[norm_text(raw)] = payload
            m[key_text(raw)] = payload
        return m

    def _build_scene_map(self) -> Tuple[Dict[Tuple[str, str], Dict[str, Any]], Dict[str, Dict[str, Any]]]:
        by_jd: Dict[Tuple[str, str], Dict[str, Any]] = {}
        global_map: Dict[str, Dict[str, Any]] = {}
        for row in self.scene_dict.get("raw_scenario_mappings", []):
            raw = row.get("raw_scenario")
            sid = row.get("scenario_id")
            jd_id = row.get("jd_id")
            if not raw or not sid:
                continue
            std = self.scene_by_id.get(sid, {})
            payload = {
                "scenario_id": sid,
                "standard_name": std.get("standard_name"),
                "confidence": row.get("confidence", std.get("confidence")),
            }
            if jd_id:
                by_jd[(str(jd_id), norm_text(raw))] = payload
                by_jd[(str(jd_id), key_text(raw))] = payload
            # 只有第一次出现时设置全局映射，避免同名多义被后续覆盖
            global_map.setdefault(norm_text(raw), payload)
            global_map.setdefault(key_text(raw), payload)
        for std in self.scene_dict.get("scenario_dictionary", []):
            for alias in std.get("aliases", []):
                payload = {
                    "scenario_id": std.get("scenario_id"),
                    "standard_name": std.get("standard_name"),
                    "confidence": std.get("confidence"),
                }
                global_map.setdefault(norm_text(alias), payload)
                global_map.setdefault(key_text(alias), payload)
        return by_jd, global_map

    def match_job(self, raw_title: str) -> Dict[str, Any]:
        return self.job_map.get(norm_text(raw_title)) or self.job_map.get(key_text(raw_title)) or {
            "standard_job_id": None,
            "standard_name": None,
            "job_family": None,
            "confidence": 0.0,
            "is_pending": True,
        }

    def match_skill(self, raw_skill: str) -> Dict[str, Any]:
        return self.skill_map.get(norm_text(raw_skill)) or self.skill_map.get(key_text(raw_skill)) or {
            "skill_id": None,
            "standard_name": None,
            "category": None,
            "parent_skill": None,
            "confidence": 0.0,
            "is_pending": True,
        }

    def match_resp(self, raw_resp: str) -> Dict[str, Any]:
        return self.resp_map.get(norm_text(raw_resp)) or self.resp_map.get(key_text(raw_resp)) or {
            "responsibility_id": None,
            "standard_name": None,
            "confidence": 0.0,
            "is_pending": True,
        }

    def match_scene(self, jd_id: str, raw_scene: str) -> Dict[str, Any]:
        return (
            self.scene_map_by_jd.get((jd_id, norm_text(raw_scene)))
            or self.scene_map_by_jd.get((jd_id, key_text(raw_scene)))
            or self.scene_map_global.get(norm_text(raw_scene))
            or self.scene_map_global.get(key_text(raw_scene))
            or {"scenario_id": None, "standard_name": None, "confidence": 0.0, "is_pending": True}
        )


def iter_skill_items(jd: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    for source_field, source_type in [("required_skills", "required"), ("preferred_skills", "preferred")]:
        for item in jd.get(source_field, []) or []:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if not name:
                continue
            yield {
                "raw_skill": name,
                "source_type": source_type,
                "raw_category": item.get("category"),
                "evidence": item.get("evidence"),
            }
    for tool in jd.get("tools", []) or []:
        if isinstance(tool, dict):
            name = tool.get("name") or tool.get("tool") or tool.get("standard_name")
        else:
            name = str(tool)
        if name:
            yield {"raw_skill": name, "source_type": "tool", "raw_category": "平台工具", "evidence": ""}


def iter_responsibility_items(jd: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    for item in jd.get("responsibilities", []) or []:
        if isinstance(item, dict):
            raw = item.get("name") or item.get("evidence")
            evidence = item.get("evidence")
        else:
            raw = str(item)
            evidence = str(item)
        if raw:
            yield {"raw_responsibility": raw, "evidence": evidence}


def iter_scenario_items(jd: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    for item in jd.get("application_scenarios", []) or []:
        if isinstance(item, dict):
            raw = item.get("name") or item.get("evidence")
            evidence = item.get("evidence")
        else:
            raw = str(item)
            evidence = str(item)
        if raw:
            yield {"raw_scenario": raw, "evidence": evidence}


def load_jd_files(data_dir: Path, jd_files: Optional[List[str]]) -> List[Dict[str, Any]]:
    if jd_files:
        paths = [Path(x) if Path(x).is_absolute() else data_dir / x for x in jd_files]
    else:
        paths = []
        for year in range(2022, 2027):
            p = first_existing([
                data_dir / f"人工智能岗位招聘数据_{year}小样本_结构化抽取.json",
                data_dir / f"人工智能岗位招聘数据_{year}小样本_结构化抽取(1).json",
            ])
            if not p:
                raise FileNotFoundError(f"未找到 {year} 年结构化抽取 JSON")
            paths.append(p)

    records: List[Dict[str, Any]] = []
    for p in paths:
        data = load_json(p)
        if isinstance(data, dict):
            # 兼容 {records: [...]} 或 {data: [...]} 的情况
            data = data.get("records") or data.get("data") or data.get("items") or []
        if not isinstance(data, list):
            raise ValueError(f"文件不是 JD 列表格式：{p}")
        records.extend(data)
    return records


def normalize_records(records: List[Dict[str, Any]], matcher: DictionaryMatcher) -> List[Dict[str, Any]]:
    normalized: List[Dict[str, Any]] = []
    for jd in records:
        jd_id = str(jd.get("jd_id", ""))
        year = as_year(jd.get("year"))
        raw_title = jd.get("raw_job_title") or jd.get("job_title") or ""

        job_match = matcher.match_job(raw_title)
        edu = matcher.education_by_jd.get(jd_id, {})
        exp = matcher.experience_by_jd.get(jd_id, {})

        norm_skills = []
        seen_skill_ids = set()
        unique_skill_names = []
        for item in iter_skill_items(jd):
            raw_skill = norm_text(item["raw_skill"])
            match = matcher.match_skill(raw_skill)
            row = {
                "raw_skill": raw_skill,
                "skill_id": match.get("skill_id"),
                "standard_name": match.get("standard_name"),
                "category": match.get("category") or item.get("raw_category"),
                "parent_skill": match.get("parent_skill"),
                "source_type": item.get("source_type"),
                "evidence": item.get("evidence"),
                "confidence": match.get("confidence"),
                "is_pending": bool(match.get("is_pending")),
            }
            norm_skills.append(row)
            if row["skill_id"] and row["skill_id"] not in seen_skill_ids:
                seen_skill_ids.add(row["skill_id"])
                unique_skill_names.append(row["standard_name"])

        norm_resps = []
        seen_resp_ids = set()
        unique_resp_names = []
        for item in iter_responsibility_items(jd):
            raw_resp = norm_text(item["raw_responsibility"])
            # 优先用 name；如未匹配，再用 evidence
            match = matcher.match_resp(raw_resp)
            if match.get("is_pending") and item.get("evidence"):
                match = matcher.match_resp(item["evidence"])
            row = {
                "raw_responsibility": raw_resp,
                "responsibility_id": match.get("responsibility_id"),
                "standard_name": match.get("standard_name"),
                "evidence": item.get("evidence"),
                "confidence": match.get("confidence"),
                "is_pending": bool(match.get("is_pending")),
            }
            norm_resps.append(row)
            if row["responsibility_id"] and row["responsibility_id"] not in seen_resp_ids:
                seen_resp_ids.add(row["responsibility_id"])
                unique_resp_names.append(row["standard_name"])

        norm_scenes = []
        seen_scene_ids = set()
        unique_scene_names = []
        for item in iter_scenario_items(jd):
            raw_scene = norm_text(item["raw_scenario"])
            match = matcher.match_scene(jd_id, raw_scene)
            row = {
                "raw_scenario": raw_scene,
                "scenario_id": match.get("scenario_id"),
                "standard_name": match.get("standard_name"),
                "evidence": item.get("evidence"),
                "confidence": match.get("confidence"),
                "is_pending": bool(match.get("is_pending")),
            }
            norm_scenes.append(row)
            if row["scenario_id"] and row["scenario_id"] not in seen_scene_ids:
                seen_scene_ids.add(row["scenario_id"])
                unique_scene_names.append(row["standard_name"])

        record = {
            "jd_id": jd_id,
            "year": year,
            "raw_job_title": raw_title,
            "company": jd.get("company"),
            "standard_job_id": job_match.get("standard_job_id"),
            "standard_job_name": job_match.get("standard_name"),
            "job_family": job_match.get("job_family"),
            "job_normalization_confidence": job_match.get("confidence"),
            "job_is_pending": bool(job_match.get("is_pending")),
            "normalized_education": {
                "raw_education": edu.get("raw_education", jd.get("education")),
                "normalized_min_education": edu.get("normalized_min_education"),
                "education_level": edu.get("education_level"),
                "confidence": edu.get("confidence"),
            },
            "normalized_experience": {
                "raw_experience": exp.get("raw", jd.get("experience_years")),
                "min_years": exp.get("min_years"),
                "max_years": exp.get("max_years"),
                "experience_type": exp.get("experience_type"),
                "confidence": exp.get("confidence"),
            },
            "normalized_skills": norm_skills,
            "unique_skill_ids": sorted(seen_skill_ids),
            "unique_skill_names": unique_skill_names,
            "normalized_responsibilities": norm_resps,
            "unique_responsibility_ids": sorted(seen_resp_ids),
            "unique_responsibility_names": unique_resp_names,
            "normalized_scenarios": norm_scenes,
            "unique_scenario_ids": sorted(seen_scene_ids),
            "unique_scenario_names": unique_scene_names,
        }
        normalized.append(record)
    return normalized


def export_long_tables(records: List[Dict[str, Any]], out_dir: Path) -> None:
    job_rows: List[Dict[str, Any]] = []
    skill_rows: List[Dict[str, Any]] = []
    resp_rows: List[Dict[str, Any]] = []
    scene_rows: List[Dict[str, Any]] = []

    for r in records:
        base = {
            "jd_id": r.get("jd_id"),
            "year": r.get("year"),
            "raw_job_title": r.get("raw_job_title"),
            "standard_job_id": r.get("standard_job_id"),
            "standard_job_name": r.get("standard_job_name"),
            "job_family": r.get("job_family"),
        }
        job_rows.append({
            **base,
            "job_normalization_confidence": r.get("job_normalization_confidence"),
            "job_is_pending": r.get("job_is_pending"),
            "normalized_min_education": r.get("normalized_education", {}).get("normalized_min_education"),
            "education_level": r.get("normalized_education", {}).get("education_level"),
            "min_years": r.get("normalized_experience", {}).get("min_years"),
            "max_years": r.get("normalized_experience", {}).get("max_years"),
            "experience_type": r.get("normalized_experience", {}).get("experience_type"),
        })
        for s in r.get("normalized_skills", []):
            skill_rows.append({**base, **s})
        for resp in r.get("normalized_responsibilities", []):
            resp_rows.append({**base, **resp})
        for scene in r.get("normalized_scenarios", []):
            scene_rows.append({**base, **scene})

    write_csv(out_dir / "normalized_job_records.csv", job_rows, [
        "jd_id", "year", "raw_job_title", "standard_job_id", "standard_job_name", "job_family",
        "job_normalization_confidence", "job_is_pending", "normalized_min_education", "education_level",
        "min_years", "max_years", "experience_type",
    ])
    write_csv(out_dir / "normalized_skill_occurrences.csv", skill_rows, [
        "jd_id", "year", "raw_job_title", "standard_job_id", "standard_job_name", "job_family",
        "raw_skill", "skill_id", "standard_name", "category", "parent_skill", "source_type",
        "evidence", "confidence", "is_pending",
    ])
    write_csv(out_dir / "normalized_responsibility_occurrences.csv", resp_rows, [
        "jd_id", "year", "raw_job_title", "standard_job_id", "standard_job_name", "job_family",
        "raw_responsibility", "responsibility_id", "standard_name", "evidence", "confidence", "is_pending",
    ])
    write_csv(out_dir / "normalized_scenario_occurrences.csv", scene_rows, [
        "jd_id", "year", "raw_job_title", "standard_job_id", "standard_job_name", "job_family",
        "raw_scenario", "scenario_id", "standard_name", "evidence", "confidence", "is_pending",
    ])


def main() -> None:
    parser = argparse.ArgumentParser(description="对 JD 小样本按归一化字典进行标准化")
    script_dir = Path(__file__).resolve().parent
    workspace_root = script_dir.parents[1]
    parser.add_argument("--data-dir", default=str(workspace_root / "data" / "samples" / "2022_2026" / "structured"), help="结构化抽取 JSON 所在目录")
    parser.add_argument("--dict-dir", default=str(workspace_root / "data" / "dictionaries" / "sample_2022_2026"), help="归一化字典所在目录")
    parser.add_argument("--out-dir", default=str(workspace_root / "data" / "processed" / "sample_2022_2026"), help="输出目录")
    parser.add_argument("--jd-files", nargs="*", default=None, help="可选：指定 JD 结构化 JSON 文件名/路径；不指定则默认读取 2022-2026 五个文件")
    args = parser.parse_args()

    data_dir = Path(args.data_dir).resolve()
    dict_dir = Path(args.dict_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    matcher = DictionaryMatcher(dict_dir)
    raw_records = load_jd_files(data_dir, args.jd_files)
    normalized = normalize_records(raw_records, matcher)

    payload = {
        "metadata": {
            "record_count": len(normalized),
            "years": sorted({r.get("year") for r in normalized if r.get("year") is not None}),
            "description": "JD records normalized by job, skill, responsibility, scenario, education and experience dictionaries.",
        },
        "records": normalized,
    }
    dump_json(payload, out_dir / "normalized_jds_2022_2026.json")
    with (out_dir / "normalized_jds_2022_2026.jsonl").open("w", encoding="utf-8") as f:
        for r in normalized:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    export_long_tables(normalized, out_dir)
    print(f"完成归一化：{len(normalized)} 条 JD")
    print(f"输出目录：{out_dir}")


if __name__ == "__main__":
    main()
