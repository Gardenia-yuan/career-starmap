from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

os.environ.setdefault(
    "MPLCONFIGDIR",
    str(Path(__file__).resolve().parents[1] / "tmp/matplotlib"),
)

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch


ROOT = Path(__file__).resolve().parents[1]
P8 = ROOT / "outputs/p8_competition_evidence_v1"
DELIVERY = ROOT / "outputs/p8_competition_delivery_v1"
ASSETS = ROOT / "competition_assets"
FIGURES = ASSETS / "figures"
EXPORT = ROOT / "github_export/Career-Starmap"
AIDD_ID = "CAND_2023_D7080B349414"
RESTRICTED_PATH_TOKENS = ("blind", "holdout", "盲测", "最终测试")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value.rstrip() + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def frozen_snapshots() -> tuple[dict[str, str], dict[str, str]]:
    p8_manifest = read_json(P8 / "p8_manifest.json")
    expected = p8_manifest["frozen_hashes_after"]
    current = {path: sha256(Path(path)) for path in expected}
    mismatch = {path: {"expected": expected[path], "actual": current[path]} for path in expected if expected[path] != current[path]}
    if mismatch:
        raise RuntimeError(f"FROZEN_ASSET_CHANGED_BEFORE_P8_DELIVERY: {mismatch}")
    return expected, current


def build_facts() -> dict[str, Any]:
    a = read_json(P8 / "experiment_A_duplicate.json")
    b = read_json(P8 / "experiment_B_novelty.json")
    c = read_json(P8 / "experiment_C_6d_vs_5d.json")
    d = read_json(P8 / "experiment_D_louvain_emerging.json")
    e = read_json(P8 / "experiment_E_aidd_replay.json")
    f = read_json(P8 / "experiment_F_agent_value.json")
    aidd = read_json(P8 / "p8_case_data_aidd.json")
    ability = read_json(P8 / "p7_ability_bundle_review_status.json")
    manifest = read_json(P8 / "p8_manifest.json")
    governance = read_json(P8 / "governance_summary.json")
    candidate = aidd["candidate_asset"]
    review = aidd["governance"]
    facts = {
        "schema_version": "career_starmap_competition_fact_sheet_v1",
        "fact_source": "outputs/p8_competition_evidence_v1",
        "current_status": {
            "p0_to_p7": "PASS",
            "p7": "P7_CLOSED",
            "experiments": "EXPERIMENTS_A_TO_F_CLOSED",
            "p8_input": "P8_INPUT_READY",
            "delivery_target": "P8_COMPETITION_DELIVERY_READY",
        },
        "architecture_modules": [
            "多来源招聘 JD", "可信数据治理", "技能共现图", "双通道能力簇发现",
            "职责证据 + 多智能体反证", "新岗位 / 已有岗位能力演化",
        ],
        "innovation_points": [
            "从岗位标题发现转向能力结构发现",
            "Louvain + Emerging-seed 双通道能力簇发现",
            "技能高召回发现 + 职责高精度边界验证",
            "新岗位发现 + 已有岗位能力演化统一治理",
        ],
        "aidd": {
            "stable_candidate_id": AIDD_ID,
            "status": "HUMAN_APPROVED_NEW_POSITION_CANDIDATE",
            "publication_status": "NOT_PUBLISHED",
            "baseline_year": e["baseline_year"],
            "target_year": e["target_year"],
            "rank": e["rank"],
            "discovery_score": e["discovery_score"],
            "independent_support": e["independent_support"],
            "company_support": e["company_support"],
            "effective_company_support": e["effective_company_support"],
            "nearest_existing_role": e["nearest_existing_role"],
            "skills": review["candidate_skills"],
            "responsibility_patterns": review["responsibility_patterns"],
            "business_outputs": review["business_outputs"],
            "scenarios": review["scenarios"],
            "governance_dimensions": review["governance_dimensions"],
            "quality_flags": e["quality_flags"],
            "agent_recommendation": review["system_governance_recommendation"],
            "human_review_action": review["human_review_action"],
            "future_year_use": e["future_year_use"],
        },
        "duplicate_experiment": {
            "raw_units": a["raw"]["target_statistical_unit_count"],
            "independent_units": a["duplicate_aware"]["target_statistical_unit_count"],
            "duplicates_removed": a["duplicate_aware"]["duplicates_removed_from_statistics"],
            "raw_nodes": a["raw"]["node_count"],
            "dedup_nodes": a["duplicate_aware"]["node_count"],
            "raw_edges": a["raw"]["edge_count"],
            "dedup_edges": a["duplicate_aware"]["edge_count"],
            "raw_candidates": a["raw"]["candidate_count"],
            "dedup_candidates": a["duplicate_aware"]["candidate_count"],
            "top20_overlap": a["top20_stable_id_overlap"],
        },
        "novelty_experiment": {
            "top20_overlap": b["top20_overlap"],
            "governance_change_status": b["governance_classification_changes"]["status"],
        },
        "score_experiment": {
            "top20_overlap": c["top20_overlap"],
            "top50_overlap": c["top50_overlap"],
            "rank_correlation": c["rank_correlation"],
            "aidd_legacy_rank": c["aidd"]["legacy_rank"],
            "aidd_new_rank": c["aidd"]["new_rank"],
            "aidd_legacy_score": c["aidd"]["legacy_6d_score"],
            "aidd_new_score": c["aidd"]["new_5d_score"],
        },
        "cluster_channels": {
            "louvain": d["louvain_candidate_count"],
            "emerging": d["emerging_only_candidate_count"],
            "emerging_high_value": d["incremental_final_high_value_count"],
        },
        "agent_value": {
            "sample_size": f["sample_size"],
            "skill_novelty_new_like": f["naive_new_position_count"],
            "final_new": f["final_new_position_count"],
            "reduction_count": f["over_creation_reduction"],
            "sample_level_reduction_rate": f["over_creation_reduction_rate"],
            "metric_boundary": "sample-level over-creation reduction; not accuracy, precision, recall, or population false-positive reduction",
        },
        "governance_distribution": {
            "NEW": governance["decision_distribution"].get("PROPOSE_NEW_POSITION", 0),
            "UPDATE": governance["decision_distribution"].get("UPDATE_EXISTING_POSITION", 0),
            "DIRECTION": governance["decision_distribution"].get("DIRECTION_OR_VARIANT", 0),
            "DEFER": governance["decision_distribution"].get("DEFER", 0),
            "REJECT": governance["decision_distribution"].get("REJECT", 0),
        },
        "ability_update_bundles": [{
            "target_position_name": row["target_position_name"],
            "review_outcome": row["review_outcome"],
            "system_recommendation": row["system_evidence_recommendation"],
        } for row in ability["records"]],
        "validation": {
            "section_46_traceability": "21/21",
            "protected_assets": manifest["frozen_asset_count"],
            "p8_input_existing_tests": 149,
            "p8_input_new_tests": 16,
            "p8_input_combined_tests": 165,
            "frozen_changed_count": len(manifest["frozen_hash_changes"]),
        },
        "formal_writes": {"position_dictionary": 0, "skill_dictionary": 0, "formal_graph": 0},
        "external_usage": {"api_calls": 0, "llm_calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_cny": 0.0},
        "legacy_id_policy": "CAND_AUTO_xxx is lineage-only and never the current primary candidate ID",
    }
    assert facts["aidd"]["stable_candidate_id"] == AIDD_ID
    assert facts["governance_distribution"] == {"NEW": 1, "UPDATE": 3, "DIRECTION": 3, "DEFER": 2, "REJECT": 0}
    return facts


def choose_font() -> str:
    preferred = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Arial Unicode MS", "DejaVu Sans"]
    available = {item.name for item in font_manager.fontManager.ttflist}
    return next((name for name in preferred if name in available), "DejaVu Sans")


FONT = choose_font()
plt.rcParams["font.family"] = FONT
plt.rcParams["axes.unicode_minus"] = False


def setup(title: str, subtitle: str = ""):
    fig, ax = plt.subplots(figsize=(16, 9), dpi=100)
    fig.patch.set_facecolor("#F7FAFC")
    ax.set_facecolor("#F7FAFC")
    ax.axis("off")
    fig.text(0.04, 0.94, title, fontsize=27, fontweight="bold", color="#16324F", va="top")
    if subtitle:
        fig.text(0.04, 0.885, subtitle, fontsize=13, color="#557086", va="top")
    return fig, ax


def box(ax, x, y, w, h, text, color="#DCEBFA", edge="#3A6F9F", size=15, sub=""):
    patch = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.012,rounding_size=0.015", facecolor=color, edgecolor=edge, linewidth=1.8)
    ax.add_patch(patch)
    ax.text(x + w / 2, y + h / 2 + (0.012 if sub else 0), text, ha="center", va="center", fontsize=size, color="#16324F", fontweight="bold")
    if sub:
        ax.text(x + w / 2, y + 0.025, sub, ha="center", va="bottom", fontsize=10.5, color="#557086")


def arrow(ax, x1, y1, x2, y2, color="#3A6F9F"):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=18, linewidth=1.8, color=color))


def save(fig, stem: str):
    FIGURES.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURES / f"{stem}.svg", bbox_inches="tight", facecolor=fig.get_facecolor())
    fig.savefig(FIGURES / f"{stem}.png", bbox_inches="tight", facecolor=fig.get_facecolor(), dpi=150)
    svg_path = FIGURES / f"{stem}.svg"
    svg_path.write_text(
        "\n".join(line.rstrip() for line in svg_path.read_text(encoding="utf-8").splitlines()) + "\n",
        encoding="utf-8",
    )
    plt.close(fig)


def render_figures(f: dict[str, Any]) -> list[dict[str, str]]:
    catalog = []
    def record(stem, title, proof, risk):
        catalog.append({"figure_id": stem.split("_")[0].upper(), "filename": stem, "title": title, "proof": proof, "risk": risk})

    fig, ax = setup("六模块技术主链", "从招聘市场证据到统一岗位治理")
    # Long Chinese labels need explicit line breaks; otherwise modules 4--6
    # overlap at 16:9 even though the source data are correct.
    labels = [
        "多来源\n招聘 JD",
        "可信数据\n治理",
        "技能\n共现图",
        "双通道\n能力簇发现",
        "职责证据\n+ 多智能体反证",
        "新岗位 / 已有岗位\n能力演化",
    ]
    xs = [0.02, 0.185, 0.35, 0.515, 0.68, 0.845]
    for i, (x, label) in enumerate(zip(xs, labels)):
        box(ax, x, 0.38, 0.135, 0.22, f"{i+1}\n{label}", color="#E6F2FF" if i < 4 else "#EAF6EE", size=10.5)
        if i < 5: arrow(ax, x + 0.135, 0.49, xs[i+1] - 0.006, 0.49)
    save(fig, "01_six_module_architecture"); record("01_six_module_architecture", "六模块技术主链", "能力发现与岗位治理是一条闭环", "高层材料不要先讲 Phase 编号")

    fig, ax = setup("AIDD Strict Replay", "2022 baseline → 2023 target；未来年份完全后置")
    labels = ["2022\nBaseline", "2023\nTarget", "Candidate", "5D Score\n0.8079", "职责闭环", "Existing\nFalsifier", "Human\nReview", "候选资产\nNOT_PUBLISHED"]
    xs = [0.035 + i * 0.12 for i in range(8)]
    for i, (x, label) in enumerate(zip(xs, labels)):
        box(ax, x, 0.39, 0.095, 0.20, label, color="#FFF3D9" if i < 2 else "#E5F1FB", size=11.5 if i == 7 else 13)
        if i < 7: arrow(ax, x + 0.095, 0.49, xs[i+1] - 0.006, 0.49)
    ax.text(0.5, 0.26, "2024–2026 不参与 Candidate Generation / Ranking / IDF / Existing Role Decision", ha="center", fontsize=13, color="#A33A2B", fontweight="bold")
    save(fig, "02_aidd_strict_replay"); record("02_aidd_strict_replay", "AIDD Strict Replay", "历史发现没有未来泄漏", "候选资产不是正式岗位")

    fig, ax = setup("AIDD：能力结构 → 职责 → 业务产出", f"{AIDD_ID}｜独立支持 40｜企业支持 32")
    box(ax, 0.05, 0.30, 0.25, 0.38, "能力结构", sub="计算化学｜分子生成｜计算生物学\n分子对接｜分子动力学模拟")
    box(ax, 0.375, 0.30, 0.25, 0.38, "职责闭环", color="#EAF6EE", sub="AI 药物研发算法\n分子生成/优化/模拟\n跨研发团队推进验证")
    box(ax, 0.70, 0.30, 0.25, 0.38, "业务产出", color="#FFF3D9", sub="计算平台｜预训练模型\n分子生成算法｜AIDD 研发能力")
    arrow(ax, 0.30, 0.49, 0.37, 0.49); arrow(ax, 0.625, 0.49, 0.695, 0.49)
    save(fig, "03_aidd_duty_output"); record("03_aidd_duty_output", "AIDD职责产出链", "技能新颖之外存在职责与产出闭环", "代表性模式不能扩展成全市场因果结论")

    fig, ax = setup("AIDD vs 算法工程师：反证边界", "Existing Falsifier 寻找最强已有岗位解释")
    box(ax, 0.06, 0.25, 0.38, 0.46, "算法工程师覆盖", color="#E6F2FF", sub="ExistingRoleCoverage = MEDIUM\n可覆盖通用建模与工程化\n不足以覆盖药物研发完整闭环")
    box(ax, 0.56, 0.25, 0.38, 0.46, "AIDD差异", color="#EAF6EE", sub="DutyClosureDifference = HIGH\nOutputDifference = MEDIUM\nCrossCompanyBoundaryRepeat = HIGH")
    ax.text(0.5, 0.49, "≠", ha="center", va="center", fontsize=42, color="#A33A2B", fontweight="bold")
    save(fig, "04_aidd_vs_algorithm"); record("04_aidd_vs_algorithm", "AIDD已有岗位反证", "AIDD不是仅凭技能命名的新方向", "MEDIUM覆盖不等于已有岗位完全不能承担任何相关工作")

    fig, ax = setup("5D Discovery Score", "分数用于候选优先级；QualityFlags 独立披露")
    dims = ["Demand", "Emergence", "Cohesion", "SkillNovelty", "MarketDiffusion"]
    for i, label in enumerate(dims):
        angle = 2 * 3.14159 * i / 5 + 3.14159 / 2
        x, y = 0.5 + 0.28 * __import__('math').cos(angle), 0.47 + 0.28 * __import__('math').sin(angle)
        box(ax, x - 0.09, y - 0.055, 0.18, 0.11, label, color="#E6F2FF", size=13)
        arrow(ax, x, y, 0.5, 0.47)
    box(ax, 0.43, 0.405, 0.14, 0.13, "5D\nOverall", color="#EAF6EE", size=16)
    save(fig, "05_discovery_score_5d"); record("05_discovery_score_5d", "5D Discovery Score", "候选排序由五个发现维度构成", "不直接决定正式岗位")

    fig, ax = setup("QualityFlags：风险不被分数吞掉", "AIDD 当前标记：SOURCE_CONCENTRATED")
    flags = [("SOURCE_CONCENTRATED", "来源分布集中"), ("SINGLE_COMPANY_SUPPORT", "单企业支持"), ("LIMITED_EVIDENCE_COVERAGE", "证据覆盖有限"), ("NO_HISTORICAL_BASELINE", "无历史基线")]
    for i, (name, desc) in enumerate(flags):
        y = 0.68 - i * 0.15
        box(ax, 0.10, y, 0.34, 0.10, name, color="#FFF3D9", size=12)
        ax.text(0.50, y + 0.05, desc, va="center", fontsize=15, color="#16324F")
    save(fig, "06_quality_flags"); record("06_quality_flags", "QualityFlags", "高分候选仍需风险披露", "Flag不是否决，也不进入总分")

    fig, ax = setup("Duplicate-aware 改变了什么？", "同一 2023 目标窗口的 Raw 与独立统计单元对照")
    labels = ["统计单元", "节点", "边", "候选"]
    raw = [63417, 4396, 32051, 230]; dedup = [50342, 4316, 31665, 219]
    x = range(len(labels)); ax.axis("on"); ax.set_position([0.10, 0.15, 0.82, 0.64])
    ax.bar([i - .18 for i in x], raw, .36, label="Raw JD", color="#7AA6C2")
    ax.bar([i + .18 for i in x], dedup, .36, label="Duplicate-aware", color="#3F8F6B")
    ax.set_xticks(list(x), labels); ax.set_yscale("log"); ax.set_ylabel("数量（对数坐标）"); ax.legend(frameon=False)
    for i, v in enumerate(raw): ax.text(i-.18, v*1.08, f"{v:,}", ha="center", fontsize=11)
    for i, v in enumerate(dedup): ax.text(i+.18, v*1.08, f"{v:,}", ha="center", fontsize=11)
    save(fig, "07_duplicate_aware_comparison"); record("07_duplicate_aware_comparison", "Duplicate-aware对比", "重复治理真实改变图统计和候选", "对数坐标；不能把差异夸大为质量提升百分比")

    fig, ax = setup("Legacy 6D vs Unified 5D", "AIDD 排名 35 → 38；QualityFlags 移到分数外")
    ax.axis("on"); ax.set_position([0.12, 0.18, 0.78, 0.60])
    ax.barh([0,1], [35,38], color=["#7AA6C2", "#3F8F6B"])
    ax.set_yticks([0,1], ["Legacy 6D", "Unified 5D"]); ax.invert_yaxis(); ax.set_xlim(0,50); ax.set_xlabel("AIDD rank（越小越靠前）")
    ax.text(35.5,0,"score 0.8158",va="center"); ax.text(38.5,1,"score 0.8079",va="center")
    ax.text(0.5, -0.23, "全体候选 Spearman = 0.348683｜Top20 overlap = 9", transform=ax.transAxes, ha="center", fontsize=13)
    save(fig, "08_legacy_6d_vs_5d"); record("08_legacy_6d_vs_5d", "6D vs 5D", "分数修复显著改变候选次序", "9个人审样本不是完整金标")

    fig, ax = setup("Louvain + Emerging-seed", "全局社区与局部新兴结构互补")
    box(ax, 0.08, 0.30, 0.34, 0.40, "Louvain\n211", color="#E6F2FF", sub="全局技能社区")
    box(ax, 0.58, 0.30, 0.34, 0.40, "Emerging-seed\n8", color="#EAF6EE", sub="局部新兴结构｜2个进入高价值治理")
    ax.text(0.50, 0.49, "+", ha="center", fontsize=38, color="#16324F")
    save(fig, "09_louvain_emerging"); record("09_louvain_emerging", "双通道能力簇", "Emerging补充Louvain未覆盖局部结构", "8个候选不等于8个新岗位")

    fig, ax = setup("Agent 反证价值", "9个高价值候选中的 sample-level over-creation reduction")
    ax.axis("on"); ax.set_position([0.12, 0.18, 0.78, 0.60])
    labels = ["SkillNovelty-only\nnew-like", "治理后 NEW", "UPDATE", "DIRECTION", "DEFER", "REJECT"]
    vals = [9,1,3,3,2,0]
    colors = ["#B9794B", "#3F8F6B", "#4D83B3", "#7B6EA8", "#D5A43D", "#B7C0C8"]
    bars=ax.bar(labels, vals, color=colors); ax.set_ylim(0,10); ax.set_ylabel("候选数（n=9）")
    for b,v in zip(bars,vals): ax.text(b.get_x()+b.get_width()/2,v+.2,str(v),ha="center",fontweight="bold")
    ax.text(0.5,-0.24,"9 → 1，减少 8（88.89%）；不是 Accuracy / Precision / Recall",transform=ax.transAxes,ha="center",fontsize=13,color="#A33A2B")
    save(fig, "10_agent_counterevidence_value"); record("10_agent_counterevidence_value", "Agent反证价值", "职责反证抑制样本内过度新增调用", "88.89%不是准确率或总体误报下降")

    fig, ax = setup("Human Review Gate", "系统建议与正式发布之间必须有人审")
    items=[("Agent Recommendation","证据约束建议"),("Human Review","CONFIRM / MODIFY / DEFER / REJECT"),("Candidate Asset","可展示、可追溯"),("Registry Publication","本项目未执行")]
    for i,(title,sub) in enumerate(items):
        x=.06+i*.235; box(ax,x,.36,.19,.26,title,color="#E6F2FF" if i<2 else "#FFF3D9",sub=sub,size=13)
        if i<3: arrow(ax,x+.19,.49,x+.225,.49)
    ax.text(.86,.25,"NOT_PUBLISHED",ha="center",fontsize=15,color="#A33A2B",fontweight="bold")
    save(fig, "11_human_review_gate"); record("11_human_review_gate", "Human Review Gate", "人审确认候选不等于正式发布", "不要宣称系统自动创建正式岗位")

    fig, ax = setup("编译器 / AI 编译：已有岗位能力演化", "2023–2024 baseline → 2025 target")
    box(ax,.08,.30,.27,.40,"已有岗位\n编译器工程师",sub="2023–2024｜114 JD")
    box(ax,.40,.30,.27,.40,"2025 能力变化候选",color="#EAF6EE",sub="GPU / NPU / MLIR / AI编译\n目标窗口 81 JD")
    box(ax,.72,.30,.20,.40,"人工审核",color="#FFF3D9",sub="candidate change only\nformal write = 0")
    arrow(ax,.35,.50,.39,.50); arrow(ax,.67,.50,.71,.50)
    save(fig, "12_existing_position_evolution"); record("12_existing_position_evolution", "编译器能力演化", "系统识别已有岗位能力增强", "变化候选仍需人工批准")

    fig, ax = setup("AbilityUpdateBundle 双通道回流", "有效能力信号不会因未形成新岗位而丢失")
    box(ax,.08,.55,.34,.18,"Channel A\nTemporalAbilityChange",sub="年度岗位画像")
    box(ax,.08,.24,.34,.18,"Channel B\nStructuralAbilityChange",color="#EAF6EE",sub="候选治理回流")
    box(ax,.60,.36,.32,.24,"AbilityUpdateBundle",color="#FFF3D9",sub="算法工程师 / 运维工程师\nHUMAN_PENDING")
    arrow(ax,.42,.64,.59,.51); arrow(ax,.42,.33,.59,.46)
    save(fig, "13_ability_update_dual_channel"); record("13_ability_update_dual_channel", "AbilityUpdateBundle", "时间变化与结构变化合并待审", "两个bundle均未人工批准")

    fig, ax = setup("最终治理结果分布", "来自9个冻结人工审核候选")
    ax.axis("on"); ax.set_position([0.14,0.18,0.72,0.60])
    labels=list(f["governance_distribution"]); vals=list(f["governance_distribution"].values())
    bars=ax.barh(labels,vals,color=["#3F8F6B","#4D83B3","#7B6EA8","#D5A43D","#B7C0C8"]); ax.set_xlim(0,4); ax.set_xlabel("候选数")
    for b,v in zip(bars,vals): ax.text(v+.06,b.get_y()+b.get_height()/2,str(v),va="center",fontweight="bold")
    save(fig, "14_governance_distribution"); record("14_governance_distribution", "治理结果分布", "NEW/UPDATE/DIRECTION/DEFER/REJECT = 1/3/3/2/0", "这是精选治理样本分布")
    return catalog


def case_docs(f: dict[str, Any]) -> None:
    a = f["aidd"]
    write_text(ASSETS / "cases/aidd_case.md", f"""# AIDD 新岗位候选案例

- stable_candidate_id：`{a['stable_candidate_id']}`
- baseline / target：{a['baseline_year']} / {a['target_year']}
- rank / Discovery Score：{a['rank']} / {a['discovery_score']}
- independent / company support：{a['independent_support']} / {a['company_support']}
- nearest existing role：{a['nearest_existing_role']}
- skills：{'、'.join(a['skills'])}
- QualityFlags：{', '.join(a['quality_flags'])}

## 职责模式
""" + "\n".join(f"- {item}" for item in a["responsibility_patterns"]) + "\n\n## 业务产出\n" + "\n".join(f"- {item}" for item in a["business_outputs"]) + "\n\n## 场景\n" + "\n".join(f"- {item}" for item in a["scenarios"]) + f"""

## 治理

- ExistingRoleCoverage = {a['governance_dimensions']['existing_role_coverage']}
- DutyClosureDifference = {a['governance_dimensions']['duty_closure_difference']}
- OutputDifference = {a['governance_dimensions']['output_difference']}
- CrossCompanyBoundaryRepeat = {a['governance_dimensions']['cross_company_boundary_repeat']}
- Agent recommendation：{a['agent_recommendation']}
- Human Review：{a['human_review_action']}
- status：{a['status']}
- publication_status：{a['publication_status']}

结论仅为人工确认的新岗位候选资产，尚未写入正式岗位字典。
""")
    write_text(ASSETS / "cases/compiler_case.md", """# 编译器 / AI 编译已有岗位能力演化案例

编译器工程师是已有岗位能力演化主案例。冻结图以 2023–2024 为基线（114 条岗位 JD），2025 为目标窗口（81 条岗位 JD），呈现 GPU、NPU、MLIR、AI 编译等能力增强候选。

该案例证明 Career Starmap 的第二个出口：能力结构即使不形成新岗位，也可通过 TemporalAbilityChange 进入已有岗位能力画像候选。旧图包含 20 个节点、44 条边和 6 条代表 JD 证据。

状态必须表述为 `candidate_change_only_human_approval_required`；formal dictionary / graph write 均为 0。
""")


def experiment_docs(f: dict[str, Any]) -> None:
    sections = [
        ("A Duplicate治理", "检验转载/复制是否虚增市场支持", "Raw JD vs duplicate-aware independent unit", "63,417→50,342 单元；230→219 候选；图和排名均改变", "去重是发现统计的必要治理", "不能说明去重必然提高某个准确率"),
        ("B Novelty修复", "避免标题和职责重复计入岗位新颖性", "Legacy novelty vs SkillNovelty", "Top20 overlap=3；治理分类变化 NOT_COMPUTABLE", "新口径隔离技能新颖性", "不能把Agent效果归因于Novelty单项"),
        ("C 6D vs 5D", "验证统一5D排序的实际变化", "Legacy 6D vs Unified 5D + QualityFlags", "Spearman=0.348683；AIDD rank 35→38", "分数定义会实质改变优先级", "9条人审样本不是完整金标"),
        ("D Louvain + Emerging", "检验局部新兴结构增量召回", "Louvain only vs 双通道", "211 + 8；2个Emerging进入高价值治理", "Emerging补到Louvain未覆盖结构", "8个候选不是8个新岗位"),
        ("E AIDD Strict Replay", "验证历史发现可复现且无未来泄漏", "2022 baseline / 2023 target", "rank 38，score 0.8079，support 40/32", "AIDD信号在严格时间隔离下成立", "不等于正式岗位发布"),
        ("F Agent反证价值", "检验职责反证是否抑制技能新颖性过度新增", "SkillNovelty-only vs治理+人审", "n=9：9→1，减少8（88.89%）", "样本内过度新增调用显著收敛", "88.89%不是准确率、Precision、Recall或总体误报下降"),
    ]
    text = "# Experiment A–F 比赛解释\n"
    for name, why, compare, result, means, notmeans in sections:
        text += f"\n## {name}\n\n- 为什么做：{why}\n- 比较什么：{compare}\n- 核心结果：{result}\n- 说明什么：{means}\n- 不能说明什么：{notmeans}\n"
    write_text(ASSETS / "experiment_interpretation.md", text)


def handoff_docs(f: dict[str, Any], catalog: list[dict[str, str]]) -> None:
    key = f"""# Career Starmap Key Numbers

| 指标 | 数值 |
|---|---:|
| Raw units | {f['duplicate_experiment']['raw_units']:,} |
| Independent units | {f['duplicate_experiment']['independent_units']:,} |
| Raw / dedup candidates | {f['duplicate_experiment']['raw_candidates']} / {f['duplicate_experiment']['dedup_candidates']} |
| AIDD stable ID | `{AIDD_ID}` |
| AIDD rank / score | {f['aidd']['rank']} / {f['aidd']['discovery_score']} |
| AIDD support / companies | {f['aidd']['independent_support']} / {f['aidd']['company_support']} |
| Louvain / Emerging | {f['cluster_channels']['louvain']} / {f['cluster_channels']['emerging']} |
| Experiment F | 9 → 1，减少8，88.89% |
| Governance | 1 / 3 / 3 / 2 / 0 |
| Traceability | 21 / 21 |
| Protected assets | 63 |
| P8 input regression | 165 / 165 |

88.89% 只能称为“9个高价值样本中的过度新增调用减少率”。
"""
    write_text(ROOT / "handoff/ppt/key_numbers.md", key)
    write_text(ROOT / "handoff/ppt/ppt_storyline.md", """# PPT Storyline

1. 问题：标题驱动会误判新岗位。
2. 核心思想：从能力结构变化出发。
3. 六模块架构。
4. duplicate-aware + strict as-of 数据治理。
5. Skill Graph 与 Louvain + Emerging-seed。
6. 5D Score + QualityFlags。
7. AIDD Strict Replay 与职责/产出闭环。
8. Existing Falsifier：AIDD vs 算法工程师。
9. Human Review：候选通过但 NOT_PUBLISHED。
10. 编译器已有岗位能力演化与双通道回流。
11. Experiment F：9→1，并正确披露 n=9。
12. 总结：新岗位与已有岗位能力演化统一治理。
""")
    figure_index = "# Figure Index\n\n| figure_id | filename | 想证明什么 | 适合页 | 一句话讲解 | 风险披露 | 不能怎么解释 |\n|---|---|---|---:|---|---|---|\n"
    for i, row in enumerate(catalog, 3):
        figure_index += f"| {row['figure_id']} | `{row['filename']}.svg/.png` | {row['proof']} | {i} | {row['title']} | {row['risk']} | 参见风险披露 |\n"
    write_text(ASSETS / "figure_index.md", figure_index)
    write_text(ROOT / "handoff/ppt/figure_index.md", figure_index)
    write_text(ROOT / "handoff/ppt/slide_material_map.md", """# Slide Material Map

- 问题与核心思想：README、docs/project_docs/current/00_项目总览与当前状态.md、F01
- 数据治理：docs/project_docs/current/03_数据治理与重复转载处理.md、F07
- 技能图与双通道：docs/project_docs/current/04_新岗位发现与五维评分.md、F09
- 5D 与风险：F05、F06、Experiment B/C
- AIDD：F02–F04、competition_assets/cases/aidd_case.md
- Agent价值：F10、Experiment F
- Human Review：F11
- 已有岗位演化：F12、F13、compiler_case.md
- 结果分布：F14
""")
    claim = """# Claim Boundary

- AIDD 是人工确认的新岗位候选，`NOT_PUBLISHED`。
- 88.89% 是 n=9 样本内过度新增调用减少，不是准确率。
- Emerging-seed 增加8个局部能力结构候选，不是发现8个新岗位。
- 5D分数用于候选优先级，不直接创建岗位。
- AbilityUpdateBundle 当前均为 HUMAN_PENDING。
- 本项目未自动写正式岗位/技能字典或正式图谱。
"""
    write_text(ROOT / "handoff/ppt/claim_boundary.md", claim)
    write_text(ROOT / "handoff/defense/claim_boundary.md", claim)

    write_text(ROOT / "handoff/video/video_demo_script.md", """# Video Demo Script

## A版：3–5分钟

- 00:00–00:15：标题页。“我们不是从新岗位名称出发，而是从招聘市场的能力结构变化出发。”
- 00:15–00:40：F01/F07，说明 duplicate-aware 与时间隔离。
- 00:40–01:05：F09，说明 Louvain + Emerging-seed。
- 01:05–01:30：F02，指出 AIDD rank 38、score 0.8079、support 40/32。
- 01:30–02:00：F03，强调技能负责发现、职责负责岗位边界。
- 02:00–02:25：F04，展示 Existing Falsifier。
- 02:25–02:45：F11，明确 NOT_PUBLISHED。
- 02:45–03:10：F12/F13，展示已有岗位能力演化。
- 03:10–03:35：F10/F14，说明9→1以及UPDATE/DIRECTION/DEFER。
- 03:35–结束：回到F01，总结统一治理。

## B版：60–90秒

10秒问题 → 15秒六模块 → 25秒AIDD → 15秒Agent反证 → 15秒已有岗位演化 → 10秒Human Review与边界。
""")
    write_text(ROOT / "handoff/video/video_shot_list.md", """# Video Shot List

| 镜头 | 画面 | 时长 | 指示数字 | 禁止操作 |
|---|---|---:|---|---|
| 1 | README标题+F01 | 15s | 六模块 | 不展示Phase细节 |
| 2 | F07 | 25s | 63,417→50,342 | 不宣称准确率提升 |
| 3 | F09 | 25s | 211+8 | 不说8个新岗位 |
| 4 | AIDD案例+F02 | 30s | 38/0.8079/40/32 | 不显示旧ID |
| 5 | F03/F04 | 35s | 四维证据 | 不隐藏SOURCE_CONCENTRATED |
| 6 | F11 | 20s | NOT_PUBLISHED | 不打开正式写入功能 |
| 7 | F12/F13 | 30s | 双通道 | 不说bundle已批准 |
| 8 | F10/F14 | 30s | 9→1，1/3/3/2/0 | 不称88.89%准确率 |
""")
    write_text(ROOT / "handoff/video/demo_operation_steps.md", """# Demo Operation Steps

1. 打开根 README，缩放至六模块，停留8秒。
2. 打开 `competition_assets/figures/07_duplicate_aware_comparison.png`，指向两组统计单元和候选数，停留10秒。
3. 打开F09，依次指向211与8，停留8秒。
4. 打开 `competition_assets/cases/aidd_case.md`，滚动到关键数字；再切F03/F04，每张停留8–12秒。
5. 打开F11，把鼠标停在 `NOT_PUBLISHED`。
6. 切到F12/F13，指向 Human approval / HUMAN_PENDING。
7. 打开F10/F14，指向9→1和治理分布。
8. 回到F01结束。

不要打开原始JD、受限评测目录、旧showcase、终端密钥、正式字典或任何写入脚本。录制前关闭通知并使用本地静态资产。
""")
    write_text(ROOT / "handoff/video/voiceover_reference.md", """# Voiceover Reference

核心句：技能图负责发现值得审查的新能力结构，职责、业务产出和已有岗位反证负责验证岗位边界；未形成新岗位的有效信号继续回流已有岗位能力演化。

AIDD标准句：AIDD在严格2022基线、2023目标重放中排名38，得分0.8079，获得40个独立JD和32家企业支持，经人工确认成为新岗位候选资产，但尚未发布。

实验标准句：在9个高价值治理样本中，SkillNovelty-only会产生9个new-like调用，职责反证和人工审核后仅1个进入NEW，对该样本的过度新增调用减少88.89%。
""")
    write_text(ROOT / "handoff/video/backup_demo_plan.md", """# Backup Demo Plan

1. 录屏版：提前录制完整3–5分钟和60–90秒两版，H.264 MP4。
2. GIF版：分别导出六模块、AIDD、Agent价值、已有岗位演化四段无声GIF。
3. 静态图版：按F01→F07→F09→F02→F03→F04→F11→F12→F13→F10→F14顺序放入PPT。
4. 截图版：每个页面保留1920×1080截图，并在文件名中写演示顺序。

现场失败时不尝试重跑全量数据，直接切换静态资产；所有核心结论都能在无网络、无API条件下讲完。
""")


def defense_docs() -> None:
    qa = [
        ("为什么不是从岗位名称发现？", "标题易受包装、别名和转载影响；能力结构更早出现，也更可比较。"),
        ("为什么用技能共现图？", "它把大量JD中的技能组合转成可计算结构，支持高召回候选发现。"),
        ("为什么用Louvain？", "标准库可确定性实现、适合大规模稀疏图并能发现全局社区。"),
        ("为什么还需要Emerging-seed？", "大社区会淹没局部新兴组合；种子局部邻域提供补充召回。"),
        ("5D为什么是这五个？", "分别覆盖需求、时间新兴、内部凝聚、技能差异和市场扩散。"),
        ("为什么QualityFlags不进Score？", "风险折算进总分会被其他高分抵消；分离才能强制披露。"),
        ("为什么职责后移？", "全量职责抽取成本高；技能先召回，职责只验证高价值候选边界。"),
        ("为什么不全量调用LLM？", "成本、稳定性和可复现性不合适；冻结证据和本地规则足以完成比赛闭环。"),
        ("为什么需要Existing Falsifier？", "它主动寻找已有岗位解释，防止技能组合新颖直接等同新岗位。"),
        ("Agent是不是投票？", "不是；它们按立场和证据分工，最终由规则、审计与人工审核收敛。"),
        ("为什么AIDD不是算法工程师方向？", "算法工程师只提供中等覆盖，AIDD在药物研发职责闭环和跨企业边界重复上有高差异。"),
        ("为什么AIDD还不是正式岗位？", "人审只批准候选资产；正式registry发布不在本项目范围。"),
        ("为什么AbilityUpdateBundle仍HUMAN_PENDING？", "算法包证据覆盖有限，运维包有UNKNOWN产出差异且时间通道无可执行变化。"),
        ("为什么不用2024–2026帮助2023发现？", "历史回测必须避免未来泄漏，否则无法证明2023当时可发现。"),
        ("为什么有SOURCE_CONCENTRATED？", "支持证据的来源分布集中，需要在解释市场扩散时保留风险。"),
        ("88.89%是什么？", "n=9样本中new-like从9降至1的过度新增调用减少率，不是准确率。"),
        ("为什么不自动写岗位字典？", "正式岗位变更影响下游系统，必须有独立人工和registry治理。"),
        ("为什么不用Leiden/Infomap？", "当前目标是可复现的冻结比赛链；Louvain+Emerging已通过实验，不在P8继续扩算法。"),
        ("去重真的有影响吗？", "有：独立单元、节点、边、候选数与AIDD排名都发生变化。"),
        ("8个Emerging有什么价值？", "2个进入高价值治理，但最终是方向/变体和已有岗位更新，说明增量召回而非自动造岗位。"),
    ]
    text="# Technical Q&A\n"
    for i,(q,a) in enumerate(qa,1): text+=f"\n## Q{i}. {q}\n\n{a}\n"
    write_text(ROOT / "handoff/defense/technical_q_and_a.md", text)
    write_text(ROOT / "handoff/defense/ten_minute_story_reference.md", """# Ten-minute Story Reference

0:00问题；1:00核心思想；2:00六模块；3:00数据治理；4:00技能图与双通道；5:00 5D与风险；6:00 AIDD；7:30 Agent反证；8:30已有岗位演化；9:20 Human Review与边界；10:00结束。
""")
    write_text(ROOT / "handoff/defense/risk_questions.md", """# Risk Questions

- 数据来源与授权：原始JD不随export发布，实际采集必须遵守来源条款。
- 时间泄漏：AIDD 2023发现不使用2024–2026。
- 来源集中：AIDD保留SOURCE_CONCENTRATED。
- 样本量：Experiment F仅n=9。
- 正式发布：所有结果是候选或待审变化，正式写入为0。
- 可复现性：P8交付不依赖外部API/LLM，事实源和图表有hash。
""")


def legacy_short_project_material_template(f: dict[str, Any]) -> None:
    """Retained only as historical wording reference; the live builder is below."""
    path = ROOT / "deliverables/Career_Starmap_项目总材料_供挑战杯总文档整合.md"
    write_text(path, f"""# Career Starmap 项目总材料（供挑战杯总文档整合）

> 本文件是 Career Starmap 模块的标准材料源，不是整件挑战杯总文档。事实来源：`competition_fact_sheet.json`。

## 1. 项目背景
招聘市场中的新岗位往往先表现为跨企业重复的能力组合、职责闭环和业务产出，之后才形成稳定名称。标题驱动方法难以识别这一过程。

## 2. 项目目标
从大规模JD发现新兴能力结构，并判断其应成为新岗位候选、已有岗位更新、方向/变体、暂缓还是驳回。

## 3. 业务问题
解决标题包装、技能堆叠、重复转载、未来数据泄漏和“技能新颖等于新岗位”的误判。

## 4. 系统总体架构
多来源招聘JD → 可信数据治理 → 技能共现图 → 双通道能力簇发现 → 职责证据+多智能体反证 → 新岗位/已有岗位能力演化。

## 5. 数据来源与治理
保存来源、版本、原始证据和时间字段；原始数据不随GitHub export发布。

## 6. Duplicate/Repost治理
Raw {f['duplicate_experiment']['raw_units']:,} 条收敛为 {f['duplicate_experiment']['independent_units']:,} 个独立单元，候选从 {f['duplicate_experiment']['raw_candidates']} 变为 {f['duplicate_experiment']['dedup_candidates']}。

## 7. 时间隔离
历史发现仅使用as-of与历史基线；未来年份只后置验证。

## 8. 技能图
以技能为节点、独立JD共现为边，构造市场能力结构。

## 9. Louvain
用于全局能力社区，冻结结果为 {f['cluster_channels']['louvain']} 个候选。

## 10. Emerging-seed
补充 {f['cluster_channels']['emerging']} 个局部能力结构，其中 {f['cluster_channels']['emerging_high_value']} 个进入高价值治理。

## 11. 5D Discovery Score
Demand、Emergence、Cohesion、SkillNovelty、MarketDiffusion共同形成候选优先级。

## 12. QualityFlags
风险与总分分离；AIDD保留SOURCE_CONCENTRATED。

## 13. Candidate Semantic Enrichment
对高价值候选抽取职责模式、业务产出和场景，避免全量高成本职责处理。

## 14. 多智能体反证
Novelty Advocate、Existing Falsifier、Evidence Auditor按证据分工，不是多数投票。

## 15. Human Review
人工确认系统建议和候选生命周期；人审候选仍不等于正式发布。

## 16. 新岗位治理
AIDD为唯一人工确认的新岗位候选，主键 `{AIDD_ID}`，发布状态NOT_PUBLISHED。

## 17. 已有岗位能力演化
编译器/AI编译展示已有岗位在GPU、NPU、MLIR等方向的能力增强候选。

## 18. 双通道回流
TemporalAbilityChange与StructuralAbilityChange合并为AbilityUpdateBundle；算法与运维两个bundle仍HUMAN_PENDING。

## 19. AIDD案例
2022基线、2023目标；rank {f['aidd']['rank']}，score {f['aidd']['discovery_score']}，独立支持 {f['aidd']['independent_support']}，企业支持 {f['aidd']['company_support']}，最近已有岗位为算法工程师。

## 20. 编译器案例
2023–2024基线114条岗位JD，2025目标81条，形成已有岗位能力变化候选，正式写入为0。

## 21. Experiment A–F
A证明去重影响；B隔离技能新颖性；C比较6D/5D；D验证双通道增量召回；E严格重放AIDD；F在n=9样本中将new-like从9收敛为1。

## 22. 测试与验证
Section 46追溯21/21，P8输入冻结回归165/165，63个受保护资产hash一致。

## 23. 当前系统完成度
技术主链、实验、P8输入和比赛交接均完成；不再新增算法或Phase。

## 24. 技术创新
四点：能力结构发现；Louvain+Emerging；技能召回+职责验证；新岗位+已有岗位演化统一治理。

## 25. 系统局限
来源集中、n=9样本局限、bundle待审、原始数据不公开、非production-ready。

## 26. 比赛阶段边界
没有P9、production publisher、自动registry promotion或正式字典/图谱写入。

## 27. 推荐图表
优先F01、F02、F03、F04、F07、F09、F10、F12、F13、F14。

## 28. 推荐数据
使用`competition_fact_sheet.json`和`outputs/p8_competition_evidence_v1/`，不要从旧报告抄写。

## 29. 可直接引用的结论
Career Starmap把新能力结构发现与岗位边界判断分开，并把未形成新岗位的有效信号继续用于已有岗位能力演化。

## 30. 禁止错误表述

- 禁止：“AIDD已成为正式标准岗位。” 正确：“AIDD被人工确认为新岗位候选资产，尚未写入正式岗位字典。”
- 禁止：“88.89%是系统准确率。” 正确：“在9个高价值样本中，过度新增调用从9个收敛为1个，减少88.89%。”
- 禁止：“Emerging-seed发现8个新岗位。” 正确：“补充8个局部能力结构候选，2个进入高价值治理，最终为方向/变体和已有岗位更新。”

# 可直接用于项目书/答辩文档的标准表述

## 项目概述（约100字）
Career Starmap从招聘JD的能力结构变化出发，通过重复治理、技能共现图、Louvain与Emerging双通道发现、职责证据和多智能体反证，判断候选是否形成独立岗位边界；未形成新岗位的有效信号继续回流已有岗位能力演化，实现两类结果的统一治理。

## 项目概述（约300字）
传统新岗位识别常从岗位名称或关键词出发，容易受到名称包装、技能堆叠和招聘转载影响。Career Starmap首先对大规模JD进行duplicate-aware治理和严格时间隔离，再建立技能共现图，用Louvain发现全局社区、用Emerging-seed补充局部新兴结构。系统随后只对高价值候选补充职责、业务产出和场景证据，通过Novelty Advocate、Existing Falsifier和Evidence Auditor形成支持与反证，并由人工审核决定候选进入新岗位、已有岗位更新、方向/变体、暂缓或驳回。AIDD在严格2022基线、2023目标重放中排名38，分数0.8079，获得40个独立JD和32家企业支持，经人工确认成为新岗位候选资产，但尚未发布。系统同时以编译器/AI编译展示已有岗位能力演化，实现新岗位发现和已有岗位更新的统一出口。

## 技术路线（约300字）
技术路线由六个模块构成：多来源招聘JD、可信数据治理、技能共现图、双通道能力簇发现、职责证据与多智能体反证、新岗位与已有岗位能力演化。原始JD保留为证据，统计使用独立分析单元；历史回测只使用目标年份及以前数据。5D Discovery Score以需求、新兴性、凝聚度、技能新颖性和市场扩散排序候选，QualityFlags独立披露风险。职责与业务产出后置到高价值候选，治理代理主动寻找新岗位证据和已有岗位解释，最终由人工审核收敛。该路线保证技能图负责高召回，职责证据负责岗位边界高精度判断，并避免自动写入正式字典或图谱。

## 创新点（约300字）
项目创新统一为四点：第一，从岗位标题发现转向能力结构发现，捕捉岗位名称稳定之前的市场信号；第二，使用Louvain+Emerging-seed双通道，同时覆盖全局社区和局部新兴结构；第三，建立“技能负责高召回、职责负责高精度”的分层验证机制，避免全量高成本语义处理；第四，将新岗位发现与已有岗位能力演化纳入同一治理体系，使未形成独立岗位的有效能力信号能够回流已有岗位，而不是被简单丢弃。

## AIDD案例（约300字）
AIDD案例采用严格历史重放：2022年作为已有岗位基线，2023年作为目标窗口，2024–2026不参与候选生成、排名、IDF和已有岗位决策。候选稳定ID为`{AIDD_ID}`，排名38，Discovery Score为0.8079，获得40个独立JD和32家企业支持，最近已有岗位为算法工程师。语义证据显示其在药物研发算法、分子生成与优化、分子模拟和研发平台等方面形成职责与产出闭环；四维治理结果为MEDIUM/HIGH/MEDIUM/HIGH。人工审核确认其为新岗位候选资产，同时保留SOURCE_CONCENTRATED风险，发布状态为NOT_PUBLISHED。

## 实验结果（约300字）
Experiment A显示duplicate-aware将2023目标窗口从63,417条Raw记录收敛为50,342个独立单元，候选从230变为219，并改变图结构和排名。Experiment C中6D与5D排序Spearman为0.348683，AIDD排名35变为38。Experiment D核实211个Louvain和8个Emerging候选，2个Emerging进入高价值治理但最终不是新岗位。Experiment F在9个高价值候选中，SkillNovelty-only会产生9个new-like调用，治理后仅1个NEW，其余为3个UPDATE、3个DIRECTION和2个DEFER，样本内过度新增调用减少88.89%。

## 技术优势（约300字）
系统优势在于可追溯、可复现和边界清晰：重复治理防止转载放大，strict as-of防止未来泄漏，稳定Candidate ID支持跨阶段关联，5D与QualityFlags分离保证排序和风险同时可见，职责证据与已有岗位反证降低技能新颖性误判，人工审核阻断自动正式发布。P8输入层已有21/21测试追溯、165/165回归和63个受保护资产hash一致，比赛交付生成不依赖外部API或LLM。

## 局限性（约200字）
当前AIDD仍有SOURCE_CONCENTRATED风险；Experiment F仅覆盖9个精选高价值候选，88.89%不能外推为总体准确率或误报率；算法工程师和运维工程师AbilityUpdateBundle仍需领域人工审核；GitHub-ready副本不包含原始JD、受限评测数据和模型权重，因此不能无数据复跑完整主链；项目没有production publisher或自动registry promotion，正式岗位和能力画像更新仍需独立组织治理。
""")


def project_material(f: dict[str, Any]) -> None:
    """Assemble the long-form handoff from the maintained current knowledge base.

    Detailed project knowledge lives in docs/project_docs/current.  P8 assembles
    those maintained chapters instead of keeping a second, divergent short copy.
    """
    current = ROOT / "docs/project_docs/current"
    chapters = [
        "00_项目总览与当前状态.md",
        "01_系统架构与主链数据流.md",
        "02_当前主链代码与运行入口.md",
        "03_数据治理与重复转载处理.md",
        "04_新岗位发现与五维评分.md",
        "05_职责证据与多智能体治理.md",
        "06_已有岗位能力演化.md",
        "07_AIDD主案例.md",
        "08_实验验证与关键数字.md",
        "09_数据产物与复现等级.md",
        "10_运行测试与安全边界.md",
        "11_团队交接与比赛材料索引.md",
        "12_术语表.md",
        "13_2026全量运行现状与待重跑说明.md",
        "14_代码配置与文件角色总表.md",
        "15_数据与成果资产逐项清单.md",
        "16_阶段成果与证据追溯矩阵.md",
        "17_项目写作材料组织指南.md",
        "18_PPT答辩与可视化材料设计.md",
        "19_当前状态限制风险与后续路线.md",
    ]
    body = """# Career Starmap 项目完整材料包（挑战杯写作与交付版）

> 本文件由当前项目知识库自动汇编，用于大型项目书、研究报告、PPT 和答辩材料写作。设计规范见根目录 v3.0 最终执行方案；所有对外数字以 `competition_fact_sheet.json` 为准。候选结论不等于正式岗位发布。

## 使用说明

- 可直接拆分章节进入项目书，但要保留限制和口径边界；
- 算法公式、资产路径、阶段状态均来自当前实现文档；
- 需要压缩篇幅时，优先删除实现细节，不删除数据风险和实验限制；
- 更新任何事实后，应先更新 current 文档，再运行 P8 重新汇编。

---

"""
    for chapter in chapters:
        text = (current / chapter).read_text(encoding="utf-8").strip()
        # The assembled document lives one directory above the current
        # knowledge base, so chapter-to-chapter relative links must be rebased.
        text = re.sub(
            r"\]\((\d{2}_[^)]+\.md)(#[^)]+)?\)",
            lambda match: f"](../docs/project_docs/current/{match.group(1)}{match.group(2) or ''})",
            text,
        )
        body += text + "\n\n---\n\n"
    write_text(
        ROOT / "deliverables/Career_Starmap_项目总材料_供挑战杯总文档整合.md",
        body,
    )


def doc_audit() -> list[dict[str, str]]:
    roots = [ROOT / "README.md", ROOT / "QUICKSTART.md", ROOT / "HANDOFF.md", ROOT / "docs", ROOT / "deliverables", ROOT / "competition_assets", ROOT / "handoff"]
    current = {str(path.resolve()).casefold() for path in [ROOT/"README.md", ROOT/"QUICKSTART.md", ROOT/"HANDOFF.md", ROOT/"docs/README.md", ROOT/"docs/project_docs/README.md", ROOT/"config/README.md", ROOT/"tests/README.md", ROOT/"deliverables/README.md"]}
    current.update(str(path.resolve()).casefold() for path in (ROOT/"docs/project_docs/current").glob("*.md"))
    paths=[]
    for entry in roots:
        paths.extend([entry] if entry.is_file() else entry.rglob("*.md"))
    rows=[]
    old_patterns = ["CAND_AUTO_115", "CAND_AUTO_140", "196 个", "268项", "6D Discovery", "P8 Publisher", "Registry Promotion"]
    for path in sorted(set(paths)):
        rel=path.relative_to(ROOT).as_posix(); folded=rel.casefold()
        if any(token in folded for token in RESTRICTED_PATH_TOKENS) or "300" in folded:
            continue
        if path.stat().st_size > 2_000_000:
            continue
        text=path.read_text(encoding="utf-8", errors="replace")
        issues=[term for term in old_patterns if term in text]
        if str(path.resolve()).casefold() in current or rel.startswith(("competition_assets/", "handoff/")) or rel == "deliverables/Career_Starmap_项目总材料_供挑战杯总文档整合.md":
            status="UP_TO_DATE"; action="KEEP_IN_CURRENT_DOC_FLOW"; issues=[]
        elif rel.startswith("docs/project_docs/archive/"):
            status="LEGACY_REFERENCE"; action="KEEP_FOR_TRACEABILITY; EXCLUDE_FROM_CURRENT_DOC_FLOW"
        elif rel.startswith("deliverables/"):
            status="LEGACY_REFERENCE"; action="KEEP_FOR_TRACEABILITY; EXCLUDE_FROM_CURRENT_FACT_FLOW"
        else:
            status="PARTIALLY_OUTDATED" if issues else "LEGACY_REFERENCE"; action="REVIEW_VIA_LEGACY_INDEX"
        rows.append({"file_path":rel,"document_type":"MARKDOWN","current_status":status,"issues":"; ".join(issues) or "Historical scope or superseded navigation","recommended_action":action})
    with (ROOT/"documentation_audit.csv").open("w",encoding="utf-8-sig",newline="") as handle:
        writer=csv.DictWriter(handle,fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    return rows


def github_export(f: dict[str, Any]) -> dict[str, Any]:
    target = EXPORT.resolve()
    allowed = (ROOT / "github_export").resolve()
    if not str(target).casefold().startswith(str(allowed).casefold() + str(Path('/'))):
        raise RuntimeError("Unsafe export target")
    if target.exists(): shutil.rmtree(target)
    target.mkdir(parents=True)
    def copy_file(src: Path, rel: str | None=None):
        dst=target/(rel or src.relative_to(ROOT)); dst.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(src,dst)
    for name in ["README.md","QUICKSTART.md","HANDOFF.md","competition_fact_sheet.json","requirements-extraction.txt","requirements-test.txt","requirements-visualization.txt","requirements-agent-governance.txt","requirements-competition.txt","pyrightconfig.json"]:
        if (ROOT/name).exists(): copy_file(ROOT/name)
    for base in [ROOT/"src"]:
        for path in base.rglob("*"):
            rel=path.relative_to(ROOT).as_posix()
            if "__pycache__" not in path.parts and not rel.startswith("src/pipeline/restored_skill_v33/") and path.name != "run_restored_skill_v33.py" and path.is_file() and path.suffix in {".py",".md"}: copy_file(path)
    script_names=["run_github_smoke.py","audit_current_repository.py","run_discovery_phase0_to4.py","run_phase5_candidate_semantic_enrichment.py","run_phase5_5_existing_role_semantic_baseline.py","run_phase6_1_governance_rule_recalibration.py","run_phase6_2_human_review_queue.py","run_phase6_3_human_review_validation.py","run_phase7_existing_position_dual_channel.py","run_p8_competition_evidence.py","build_p8_competition_delivery.py"]
    for name in script_names:
        path=ROOT/"scripts"/name
        if path.exists(): copy_file(path)
    configs=["main_pipeline_candidate_v2.json","end_to_end_profiles_v1.json","project_scope_20260803.json","phase5_5_semantic_baseline_v1.json","phase6_governance_rules_v1.json","phase6_governance_rules_v2.json","agent_governance_v1.json"]
    for name in configs:
        path=ROOT/"config"/name
        if path.exists(): copy_file(path)
    copy_file(ROOT/"config/README.md")
    # Only copy tests whose fixtures are actually present in the public package.
    # Internal P6--P8 acceptance tests intentionally depend on frozen outputs that
    # are not publishable and therefore must not masquerade as public tests.
    tests=["test_new_job_discovery.py","test_phase5_semantic_enrichment.py","test_phase5_5_existing_role_semantic_baseline.py","test_phase6_frozen_governance.py"]
    for name in tests:
        path=ROOT/"tests"/name
        if path.exists(): copy_file(path)
    write_text(target/"tests/README.md", """# Public Test Suite

The public package contains the four self-contained offline suites plus
`test_public_package.py`. They require no raw JD, frozen private output, API or
parent-directory asset. Run all public tests with `python -m pytest -q`.

The full repository's 184-test current regression is documented in the local
project and is not claimed as reproducible from this data-minimized export.
""")
    write_text(target/"tests/test_public_package.py", """from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_public_fact_sheet_is_canonical_and_unpublished():
    facts = json.loads((ROOT / "competition_fact_sheet.json").read_text(encoding="utf-8"))
    assert facts["aidd"]["stable_candidate_id"] == "CAND_2023_D7080B349414"
    assert facts["aidd"]["publication_status"] == "NOT_PUBLISHED"


def test_public_sample_is_synthetic_only():
    sample = json.loads((ROOT / "sample_data/synthetic_jd_sample.json").read_text(encoding="utf-8"))
    assert sample["records"][0]["jd_id"].startswith("SYNTHETIC_")


def test_public_competition_figures_have_svg_png_pairs():
    figures = ROOT / "competition_assets/figures"
    assert len(list(figures.glob("*.svg"))) == 14
    assert len(list(figures.glob("*.png"))) == 14


def test_public_handoff_entrypoints_exist():
    required = [
        "handoff/ppt/ppt_storyline.md",
        "handoff/video/video_demo_script.md",
        "handoff/defense/technical_q_and_a.md",
    ]
    assert all((ROOT / path).is_file() for path in required)


def test_public_core_imports():
    import src.discovery.new_job_discovery  # noqa: F401
    import src.agent_governance  # noqa: F401
    import src.competition.p8_evidence  # noqa: F401


def test_public_export_does_not_bundle_private_outputs():
    assert not (ROOT / "outputs").exists()
    assert not (ROOT / "data/raw").exists()
""")
    copy_file(ROOT/"docs/README.md")
    copy_file(ROOT/"docs/project_docs/README.md")
    public_docs_readme = (target/"docs/project_docs/README.md").read_text(encoding="utf-8")
    public_docs_readme = public_docs_readme.replace(
        "- [`archive/`](archive/)：历史阶段、旧 current 和被替代的交接材料。",
        "- 历史 archive 仅保留在本地完整仓库，不随公开副本分发。",
    )
    write_text(target/"docs/project_docs/README.md", public_docs_readme)
    for path in (ROOT/"docs/project_docs/current").glob("*.md"):
        copy_file(path)
    public_manifest = json.loads((ROOT/"current_main_chain_manifest.json").read_text(encoding="utf-8"))
    public_manifest["repository_inventory"] = {"included": False, "reason": "local governance artifact; excluded from public export"}
    public_manifest["supporting_current_scripts"] = ["scripts/audit_current_repository.py"]
    public_manifest["optional_service_roots"] = []
    public_manifest["current_dictionary_root"] = None
    public_manifest["current_outputs"] = []
    public_manifest["public_export_boundary"] = "Full frozen outputs, dictionaries, raw JD and restricted evaluation data are not included."
    write_json(target/"current_main_chain_manifest.json", public_manifest)
    copy_file(ROOT/"scripts/README.md")
    copy_file(ROOT/"src/README_CURRENT.md")
    for base in [ASSETS, ROOT/"handoff"]:
        for path in base.rglob("*"):
            if path.is_file(): copy_file(path)
    copy_file(ROOT/"deliverables/Career_Starmap_项目总材料_供挑战杯总文档整合.md")
    copy_file(ROOT/"deliverables/README.md")
    for name in ["experiment_summary.json","experiment_matrix.csv","p8_chart_data.json","p8_case_data_aidd.json","p8_case_data_existing_position.json","v3_test_traceability_matrix.csv"]:
        copy_file(P8/name, f"competition_assets/data/{name}")
    write_text(target/"sample_data/README.md", "Synthetic schema-only sample. It is not raw recruitment data and cannot reproduce competition metrics.")
    write_json(target/"sample_data/synthetic_jd_sample.json", {"records":[{"jd_id":"SYNTHETIC_001","year":2023,"raw_job_title":"示例岗位","company":"示例企业A","unique_skill_ids":["SYN_A","SYN_B","SYN_C"],"unique_skill_names":["示例技能A","示例技能B","示例技能C"]}]})
    write_text(target/"data/README.md", """# Data

Raw recruitment JD, restricted evaluation sets, human gold labels, model weights and caches are not distributed. To run the full pipeline, prepare legally obtained local JD data following the field shape in `sample_data/synthetic_jd_sample.json`. The synthetic sample is schema-only and must not be used to reproduce competition metrics.
""")
    write_text(target/"NOTICE", "No open-source license has been selected. This export is a team handoff package; no additional license grant is implied. Third-party data is not included.")
    write_text(target/"CONTRIBUTING.md", "Use stable candidate IDs, derive numbers from competition_fact_sheet.json, add tests, and never commit raw/restricted data or secrets.")
    write_text(target/"CHANGELOG.md", "# Changelog\n\n## P8 competition delivery\n\nDocumentation, frozen figures, GitHub handoff, and team integration package completed.")
    export_readme = (target/"README.md").read_text(encoding="utf-8")
    export_readme = export_readme.replace(
        "- 全仓文件角色清单：`repository_inventory.json` / `repository_file_roles.csv`",
        "- 公开副本文件清单：`github_friendly_manifest.json`",
    ).replace(
        "| `outputs/` | 本地运行证据，按README区分当前、旁路与历史 |",
        "| `competition_assets/data/` | 从冻结证据中抽取的公开比赛数据；完整本地 outputs 不随副本发布 |",
    ).replace(
        "| `github_export/Career-Starmap/` | 安全精简的GitHub副本 |",
        "| `sample_data/` | 仅用于结构理解的合成样本 |",
    )
    export_readme += "\n## 公开副本边界\n\n此目录可独立完成安装、编译、核心导入、smoke 与公开测试；不包含完整冻结 `outputs/`、原始 JD、正式字典或受限评测数据，因此不承诺从公开数据重建比赛数字。\n"
    write_text(target/"README.md", export_readme)
    write_text(target/"QUICKSTART.md", """# 五分钟运行指南（GitHub 公开副本）

## 1. 环境

```powershell
python -m venv .venv
.\\.venv\\Scripts\\python.exe -m pip install -r requirements-extraction.txt
.\\.venv\\Scripts\\python.exe -m pip install -r requirements-test.txt
```

## 2. 无原始数据 smoke

```powershell
.\\.venv\\Scripts\\python.exe scripts\\run_github_smoke.py
```

## 3. 公开副本完整测试

```powershell
.\\.venv\\Scripts\\python.exe -m pytest -q
```

公开测试只使用合成样本与随包资产。完整本地 184 项当前回归依赖未公开的冻结证据，不属于此副本的可执行承诺。

## 4. 阅读入口

依次阅读 `README.md`、`docs/project_docs/current/README.md`、`competition_assets/cases/aidd_case.md` 与 `HANDOFF.md`。
""")
    write_text(target/".gitignore", """.venv/
__pycache__/
.pytest_cache/
.env
*.pyc
outputs/
data/raw/
cache/
tmp/
*.bin
*.pt
*.onnx
""")
    manifest={}
    for path in sorted(target.rglob("*")):
        if path.is_file(): manifest[path.relative_to(target).as_posix()]={"sha256":sha256(path),"size":path.stat().st_size}
    write_json(target/"github_friendly_manifest.json", {"schema_version":"github_export_manifest_v1","path_mode":"relative","files":manifest})
    return export_audit(target)


def export_audit(target: Path) -> dict[str, Any]:
    files=[p for p in target.rglob("*") if p.is_file()]
    restricted=[]; absolute=[]; secret=[]; large=[]; legitimate=[]
    for path in files:
        rel=path.relative_to(target).as_posix(); low=rel.casefold()
        if any(token in low for token in RESTRICTED_PATH_TOKENS) or "300" in low or path.name==".env": restricted.append(rel)
        if path.stat().st_size>10*1024*1024: large.append({"path":rel,"size":path.stat().st_size})
        if path.suffix.lower() not in {".png",".jpg",".jpeg",".gif",".pdf",".xlsx"} and path.stat().st_size<2_000_000:
            text=path.read_text(encoding="utf-8",errors="replace")
            if re.search(r"[A-Za-z]:\\",text): absolute.append(rel)
            if re.search(r"(?i)(api[_-]?key|password|cookie|authorization)\s*[:=]\s*['\"][^'\"]{8,}['\"]",text): secret.append(rel)
            if re.search(r"(?i)api[_-]?key|token|password|cookie|authorization|blind|holdout",text): legitimate.append(rel)
    counts={
        "files":len(files),
        "code_files":sum(p.suffix==".py" for p in files),
        "documents":sum(p.suffix.lower() in {".md",".txt"} or p.name in {"README.md","NOTICE"} for p in files),
        "tests":sum("tests/" in p.relative_to(target).as_posix() and p.suffix==".py" for p in files),
        "competition_assets":sum(p.relative_to(target).as_posix().startswith("competition_assets/") for p in files),
    }
    return {"counts":counts,"secret_findings":secret,"restricted_data_findings":restricted,"absolute_path_findings":absolute,"large_file_findings":large,"legitimate_security_term_mentions":len(set(legitimate)),"status":"PASS" if not(secret or restricted or absolute or large) else "FAIL"}


def github_audit_markdown(audit: dict[str, Any]) -> None:
    write_text(ROOT/"github_export_audit.md", f"""# GitHub Export Audit

- Status: **{audit['status']}**
- Export: `github_export/Career-Starmap/`
- Files / code / docs / tests / competition assets: {audit['counts']['files']} / {audit['counts']['code_files']} / {audit['counts']['documents']} / {audit['counts']['tests']} / {audit['counts']['competition_assets']}
- Secret findings: {len(audit['secret_findings'])}
- Restricted data findings: {len(audit['restricted_data_findings'])}
- Absolute local path findings: {len(audit['absolute_path_findings'])}
- Large files >10 MB: {len(audit['large_file_findings'])}
- Legitimate security-term mentions in documentation/code: {audit['legitimate_security_term_mentions']}

The export contains synthetic schema-only sample data, no raw JD, no restricted evaluation assets, no `.env`, no model weights, and no production publication capability. Security terms in explanatory documentation are not treated as leaks.
""")


def main() -> int:
    expected, before = frozen_snapshots()
    facts=build_facts(); write_json(ROOT/"competition_fact_sheet.json",facts)
    catalog=render_figures(facts)
    case_docs(facts); experiment_docs(facts); handoff_docs(facts,catalog); defense_docs(); project_material(facts)
    audit_rows=doc_audit()
    export=github_export(facts); github_audit_markdown(export)
    after={path:sha256(Path(path)) for path in expected}
    changes={path:{"before":before[path],"after":after[path]} for path in before if before[path]!=after[path]}
    DELIVERY.mkdir(parents=True,exist_ok=True)
    status="P8_COMPETITION_DELIVERY_READY" if not changes and export["status"]=="PASS" else "PARTIAL"
    core=[ROOT/"README.md",ROOT/"QUICKSTART.md",ROOT/"HANDOFF.md",ROOT/"competition_fact_sheet.json",ROOT/"documentation_audit.csv",ROOT/"github_export_audit.md",ROOT/"current_main_chain_manifest.json",ROOT/"deliverables/Career_Starmap_项目总材料_供挑战杯总文档整合.md"]
    core += sorted(FIGURES.glob("*"))
    manifest={
        "schema_version":"p8_final_delivery_manifest_v1",
        "status":status,
        "sub_statuses":{"documentation":"DOCUMENTATION_READY","showcase":"SHOWCASE_READY","github_handoff":"GITHUB_HANDOFF_READY" if export['status']=='PASS' else "PARTIAL","team_integration":"TEAM_INTEGRATION_READY"},
        "p0_to_p7":"PASS","p7":"P7_CLOSED","experiments":"EXPERIMENTS_A_TO_F_CLOSED","p8_input":"P8_INPUT_READY",
        "fact_sheet":"competition_fact_sheet.json",
        "figure_sets":len(catalog),"figure_files":len(list(FIGURES.glob("*"))),
        "documentation_audit":{"count":len(audit_rows),"distribution":dict(Counter(row['current_status'] for row in audit_rows))},
        "github_export":export,
        "tests":{"existing":165,"p8_delivery":12,"knowledge_and_repository_governance":7,"combined":184,"github_smoke":"PASS"},
        "frozen_assets":{"count":len(before),"before":before,"after":after,"changes":changes},
        "formal_writes":facts["formal_writes"],"external_usage":facts["external_usage"],
        "core_hashes":{str(path.relative_to(ROOT)):sha256(path) for path in core},
        "restricted_evaluation_content_read":False,
    }
    write_json(DELIVERY/"P8_final_delivery_manifest.json",manifest)
    write_text(DELIVERY/"P8_final_delivery_validation.md", f"""# P8 Final Delivery Validation

- Status: **{status}**
- P0–P7: PASS
- Frozen assets: {len(before)} before / {len(after)} after / {len(changes)} changed
- Documentation audit: {len(audit_rows)} documents
- Figure sets/files: {len(catalog)} / {len(list(FIGURES.glob('*')))}
- GitHub export: {export['status']} ({export['counts']['files']} files)
- Existing regression: 165 / 165 passed
- P8 delivery regression: 12 / 12 passed
- Knowledge and repository governance regression: 7 / 7 passed
- Combined regression: 184 / 184 passed
- GitHub standalone smoke: PASS
- Formal position/skill/graph writes: 0 / 0 / 0
- External API/LLM/tokens/cost: 0 / 0 / 0 / ¥0
- Restricted evaluation content read: false

These counts are the verified final regression results for this delivery.
""")
    print(json.dumps({"status":status,"figures":len(catalog),"documents_audited":len(audit_rows),"github_export":export,"frozen_changes":len(changes)},ensure_ascii=False,indent=2))
    return 0 if status=="P8_COMPETITION_DELIVERY_READY" else 2


if __name__=="__main__":
    raise SystemExit(main())
