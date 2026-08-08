# -*- coding: utf-8 -*-
r"""
JD 岗位技能趋势结果可视化脚本

输入：calculate_jd_metrics.py 生成的 5 个 CSV：
1. year_totals.csv
2. skill_annual_metrics.csv
3. skill_summary_metrics.csv
4. skill_combo_annual_metrics.csv
5. skill_combo_summary_metrics.csv

输出：若干 PNG 图表，默认保存到 visual_output/ 文件夹。

运行示例：
.\.venv\Scripts\python.exe tools\visualization\skill_trend_charts.py

如果你的 CSV 文件名带有括号，例如 skill_annual_metrics(1).csv，也可以直接运行，程序会自动识别。
"""

from __future__ import annotations

import argparse
import math
import os
import re
import textwrap
from pathlib import Path
from typing import Iterable, List, Optional

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("MPLCONFIGDIR", str(WORKSPACE_ROOT / ".cache" / "matplotlib"))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib import font_manager


# -----------------------------
# 1. 基础工具函数
# -----------------------------

def setup_chinese_font() -> None:
    """尽量自动设置中文字体，避免图中中文乱码。"""
    candidates = [
        "Microsoft YaHei",
        "SimHei",
        "Noto Sans CJK SC",
        "Noto Sans CJK JP",
        "Source Han Sans SC",
        "WenQuanYi Micro Hei",
        "Arial Unicode MS",
    ]
    available = {f.name for f in font_manager.fontManager.ttflist}
    for name in candidates:
        if name in available:
            plt.rcParams["font.sans-serif"] = [name]
            break
    plt.rcParams["axes.unicode_minus"] = False


def find_csv(input_dir: Path, keyword: str, exclude_keywords: Optional[Iterable[str]] = None) -> Path:
    """按关键词自动查找 CSV 文件。"""
    exclude_keywords = list(exclude_keywords or [])
    candidates = []
    for path in input_dir.glob("*.csv"):
        name = path.name.lower()
        if keyword.lower() in name and all(ex.lower() not in name for ex in exclude_keywords):
            candidates.append(path)
    if not candidates:
        raise FileNotFoundError(f"未在 {input_dir} 找到包含关键词 {keyword!r} 的 CSV 文件")
    # 优先选择文件名更短的，避免同目录下有太多副本时误选
    return sorted(candidates, key=lambda p: (len(p.name), p.name))[0]


def read_metrics(input_dir: Path) -> dict[str, pd.DataFrame]:
    """读取 5 张指标表。"""
    files = {
        "year_totals": find_csv(input_dir, "year_totals"),
        "skill_annual": find_csv(input_dir, "skill_annual_metrics", exclude_keywords=["combo"]),
        "skill_summary": find_csv(input_dir, "skill_summary_metrics", exclude_keywords=["combo"]),
        "combo_annual": find_csv(input_dir, "skill_combo_annual_metrics"),
        "combo_summary": find_csv(input_dir, "skill_combo_summary_metrics"),
    }
    print("读取到的文件：")
    for k, v in files.items():
        print(f"  {k}: {v.name}")

    data = {k: pd.read_csv(v) for k, v in files.items()}
    return data


def safe_percent(series: pd.Series) -> pd.Series:
    """把 0~1 的渗透率转成百分数。"""
    return pd.to_numeric(series, errors="coerce").fillna(0) * 100


def wrap_label(label: str, width: int = 14) -> str:
    """长标签自动换行。"""
    if not isinstance(label, str):
        label = str(label)
    # 对包含 + 的技能组合优先在 + 后换行
    label = label.replace(" + ", "+")
    label = label.replace("+", "+\n")
    lines = []
    for part in label.split("\n"):
        lines.extend(textwrap.wrap(part, width=width) or [part])
    return "\n".join(lines)


def save_fig(fig: plt.Figure, output_dir: Path, filename: str) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / filename
    fig.tight_layout()
    fig.savefig(path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    print(f"已保存：{path}")


def top_n_by(df: pd.DataFrame, col: str, n: int) -> pd.DataFrame:
    return df.sort_values(col, ascending=False).head(n).copy()


# -----------------------------
# 2. 单技能图表
# -----------------------------

def plot_top_skills_total(skill_summary: pd.DataFrame, output_dir: Path, top_n: int = 20) -> None:
    """五年累计出现 JD 数 Top 技能。"""
    df = top_n_by(skill_summary, "total_jd_count", top_n).sort_values("total_jd_count")

    fig, ax = plt.subplots(figsize=(10, max(6, top_n * 0.35)))
    ax.barh(df["skill_name"].map(lambda x: wrap_label(x, 18)), df["total_jd_count"])
    ax.set_title(f"2022—2026 年累计出现 JD 数 Top {top_n} 技能")
    ax.set_xlabel("累计出现 JD 数")
    ax.set_ylabel("技能")
    ax.grid(axis="x", alpha=0.25)

    for i, value in enumerate(df["total_jd_count"]):
        ax.text(value + 0.2, i, str(int(value)), va="center", fontsize=9)

    save_fig(fig, output_dir, "01_累计出现JD数_Top技能.png")


def plot_latest_top_skills(skill_summary: pd.DataFrame, output_dir: Path, top_n: int = 20) -> None:
    """最新年份 Top 技能。"""
    latest_year = int(skill_summary["latest_year"].max())
    df = top_n_by(skill_summary, "latest_year_jd_count", top_n).sort_values("latest_year_jd_count")
    df["latest_year_penetration_pct"] = safe_percent(df["latest_year_penetration"])

    fig, ax = plt.subplots(figsize=(10, max(6, top_n * 0.35)))
    ax.barh(df["skill_name"].map(lambda x: wrap_label(x, 18)), df["latest_year_penetration_pct"])
    ax.set_title(f"{latest_year} 年渗透率 Top {top_n} 技能")
    ax.set_xlabel("年度渗透率（%）")
    ax.set_ylabel("技能")
    ax.grid(axis="x", alpha=0.25)

    for i, row in enumerate(df.itertuples()):
        ax.text(row.latest_year_penetration_pct + 0.3, i, f"{row.latest_year_jd_count}条", va="center", fontsize=9)

    save_fig(fig, output_dir, "02_最新年份渗透率_Top技能.png")


def plot_top_skill_trends(skill_annual: pd.DataFrame, skill_summary: pd.DataFrame, output_dir: Path, top_n: int = 8) -> None:
    """累计高频技能的年度渗透率趋势。"""
    top_skills = top_n_by(skill_summary, "total_jd_count", top_n)["skill_name"].tolist()
    df = skill_annual[skill_annual["skill_name"].isin(top_skills)].copy()
    df["annual_penetration_pct"] = safe_percent(df["annual_penetration"])
    pivot = df.pivot_table(index="year", columns="skill_name", values="annual_penetration_pct", aggfunc="max").fillna(0)
    pivot = pivot.reindex(sorted(pivot.index))

    fig, ax = plt.subplots(figsize=(11, 6))
    for skill in top_skills:
        if skill in pivot.columns:
            ax.plot(pivot.index, pivot[skill], marker="o", linewidth=2, label=skill)

    ax.set_title(f"高频技能年度渗透率趋势 Top {top_n}")
    ax.set_xlabel("年份")
    ax.set_ylabel("年度渗透率（%）")
    ax.set_xticks(sorted(skill_annual["year"].unique()))
    ax.grid(alpha=0.25)
    ax.legend(loc="best", fontsize=9)

    save_fig(fig, output_dir, "03_高频技能年度渗透率趋势.png")


def plot_llm_skill_trends(skill_annual: pd.DataFrame, output_dir: Path) -> None:
    """大模型/Agent/RAG 等新兴技能趋势。"""
    wanted = [
        "大模型",
        "Agent",
        "智能体",
        "RAG",
        "Prompt",
        "Prompt Engineering",
        "LangChain",
        "LangGraph",
        "LLM",
        "AIGC",
        "生成式AI",
        "深度学习",
        "机器学习",
    ]
    existing = [x for x in wanted if x in set(skill_annual["skill_name"].astype(str))]
    if not existing:
        print("跳过大模型技能趋势图：未找到相关技能")
        return

    df = skill_annual[skill_annual["skill_name"].isin(existing)].copy()
    df["annual_penetration_pct"] = safe_percent(df["annual_penetration"])
    pivot = df.pivot_table(index="year", columns="skill_name", values="annual_penetration_pct", aggfunc="max").fillna(0)
    pivot = pivot.reindex(sorted(skill_annual["year"].unique())).fillna(0)

    fig, ax = plt.subplots(figsize=(11, 6))
    for skill in existing:
        if skill in pivot.columns and pivot[skill].sum() > 0:
            ax.plot(pivot.index, pivot[skill], marker="o", linewidth=2, label=skill)

    ax.set_title("大模型与 AI 相关技能年度渗透率趋势")
    ax.set_xlabel("年份")
    ax.set_ylabel("年度渗透率（%）")
    ax.set_xticks(sorted(skill_annual["year"].unique()))
    ax.grid(alpha=0.25)
    ax.legend(loc="best", fontsize=9)

    save_fig(fig, output_dir, "04_大模型与AI相关技能趋势.png")


def plot_skill_heatmap(skill_annual: pd.DataFrame, skill_summary: pd.DataFrame, output_dir: Path, top_n: int = 25) -> None:
    """Top 技能年度渗透率热力图。"""
    top_skills = top_n_by(skill_summary, "total_jd_count", top_n)["skill_name"].tolist()
    df = skill_annual[skill_annual["skill_name"].isin(top_skills)].copy()
    df["annual_penetration_pct"] = safe_percent(df["annual_penetration"])
    pivot = df.pivot_table(index="skill_name", columns="year", values="annual_penetration_pct", aggfunc="max").fillna(0)
    # 按总出现数排序
    order = skill_summary.set_index("skill_name").loc[top_skills, "total_jd_count"].sort_values(ascending=True).index.tolist()
    pivot = pivot.loc[order]

    fig, ax = plt.subplots(figsize=(9, max(7, top_n * 0.33)))
    im = ax.imshow(pivot.values, aspect="auto")

    ax.set_title(f"Top {top_n} 技能年度渗透率热力图")
    ax.set_xlabel("年份")
    ax.set_ylabel("技能")
    ax.set_xticks(range(len(pivot.columns)))
    ax.set_xticklabels(pivot.columns)
    ax.set_yticks(range(len(pivot.index)))
    ax.set_yticklabels([wrap_label(x, 16) for x in pivot.index])

    cbar = fig.colorbar(im, ax=ax)
    cbar.set_label("年度渗透率（%）")

    for i in range(pivot.shape[0]):
        for j in range(pivot.shape[1]):
            value = pivot.iloc[i, j]
            if value >= 10:
                ax.text(j, i, f"{value:.0f}", ha="center", va="center", fontsize=7)

    save_fig(fig, output_dir, "05_Top技能年度渗透率热力图.png")


def plot_skill_growth_scatter(skill_summary: pd.DataFrame, output_dir: Path, min_total: int = 3) -> None:
    """最新渗透率 vs 总体增长率散点图，用于识别增长型技能。"""
    df = skill_summary.copy()
    df = df[pd.to_numeric(df["total_jd_count"], errors="coerce").fillna(0) >= min_total]
    df["latest_year_penetration_pct"] = safe_percent(df["latest_year_penetration"])
    df["overall_growth_pct"] = pd.to_numeric(df["overall_penetration_growth_rate"], errors="coerce") * 100
    df = df.replace([math.inf, -math.inf], pd.NA).dropna(subset=["overall_growth_pct"])
    if df.empty:
        print("跳过技能增长散点图：没有可用增长率")
        return

    fig, ax = plt.subplots(figsize=(10, 6))
    ax.scatter(df["latest_year_penetration_pct"], df["overall_growth_pct"], alpha=0.65)
    ax.axhline(0, linewidth=1, alpha=0.5)
    ax.set_title("技能最新渗透率与总体增长率关系")
    ax.set_xlabel("最新年份渗透率（%）")
    ax.set_ylabel("2022—2026 总体增长率（%）")
    ax.grid(alpha=0.25)

    # 标注最新年份渗透率最高的若干技能和增长率最高的若干技能
    label_df = pd.concat([
        df.sort_values("latest_year_penetration_pct", ascending=False).head(8),
        df.sort_values("overall_growth_pct", ascending=False).head(8),
    ]).drop_duplicates(subset=["skill_name"])
    for row in label_df.itertuples():
        ax.annotate(str(row.skill_name), (row.latest_year_penetration_pct, row.overall_growth_pct), fontsize=8, xytext=(4, 4), textcoords="offset points")

    save_fig(fig, output_dir, "06_技能渗透率与增长率散点图.png")


# -----------------------------
# 3. 技能组合图表
# -----------------------------

def plot_top_combos_total(combo_summary: pd.DataFrame, output_dir: Path, top_n: int = 20) -> None:
    """五年累计出现 JD 数 Top 技能组合。"""
    df = top_n_by(combo_summary, "total_jd_count", top_n).sort_values("total_jd_count")

    fig, ax = plt.subplots(figsize=(11, max(6, top_n * 0.42)))
    ax.barh(df["combo_name"].map(lambda x: wrap_label(x, 20)), df["total_jd_count"])
    ax.set_title(f"2022—2026 年累计出现 JD 数 Top {top_n} 技能组合")
    ax.set_xlabel("累计出现 JD 数")
    ax.set_ylabel("技能组合")
    ax.grid(axis="x", alpha=0.25)

    for i, value in enumerate(df["total_jd_count"]):
        ax.text(value + 0.2, i, str(int(value)), va="center", fontsize=9)

    save_fig(fig, output_dir, "07_累计出现JD数_Top技能组合.png")


def plot_latest_top_combos(combo_summary: pd.DataFrame, output_dir: Path, top_n: int = 15) -> None:
    """最新年份 Top 技能组合。"""
    latest_year = int(combo_summary["latest_year"].max())
    df = top_n_by(combo_summary, "latest_year_jd_count", top_n).sort_values("latest_year_jd_count")
    df["latest_year_penetration_pct"] = safe_percent(df["latest_year_penetration"])

    fig, ax = plt.subplots(figsize=(11, max(6, top_n * 0.45)))
    ax.barh(df["combo_name"].map(lambda x: wrap_label(x, 20)), df["latest_year_penetration_pct"])
    ax.set_title(f"{latest_year} 年渗透率 Top {top_n} 技能组合")
    ax.set_xlabel("年度渗透率（%）")
    ax.set_ylabel("技能组合")
    ax.grid(axis="x", alpha=0.25)

    for i, row in enumerate(df.itertuples()):
        ax.text(row.latest_year_penetration_pct + 0.2, i, f"{row.latest_year_jd_count}条", va="center", fontsize=9)

    save_fig(fig, output_dir, "08_最新年份渗透率_Top技能组合.png")


def plot_combo_trends(combo_annual: pd.DataFrame, combo_summary: pd.DataFrame, output_dir: Path, top_n: int = 8) -> None:
    """累计高频技能组合的年度渗透率趋势。"""
    top_combos = top_n_by(combo_summary, "total_jd_count", top_n)["combo_name"].tolist()
    df = combo_annual[combo_annual["combo_name"].isin(top_combos)].copy()
    df["annual_penetration_pct"] = safe_percent(df["annual_penetration"])
    pivot = df.pivot_table(index="year", columns="combo_name", values="annual_penetration_pct", aggfunc="max").fillna(0)
    pivot = pivot.reindex(sorted(combo_annual["year"].unique())).fillna(0)

    fig, ax = plt.subplots(figsize=(12, 6))
    for combo in top_combos:
        if combo in pivot.columns:
            ax.plot(pivot.index, pivot[combo], marker="o", linewidth=2, label=combo)

    ax.set_title(f"高频技能组合年度渗透率趋势 Top {top_n}")
    ax.set_xlabel("年份")
    ax.set_ylabel("年度渗透率（%）")
    ax.set_xticks(sorted(combo_annual["year"].unique()))
    ax.grid(alpha=0.25)
    ax.legend(loc="best", fontsize=8)

    save_fig(fig, output_dir, "09_高频技能组合年度渗透率趋势.png")


def plot_llm_combos(combo_annual: pd.DataFrame, combo_summary: pd.DataFrame, output_dir: Path) -> None:
    """筛选包含大模型/Agent/RAG/Python 的代表性组合趋势。"""
    keywords = ["大模型", "Agent", "智能体", "RAG", "LangChain", "Python"]
    pattern = "|".join(map(re.escape, keywords))
    related = combo_summary[combo_summary["combo_name"].astype(str).str.contains(pattern, na=False)].copy()
    if related.empty:
        print("跳过大模型相关技能组合趋势图：未找到相关组合")
        return

    # 选择累计出现最多的前 8 个相关组合
    top_combos = related.sort_values("total_jd_count", ascending=False).head(8)["combo_name"].tolist()
    df = combo_annual[combo_annual["combo_name"].isin(top_combos)].copy()
    df["annual_penetration_pct"] = safe_percent(df["annual_penetration"])
    pivot = df.pivot_table(index="year", columns="combo_name", values="annual_penetration_pct", aggfunc="max").fillna(0)
    pivot = pivot.reindex(sorted(combo_annual["year"].unique())).fillna(0)

    fig, ax = plt.subplots(figsize=(12, 6))
    for combo in top_combos:
        if combo in pivot.columns:
            ax.plot(pivot.index, pivot[combo], marker="o", linewidth=2, label=combo)

    ax.set_title("大模型/Agent/Python 相关技能组合趋势")
    ax.set_xlabel("年份")
    ax.set_ylabel("年度渗透率（%）")
    ax.set_xticks(sorted(combo_annual["year"].unique()))
    ax.grid(alpha=0.25)
    ax.legend(loc="best", fontsize=8)

    save_fig(fig, output_dir, "10_大模型Agent相关技能组合趋势.png")


# -----------------------------
# 4. 导出简单结论表
# -----------------------------

def export_summary_tables(data: dict[str, pd.DataFrame], output_dir: Path, top_n: int = 20) -> None:
    """导出几个便于写报告的 Top 表。"""
    output_dir.mkdir(parents=True, exist_ok=True)

    skill_summary = data["skill_summary"].copy()
    combo_summary = data["combo_summary"].copy()

    skill_cols = [
        "skill_name", "category", "total_jd_count", "latest_year_jd_count",
        "latest_year_penetration", "overall_penetration_growth_rate",
        "latest_yoy_growth_rate", "job_coverage_count"
    ]
    combo_cols = [
        "combo_name", "total_jd_count", "latest_year_jd_count",
        "latest_year_penetration", "overall_penetration_growth_rate",
        "latest_yoy_growth_rate", "job_coverage_count"
    ]

    top_skills = skill_summary.sort_values("total_jd_count", ascending=False).head(top_n)[skill_cols]
    top_latest_skills = skill_summary.sort_values("latest_year_jd_count", ascending=False).head(top_n)[skill_cols]
    top_combos = combo_summary.sort_values("total_jd_count", ascending=False).head(top_n)[combo_cols]
    top_latest_combos = combo_summary.sort_values("latest_year_jd_count", ascending=False).head(top_n)[combo_cols]

    top_skills.to_csv(output_dir / "报告用_Top累计技能.csv", index=False, encoding="utf-8-sig")
    top_latest_skills.to_csv(output_dir / "报告用_Top最新年份技能.csv", index=False, encoding="utf-8-sig")
    top_combos.to_csv(output_dir / "报告用_Top累计技能组合.csv", index=False, encoding="utf-8-sig")
    top_latest_combos.to_csv(output_dir / "报告用_Top最新年份技能组合.csv", index=False, encoding="utf-8-sig")
    print("已导出报告用 Top 表")


# -----------------------------
# 5. 主程序
# -----------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="JD 技能指标结果可视化")
    script_dir = Path(__file__).resolve().parent
    workspace_root = script_dir.parents[1]
    trend_dir = workspace_root / "outputs" / "sample_2022_2026" / "skill_trends"
    parser.add_argument("--input-dir", type=str, default=str(trend_dir), help="CSV 指标文件所在目录")
    parser.add_argument("--output-dir", type=str, default=str(trend_dir / "可视化图表"), help="图表输出目录")
    parser.add_argument("--top-n", type=int, default=20, help="Top 图表展示数量")
    args = parser.parse_args()

    input_dir = Path(args.input_dir).resolve()
    output_dir = Path(args.output_dir).resolve()

    setup_chinese_font()
    data = read_metrics(input_dir)

    skill_annual = data["skill_annual"]
    skill_summary = data["skill_summary"]
    combo_annual = data["combo_annual"]
    combo_summary = data["combo_summary"]

    plot_top_skills_total(skill_summary, output_dir, top_n=args.top_n)
    plot_latest_top_skills(skill_summary, output_dir, top_n=args.top_n)
    plot_top_skill_trends(skill_annual, skill_summary, output_dir, top_n=8)
    plot_llm_skill_trends(skill_annual, output_dir)
    plot_skill_heatmap(skill_annual, skill_summary, output_dir, top_n=min(args.top_n, 25))
    plot_skill_growth_scatter(skill_summary, output_dir)

    plot_top_combos_total(combo_summary, output_dir, top_n=args.top_n)
    plot_latest_top_combos(combo_summary, output_dir, top_n=min(args.top_n, 15))
    plot_combo_trends(combo_annual, combo_summary, output_dir, top_n=8)
    plot_llm_combos(combo_annual, combo_summary, output_dir)

    export_summary_tables(data, output_dir, top_n=args.top_n)

    print("\n全部完成。图表保存在：", output_dir)


if __name__ == "__main__":
    main()
