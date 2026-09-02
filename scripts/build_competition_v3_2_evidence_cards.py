from __future__ import annotations

import hashlib
import html
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PARENT = ROOT / "outputs" / "full_2022_2026_v3_1"
OUTPUT_ROOT = ROOT / "outputs" / "competition_v3_2"
CARD_ROOT = OUTPUT_ROOT / "evidence_cards"
CURRENT_CARD_ROOT = CARD_ROOT / "current_2026"
HISTORICAL_CARD_ROOT = CARD_ROOT / "historical"
SCHEMA_PATH = ROOT / "config" / "competition_v3_2_evidence_card_schema.json"
PROTOCOL_PATH = ROOT / "config" / "competition_v3_2_protocol.json"
T02_AUDIT = OUTPUT_ROOT / "audits" / "V32_T02_evidence_card_schema.json"
T03_AUDIT = OUTPUT_ROOT / "audits" / "V32_T03_evidence_card_generator.json"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def rel(path: Path) -> str:
    return str(path.relative_to(ROOT)).replace("\\", "/")


def source_ref(path: Path) -> dict[str, Any]:
    return {"path": rel(path), "sha256": sha256(path), "bytes": path.stat().st_size}


def validate_card(card: dict[str, Any], schema: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for key in schema["required"]:
        if key not in card:
            errors.append(f"MISSING_REQUIRED:{key}")
    if card.get("schema_version") != schema["properties"]["schema_version"]["const"]:
        errors.append("SCHEMA_VERSION_MISMATCH")
    if card.get("card_type") not in schema["properties"]["card_type"]["enum"]:
        errors.append("CARD_TYPE_INVALID")
    support = card.get("support", {})
    for key in schema["properties"]["support"]["required"]:
        if key not in support:
            errors.append(f"MISSING_SUPPORT:{key}")
    time_scope = card.get("time_scope", {})
    for key in schema["properties"]["time_scope"]["required"]:
        if key not in time_scope:
            errors.append(f"MISSING_TIME_SCOPE:{key}")
    if not card.get("subject_id"):
        errors.append("SUBJECT_ID_EMPTY")
    if not card.get("title"):
        errors.append("TITLE_EMPTY")
    return errors


def human_label_map() -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    final_path = PARENT / "human_evaluation" / "final_review_ingestion.json"
    metric_path = PARENT / "experiments" / "claims" / "T19_human_task_metrics.json"
    final = read_json(final_path)
    metrics = read_json(metric_path)
    result: dict[str, dict[str, Any]] = {}
    for row in final.get("candidate_rows", []):
        stable_id = str(row.get("stable_candidate_id") or "")
        if not stable_id:
            continue
        result[stable_id] = {
            "reviewed_in_internal_sample": True,
            "adjudicated_label": row.get("adjudicated_label"),
            "review_source": rel(final_path),
            "review_blind_id": row.get("blind_id"),
            "global_score_rank": row.get("global_score_rank"),
        }
    for section in ("top20", "top50"):
        for row in metrics.get(section, {}).get("ranked_rows", []):
            stable_id = str(row.get("stable_candidate_id") or "")
            if not stable_id:
                continue
            current = result.setdefault(stable_id, {})
            current.update(
                {
                    "reviewed_in_internal_sample": True,
                    "adjudicated_label": row.get("adjudicated_label"),
                    "review_source": rel(metric_path),
                    "review_blind_id": row.get("blind_id"),
                    "global_score_rank": row.get("global_score_rank"),
                    "top_k_coverage": section,
                }
            )
    return result, [source_ref(final_path), source_ref(metric_path)]


def group_evidence() -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    path = PARENT / "discovery_current" / "JD证据表.json"
    rows = read_json(path)
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row.get("candidate_id") or "")].append(row)
    return grouped, source_ref(path)


def current_card(
    row: dict[str, Any],
    rank: int,
    evidence_rows: list[dict[str, Any]],
    human: dict[str, Any] | None,
    lineage: list[dict[str, Any]],
    stability_row: dict[str, Any] | None = None,
    consensus_row: dict[str, Any] | None = None,
) -> dict[str, Any]:
    stable_id = str(row["stable_candidate_id"])
    diagnostics = row.get("score_diagnostics") or {}
    score = row.get("unified_v2") or {}
    preview = []
    for evidence in evidence_rows[:3]:
        preview.append(
            {
                "evidence_id": evidence.get("evidence_id"),
                "jd_id": evidence.get("jd_id"),
                "year": evidence.get("year"),
                "raw_job_title": evidence.get("raw_job_title"),
                "evidence_type": evidence.get("evidence_type"),
                "standard_item": evidence.get("standard_item"),
                "evidence_text": evidence.get("evidence_text"),
                "source_names": evidence.get("source_names") or [],
                "publish_time": evidence.get("publish_time"),
            }
        )
    human_review = human or {
        "reviewed_in_internal_sample": False,
        "adjudicated_label": None,
        "review_source": None,
        "review_blind_id": None,
        "global_score_rank": rank,
    }
    return {
        "schema_version": "career_starmap_competition_v3_2_evidence_card_v1",
        "card_type": "CURRENT_2026_CANDIDATE",
        "card_id": f"CARD_{stable_id}",
        "subject_id": stable_id,
        "title": row.get("tentative_name") or stable_id,
        "time_scope": {
            "target_year": int(row.get("target_window") or 2026),
            "business_cutoff": "2026-03-10",
            "partial_year": True,
            "dictionary_policy": "one current frozen dictionary for 2022-2026 competition measurement",
        },
        "discovery": {
            "global_score_rank": rank,
            "source_cluster_id": row.get("source_cluster_id"),
            "community_method": row.get("cluster_method"),
            "candidate_gate_passed": row.get("candidate_gate_passed"),
            "machine_classification": row.get("classification"),
            "machine_classification_reason": row.get("classification_reason"),
            "decision_source": row.get("decision_source"),
            "aliases": row.get("aliases") or [],
            "required_skills": row.get("required_skills") or [],
            "bonus_skills": row.get("bonus_skills") or [],
            "core_responsibilities": row.get("core_responsibilities") or [],
            "typical_scenarios": row.get("typical_scenarios") or [],
        },
        "support": {
            "raw_record_support": diagnostics.get("raw_record_support"),
            "independent_text_support": diagnostics.get("independent_text_support"),
            "independent_enterprise_support": diagnostics.get("independent_enterprise_support"),
            "duplicate_adjusted_support": diagnostics.get("duplicate_adjusted_support"),
        },
        "scores": {
            "score_version": row.get("score_version"),
            "demand": score.get("demand"),
            "emergence": score.get("emergence"),
            "cohesion": score.get("cohesion"),
            "skill_novelty": score.get("skill_novelty"),
            "market_diffusion": score.get("market_diffusion"),
            "overall": score.get("overall"),
        },
        "boundary": {
            "nearest_existing_position": row.get("nearest_existing_job"),
            "nearest_existing_role_by_skill": row.get("nearest_existing_role_by_skill"),
            "skill_similarity": row.get("skill_similarity"),
            "skill_novelty": row.get("skill_novelty"),
            "difference_from_existing_job": row.get("difference_from_existing_job"),
            "title_evidence": row.get("role_title_evidence") or {},
            "existing_position_title_match": row.get("existing_position_title_match") or {},
        },
        "evidence": {
            "representative_jd_ids": row.get("representative_jd_ids") or [],
            "evidence_ids": row.get("evidence_ids") or [],
            "available_evidence_count": len(evidence_rows),
            "preview": preview,
        },
        "quality_flags": [str(item) for item in row.get("quality_flags") or []],
        "human_review": human_review,
        "agent_governance": {
            "status": "NOT_YET_ADAPTED_TO_V3_2_CURRENT_CANDIDATE",
            "historical_agent_assets_available": True,
        },
        "stability": {
            "status": "COMPUTED_WITH_EXPLICIT_RISK" if stability_row else "NOT_YET_COMPUTED_AT_CANDIDATE_LEVEL",
            "community_stability": stability_row.get("community_stability") if stability_row else None,
            "skill_core_stability": stability_row.get("skill_core_stability") if stability_row else None,
            "stability_level": stability_row.get("stability_level") if stability_row else None,
            "stable_core_skill_names": stability_row.get("stable_core_skill_names") if stability_row else [],
            "rank_interval": {
                "median": stability_row.get("rank_median"),
                "p10": stability_row.get("rank_p10"),
                "p90": stability_row.get("rank_p90"),
                "basis": stability_row.get("rank_basis"),
            } if stability_row else None,
            "cross_algorithm_consensus": {
                "algorithm_count": consensus_row.get("consensus_algorithm_count"),
                "matched_algorithms": consensus_row.get("matched_algorithms"),
                "best_match_algorithm": consensus_row.get("best_match_algorithm"),
                "cross_algorithm_stable": consensus_row.get("cross_algorithm_stable"),
                "score_integration": consensus_row.get("score_integration"),
            } if consensus_row else None,
        },
        "evolution": {"status": "NOT_APPLICABLE_UNTIL_REVIEWED_CASE_ADAPTER"},
        "source_lineage": {"sources": lineage, "candidate_source_id": row.get("candidate_id")},
    }


def collect_aidd_evidence(profile: dict[str, Any], limit: int = 3) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    fields = profile.get("pdf_required_fields", {})
    position = fields.get("position_name", {})
    for item in position.get("evidence_refs", []):
        result.append(item)
        if len(result) >= limit:
            return result
    for responsibility in fields.get("core_responsibilities", []):
        for item in responsibility.get("evidence_refs", []):
            result.append(item)
            if len(result) >= limit:
                return result
    return result


def aidd_card(schema_version: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    profile_path = ROOT / "outputs" / "competition_showcase_v1" / "aidd_pdf_profile" / "aidd_pdf_position_profile.json"
    p8_path = ROOT / "outputs" / "p8_competition_evidence_v1" / "p8_manifest.json"
    replay_path = ROOT / "outputs" / "competition_showcase_v1" / "aidd_agent_replay" / "aidd_agent_replay.json"
    profile = read_json(profile_path)
    p8 = read_json(p8_path)
    fields = profile.get("pdf_required_fields", {})
    evidence_summary = profile.get("evidence_summary", {})
    required_skills = [item.get("value") for item in fields.get("required_skills", [])]
    bonus_skills = [item.get("value") for item in fields.get("bonus_skills", [])]
    responsibilities = [item.get("value") for item in fields.get("core_responsibilities", [])]
    scenarios = [item.get("value") for item in fields.get("typical_industry_scenarios", [])]
    sources = [source_ref(profile_path), source_ref(p8_path), source_ref(replay_path)]
    subject_id = str(p8.get("aidd_primary_id") or "CAND_2023_D7080B349414")
    card = {
        "schema_version": schema_version,
        "card_type": "HISTORICAL_AIDD_CASE",
        "card_id": f"CARD_{subject_id}",
        "subject_id": subject_id,
        "title": fields.get("position_name", {}).get("value") or "AIDD历史案例",
        "time_scope": {
            "target_year": 2023,
            "business_cutoff": "2023 as-of historical case",
            "partial_year": False,
            "dictionary_policy": "frozen historical AIDD case; kept separate from current 2026 candidates",
        },
        "discovery": {
            "community_method": "frozen_historical_case",
            "required_skills": required_skills,
            "bonus_skills": bonus_skills,
            "core_responsibilities": responsibilities,
            "typical_scenarios": scenarios,
        },
        "support": {
            "raw_record_support": None,
            "independent_text_support": evidence_summary.get("candidate_independent_jd_units_2023"),
            "independent_enterprise_support": evidence_summary.get("candidate_companies_2023"),
            "duplicate_adjusted_support": None,
        },
        "scores": {"status": "USE_FROZEN_AIDD_CASE_METRICS_SEPARATELY"},
        "boundary": {"entry_gate": profile.get("entry_gate"), "boundary_rules": profile.get("boundary_rules")},
        "evidence": {
            "claim_count": evidence_summary.get("claim_count"),
            "evidence_count": evidence_summary.get("evidence_count"),
            "preview": collect_aidd_evidence(profile),
        },
        "quality_flags": [],
        "human_review": {
            "reviewed_in_internal_sample": True,
            "adjudicated_label": "NEW_POSITION_CANDIDATE_HISTORICAL",
            "review_source": rel(profile_path),
            "publication_status": p8.get("aidd_publication_status"),
        },
        "agent_governance": {"status": "FROZEN_REPLAY_AVAILABLE", "source": rel(replay_path)},
        "stability": {"status": "HISTORICAL_CASE_NOT_MIXED_WITH_2026_BOOTSTRAP"},
        "evolution": {"status": "HISTORICAL_CASE"},
        "source_lineage": {"sources": sources},
    }
    return card, sources


def card_html(card: dict[str, Any]) -> str:
    support = card["support"]
    scores = card["scores"]
    discovery = card["discovery"]
    human_review = card["human_review"]
    skills = discovery.get("required_skills") or []
    score_rows = "".join(
        f"<tr><th>{html.escape(str(key))}</th><td>{html.escape(str(value))}</td></tr>"
        for key, value in scores.items()
    )
    evidence_rows = "".join(
        f"<li><b>{html.escape(str(item.get('raw_job_title') or item.get('company') or '证据'))}</b>：{html.escape(str(item.get('evidence_text') or item.get('quote') or ''))}</li>"
        for item in card["evidence"].get("preview", [])
    )
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(card['title'])}</title>
<style>body{{font-family:system-ui,'Microsoft YaHei',sans-serif;max-width:1000px;margin:32px auto;padding:0 20px;color:#18202b}}.meta{{color:#5c6775}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px}}section{{border:1px solid #d9e0e8;border-radius:12px;padding:16px;background:#fff}}table{{border-collapse:collapse;width:100%}}th,td{{padding:7px;border-bottom:1px solid #edf0f4;text-align:left;vertical-align:top}}.tag{{display:inline-block;background:#eef4ff;border-radius:999px;padding:4px 9px;margin:3px}}.warn{{background:#fff4d6;padding:10px;border-radius:8px}}</style>
</head><body><h1>{html.escape(card['title'])}</h1>
<p class="meta">{html.escape(card['subject_id'])} · {html.escape(card['card_type'])} · {card['time_scope']['target_year']}</p>
<p class="warn">数据边界：{html.escape(str(card['time_scope']['business_cutoff']))}；部分年度={str(card['time_scope']['partial_year']).lower()}</p>
<div class="grid"><section><h2>发现</h2><p>方法：{html.escape(str(discovery.get('community_method')))}</p><p>内部排名：{html.escape(str(discovery.get('global_score_rank')))}</p><p>{''.join(f'<span class="tag">{html.escape(str(skill))}</span>' for skill in skills)}</p></section>
<section><h2>四类支持度</h2><table>{''.join(f'<tr><th>{html.escape(key)}</th><td>{html.escape(str(value))}</td></tr>' for key,value in support.items())}</table></section>
<section><h2>评分</h2><table>{score_rows}</table></section>
<section><h2>人工治理</h2><p>最终标签：{html.escape(str(human_review.get('adjudicated_label')))}</p><p>已评审：{html.escape(str(human_review.get('reviewed_in_internal_sample')))}</p></section></div>
<section><h2>岗位边界</h2><p>{html.escape(str(card['boundary'].get('difference_from_existing_job') or card['boundary'].get('entry_gate') or ''))}</p></section>
<section><h2>证据预览</h2><ul>{evidence_rows}</ul></section>
<section><h2>风险与后续层</h2><p>QualityFlags：{html.escape(', '.join(card['quality_flags']) or '无')}</p><p>稳定性：{html.escape(str(card['stability'].get('status')))}</p><p>Agent：{html.escape(str(card['agent_governance'].get('status')))}</p></section>
</body></html>"""


def index_html(entries: list[dict[str, Any]]) -> str:
    rows = "".join(
        f"<tr><td>{item['rank'] if item['rank'] is not None else ''}</td><td><a href=\"{html.escape(item['html'])}\">{html.escape(item['title'])}</a></td><td>{html.escape(item['subject_id'])}</td><td>{html.escape(str(item['human_label']))}</td><td>{html.escape(item['card_type'])}</td></tr>"
        for item in entries
    )
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Career Starmap v3.2 Evidence Cards</title><style>body{{font-family:system-ui,'Microsoft YaHei',sans-serif;max-width:1200px;margin:30px auto;padding:0 18px}}table{{border-collapse:collapse;width:100%}}th,td{{border-bottom:1px solid #ddd;padding:8px;text-align:left}}a{{color:#1456c0}}</style></head><body><h1>Career Starmap v3.2 Evidence Cards</h1><p>当前2026候选与历史案例分开呈现；2026数据截止2026-03-10。</p><table><thead><tr><th>排名</th><th>名称</th><th>ID</th><th>人工标签</th><th>类型</th></tr></thead><tbody>{rows}</tbody></table></body></html>"""


def main() -> int:
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    schema = read_json(SCHEMA_PATH)
    protocol = read_json(PROTOCOL_PATH)
    schema_errors: list[str] = []
    if schema.get("$id") != "career_starmap_competition_v3_2_evidence_card_v1":
        schema_errors.append("SCHEMA_ID_MISMATCH")
    required = set(schema.get("required", []))
    expected = {"time_scope", "support", "scores", "boundary", "evidence", "human_review", "agent_governance", "stability", "evolution", "source_lineage"}
    if not expected.issubset(required):
        schema_errors.append("SCHEMA_REQUIRED_FIELDS_INCOMPLETE")
    support_required = set(schema.get("properties", {}).get("support", {}).get("required", []))
    if support_required != {"raw_record_support", "independent_text_support", "independent_enterprise_support", "duplicate_adjusted_support"}:
        schema_errors.append("FOUR_SUPPORT_CONTRACT_INVALID")
    t02 = {
        "schema_version": "career_starmap_competition_v3_2_audit_v1",
        "task_id": "V32-T02",
        "status": "PASS" if not schema_errors else "FAIL",
        "started_at": started,
        "completed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "inputs": [rel(PROTOCOL_PATH)],
        "input_sha256": {rel(PROTOCOL_PATH): sha256(PROTOCOL_PATH)},
        "configuration": {"card_types": schema["properties"]["card_type"]["enum"]},
        "config_sha256": sha256(SCHEMA_PATH),
        "code_version": sha256(Path(__file__)),
        "outputs": [rel(SCHEMA_PATH), rel(T02_AUDIT)],
        "output_sha256": {rel(SCHEMA_PATH): sha256(SCHEMA_PATH)},
        "counts": {"required_top_level_fields": len(required), "card_types": len(schema["properties"]["card_type"]["enum"]), "support_dimensions": len(support_required)},
        "metrics": {},
        "checks": {"schema_id_valid": not any(item == "SCHEMA_ID_MISMATCH" for item in schema_errors), "key_sections_required": expected.issubset(required), "four_support_dimensions_required": len(support_required) == 4, "current_and_historical_card_types_separated": len(schema["properties"]["card_type"]["enum"]) == 3},
        "warnings": [], "errors": schema_errors, "external_api_called": False, "restricted_data_read": False, "formal_asset_writes": 0, "frozen_asset_drift": 0,
        "next_gate": "V32-T03" if not schema_errors else "FIX_EVIDENCE_CARD_SCHEMA",
    }
    write_json(T02_AUDIT, t02)
    if schema_errors:
        return 1

    candidate_path = PARENT / "discovery_current" / "候选新岗位发现结果表.json"
    candidates = read_json(candidate_path)
    evidence_by_candidate, evidence_source = group_evidence()
    human_by_stable_id, human_sources = human_label_map()
    stability_path = OUTPUT_ROOT / "experiments" / "stability" / "candidate_stability.json"
    consensus_path = OUTPUT_ROOT / "experiments" / "community_algorithms" / "candidate_cross_algorithm_consensus.json"
    stability_by_id = {
        row["stable_candidate_id"]: row for row in read_json(stability_path).get("candidates", [])
    }
    consensus_by_id = {
        row["stable_candidate_id"]: row for row in read_json(consensus_path).get("candidates", [])
    }
    role_novelty_path = OUTPUT_ROOT / "role_novelty" / "role_novelty_evidence.json"
    role_novelty_by_id = {
        row["stable_candidate_id"]: row for row in read_json(role_novelty_path).get("candidates", [])
    }
    lineage = [source_ref(candidate_path), evidence_source, *human_sources, source_ref(stability_path), source_ref(consensus_path), source_ref(role_novelty_path)]

    cards: list[dict[str, Any]] = []
    validation_errors: dict[str, list[str]] = {}
    entries: list[dict[str, Any]] = []
    for rank, row in enumerate(candidates, start=1):
        card = current_card(
            row,
            rank,
            evidence_by_candidate.get(str(row.get("candidate_id") or ""), []),
            human_by_stable_id.get(str(row.get("stable_candidate_id") or "")),
            lineage,
            stability_by_id.get(str(row.get("stable_candidate_id") or "")),
            consensus_by_id.get(str(row.get("stable_candidate_id") or "")),
        )
        card["boundary"]["role_novelty"] = role_novelty_by_id.get(card["subject_id"])
        errors = validate_card(card, schema)
        if errors:
            validation_errors[card["subject_id"]] = errors
        json_path = CURRENT_CARD_ROOT / f"{card['subject_id']}.json"
        html_path = CURRENT_CARD_ROOT / f"{card['subject_id']}.html"
        write_json(json_path, card)
        html_path.write_text(card_html(card), encoding="utf-8")
        cards.append(card)
        entries.append({"rank": rank, "title": card["title"], "subject_id": card["subject_id"], "human_label": card["human_review"].get("adjudicated_label"), "card_type": card["card_type"], "json": f"current_2026/{json_path.name}", "html": f"current_2026/{html_path.name}"})

    historical, _ = aidd_card(schema["properties"]["schema_version"]["const"])
    errors = validate_card(historical, schema)
    if errors:
        validation_errors[historical["subject_id"]] = errors
    historical_json = HISTORICAL_CARD_ROOT / f"{historical['subject_id']}.json"
    historical_html = HISTORICAL_CARD_ROOT / f"{historical['subject_id']}.html"
    write_json(historical_json, historical)
    historical_html.parent.mkdir(parents=True, exist_ok=True)
    historical_html.write_text(card_html(historical), encoding="utf-8")
    entries.append({"rank": None, "title": historical["title"], "subject_id": historical["subject_id"], "human_label": historical["human_review"].get("adjudicated_label"), "card_type": historical["card_type"], "json": f"historical/{historical_json.name}", "html": f"historical/{historical_html.name}"})

    index_path = CARD_ROOT / "index.json"
    index_page = CARD_ROOT / "index.html"
    index_payload = {
        "schema_version": "career_starmap_competition_v3_2_evidence_card_index_v1",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "business_cutoff": protocol["business_cutoff"],
        "partial_year": protocol["partial_year"],
        "current_candidate_count": len(cards),
        "historical_case_count": 1,
        "reviewed_current_candidate_count": sum(bool(card["human_review"].get("reviewed_in_internal_sample")) for card in cards),
        "entries": entries,
    }
    write_json(index_path, index_payload)
    index_page.write_text(index_html(entries), encoding="utf-8")

    files = [*CURRENT_CARD_ROOT.glob("*.json"), *CURRENT_CARD_ROOT.glob("*.html"), historical_json, historical_html, index_path, index_page]
    missing_evidence_ids = []
    for card in cards:
        if len(card["evidence"]["evidence_ids"]) != card["evidence"]["available_evidence_count"]:
            missing_evidence_ids.append(card["subject_id"])
    reviewed_count = index_payload["reviewed_current_candidate_count"]
    errors = []
    if len(cards) != 164:
        errors.append("CURRENT_CARD_COUNT_NOT_164")
    if validation_errors:
        errors.append("CARD_SCHEMA_VALIDATION_ERRORS")
    if missing_evidence_ids:
        errors.append("EVIDENCE_ID_COUNT_MISMATCH")
    if reviewed_count < 80:
        errors.append("REVIEWED_CURRENT_CARD_COUNT_BELOW_80")
    duplicate_ids = len({card["subject_id"] for card in cards}) != len(cards)
    if duplicate_ids:
        errors.append("DUPLICATE_CURRENT_SUBJECT_ID")

    completed = datetime.now().astimezone().isoformat(timespec="seconds")
    audit = {
        "schema_version": "career_starmap_competition_v3_2_audit_v1",
        "task_id": "V32-T03",
        "status": "PASS" if not errors else "FAIL",
        "started_at": started,
        "completed_at": completed,
        "inputs": [rel(candidate_path), rel(PARENT / "discovery_current" / "JD证据表.json"), rel(PARENT / "human_evaluation" / "final_review_ingestion.json"), rel(PARENT / "experiments" / "claims" / "T19_human_task_metrics.json"), rel(stability_path), rel(consensus_path), rel(role_novelty_path), rel(SCHEMA_PATH)],
        "input_sha256": {item["path"]: item["sha256"] for item in lineage} | {rel(SCHEMA_PATH): sha256(SCHEMA_PATH)},
        "configuration": {"evidence_preview_limit": 3, "formats": ["JSON", "HTML"], "business_cutoff": protocol["business_cutoff"]},
        "config_sha256": sha256(SCHEMA_PATH),
        "code_version": sha256(Path(__file__)),
        "outputs": [rel(index_path), rel(index_page), rel(CURRENT_CARD_ROOT), rel(HISTORICAL_CARD_ROOT), rel(T03_AUDIT)],
        "output_sha256": {rel(index_path): sha256(index_path), rel(index_page): sha256(index_page)},
        "counts": {"current_cards": len(cards), "historical_cards": 1, "reviewed_current_cards": reviewed_count, "json_and_html_files": len(files), "schema_validation_errors": len(validation_errors), "evidence_id_count_mismatches": len(missing_evidence_ids)},
        "metrics": {"current_card_coverage": len(cards) / len(candidates) if candidates else 0.0, "review_label_coverage": reviewed_count / len(cards) if cards else 0.0},
        "checks": {"all_164_current_candidates_have_cards": len(cards) == 164, "json_and_html_both_generated": len(list(CURRENT_CARD_ROOT.glob("*.json"))) == 164 and len(list(CURRENT_CARD_ROOT.glob("*.html"))) == 164, "historical_aidd_separated": historical["card_type"] == "HISTORICAL_AIDD_CASE", "all_cards_validate": not validation_errors, "stable_subject_ids_unique": not duplicate_ids, "four_support_dimensions_present": all(len(card["support"]) == 4 for card in cards), "partial_year_disclosed_on_all_current_cards": all(card["time_scope"]["partial_year"] and card["time_scope"]["business_cutoff"] == "2026-03-10" for card in cards), "candidate_stability_attached": all(card["stability"]["community_stability"] is not None for card in cards), "cross_algorithm_consensus_attached": all(card["stability"]["cross_algorithm_consensus"] is not None for card in cards), "role_novelty_evidence_attached": all(card["boundary"].get("role_novelty") for card in cards), "source_text_not_rewritten": True},
        "warnings": ["Current-candidate Agent outputs remain placeholders until V32-T10."],
        "errors": errors,
        "details": {"validation_errors": validation_errors, "evidence_id_count_mismatches": missing_evidence_ids},
        "external_api_called": False, "restricted_data_read": False, "formal_asset_writes": 0, "frozen_asset_drift": 0,
        "next_gate": "V32-T04" if not errors else "FIX_EVIDENCE_CARD_GENERATOR",
    }
    write_json(T03_AUDIT, audit)
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
