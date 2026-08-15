"""Count exact job-title occurrences for every entry in the position catalog."""

from __future__ import annotations

import argparse
import csv
from collections import Counter
import math
from pathlib import Path
import re
import unicodedata

import plotly.graph_objects as go
from plotly.subplots import make_subplots


DEFAULT_CATALOG = Path("data/evaluation/llm_gen/新一代信息技术岗位名称清单.md")
DEFAULT_DATA_DIR = Path(r"D:\资料\挑战杯\岗位数据")
DEFAULT_OUTPUT = Path("data/evaluation/llm_gen/新一代信息技术岗位出现次数统计.md")
DEFAULT_DISTRIBUTION_OUTPUT = Path(
    "data/evaluation/llm_gen/新一代信息技术岗位分布按CSV对比.md"
)
DEFAULT_CHART_OUTPUT = Path(
    "data/evaluation/llm_gen/新一代信息技术岗位分布趋势图.html"
)

_PARENTHETICAL = re.compile(r"^(?P<name>.+?)（(?P<aliases>.+)）$")
_SLASH_ALIASES = {
    "图像处理/图像识别算法工程师": ["图像处理算法工程师", "图像识别算法工程师"],
    "三维视觉/三维重建算法工程师": ["三维视觉算法工程师", "三维重建算法工程师"],
    "量化策略研究员/量化研究员": ["量化策略研究员", "量化研究员"],
    "数据标注师/数据标注员": ["数据标注师", "数据标注员"],
    "无人机算法/控制相关工程师": [
        "无人机算法工程师",
        "无人机控制工程师",
        "无人机控制算法工程师",
    ],
    "无人机驾驶员/飞手": ["无人机驾驶员", "飞手"],
    "Go/Golang 开发工程师": ["Go 开发工程师", "Golang 开发工程师"],
    "C/C++ 开发工程师": ["C 开发工程师", "C++ 开发工程师"],
    "UE4/UE 开发工程师": ["UE4 开发工程师", "UE 开发工程师"],
    "AR/VR 开发工程师": ["AR 开发工程师", "VR 开发工程师"],
    "FPGA/ASIC 工程师": ["FPGA 工程师", "ASIC 工程师"],
}


def normalize_title(value: str) -> str:
    """Normalize Unicode and spacing without performing fuzzy title matching."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value).strip())


def parse_catalog(path: Path) -> list[tuple[str, str, list[str]]]:
    """Return ``(section, catalog_label, exact_titles)`` for every bullet entry."""
    entries: list[tuple[str, str, list[str]]] = []
    section = "未分类"
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if not line.startswith("- "):
            continue
        if section == "数据来源与使用说明":
            continue
        label = line[2:].strip()
        match = _PARENTHETICAL.fullmatch(label)
        canonical = match.group("name") if match else label
        aliases = [canonical]
        if match:
            aliases.extend(part.strip() for part in match.group("aliases").split("、"))
        aliases.extend(_SLASH_ALIASES.get(canonical, []))
        unique_aliases = list(dict.fromkeys(normalize_title(item) for item in aliases))
        entries.append((section, label, unique_aliases))
    return entries


def count_titles(
    data_dir: Path,
) -> tuple[Counter[str], int, list[Path], dict[Path, Counter[str]], dict[Path, int]]:
    counts: Counter[str] = Counter()
    rows = 0
    files = sorted(data_dir.glob("*.csv"))
    counts_by_file: dict[Path, Counter[str]] = {}
    rows_by_file: dict[Path, int] = {}
    if not files:
        raise FileNotFoundError(f"未找到 CSV 文件：{data_dir}")

    for file_path in files:
        file_counts: Counter[str] = Counter()
        file_rows = 0
        with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if "招聘岗位" not in (reader.fieldnames or []):
                raise ValueError(f"{file_path} 缺少“招聘岗位”列")
            for row in reader:
                title = normalize_title(row.get("招聘岗位", ""))
                if title:
                    counts[title] += 1
                    file_counts[title] += 1
                rows += 1
                file_rows += 1
        counts_by_file[file_path] = file_counts
        rows_by_file[file_path] = file_rows
    return counts, rows, files, counts_by_file, rows_by_file


def entry_count(aliases: list[str], counts: Counter[str]) -> int:
    """Return one catalog entry's count including its declared title variants."""
    return sum(counts[alias] for alias in aliases)


def distribution_distance(
    observed: list[int], reference: list[int]
) -> tuple[float, float]:
    """Return Jensen-Shannon distance and total variation distance."""
    observed_total = sum(observed)
    reference_total = sum(reference)
    if not observed_total or not reference_total:
        return 1.0, 1.0

    probabilities = [value / observed_total for value in observed]
    baseline = [value / reference_total for value in reference]
    js_divergence = 0.0
    total_variation = 0.0
    for value, baseline_value in zip(probabilities, baseline):
        midpoint = (value + baseline_value) / 2
        if value:
            js_divergence += 0.5 * value * math.log2(value / midpoint)
        if baseline_value:
            js_divergence += 0.5 * baseline_value * math.log2(baseline_value / midpoint)
        total_variation += abs(value - baseline_value)
    return math.sqrt(js_divergence), total_variation / 2


def top_labels(labels: list[str], values: list[int], limit: int = 10) -> list[str]:
    return [
        label
        for _, label in sorted(
            zip(values, labels), key=lambda item: (-item[0], item[1])
        )[:limit]
    ]


def render_distribution_report(
    entries: list[tuple[str, str, list[str]]],
    all_counts: Counter[str],
    files: list[Path],
    counts_by_file: dict[Path, Counter[str]],
    rows_by_file: dict[Path, int],
) -> str:
    """Render per-file catalog counts and their distance from the combined profile."""
    labels = [label for _, label, _ in entries]
    alias_set = {alias for _, _, aliases in entries for alias in aliases}
    overall_values = [entry_count(aliases, all_counts) for _, _, aliases in entries]
    overall_top_10 = set(top_labels(labels, overall_values))
    rows = []
    for file_path in files:
        file_counts = counts_by_file[file_path]
        values = [entry_count(aliases, file_counts) for _, _, aliases in entries]
        leave_one_out_values = [
            max(overall_value - value, 0)
            for overall_value, value in zip(overall_values, values)
        ]
        js_distance, total_variation = distribution_distance(values, leave_one_out_values)
        file_top_10 = set(top_labels(labels, values))
        matched_records = sum(file_counts[alias] for alias in alias_set)
        rows.append(
            {
                "path": file_path,
                "values": values,
                "record_count": rows_by_file[file_path],
                "matched_records": matched_records,
                "js_distance": js_distance,
                "total_variation": total_variation,
                "top_10_overlap": len(file_top_10 & overall_top_10),
            }
        )

    eligible_rows = [item for item in rows if item["record_count"] >= 50_000]
    representative_pool = eligible_rows or rows
    recommended = min(
        representative_pool,
        key=lambda item: (item["js_distance"], item["total_variation"], -item["record_count"]),
    )
    lines = [
        "# 新一代信息技术岗位分布按 CSV 对比",
        "",
        "## 比较口径",
        "",
        "- 以岗位名称清单的 231 个岗位条目为统计对象；括号内变体和预定义斜杠别名已合并到对应清单条目。",
        "- `清单命中记录`是招聘岗位名称能命中至少一个清单名称/变体的记录数，不含职位描述中的文本匹配。",
        "- 分布相似度只在清单岗位条目上归一化比较。每个 CSV 均与其余六个 CSV 的合并分布比较，避免该文件参与基准导致相似度被高估。JS 距离、总变差距离越小，说明越接近其余数据的总体分布。",
        "- `Top-10 重合`表示单个 CSV 的前十高频岗位与总体前十高频岗位的交集数。",
        "- 经验判断：JS 距离不高于 0.10、总变差距离不高于 0.15 且 Top-10 重合不少于 7 时，可视为与总体分布接近；仍应同时保留长尾岗位测试集。",
        "",
        "## 汇总对比",
        "",
        "| CSV | 记录数 | 清单命中记录 | 命中率 | JS 距离 | 总变差距离 | Top-10 重合 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for item in rows:
        coverage = item["matched_records"] / item["record_count"] if item["record_count"] else 0
        lines.append(
            f"| {item['path'].name} | {item['record_count']:,} | "
            f"{item['matched_records']:,} | {coverage:.2%} | "
            f"{item['js_distance']:.4f} | {item['total_variation']:.4f} | "
            f"{item['top_10_overlap']}/10 |"
        )
    lines.extend(
        [
            "",
            "## 建议的单文件验证集",
            "",
            f"在记录数不少于 50,000 的文件中，`{recommended['path'].name}` "
            f"与其余六个 CSV 的合并分布最接近（JS 距离 {recommended['js_distance']:.4f}，"
            f"总变差距离 {recommended['total_variation']:.4f}，"
            f"Top-10 重合 {recommended['top_10_overlap']}/10）。",
            "这只说明其岗位名称频次结构更接近总体，不能替代跨年份、低频岗位和不同职位描述风格的完整测试。",
            "",
            "## 各岗位在各 CSV 中的出现次数",
            "",
            "| 技术领域 | 岗位（清单原文） | "
            + " | ".join(path.stem for path in files)
            + " | 合计 |",
            "| --- | --- | " + " | ".join(["---:"] * (len(files) + 1)) + " |",
        ]
    )
    for index, (section, label, _) in enumerate(entries):
        values = [item["values"][index] for item in rows]
        lines.append(
            f"| {section} | {label} | "
            + " | ".join(f"{value:,}" for value in values)
            + f" | {sum(values):,} |"
        )
    lines.append("")
    return "\n".join(lines)


def write_distribution_chart(
    entries: list[tuple[str, str, list[str]]],
    all_counts: Counter[str],
    files: list[Path],
    counts_by_file: dict[Path, Counter[str]],
    output_path: Path,
) -> None:
    """Write an interactive chart using one common, overall-frequency ordering."""
    labels = [label for _, label, _ in entries]
    sections = [section for section, _, _ in entries]
    overall_values = [entry_count(aliases, all_counts) for _, _, aliases in entries]
    ordered_indices = sorted(
        range(len(entries)), key=lambda index: (-overall_values[index], labels[index])
    )
    x_values = list(range(1, len(entries) + 1))
    ordered_labels = [labels[index] for index in ordered_indices]
    ordered_sections = [sections[index] for index in ordered_indices]

    def log_series(values: list[int]) -> list[int | None]:
        return [value if value > 0 else None for value in values]

    hover_template = (
        "岗位排序：%{x}<br>"
        "技术领域：%{customdata[0]}<br>"
        "岗位：%{customdata[1]}<br>"
        "命中数：%{customdata[2]:,}<extra>%{fullData.name}</extra>"
    )
    figure = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.10,
        subplot_titles=(
            "七个 CSV 合并后的岗位命中数",
            "各 CSV 在相同岗位顺序下的命中数",
        ),
    )
    ordered_overall = [overall_values[index] for index in ordered_indices]
    figure.add_trace(
        go.Scatter(
            x=x_values,
            y=log_series(ordered_overall),
            mode="lines+markers",
            name="全部 CSV 合计",
            line={"color": "#1f77b4", "width": 2.5},
            marker={"size": 5},
            customdata=list(zip(ordered_sections, ordered_labels, ordered_overall)),
            hovertemplate=hover_template,
        ),
        row=1,
        col=1,
    )
    colors = [
        "#ff7f0e",
        "#2ca02c",
        "#d62728",
        "#9467bd",
        "#8c564b",
        "#e377c2",
        "#17becf",
    ]
    for color, file_path in zip(colors, files):
        file_values = [
            entry_count(aliases, counts_by_file[file_path]) for _, _, aliases in entries
        ]
        ordered_values = [file_values[index] for index in ordered_indices]
        figure.add_trace(
            go.Scatter(
                x=x_values,
                y=log_series(ordered_values),
                mode="lines+markers",
                name=file_path.stem.replace("人工智能招聘大数据", ""),
                line={"color": color, "width": 1.5},
                marker={"size": 4},
                customdata=list(zip(ordered_sections, ordered_labels, ordered_values)),
                hovertemplate=hover_template,
            ),
            row=2,
            col=1,
        )
    figure.update_yaxes(title_text="命中数（对数刻度）", type="log", row=1, col=1)
    figure.update_yaxes(title_text="命中数（对数刻度）", type="log", row=2, col=1)
    figure.update_xaxes(title_text="岗位排序（按全部 CSV 合计命中数降序）", row=2, col=1)
    figure.update_layout(
        title="新一代信息技术岗位命中数分布趋势",
        height=930,
        hovermode="closest",
        template="plotly_white",
        legend={"title": {"text": "数据来源"}, "orientation": "h", "y": -0.10},
        margin={"l": 70, "r": 30, "t": 100, "b": 90},
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    figure.write_html(output_path, include_plotlyjs=True, full_html=True)


def render_report(
    entries: list[tuple[str, str, list[str]]],
    counts: Counter[str],
    row_count: int,
    files: list[Path],
) -> str:
    lines = [
        "# 新一代信息技术岗位出现次数统计",
        "",
        "## 统计口径",
        "",
        "- 数据列：CSV 文件中的 `招聘岗位`。",
        "- 匹配方式：对 Unicode 和空白字符标准化后进行精确匹配，不进行包含匹配或语义归类。",
        "- `直接命中`：清单条目本体的精确命中次数。`变体合计`：条目本体、括号内变体及斜杠表达对应实际职位名称的合计。",
        "- `命中明细`列仅列出次数大于零的实际职位名称；未命中的别名不会显示。",
        f"- 共扫描 {len(files)} 个 CSV 文件、{row_count:,} 条记录。",
        "",
        "## 数据文件",
        "",
    ]
    lines.extend(f"- `{path.name}`" for path in files)

    current_section: str | None = None
    for section, label, aliases in entries:
        if section != current_section:
            lines.extend(["", f"## {section}", "", "| 岗位（清单原文） | 直接命中 | 变体合计 | 命中职位名称及次数 |", "| --- | ---: | ---: | --- |"])
            current_section = section
        direct = counts[aliases[0]]
        detail = [(alias, counts[alias]) for alias in aliases if counts[alias] > 0]
        total = sum(count for _, count in detail)
        detail_text = "；".join(f"{title}：{count:,}" for title, count in detail) or "无"
        lines.append(f"| {label} | {direct:,} | {total:,} | {detail_text} |")

    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--distribution-output", type=Path, default=DEFAULT_DISTRIBUTION_OUTPUT
    )
    parser.add_argument("--chart-output", type=Path, default=DEFAULT_CHART_OUTPUT)
    args = parser.parse_args()

    entries = parse_catalog(args.catalog)
    counts, row_count, files, counts_by_file, rows_by_file = count_titles(args.data_dir)
    report = render_report(entries, counts, row_count, files)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report, encoding="utf-8")
    distribution_report = render_distribution_report(
        entries, counts, files, counts_by_file, rows_by_file
    )
    args.distribution_output.parent.mkdir(parents=True, exist_ok=True)
    args.distribution_output.write_text(distribution_report, encoding="utf-8")
    write_distribution_chart(
        entries, counts, files, counts_by_file, args.chart_output
    )
    print(f"Wrote {args.output} for {len(entries)} catalog entries from {row_count:,} rows.")
    print(f"Wrote {args.distribution_output}.")
    print(f"Wrote {args.chart_output}.")


if __name__ == "__main__":
    main()
