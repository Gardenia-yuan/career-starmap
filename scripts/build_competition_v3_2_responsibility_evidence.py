#!/usr/bin/env python3
"""Build evidence-only responsibility snippets for all frozen 2026 candidates."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PARENT = ROOT / "outputs" / "full_2022_2026_v3_1"
OUT = ROOT / "outputs" / "competition_v3_2"
CANDIDATES = PARENT / "discovery_current" / "候选新岗位发现结果表.json"
JD_EVIDENCE = PARENT / "discovery_current" / "JD证据表.json"
STRUCTURED = PARENT / "structured" / "structured_jds.jsonl"
DUPLICATE_AWARE = PARENT / "duplicate_aware" / "structured_jds_t15_slim.jsonl"
T28 = OUT / "audits" / "V32_T28_story_protocol.json"

START = re.compile(
    r"(?:岗位职责|职位职责|工作职责|职责描述|职位描述|岗位描述|工作内容|主要职责|岗位内容)\s*[:：]?",
    re.IGNORECASE,
)
STOP = re.compile(
    r"(?:任职要求|岗位要求|任职资格|职位要求|资格要求|任职条件|岗位资格|我们希望|职位福利|福利待遇|工作要求)\s*[:：]?",
    re.IGNORECASE,
)
ACTION = re.compile(r"负责|参与|建设|设计|开发|维护|推动|实现|搭建|优化|研究|制定|支撑|落地|管理|分析")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def text_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def extract_verbatim(text: str) -> tuple[str | None, str]:
    if not text:
        return None, "NO_TEXT"
    start = START.search(text)
    if start:
        stop = STOP.search(text, start.end())
        end = stop.start() if stop else min(len(text), start.end() + 900)
        section = text[start.start():end].strip()
        if len(section) >= 12:
            return section[:900].rstrip(), "EXPLICIT_SECTION"
    stop = STOP.search(text)
    search_end = stop.start() if stop else len(text)
    prefix = text[:search_end]
    for match in re.finditer(r"[^；;。\n]{8,320}[；;。]?", prefix):
        clause = match.group(0).strip()
        if ACTION.search(clause):
            return clause, "ACTION_CLAUSE_FALLBACK"
    return None, "NO_RESPONSIBILITY_SIGNAL"


def main() -> None:
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    parent_paths = [CANDIDATES, JD_EVIDENCE, STRUCTURED, DUPLICATE_AWARE]
    hashes_before = {path.relative_to(ROOT).as_posix(): sha256(path) for path in parent_paths}
    t28 = read_json(T28)
    if t28.get("status") != "PASS":
        raise RuntimeError("V32-T28 must pass before responsibility evidence extraction")

    candidates = read_json(CANDIDATES)
    evidence = read_json(JD_EVIDENCE)
    evidence_by_candidate: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    needed_jd_ids: set[str] = set()
    for row in evidence:
        candidate_id = str(row.get("candidate_id") or "")
        jd_id = str(row.get("jd_id") or "")
        if candidate_id and jd_id:
            evidence_by_candidate[candidate_id][jd_id].append(row)
            needed_jd_ids.add(jd_id)

    independent: dict[str, dict[str, Any]] = {}
    with DUPLICATE_AWARE.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            jd_id = str(row.get("jd_id") or "")
            if jd_id in needed_jd_ids and int(row.get("year") or 0) == 2026:
                independent[jd_id] = row

    structured: dict[str, dict[str, Any]] = {}
    with STRUCTURED.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            jd_id = str(row.get("jd_id") or "")
            if jd_id in needed_jd_ids:
                structured[jd_id] = row

    rows = []
    trace_failures = []
    content_hash_mismatches = []
    for candidate in candidates:
        legacy_id = str(candidate["candidate_id"])
        stable_id = str(candidate["stable_candidate_id"])
        options = []
        for jd_id, links in evidence_by_candidate.get(legacy_id, {}).items():
            record = structured.get(jd_id)
            if not record:
                continue
            snippet, extraction_method = extract_verbatim(str(record.get("jd_text") or ""))
            independent_row = independent.get(jd_id) or {}
            evidence_hashes = {str(link.get("content_hash") or "") for link in links if link.get("content_hash")}
            source_hash = str(record.get("content_hash") or "")
            hash_match = not evidence_hashes or evidence_hashes == {source_hash}
            if not hash_match:
                content_hash_mismatches.append({"candidate_id": stable_id, "jd_id": jd_id})
            traceable = bool(snippet and snippet in str(record.get("jd_text") or ""))
            if snippet and not traceable:
                trace_failures.append({"candidate_id": stable_id, "jd_id": jd_id})
            options.append({
                "jd_id": jd_id,
                "company": record.get("company_name") or record.get("company"),
                "raw_job_title": record.get("raw_job_title"),
                "publish_time": record.get("publish_time"),
                "source_name": record.get("source_name"),
                "source_content_hash": source_hash,
                "source_hash_matches_candidate_evidence": hash_match,
                "counts_as_independent_support": bool(independent_row.get("counts_as_independent_support", True)),
                "duplicate_cluster_id": independent_row.get("duplicate_cluster_id"),
                "matched_candidate_skills": sorted({str(link.get("standard_item") or "") for link in links if link.get("standard_item")}),
                "extraction_method": extraction_method,
                "verbatim_snippet": snippet,
                "snippet_sha256": text_sha256(snippet) if snippet else None,
                "verbatim_traceable_to_frozen_jd": traceable if snippet else None,
            })
        options.sort(key=lambda row: (
            not row["counts_as_independent_support"],
            row["verbatim_snippet"] is None,
            -len(row["matched_candidate_skills"]),
            str(row["company"] or ""),
            str(row["jd_id"]),
        ))
        selected = []
        seen_companies = set()
        for row in options:
            company = str(row.get("company") or "")
            if row["verbatim_snippet"] and company not in seen_companies:
                selected.append(row)
                seen_companies.add(company)
            if len(selected) >= 5:
                break
        if len(selected) < 3:
            selected_ids = {row["jd_id"] for row in selected}
            for row in options:
                if row["verbatim_snippet"] and row["jd_id"] not in selected_ids:
                    selected.append(row)
                    selected_ids.add(row["jd_id"])
                if len(selected) >= 3:
                    break
        methods = sorted({row["extraction_method"] for row in selected})
        status = "EVIDENCE_PRESENT" if selected else "MISSING_VERBATIM_RESPONSIBILITY_EVIDENCE"
        rows.append({
            "stable_candidate_id": stable_id,
            "legacy_candidate_id": legacy_id,
            "tentative_name": candidate.get("tentative_name"),
            "machine_classification": candidate.get("classification"),
            "responsibility_evidence_status": status,
            "evidence_role": "RAW_VERBATIM_EVIDENCE_ONLY_NOT_NORMALIZED_RESPONSIBILITY",
            "human_confirmation_required": True,
            "linked_jd_count": len(options),
            "selected_evidence_count": len(selected),
            "extraction_methods": methods,
            "responsibility_evidence": selected,
        })

    hashes_after = {path.relative_to(ROOT).as_posix(): sha256(path) for path in parent_paths}
    present = sum(row["responsibility_evidence_status"] == "EVIDENCE_PRESENT" for row in rows)
    snippets = [item for row in rows for item in row["responsibility_evidence"]]
    payload = {
        "schema_version": "career_starmap_competition_v3_2_responsibility_evidence_v1",
        "task_id": "V32-T29",
        "created_at": now,
        "source_role": "evidence-only supplement; no formal candidate write",
        "claim_boundary": "Verbatim snippets indicate responsibility evidence in supporting JDs; they are not normalized responsibility labels or proof of a new occupation.",
        "counts": {
            "candidate_rows": len(rows),
            "candidates_with_verbatim_evidence": present,
            "candidates_without_verbatim_evidence": len(rows) - present,
            "selected_snippets": len(snippets),
            "explicit_section_snippets": sum(item["extraction_method"] == "EXPLICIT_SECTION" for item in snippets),
            "fallback_action_clauses": sum(item["extraction_method"] == "ACTION_CLAUSE_FALLBACK" for item in snippets),
        },
        "candidates": rows,
    }
    checks = {
        "all_164_candidates_have_status_rows": len(rows) == len(candidates) == 164,
        "all_selected_snippets_trace_to_frozen_jd_verbatim": not trace_failures and all(item["verbatim_traceable_to_frozen_jd"] for item in snippets),
        "candidate_evidence_content_hashes_match_structured_records": not content_hash_mismatches,
        "required_trace_fields_present": all(
            item.get("jd_id") and item.get("company") and item.get("publish_time")
            and item.get("verbatim_snippet") and item.get("source_content_hash")
            for item in snippets
        ),
        "evidence_only_and_human_confirmation_locked": all(
            row["human_confirmation_required"]
            and row["evidence_role"] == "RAW_VERBATIM_EVIDENCE_ONLY_NOT_NORMALIZED_RESPONSIBILITY"
            for row in rows
        ),
        "frozen_parent_assets_unchanged": hashes_before == hashes_after,
        "no_formal_candidate_write": True,
    }
    audit = {
        "schema_version": "career_starmap_competition_v3_2_responsibility_evidence_audit_v1",
        "task_id": "V32-T29",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "created_at": now,
        "counts": payload["counts"],
        "checks": checks,
        "trace_failures": trace_failures,
        "content_hash_mismatches": content_hash_mismatches,
        "frozen_parent_hashes_before": hashes_before,
        "frozen_parent_hashes_after": hashes_after,
        "limitations": [
            "Rule extraction preserves source wording and does not normalize responsibility semantics.",
            "Missing responsibility evidence is retained as missing and never imputed.",
            "2026 data ends at 2026-03-10 and is a partial-year observation."
        ],
    }
    write_json(OUT / "story" / "responsibility_evidence.json", payload)
    write_json(OUT / "audits" / "V32_T29_responsibility_evidence.json", audit)
    print(json.dumps({"task_id": "V32-T29", "status": audit["status"], "counts": payload["counts"], "checks": checks}, ensure_ascii=False, indent=2))
    if audit["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
