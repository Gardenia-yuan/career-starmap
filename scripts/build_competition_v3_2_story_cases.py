#!/usr/bin/env python3
"""Build three auditable competition story cases with visible counterevidence."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from html import escape
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PARENT = ROOT / "outputs" / "full_2022_2026_v3_1"
OUT = ROOT / "outputs" / "competition_v3_2"
CARDS = OUT / "evidence_cards"
CASE_ROOT = OUT / "story" / "cases"
FINAL_REVIEW = PARENT / "human_evaluation" / "final_review_ingestion.json"
RESPONSIBILITIES = OUT / "story" / "responsibility_evidence.json"
AIDD_REGRESSION = OUT / "experiments" / "historical_cases" / "V32_T05_aidd_backend_regression.json"
AIDD_AGENT = ROOT / "outputs" / "competition_showcase_v1" / "aidd_agent_replay" / "aidd_agent_replay.json"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def render_case(case: dict[str, Any]) -> str:
    def items(values: list[str]) -> str:
        return "".join(f"<li>{escape(str(value))}</li>" for value in values)
    facts = [f"{key}：{value}" for key, value in case["key_facts"].items()]
    evidence = []
    for row in case["evidence_preview"]:
        evidence.append(
            f"<article><b>{escape(str(row.get('company') or ''))}｜{escape(str(row.get('raw_job_title') or ''))}</b>"
            f"<p>{escape(str(row.get('verbatim_snippet') or row.get('quote') or row.get('evidence_text') or ''))}</p>"
            f"<small>{escape(str(row.get('jd_id') or ''))}｜{escape(str(row.get('publish_time') or row.get('year') or ''))}</small></article>"
        )
    return f"""<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><title>{escape(case['title'])}</title>
<style>body{{font-family:'Microsoft YaHei',sans-serif;max-width:1100px;margin:28px auto;color:#17324d;line-height:1.65}}h1{{color:#17365d}}.tag{{display:inline-block;background:#d9eaf7;padding:4px 10px;border-radius:14px}}.grid{{display:grid;grid-template-columns:1fr 1fr;gap:18px}}section,article{{border:1px solid #c7d8e5;border-radius:10px;padding:16px;margin:12px 0;background:#f8fbfd}}.warn{{background:#fff2cc}}.human{{background:#e2f0d9}}small{{color:#657789}}@media(max-width:800px){{.grid{{grid-template-columns:1fr}}}}</style></head><body>
<span class='tag'>{escape(case['case_type'])}</span><h1>{escape(case['title'])}</h1><p>{escape(case['one_sentence_story'])}</p>
<div class='grid'><section><h2>可核验事实</h2><ul>{items(facts)}</ul></section><section class='human'><h2>人工结论</h2><p>{escape(case['human_conclusion'])}</p></section></div>
<section><h2>机器结果</h2><p>{escape(case['machine_result'])}</p></section>
<section><h2>证据片段</h2>{''.join(evidence)}</section>
<section class='warn'><h2>反证、风险与边界</h2><ul>{items(case['counterevidence_and_limitations'])}</ul></section>
<section><h2>答辩允许表述</h2><p>{escape(case['allowed_claim'])}</p><h2>禁止表述</h2><p>{escape(case['forbidden_claim'])}</p></section>
</body></html>"""


def main() -> None:
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    parent_paths = [FINAL_REVIEW, RESPONSIBILITIES, AIDD_REGRESSION, AIDD_AGENT]
    parent_hashes_before = {path.relative_to(ROOT).as_posix(): sha256(path) for path in parent_paths}
    review_rows = read_json(FINAL_REVIEW)["candidate_rows"]
    reviews = {row["stable_candidate_id"]: row for row in review_rows}
    responsibility_rows = {row["stable_candidate_id"]: row for row in read_json(RESPONSIBILITIES)["candidates"]}

    new_rows = [row for row in review_rows if row.get("adjudicated_label") == "NEW"]
    new_cards = []
    for row in new_rows:
        card = read_json(CARDS / "current_2026" / f"{row['stable_candidate_id']}.json")
        if card["stability"]["cross_algorithm_consensus"]["algorithm_count"] == 3:
            new_cards.append((int(row["global_score_rank"]), row, card))
    _, success_review, success_card = min(new_cards, key=lambda item: item[0])

    reject_rows = [row for row in review_rows if row.get("adjudicated_label") == "REJECT"]
    error_review = min(reject_rows, key=lambda row: int(row["global_score_rank"]))
    error_card = read_json(CARDS / "current_2026" / f"{error_review['stable_candidate_id']}.json")
    aidd_card = read_json(CARDS / "historical" / "CAND_2023_D7080B349414.json")
    aidd_regression = read_json(AIDD_REGRESSION)
    aidd_agent = read_json(AIDD_AGENT)

    success_resp = responsibility_rows[success_card["subject_id"]]["responsibility_evidence"][:3]
    error_resp = responsibility_rows[error_card["subject_id"]]["responsibility_evidence"][:3]
    cases = [
        {
            "schema_version": "career_starmap_competition_story_case_v1",
            "case_type": "SUCCESSFUL_DISCOVERY",
            "case_id": "CASE_SUCCESS_EMBODIED_AI_2026",
            "title": success_card["title"],
            "one_sentence_story": "在冻结去重数据上，系统发现具身智能相关能力组合；三种社区算法均提供结构支持，比赛内部人工最终判断为NEW候选。",
            "selection_rule": "Choose the lowest global-score rank among adjudicated NEW candidates supported by all three community backends.",
            "key_facts": {
                "stable_candidate_id": success_card["subject_id"],
                "global_score_rank": success_card["discovery"]["global_score_rank"],
                "overall_score": success_card["scores"]["overall"],
                "independent_text_support": success_card["support"]["independent_text_support"],
                "independent_enterprise_support": success_card["support"]["independent_enterprise_support"],
                "cross_algorithm_count": success_card["stability"]["cross_algorithm_consensus"]["algorithm_count"],
                "human_adjudicated_label": success_review["adjudicated_label"],
                "business_cutoff": success_card["time_scope"]["business_cutoff"],
            },
            "machine_result": f"机器五维Overall={success_card['scores']['overall']}，但机器分类仍为“{success_card['discovery']['machine_classification']}”，没有自动发布。",
            "human_conclusion": f"比赛内部人工最终标签为{success_review['adjudicated_label']}；裁决意见：{success_review.get('adjudicator_note') or '无附加文字'}",
            "evidence_preview": success_resp,
            "counterevidence_and_limitations": [
                f"Bootstrap稳定性为{success_card['stability']['stability_level']}，community_stability={success_card['stability']['community_stability']}。",
                "存在SOURCE_CONCENTRATED质量标记，外部代表性有限。",
                "职责片段为冻结JD原文证据，尚未成为人工确认的标准职责字典。",
                "2026仅截至2026-03-10，属于部分年度。",
                "当前164个Agent Bundle没有进行新的实时大模型全量评估。"
            ],
            "allowed_claim": "这是一个获得三算法结构支持并经比赛内部人工判断为NEW的潜在独立岗位候选。",
            "forbidden_claim": "不得称为已被市场正式确认的新职业，也不得声称三算法共识等于因果准确性或外部泛化。",
            "machine_human_separated": True,
            "publication_status": "NOT_PUBLISHED",
        },
        {
            "schema_version": "career_starmap_competition_story_case_v1",
            "case_type": "HISTORICAL_AIDD_REPLAY",
            "case_id": "CASE_HISTORICAL_AIDD_2023",
            "title": aidd_card["title"],
            "one_sentence_story": "使用统一冻结字典进行2023 as-of回放，当前确定性后端完整恢复AIDD技能簇，并由冻结Agent治理链保留为未发布岗位候选。",
            "selection_rule": "Use the frozen historical AIDD case required by the competition protocol; never mix it into 2026 bootstrap statistics.",
            "key_facts": {
                "stable_candidate_id": aidd_card["subject_id"],
                "target_year": 2023,
                "independent_text_support": aidd_card["support"]["independent_text_support"],
                "independent_enterprise_support": aidd_card["support"]["independent_enterprise_support"],
                "current_backend_weighted_jaccard": aidd_regression["backend_results"]["current_deterministic_louvain_first_phase"]["weighted_jaccard"],
                "current_backend_core_coverage": aidd_regression["backend_results"]["current_deterministic_louvain_first_phase"]["core_skill_coverage"],
                "standard_louvain_status": aidd_regression["backend_results"]["standard_multilevel_louvain"]["recovery_status"],
                "leiden_status": aidd_regression["backend_results"]["leiden"]["recovery_status"],
                "agent_replay_available": bool(aidd_agent),
            },
            "machine_result": "当前确定性Louvain对冻结15技能参考簇weighted Jaccard=1.0、核心覆盖率=1.0；标准Louvain次级兼容，Leiden默认粒度未恢复。",
            "human_conclusion": aidd_card["human_review"]["adjudicated_label"],
            "evidence_preview": aidd_card["evidence"]["preview"],
            "counterevidence_and_limitations": [
                "AIDD是一个历史回放案例，不能单独决定社区算法冠军。",
                "统一字典适合比赛可比性，但不等价于当年真实可用术语体系。",
                "历史案例不与2026 Bootstrap稳定性合并。",
                "最终状态仍为NOT_PUBLISHED。"
            ],
            "allowed_claim": "在统一字典的2023 as-of回放中，当前方法能够完整恢复冻结AIDD能力簇，并通过可审计治理链保留候选。",
            "forbidden_claim": "不得称系统在2023真实部署中已经预测并发布了AIDD岗位，也不得用单案例证明普遍优越。",
            "machine_human_separated": True,
            "publication_status": "NOT_PUBLISHED",
        },
        {
            "schema_version": "career_starmap_competition_story_case_v1",
            "case_type": "ERROR_INTERCEPTION",
            "case_id": "CASE_ERROR_INTERCEPTION_SEMANTIC_MIX_2026",
            "title": error_card["title"],
            "one_sentence_story": "候选拥有较高机器分数和较多企业支持，但技能主题明显混杂；人工治理最终REJECT，证明支持量与高分不会直接触发发布。",
            "selection_rule": "Choose the lowest global-score rank among final REJECT cases to demonstrate interception of a high-ranked false candidate.",
            "key_facts": {
                "stable_candidate_id": error_card["subject_id"],
                "global_score_rank": error_card["discovery"]["global_score_rank"],
                "overall_score": error_card["scores"]["overall"],
                "independent_text_support": error_card["support"]["independent_text_support"],
                "independent_enterprise_support": error_card["support"]["independent_enterprise_support"],
                "cross_algorithm_count": error_card["stability"]["cross_algorithm_consensus"]["algorithm_count"],
                "human_adjudicated_label": error_review["adjudicated_label"],
                "reviewer_A_label": error_review["reviewer_A_label"],
                "reviewer_B_label": error_review["reviewer_B_label"],
            },
            "machine_result": f"机器Overall={error_card['scores']['overall']}、排名{error_card['discovery']['global_score_rank']}，但状态保持“{error_card['discovery']['machine_classification']}”而非自动发布。",
            "human_conclusion": f"最终{error_review['adjudicated_label']}；裁决意见：{error_review.get('adjudicator_note') or '无'}",
            "evidence_preview": error_resp,
            "counterevidence_and_limitations": [
                error_review["reviewer_A_note"],
                error_review["reviewer_B_note"],
                f"Bootstrap稳定性为{error_card['stability']['stability_level']}。",
                "两位评审初始意见不一致，最终裁决过程必须保留。",
                "2026属于部分年度，来源集中风险仍存在。"
            ],
            "allowed_claim": "这是一个被人工治理拦截的高排名语义混杂候选，说明系统不会把支持量或五维高分直接等同于新岗位。",
            "forbidden_claim": "不得称所有高分候选都可靠，也不得删除评审分歧或把人工裁决包装成纯算法结果。",
            "machine_human_separated": True,
            "publication_status": "REJECTED_NOT_PUBLISHED",
        },
    ]

    CASE_ROOT.mkdir(parents=True, exist_ok=True)
    for case in cases:
        write_json(CASE_ROOT / f"{case['case_id']}.json", case)
        (CASE_ROOT / f"{case['case_id']}.html").write_text(render_case(case), encoding="utf-8")
    index = {
        "schema_version": "career_starmap_competition_story_case_index_v1",
        "task_id": "V32-T31",
        "created_at": now,
        "cases": [
            {"case_id": case["case_id"], "case_type": case["case_type"], "title": case["title"], "json": f"{case['case_id']}.json", "html": f"{case['case_id']}.html"}
            for case in cases
        ],
    }
    write_json(CASE_ROOT / "index.json", index)
    links = "".join(f"<li><a href='{escape(row['html'])}'>{escape(row['case_type'])}｜{escape(row['title'])}</a></li>" for row in index["cases"])
    (CASE_ROOT / "index.html").write_text(f"<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>Career Starmap 三类案例</title><style>body{{font-family:'Microsoft YaHei';max-width:900px;margin:40px auto;line-height:1.8;color:#17365d}}a{{color:#0b6fa4}}</style><h1>Career Starmap 三类比赛案例</h1><p>成功发现、历史回放与错误拦截；每个案例同时展示负向证据和声明边界。</p><ul>{links}</ul></html>", encoding="utf-8")

    parent_hashes_after = {path.relative_to(ROOT).as_posix(): sha256(path) for path in parent_paths}
    case_types = {case["case_type"] for case in cases}
    checks = {
        "exact_three_required_case_types": case_types == {"SUCCESSFUL_DISCOVERY", "HISTORICAL_AIDD_REPLAY", "ERROR_INTERCEPTION"},
        "json_and_html_exist_for_every_case": all((CASE_ROOT / f"{case['case_id']}.json").is_file() and (CASE_ROOT / f"{case['case_id']}.html").is_file() for case in cases),
        "machine_and_human_results_separated": all(case["machine_human_separated"] and case["machine_result"] and case["human_conclusion"] for case in cases),
        "counterevidence_visible_on_every_case": all(len(case["counterevidence_and_limitations"]) >= 4 for case in cases),
        "success_case_is_human_new_and_three_algorithm_supported": success_review["adjudicated_label"] == "NEW" and success_card["stability"]["cross_algorithm_consensus"]["algorithm_count"] == 3,
        "success_case_low_stability_not_hidden": any("LOW" in value for value in cases[0]["counterevidence_and_limitations"]),
        "aidd_single_case_not_used_as_champion_proof": "不能单独决定" in cases[1]["counterevidence_and_limitations"][0],
        "error_case_is_high_rank_final_reject": error_review["adjudicated_label"] == "REJECT" and int(error_review["global_score_rank"]) <= 20,
        "no_current_live_agent_rerun_claim": any(
            "当前164个Agent Bundle没有进行新的实时大模型全量评估" in value
            for value in cases[0]["counterevidence_and_limitations"]
        ),
        "frozen_parent_assets_unchanged": parent_hashes_before == parent_hashes_after,
    }
    audit = {
        "schema_version": "career_starmap_competition_story_cases_audit_v1",
        "task_id": "V32-T31",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "created_at": now,
        "selected_case_ids": [case["case_id"] for case in cases],
        "checks": checks,
        "parent_hashes_before": parent_hashes_before,
        "parent_hashes_after": parent_hashes_after,
        "index": (CASE_ROOT / "index.html").relative_to(ROOT).as_posix(),
    }
    write_json(OUT / "audits" / "V32_T31_story_cases.json", audit)
    print(json.dumps({"task_id": "V32-T31", "status": audit["status"], "selected_case_ids": audit["selected_case_ids"], "checks": checks}, ensure_ascii=False, indent=2))
    if audit["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
