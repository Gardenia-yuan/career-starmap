"""V3.3 deterministic requirement-section evidence gate.

The extractor may see the complete JD so it can discover skills, but the final
entity list should represent hiring requirements rather than every technology
mentioned in a duty, product, project, or result description.  This module
keeps a prediction when at least one exact occurrence is inside a recognized
requirement/preference section, or when its local sentence contains an
explicit qualification trigger.  It never consults gold labels and never adds
new entities.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
DEFAULT_TEST = (
    ROOT
    / "outputs"
    / "semantic_normalization_v3_0"
    / "NEWTEST_skill_entity_gold_v5_repaired.csv"
)
DEFAULT_PREDICTIONS = (
    ROOT
    / "outputs"
    / "tiered_skill_extraction_v3_1_generalized"
    / "tiered_predictions_generalized_review.json"
)
DEFAULT_OUT = ROOT / "outputs" / "v3_3_requirement_gate_dev200"


SECTION_HEADING = re.compile(
    r"(?P<requirement>"
    r"任职要求|任职资格|任职条件|任职详细要求|岗位要求|岗位条件|"
    r"职位要求|职位资格|资格要求|技能要求|能力要求|专业要求|"
    r"基本要求|招聘要求|优先条件|加分项|优先项|我们希望|你需要"
    r")|(?P<duty>"
    r"岗位职责|工作职责|职位职责|主要职责|岗位描述|职位描述|"
    r"工作内容|职责描述|工作任务|主要工作|岗位任务"
    r")",
    re.IGNORECASE,
)

STRONG_REQUIREMENT_TRIGGER = re.compile(
    r"(?:熟悉|熟练|精通|掌握|了解|具备|拥有|要求|需要|应具备|"
    r"有.+?经验|经验者优先|优先考虑|优先|擅长|能够使用|会使用|"
    r"能力|基础|背景|知识|技能)",
    re.IGNORECASE,
)

NEGATIVE_CONTEXT = re.compile(
    r"(?:负责|参与|完成|承担|推动|协助|跟踪|制定|编写|输出|交付|"
    r"实现|建设|维护|迭代|提升|确保|支持|开展|解决|优化.*?目标)",
    re.IGNORECASE,
)

SENTENCE_BOUNDARY = re.compile(r"[\n\r。；;！？!?]")


def clean(value: Any) -> str:
    return re.sub(
        r"\s+", " ", unicodedata.normalize("NFKC", str(value or ""))
    ).strip()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def section_intervals(text: str) -> list[dict[str, Any]]:
    matches = list(SECTION_HEADING.finditer(text))
    intervals: list[dict[str, Any]] = []
    for index, match in enumerate(matches):
        role = "requirement" if match.lastgroup == "requirement" else "duty"
        intervals.append(
            {
                "start": match.start(),
                "end": matches[index + 1].start() if index + 1 < len(matches) else len(text),
                "role": role,
                "heading": match.group(0),
            }
        )
    return intervals


def sentence_window(text: str, position: int) -> str:
    left = 0
    right = len(text)
    for match in SENTENCE_BOUNDARY.finditer(text):
        if match.end() <= position:
            left = match.end()
            continue
        right = match.start()
        break
    return clean(text[left:right])[:500]


def occurrence_positions(text: str, span: str) -> list[int]:
    positions: list[int] = []
    lowered = text.casefold()
    needle = span.casefold()
    start = 0
    while needle:
        position = lowered.find(needle, start)
        if position < 0:
            break
        positions.append(position)
        start = position + max(1, len(needle))
    return positions


def role_at(position: int, intervals: list[dict[str, Any]]) -> str:
    for interval in intervals:
        if interval["start"] <= position < interval["end"]:
            return interval["role"]
    return "unknown"


def decide_prediction(text: str, span: str) -> dict[str, Any]:
    positions = occurrence_positions(text, span)
    intervals = section_intervals(text)
    has_requirement_section = any(row["role"] == "requirement" for row in intervals)
    evidence_rows = []
    for position in positions:
        sentence = sentence_window(text, position)
        role = role_at(position, intervals)
        strong = bool(STRONG_REQUIREMENT_TRIGGER.search(sentence))
        duty_action = bool(NEGATIVE_CONTEXT.search(sentence))
        evidence_rows.append(
            {
                "position": position,
                "role": role,
                "sentence": sentence,
                "strong_requirement_trigger": strong,
                "duty_action_trigger": duty_action,
            }
        )

    if not evidence_rows:
        return {
            "action": "remove",
            "decision": "span_not_found",
            "evidence": "",
            "section_role": "missing",
        }

    requirement_evidence = [row for row in evidence_rows if row["role"] == "requirement"]
    triggered_evidence = [row for row in evidence_rows if row["strong_requirement_trigger"]]
    if requirement_evidence:
        chosen = requirement_evidence[0]
        return {
            "action": "keep",
            "decision": "requirement_section",
            "evidence": chosen["sentence"],
            "section_role": chosen["role"],
        }
    if triggered_evidence:
        chosen = triggered_evidence[0]
        return {
            "action": "keep",
            "decision": "explicit_requirement_trigger",
            "evidence": chosen["sentence"],
            "section_role": chosen["role"],
        }
    if has_requirement_section:
        chosen = evidence_rows[0] if evidence_rows else {}
        return {
            "action": "remove",
            "decision": "outside_requirement_section",
            "evidence": chosen.get("sentence", ""),
            "section_role": chosen.get("role", "missing"),
        }
    if evidence_rows:
        chosen = evidence_rows[0]
        # Without recognizable headings, an unmarked technology can still be a
        # qualification in terse list-style JDs.  Keep it for recall and leave
        # stricter semantic validation to the next stage.
        return {
            "action": "keep",
            "decision": "no_section_structure_recall_safe",
            "evidence": chosen["sentence"],
            "section_role": chosen["role"],
        }
    raise AssertionError("unreachable requirement-gate state")


def run(test_path: Path, predictions_path: Path, output_dir: Path) -> dict[str, Any]:
    test_rows = read_csv(test_path)
    test_by_id = {clean(row.get("测试ID")): row for row in test_rows}
    payload = json.loads(predictions_path.read_text(encoding="utf-8"))
    audit: list[dict[str, Any]] = []
    final_items = []
    for item in payload.get("items", []):
        test_id = clean(item.get("test_id"))
        source = test_by_id.get(test_id)
        if source is None:
            raise KeyError(f"prediction test_id missing from input: {test_id}")
        text = clean(source.get("职位描述"))
        kept = []
        for skill in item.get("skills", []):
            span = clean(skill.get("raw_span"))
            decision = decide_prediction(text, span)
            audit.append(
                {
                    "test_id": test_id,
                    "title": clean(source.get("招聘岗位")),
                    "raw_span": span,
                    "label_type": clean(skill.get("label_type")),
                    "source": clean(skill.get("source")),
                    "confidence": skill.get("confidence", ""),
                    **decision,
                }
            )
            if decision["action"] == "keep":
                kept.append({**skill, "requirement_gate": decision["decision"]})
        final_items.append({**item, "skills": kept})

    output_dir.mkdir(parents=True, exist_ok=True)
    final_payload = {
        **payload,
        "pipeline": payload.get("pipeline", "") + " -> v3_3_requirement_section_gate",
        "requirement_section_gate": {
            "version": "v3_3_requirement_section_gate_1",
            "gold_consulted": False,
            "source_predictions": str(predictions_path),
        },
        "items": final_items,
    }
    (output_dir / "tiered_predictions.json").write_text(
        json.dumps(final_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    fields = [
        "action",
        "decision",
        "section_role",
        "test_id",
        "title",
        "raw_span",
        "label_type",
        "source",
        "confidence",
        "evidence",
    ]
    with (output_dir / "requirement_section_gate_audit.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(audit)
    counts = Counter(row["decision"] for row in audit)
    report = {
        "version": "v3_3_requirement_section_gate_1",
        "test_count": len(final_items),
        "source_prediction_count": len(audit),
        "final_prediction_count": sum(len(item["skills"]) for item in final_items),
        "removed_count": sum(row["action"] == "remove" for row in audit),
        "kept_count": sum(row["action"] == "keep" for row in audit),
        "decision_counts": dict(sorted(counts.items())),
        "gold_consulted": False,
    }
    (output_dir / "requirement_section_gate_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default=str(DEFAULT_TEST))
    parser.add_argument("--predictions", default=str(DEFAULT_PREDICTIONS))
    parser.add_argument("--output", default=str(DEFAULT_OUT))
    args = parser.parse_args()
    report = run(Path(args.input), Path(args.predictions), Path(args.output))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
