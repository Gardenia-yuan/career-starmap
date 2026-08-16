from __future__ import annotations

import hashlib
import json
import math
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping
from xml.etree import ElementTree as ET


MAIN_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL_NS = {"r": "http://schemas.openxmlformats.org/package/2006/relationships"}
DOC_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"

ACTION_OPTIONS = {"CONFIRM", "MODIFY", "DEFER", "REJECT"}
DECISION_OPTIONS = {
    "PROPOSE_NEW_POSITION",
    "UPDATE_EXISTING_POSITION",
    "DIRECTION_OR_VARIANT",
    "DEFER",
    "REJECT",
}
CONFIDENCE_OPTIONS = {"", "HIGH", "MEDIUM", "LOW"}
TARGET_REQUIRED = {"UPDATE_EXISTING_POSITION", "DIRECTION_OR_VARIANT"}
HUMAN_FIELDS = (
    "human_review_action",
    "human_final_decision",
    "human_target_existing_role_id",
    "human_target_existing_role_name",
    "human_review_note",
    "human_confidence",
    "reviewer_id",
    "reviewed_at",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_workbook_sheets(path: Path) -> tuple[dict[str, ET.Element], list[str]]:
    if not zipfile.is_zipfile(path):
        raise ValueError("INVALID_XLSX_CONTAINER")
    with zipfile.ZipFile(path) as archive:
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {
            node.attrib["Id"]: node.attrib["Target"]
            for node in relationships.findall("r:Relationship", REL_NS)
        }
        shared: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in root.findall("m:si", MAIN_NS):
                shared.append(
                    "".join(node.text or "" for node in item.iterfind(".//m:t", MAIN_NS))
                )
        sheets: dict[str, ET.Element] = {}
        for node in workbook.findall("m:sheets/m:sheet", MAIN_NS):
            target = targets[node.attrib[DOC_REL]].lstrip("/")
            if not target.startswith("xl/"):
                target = f"xl/{target}"
            sheets[node.attrib["name"]] = ET.fromstring(archive.read(target))
        return sheets, shared


def worksheet_cells(sheet: ET.Element, shared: list[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for cell in sheet.findall(".//m:sheetData/m:row/m:c", MAIN_NS):
        ref = cell.attrib["r"]
        cell_type = cell.attrib.get("t")
        value_node = cell.find("m:v", MAIN_NS)
        if cell_type == "s" and value_node is not None:
            value = shared[int(value_node.text or "0")]
        elif cell_type == "inlineStr":
            value = "".join(
                node.text or "" for node in cell.iterfind(".//m:t", MAIN_NS)
            )
        else:
            value = value_node.text if value_node is not None else ""
        values[ref] = value
    return values


def _column_letter(index: int) -> str:
    value = index + 1
    result = ""
    while value:
        value, remainder = divmod(value - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _equivalent(actual: str, expected: Any) -> bool:
    if expected is None:
        return actual == ""
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        try:
            return math.isclose(float(actual), float(expected), rel_tol=0, abs_tol=1e-9)
        except ValueError:
            return False
    return actual == str(expected)


def _valid_timestamp(value: str) -> bool:
    if not value:
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def validate_review_workbook(
    workbook_path: Path,
    source_data: Mapping[str, Any],
) -> dict[str, Any]:
    sheets, shared = read_workbook_sheets(workbook_path)
    required_sheets = ["人工审核", "审核说明", "证据索引", "AIDD主案例"]
    sheet_check = list(sheets) == required_sheets
    queue_cells = worksheet_cells(sheets["人工审核"], shared)
    headers = [queue_cells.get(f"{_column_letter(index)}1", "") for index in range(37)]
    expected_headers = list(source_data["queue_fields"])
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    system_unchanged = headers == expected_headers
    for offset, expected in enumerate(source_data["queue_rows"], start=2):
        actual = {
            field: queue_cells.get(f"{_column_letter(index)}{offset}", "")
            for index, field in enumerate(headers)
            if field
        }
        for index, field in enumerate(expected_headers[:29]):
            if not _equivalent(actual.get(field, ""), expected[field]):
                system_unchanged = False
                errors.append(
                    {
                        "stable_candidate_id": expected["stable_candidate_id"],
                        "field": field,
                        "code": "SYSTEM_FIELD_CHANGED",
                        "expected": expected[field],
                        "actual": actual.get(field, ""),
                    }
                )
        action = actual.get("human_review_action", "")
        explicit_decision = actual.get("human_final_decision", "")
        if action not in ACTION_OPTIONS:
            errors.append(
                {
                    "stable_candidate_id": expected["stable_candidate_id"],
                    "field": "human_review_action",
                    "code": "INVALID_REVIEW_ACTION",
                    "actual": action,
                }
            )
            resolved = ""
        elif action == "CONFIRM":
            resolved = explicit_decision or expected["system_governance_recommendation"]
            if explicit_decision and explicit_decision != expected["system_governance_recommendation"]:
                errors.append(
                    {
                        "stable_candidate_id": expected["stable_candidate_id"],
                        "field": "human_final_decision",
                        "code": "CONFIRM_DECISION_MISMATCH",
                        "expected": expected["system_governance_recommendation"],
                        "actual": explicit_decision,
                    }
                )
        elif action == "MODIFY":
            resolved = explicit_decision
            if explicit_decision not in DECISION_OPTIONS:
                errors.append(
                    {
                        "stable_candidate_id": expected["stable_candidate_id"],
                        "field": "human_final_decision",
                        "code": "MODIFY_REQUIRES_VALID_DECISION",
                        "actual": explicit_decision,
                    }
                )
        elif action == "DEFER":
            resolved = "DEFER"
        else:
            resolved = "REJECT"
        if resolved in TARGET_REQUIRED and not (
            actual.get("human_target_existing_role_id")
            and actual.get("human_target_existing_role_name")
        ):
            errors.append(
                {
                    "stable_candidate_id": expected["stable_candidate_id"],
                    "field": "human_target_existing_role_id/name",
                    "code": "TARGET_REQUIRED",
                }
            )
        confidence = actual.get("human_confidence", "")
        if confidence not in CONFIDENCE_OPTIONS:
            errors.append(
                {
                    "stable_candidate_id": expected["stable_candidate_id"],
                    "field": "human_confidence",
                    "code": "INVALID_CONFIDENCE_ENUM",
                    "expected": ["HIGH", "MEDIUM", "LOW", ""],
                    "actual": confidence,
                }
            )
        if not actual.get("reviewer_id"):
            errors.append(
                {
                    "stable_candidate_id": expected["stable_candidate_id"],
                    "field": "reviewer_id",
                    "code": "REVIEWER_REQUIRED",
                }
            )
        if not _valid_timestamp(actual.get("reviewed_at", "")):
            errors.append(
                {
                    "stable_candidate_id": expected["stable_candidate_id"],
                    "field": "reviewed_at",
                    "code": "VALID_REVIEW_TIMESTAMP_REQUIRED",
                    "actual": actual.get("reviewed_at", ""),
                }
            )
        rows.append(
            {
                "stable_candidate_id": expected["stable_candidate_id"],
                "candidate_display_name": expected["candidate_display_name"],
                "system_governance_recommendation": expected[
                    "system_governance_recommendation"
                ],
                **{field: actual.get(field, "") for field in HUMAN_FIELDS},
                "resolved_human_decision": resolved,
            }
        )

    main_cells = worksheet_cells(sheets["AIDD主案例"], shared)
    main_human = {
        main_cells.get(f"B{row}", ""): main_cells.get(f"C{row}", "")
        for row in range(40, 48)
    }
    main_row = rows[0]
    main_consistent = all(
        main_human.get(field, "") == main_row[field] for field in HUMAN_FIELDS
    )
    if not main_consistent:
        errors.append(
            {
                "stable_candidate_id": main_row["stable_candidate_id"],
                "field": "AIDD主案例人工审核区域",
                "code": "MAIN_CASE_DUPLICATE_FIELDS_MISMATCH",
            }
        )
    error_counts = Counter(row["code"] for row in errors)
    status = "PASS" if not errors else "NEEDS_CORRECTION"
    return {
        "schema_version": "phase6_3_human_review_validation_v1",
        "status": status,
        "review_status": (
            "HUMAN_REVIEW_VALIDATED" if status == "PASS" else "HUMAN_REVIEW_CORRECTION_REQUIRED"
        ),
        "workbook_sha256": file_sha256(workbook_path),
        "candidate_count": len(rows),
        "required_sheets_preserved": sheet_check,
        "system_fields_unchanged": system_unchanged,
        "main_case_duplicate_fields_consistent": main_consistent,
        "review_rows": rows,
        "resolved_decision_distribution": dict(
            Counter(row["resolved_human_decision"] for row in rows)
        ),
        "error_count": len(errors),
        "error_counts": dict(error_counts),
        "errors": errors,
        "reviewed_governance_artifact_eligible": status == "PASS",
        "phase7_enabled": status == "PASS",
        "external_api_calls": 0,
        "llm_calls": 0,
        "cost_cny": 0.0,
    }


def validation_markdown(report: Mapping[str, Any], workbook_path: Path) -> str:
    lines = [
        "# Phase 6.3 Human Review Validation",
        "",
        f"- Status：**{report['status']}**",
        f"- Review status：`{report['review_status']}`",
        f"- Input：`{workbook_path}`",
        f"- SHA-256：`{report['workbook_sha256']}`",
        f"- Candidate count：{report['candidate_count']}",
        f"- System fields unchanged：{report['system_fields_unchanged']}",
        f"- Resolved distribution：{report['resolved_decision_distribution']}",
        f"- Error count：{report['error_count']}",
        f"- Phase 7 enabled：{report['phase7_enabled']}",
        "- External API / LLM / cost：0 / 0 / ¥0",
        "",
    ]
    if report["errors"]:
        lines.extend(["## Required corrections", ""])
        for error in report["errors"]:
            lines.append(
                f"- `{error['stable_candidate_id']}` / `{error['field']}`："
                f"`{error['code']}`；actual=`{error.get('actual', '')}`"
            )
    else:
        lines.extend(["人工审核验证通过，可以生成 Reviewed Governance Artifact。"])
    return "\n".join(lines) + "\n"
