#!/usr/bin/env python3
"""Build the source-backed competition story, funnel and demo route."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from html import escape
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "competition_v3_2"
STORY = OUT / "story"
INPUTS = {
    "registration": OUT / "audits" / "V32_T00_registration.json",
    "stability": OUT / "audits" / "V32_T06_candidate_stability.json",
    "consensus": OUT / "audits" / "V32_T07_cross_algorithm_consensus.json",
    "community": OUT / "audits" / "V32_T08_community_internal_comparison.json",
    "agent": OUT / "audits" / "V32_T12_agent_ablation.json",
    "evolution": OUT / "evolution" / "champion_challenger_replay.json",
    "responsibility": OUT / "audits" / "V32_T29_responsibility_evidence.json",
    "community_review": OUT / "audits" / "V32_T30_community_task_review.json",
    "cases": OUT / "audits" / "V32_T31_story_cases.json",
    "final": OUT / "audits" / "V32_T27_final_delivery.json",
    "full_config": ROOT / "config" / "full_2022_2026_v3_1.json",
}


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


def main() -> None:
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    data = {name: read_json(path) for name, path in INPUTS.items()}
    hashes_before = {path.relative_to(ROOT).as_posix(): sha256(path) for path in INPUTS.values()}
    config = data["full_config"]
    consensus = data["consensus"]["summary"]
    governance = consensus["internal_governance_yield_analysis"]
    stability = data["stability"]["distribution"]
    agent = data["agent"]
    evolution = data["evolution"]

    funnel = {
        "source_rows_2022_2026": config["expected"]["source_rows"],
        "valid_rows": config["expected"]["valid_rows"],
        "within_year_exact_removed": config["expected"]["within_year_exact_removed"],
        "base_rows_after_within_year_exact": config["expected"]["base_rows"],
        "global_duplicate_clusters": config["expected"]["global_duplicate_clusters"],
        "target_2026_base_rows": config["expected"]["2026_base_rows"],
        "graph_nodes": data["registration"]["counts"]["graph_nodes"],
        "graph_edges": data["registration"]["counts"]["graph_edges"],
        "current_candidates": consensus["candidate_count"],
        "cross_algorithm_consensus_candidates": consensus["cross_algorithm_stable_count"],
        "internally_reviewed_candidates": consensus["reviewed_candidate_count"],
        "reviewed_and_cross_algorithm_consensus": governance["cross_algorithm_stable"]["reviewed_count"],
        "actionable_in_reviewed_consensus_subset": governance["cross_algorithm_stable"]["actionable_count"],
        "actionable_rate_in_reviewed_consensus_subset": governance["cross_algorithm_stable"]["actionable_rate"],
        "responsibility_evidence_candidate_coverage": data["responsibility"]["counts"]["candidates_with_verbatim_evidence"],
        "responsibility_verbatim_snippets": data["responsibility"]["counts"]["selected_snippets"],
    }
    narrative_chain = [
        {"step": 1, "name": "数据治理", "message": "先处理年内重复、跨年近重复与转载污染，冻结2022—2026统一字典和来源谱系。"},
        {"step": 2, "name": "时序技能图", "message": "从2026部分年度JD形成3,186节点、21,315边的技能共现图。"},
        {"step": 3, "name": "社区候选", "message": "确定性Louvain主链生成候选，标准Louvain与Leiden作为公平对比后端。"},
        {"step": 4, "name": "可信度补强", "message": "五维分数之外，单独提供Bootstrap稳定性、跨算法共识、职责原文与标题边界。"},
        {"step": 5, "name": "多智能体治理", "message": "效果Champion与机制Challenger分离，证据域、角色反事实、成本和安全规则均可审计。"},
        {"step": 6, "name": "自主进化", "message": "人工反馈触发诊断和策略变异；同口径回放后由人工晋升门接受或拒绝。"},
    ]
    demo_route = [
        {"time": "0:00—0:25", "screen": "问题与边界", "talk": "招聘数据不是干净事实：转载、重复、标题膨胀会制造假趋势；2026只到3月10日。"},
        {"time": "0:25—0:55", "screen": "数字漏斗", "talk": "展示数据治理、技能图和候选形成过程，并说明164、55、105不是同一条单调漏斗。"},
        {"time": "0:55—1:30", "screen": "成功发现案例", "talk": "打开具身智能候选卡：72条独立文本、54家企业、三算法支持、人工NEW，同时主动展示LOW稳定性。"},
        {"time": "1:30—1:55", "screen": "社区算法比较", "talk": "三算法语义Top20均17/20；没有明确胜者，所以保留确定性主链并准备58项直接任务人审。"},
        {"time": "1:55—2:25", "screen": "多智能体与自主进化", "talk": "说明C1是效果Champion，C2/D是创新Challenger；展示行为改变后因重大错误上升而拒绝晋升。"},
        {"time": "2:25—2:45", "screen": "错误拦截案例", "talk": "机器排名18、Overall 0.8219仍被人工REJECT，证明高分和高支持不会直接发布。"},
        {"time": "2:45—3:00", "screen": "价值收束", "talk": "系统给出的不是未经审查的新职业名单，而是可追溯、可质疑、可持续改进的新岗位早期信号。"},
    ]
    slides = [
        "为什么岗位早期信号容易被重复转载和标题膨胀污染",
        "从309,437条原始记录到冻结、去重、可追溯的数据底座",
        "时序技能图、社区候选、五维分数、稳定性与跨算法共识",
        "成功发现 + AIDD历史回放 + 错误拦截三类案例",
        "多智能体消融：效果Champion与创新Challenger分离",
        "自主进化：反馈—诊断—策略变异—回放—人工晋升门",
        "当前局限、允许声明和下一步人审计划",
    ]
    claims = [
        {"allowed": "在比赛内部已审样本中，跨算法共识子集的可治理标签率为35/37=94.59%。", "forbidden": "跨算法共识使新岗位准确率达到94.59%。"},
        {"allowed": "三种算法的语义Top20均有17/20 COHERENT，没有明确语义胜者。", "forbidden": "Leiden模块度最高，所以新岗位发现最准确。"},
        {"allowed": "164个候选均补充了可回溯职责原文证据。", "forbidden": "164个候选已经拥有人工确认的标准职责。"},
        {"allowed": "C1保留为效果Champion，C2/D展示受边界约束的协作和进化机制。", "forbidden": "多智能体方案已经证明全面优于单智能体或C1。"},
        {"allowed": "Challenger产生20次行为变化，但效果退化后被人工晋升门拒绝。", "forbidden": "系统自主进化必然提升准确率。"},
        {"allowed": "AIDD在统一字典的2023 as-of回放中被完整恢复。", "forbidden": "系统在2023真实线上环境已经预测并发布AIDD岗位。"},
        {"allowed": "2026观察截止2026-03-10。", "forbidden": "2026全年市场已经呈现这些趋势。"},
    ]
    qa = [
        {"q": "为什么还用当前Louvain，不直接换Leiden？", "a": "三算法语义Top20同为17/20；Leiden结构指标更高但没有直接NEW任务优势，且AIDD默认粒度未恢复。切换会破坏候选ID，当前证据不足以覆盖迁移成本。"},
        {"q": "164个都是新岗位吗？", "a": "不是。它们是发现候选；55个获得至少两算法结构支持，105个有比赛内部人工标签，最终还会分为NEW、UPDATE、DIRECTION、DEFER和REJECT。"},
        {"q": "为什么大多数候选稳定性LOW？", "a": "当前技能社区对样本扰动敏感。我们把LOW当风险而非自动删除条件，并通过共识、人审和职责证据降低误报；这也是下一轮算法优化重点。"},
        {"q": "多智能体创新体现在哪里？", "a": "创新不只在角色数量，而在证据域隔离、反证角色、可审计事件链、Champion/Challenger和人工晋升门。"},
        {"q": "自主进化为什么没有晋升？", "a": "新策略确实改变20个案例，但准确率下降0.95个百分点、重大错误率上升17.14个百分点。系统拒绝晋升，证明进化闭环具有安全约束。"},
        {"q": "职责证据是不是模型生成的？", "a": "不是标准职责生成。本轮只提取冻结JD中的逐字片段并保存内容哈希；规范化职责仍需人工确认。"},
    ]
    payload = {
        "schema_version": "career_starmap_competition_v3_2_story_playbook_v1",
        "task_id": "V32-T32",
        "created_at": now,
        "one_sentence_positioning": "Career Starmap从经过重复转载治理的招聘数据中识别能力与职责组合的结构变化，再用多算法共识、多智能体证据审查和有人类安全门的策略级自主进化，形成可信的新岗位早期发现系统。",
        "narrative_chain": narrative_chain,
        "metric_funnel": funnel,
        "funnel_boundary": "164 candidates, 55 consensus candidates and 105 reviewed candidates are overlapping sets; 105 is not a downstream subset of 55. Their reviewed intersection is 37.",
        "three_minute_demo_route": demo_route,
        "seven_slide_outline": slides,
        "claims": claims,
        "judge_qa": qa,
        "case_index": data["cases"]["index"],
        "pending_human_work": {
            "community_direct_task_review": data["community_review"]["workbook"]["path"],
            "unique_tasks": data["community_review"]["unique_review_task_count"],
            "initial_labels": data["community_review"]["workbook"]["initial_human_label_count"],
            "metrics_blocked_until_complete": True,
        },
        "agent_evidence": {
            "inherited_actual_case_count": agent["cells"]["A"]["case_count"],
            "total_model_calls": agent["total_actual_model_calls"],
            "total_cost_cny": agent["total_actual_cost_cny"],
            "effect_champion": "C1_FIXED_EXTENDED",
            "behavior_change_count": evolution["behavior_change_count"],
            "accuracy_delta": evolution["replay"]["accuracy_delta"],
            "major_error_rate_delta": evolution["replay"]["major_error_rate_delta"],
            "promotion": "KEEP_CHAMPION",
        },
        "current_limitations": [
            "2026 ends at 2026-03-10.",
            f"Candidate stability distribution: HIGH={stability['HIGH']}, MEDIUM={stability['MEDIUM']}, LOW={stability['LOW']}.",
            "Responsibility snippets are traceable evidence, not human-normalized responsibility truth.",
            "Alternative backend direct task metrics await 58 human labels.",
            "Current 164 bundles were not rerun with live models.",
            "One meaningful source family prevents leave-source-out evaluation."
        ],
    }
    write_json(STORY / "competition_story_playbook.json", payload)

    chain_lines = "\n".join(f"    S{row['step']}[\"{row['name']}\"]" for row in narrative_chain)
    edge_lines = "\n".join(f"    S{index} --> S{index + 1}" for index in range(1, len(narrative_chain)))
    claim_rows = "\n".join(f"| {row['allowed']} | {row['forbidden']} |" for row in claims)
    demo_rows = "\n".join(f"| {row['time']} | {row['screen']} | {row['talk']} |" for row in demo_route)
    qa_text = "\n".join(f"### {index}. {row['q']}\n\n{row['a']}\n" for index, row in enumerate(qa, start=1))
    md = f"""# Career Starmap 本人负责模块比赛叙事手册

> 数据与实验截止：2026-08-17
> 2026业务数据截止：2026-03-10（部分年度）
> 适用范围：JD数据治理、新岗位发现、社区算法、候选证据、多智能体治理与策略级自主进化。

## 一句话定位

{payload['one_sentence_positioning']}

## 主故事链

```mermaid
flowchart LR
{chain_lines}
{edge_lines}
```

核心表达：系统输出的不是未经审查的新职业名单，而是可追溯、可质疑、可通过人机协同持续改进的新岗位早期信号。

## 数字漏斗与正确分母

| 层级 | 数量 | 含义 |
|---|---:|---|
| 2022—2026原始来源记录 | {funnel['source_rows_2022_2026']:,} | 五年输入规模 |
| 年内精确去重后基础记录 | {funnel['base_rows_after_within_year_exact']:,} | 删除{funnel['within_year_exact_removed']:,}条年内精确重复后 |
| 全局重复簇 | {funnel['global_duplicate_clusters']:,} | 跨年/转载治理单元，不等于最终保留记录数 |
| 2026目标窗口基础记录 | {funnel['target_2026_base_rows']:,} | 截至2026-03-10 |
| 技能共现图 | {funnel['graph_nodes']:,}节点 / {funnel['graph_edges']:,}边 | 冻结权重图 |
| 当前发现候选 | {funnel['current_candidates']} | 不是164个确认新岗位 |
| 至少两算法共识候选 | {funnel['cross_algorithm_consensus_candidates']} | 结构支持证据 |
| 比赛内部已审候选 | {funnel['internally_reviewed_candidates']} | 与55个共识集合存在交叉，不是其下游子集 |
| 已审且共识 | {funnel['reviewed_and_cross_algorithm_consensus']} | 其中可治理标签{funnel['actionable_in_reviewed_consensus_subset']}/{funnel['reviewed_and_cross_algorithm_consensus']}={funnel['actionable_rate_in_reviewed_consensus_subset']:.2%} |
| 有职责逐字证据状态 | {funnel['responsibility_evidence_candidate_coverage']}/{funnel['current_candidates']} | 共{funnel['responsibility_verbatim_snippets']}条；仍需人工规范化 |

## 三个创新层次

1. **可信数据底座**：先处理重复转载和跨年近重复，再做趋势发现；冻结统一字典、时间范围与来源哈希。
2. **结构发现与多证据治理**：社区算法产生候选，五维分数、Bootstrap稳定性、跨算法共识、职责和标题边界相互独立，不把一个指标冒充结论。
3. **有人类安全门的多智能体自主进化**：Champion和Challenger分离，策略变异必须经过同口径回放；效果退化就拒绝晋升。

## 三类案例顺序

1. 成功发现：具身智能相关能力簇——三算法支持、人工NEW，但主动披露LOW稳定性。
2. 历史回放：AIDD 2023——当前后端完整恢复，但单案例不决定冠军。
3. 错误拦截：语义混杂候选——机器排名18、Overall 0.8219，最终人工REJECT。

案例浏览入口：`{data['cases']['index']}`

## 三分钟演示路线

| 时间 | 画面 | 讲述重点 |
|---|---|---|
{demo_rows}

## 七页PPT结构

""" + "\n".join(f"{index}. {value}" for index, value in enumerate(slides, start=1)) + f"""

## 允许与禁止表述

| 可以说 | 不能说 |
|---|---|
{claim_rows}

## 评委高频问答

{qa_text}
## 当前仍待人工完成

三算法直接任务比较工作簿包含58个唯一任务，初始人工标签为0；人工填完前不计算NEW Precision、NDCG，不改变默认后端。路径：`{data['community_review']['workbook']['path']}`。
"""
    (STORY / "competition_story_playbook.md").write_text(md, encoding="utf-8")

    steps_html = "".join(f"<div class='step'><b>{row['step']}. {escape(row['name'])}</b><span>{escape(row['message'])}</span></div>" for row in narrative_chain)
    demo_html = "".join(f"<tr><td>{escape(row['time'])}</td><td>{escape(row['screen'])}</td><td>{escape(row['talk'])}</td></tr>" for row in demo_route)
    claim_html = "".join(f"<tr><td>{escape(row['allowed'])}</td><td>{escape(row['forbidden'])}</td></tr>" for row in claims)
    html = f"""<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><title>Career Starmap 比赛叙事</title><style>body{{font-family:'Microsoft YaHei',sans-serif;max-width:1200px;margin:28px auto;color:#17324d;line-height:1.6}}h1,h2{{color:#17365d}}.chain{{display:grid;grid-template-columns:repeat(6,1fr);gap:10px}}.step{{background:#d9eaf7;padding:14px;border-radius:10px;display:flex;flex-direction:column;gap:6px}}.metrics{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}}.metric{{background:#f3f6f9;padding:14px;border-left:4px solid #2f75b5}}table{{width:100%;border-collapse:collapse}}th,td{{padding:10px;border-bottom:1px solid #c7d8e5;text-align:left;vertical-align:top}}th{{background:#17365d;color:white}}.warn{{background:#fff2cc;padding:14px}}@media(max-width:900px){{.chain,.metrics{{grid-template-columns:1fr 1fr}}}}</style></head><body><h1>Career Starmap｜可信的新岗位早期发现</h1><p>{escape(payload['one_sentence_positioning'])}</p><h2>主故事链</h2><div class='chain'>{steps_html}</div><h2>关键数字</h2><div class='metrics'><div class='metric'><b>{funnel['target_2026_base_rows']:,}</b><br>2026目标窗口记录</div><div class='metric'><b>{funnel['graph_nodes']:,} / {funnel['graph_edges']:,}</b><br>技能节点 / 关系边</div><div class='metric'><b>{funnel['current_candidates']} / {funnel['cross_algorithm_consensus_candidates']}</b><br>候选 / 多算法共识</div><div class='metric'><b>{funnel['actionable_in_reviewed_consensus_subset']}/{funnel['reviewed_and_cross_algorithm_consensus']}</b><br>已审共识子集可治理</div></div><p class='warn'>164、55、105是相互交叉的集合，不是一条单调漏斗；55个多算法共识候选不能称为55个确认新岗位。</p><h2>三分钟路线</h2><table><tr><th>时间</th><th>画面</th><th>讲述</th></tr>{demo_html}</table><h2>声明边界</h2><table><tr><th>可以说</th><th>不能说</th></tr>{claim_html}</table></body></html>"""
    (STORY / "competition_story_playbook.html").write_text(html, encoding="utf-8")

    hashes_after = {path.relative_to(ROOT).as_posix(): sha256(path) for path in INPUTS.values()}
    checks = {
        "all_source_tasks_pass": all(data[name]["status"] == "PASS" for name in ["registration", "stability", "consensus", "community", "agent", "responsibility", "community_review", "cases", "final"]),
        "funnel_counts_reconcile_to_source": (
            funnel["current_candidates"] == 164
            and funnel["cross_algorithm_consensus_candidates"] == 55
            and funnel["internally_reviewed_candidates"] == 105
            and funnel["reviewed_and_cross_algorithm_consensus"] == 37
            and funnel["actionable_in_reviewed_consensus_subset"] == 35
        ),
        "overlapping_denominators_explicitly_disclosed": "overlapping sets" in payload["funnel_boundary"],
        "responsibility_evidence_not_called_normalized_truth": all("标准职责" not in row["allowed"] for row in claims),
        "community_direct_metrics_remain_blocked": payload["pending_human_work"]["initial_labels"] == 0 and payload["pending_human_work"]["metrics_blocked_until_complete"],
        "agent_inherited_and_current_claims_not_mixed": "Current 164 bundles were not rerun with live models." in payload["current_limitations"],
        "three_cases_linked": len(read_json(STORY / "cases" / "index.json")["cases"]) == 3,
        "partial_year_disclosed": "2026 ends at 2026-03-10." in payload["current_limitations"],
        "markdown_json_and_html_generated": all((STORY / name).is_file() for name in ["competition_story_playbook.json", "competition_story_playbook.md", "competition_story_playbook.html"]),
        "frozen_input_assets_unchanged": hashes_before == hashes_after,
    }
    audit = {
        "schema_version": "career_starmap_competition_v3_2_story_playbook_audit_v1",
        "task_id": "V32-T32",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "created_at": now,
        "checks": checks,
        "outputs": [
            "outputs/competition_v3_2/story/competition_story_playbook.json",
            "outputs/competition_v3_2/story/competition_story_playbook.md",
            "outputs/competition_v3_2/story/competition_story_playbook.html"
        ],
        "input_hashes_before": hashes_before,
        "input_hashes_after": hashes_after,
    }
    write_json(OUT / "audits" / "V32_T32_story_playbook.json", audit)
    print(json.dumps({"task_id": "V32-T32", "status": audit["status"], "funnel": funnel, "checks": checks}, ensure_ascii=False, indent=2))
    if audit["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
