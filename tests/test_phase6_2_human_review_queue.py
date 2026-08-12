from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "outputs" / "phase6_2_human_review_queue_v1"
WORKBOOK = OUTPUT / "phase6_2_human_review_queue.xlsx"
SOURCE = OUTPUT / "phase6_2_review_queue_source.json"
MANIFEST = OUTPUT / "phase6_2_review_package_manifest.json"
VALIDATION = OUTPUT / "phase6_2_validation_report.json"

MAIN_CASE_ID = "CAND_2023_D7080B349414"
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL_NS = {"r": "http://schemas.openxmlformats.org/package/2006/relationships"}
DOC_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def workbook_parts():
    with zipfile.ZipFile(WORKBOOK) as archive:
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        rel_targets = {
            node.attrib["Id"]: node.attrib["Target"]
            for node in relationships.findall("r:Relationship", REL_NS)
        }
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared_root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in shared_root.findall("m:si", NS):
                shared.append("".join(node.text or "" for node in item.iterfind(".//m:t", NS)))
        sheets = {}
        for node in workbook.findall("m:sheets/m:sheet", NS):
            target = rel_targets[node.attrib[DOC_REL]].lstrip("/")
            if not target.startswith("xl/"):
                target = f"xl/{target}"
            sheets[node.attrib["name"]] = ET.fromstring(archive.read(target))
        return sheets, shared


def sheet_cells(sheet, shared):
    values = {}
    for cell in sheet.findall(".//m:sheetData/m:row/m:c", NS):
        ref = cell.attrib["r"]
        cell_type = cell.attrib.get("t")
        value_node = cell.find("m:v", NS)
        if cell_type == "s" and value_node is not None:
            value = shared[int(value_node.text)]
        elif cell_type == "inlineStr":
            value = "".join(node.text or "" for node in cell.iterfind(".//m:t", NS))
        else:
            value = value_node.text if value_node is not None else ""
        values[ref] = value
    return values


def test_review_queue_contains_exactly_9_candidates():
    data = load_json(SOURCE)
    assert len(data["queue_rows"]) == 9
    assert data["queue_rows"][0]["stable_candidate_id"] == MAIN_CASE_ID


def test_review_queue_uses_stable_candidate_id():
    data = load_json(SOURCE)
    stable_ids = [row["stable_candidate_id"] for row in data["queue_rows"]]
    assert len(stable_ids) == len(set(stable_ids)) == 9
    assert all(re.fullmatch(r"CAND_2023_[0-9A-F]{12}", value) for value in stable_ids)


def test_aidd_uses_phase5_5_dimensions():
    row = load_json(SOURCE)["queue_rows"][0]
    assert (
        row["existing_role_coverage"],
        row["duty_closure_difference"],
        row["output_difference"],
        row["cross_company_boundary_repeat"],
    ) == ("MEDIUM", "HIGH", "MEDIUM", "HIGH")
    assert row["system_governance_recommendation"] == "PROPOSE_NEW_POSITION"


def test_other_candidates_use_frozen_governance_dimensions():
    data = load_json(SOURCE)
    frozen = load_json(
        ROOT
        / "outputs/phase6_1_governance_rule_recalibration_v2/candidate_shadow_results.json"
    )
    frozen_by_id = {row["stable_candidate_id"]: row for row in frozen}
    for row in data["queue_rows"][1:]:
        dimensions = frozen_by_id[row["stable_candidate_id"]]["input_dimensions"]
        assert all(row[field] == dimensions[field] for field in dimensions)


def test_human_fields_initially_empty():
    data = load_json(SOURCE)
    assert all(
        all(row[field] == "" for field in data["human_fields"])
        for row in data["queue_rows"]
    )
    assert all(value == "" for value in data["main_case"]["human_fields"].values())


def test_reviewer_id_initially_empty():
    assert all(row["reviewer_id"] == "" for row in load_json(SOURCE)["queue_rows"])


def test_reviewed_at_initially_empty():
    assert all(row["reviewed_at"] == "" for row in load_json(SOURCE)["queue_rows"])


def test_human_review_action_validation():
    data = load_json(SOURCE)
    assert data["validation_options"]["human_review_action"] == [
        "CONFIRM",
        "MODIFY",
        "DEFER",
        "REJECT",
    ]
    sheets, _ = workbook_parts()
    refs = [node.attrib.get("sqref") for node in sheets["人工审核"].findall(".//m:dataValidation", NS)]
    assert "AD2:AD10" in refs


def test_human_final_decision_validation():
    data = load_json(SOURCE)
    assert data["validation_options"]["human_final_decision"] == [
        "PROPOSE_NEW_POSITION",
        "UPDATE_EXISTING_POSITION",
        "DIRECTION_OR_VARIANT",
        "DEFER",
        "REJECT",
    ]
    sheets, _ = workbook_parts()
    refs = [node.attrib.get("sqref") for node in sheets["人工审核"].findall(".//m:dataValidation", NS)]
    assert "AE2:AE10" in refs


def test_human_confidence_validation():
    sheets, _ = workbook_parts()
    refs = [node.attrib.get("sqref") for node in sheets["人工审核"].findall(".//m:dataValidation", NS)]
    assert "AI2:AI10" in refs


def test_key_evidence_ids_resolvable():
    data = load_json(SOURCE)
    indexed = {row["evidence_id"] for row in load_json(OUTPUT / "phase6_2_evidence_index.json")}
    referenced = {
        evidence_id
        for row in data["queue_rows"]
        for evidence_id in row["key_evidence_ids"].split("|")
        if evidence_id
    }
    assert referenced
    assert referenced <= indexed


def test_aidd_support_and_falsifier_both_visible():
    main = load_json(SOURCE)["main_case"]
    assert "支持" in main["advocate_summary"]
    assert "算法工程师" in main["falsifier_summary"]
    assert "942" in main["falsifier_summary"]
    assert "9.09%" in main["falsifier_summary"]
    assert "54.55%" in main["falsifier_summary"]


def test_aidd_required_outputs_visible():
    text = "\n".join(row["summary"] for row in load_json(SOURCE)["main_case"]["business_outputs"])
    for term in ("计算平台", "预训练模型", "基于口袋", "医疗", "AI辅助药物"):
        assert term in text


def test_source_concentrated_preserved():
    data = load_json(SOURCE)
    assert "SOURCE_CONCENTRATED" in data["queue_rows"][0]["quality_flags"]
    assert "来源渠道集中" in data["main_case"]["quality_risks"][0]["explanation"]


def test_no_single_company_misinterpretation():
    data = load_json(SOURCE)
    assert data["queue_rows"][0]["representative_company_count"] == 10
    assert "SINGLE_COMPANY_SUPPORT" not in data["queue_rows"][0]["quality_flags"]
    assert "不是单企业支持" in data["main_case"]["quality_risks"][0]["explanation"]


def test_workbook_has_required_sheets():
    sheets, _ = workbook_parts()
    assert list(sheets) == ["人工审核", "审核说明", "证据索引", "AIDD主案例"]


def test_workbook_human_cells_are_blank():
    sheets, shared = workbook_parts()
    cells = sheet_cells(sheets["人工审核"], shared)
    for row in range(2, 11):
        for column in ("AD", "AE", "AF", "AG", "AH", "AI", "AJ", "AK"):
            assert cells.get(f"{column}{row}", "") == ""


def test_no_formal_dictionary_write():
    manifest = load_json(MANIFEST)
    assert manifest["formal_dictionary_write"] is False


def test_phase7_disabled():
    manifest = load_json(MANIFEST)
    report = load_json(VALIDATION)
    assert manifest["phase7_enabled"] is False
    assert report["phase7_executed"] is False


def test_no_external_api_calls():
    manifest = load_json(MANIFEST)
    assert manifest["external_api_calls"] == manifest["llm_calls"] == 0
    assert manifest["input_tokens"] == manifest["output_tokens"] == 0
    assert manifest["cost_cny"] == 0


def test_frozen_hashes_preserved():
    report = load_json(VALIDATION)
    assert report["frozen_assets_before"] == report["frozen_assets_after"]
    assert report["checks"]["frozen_hashes_preserved"] is True


def test_review_file_machine_parseable():
    assert zipfile.is_zipfile(WORKBOOK)
    sheets, shared = workbook_parts()
    cells = sheet_cells(sheets["人工审核"], shared)
    assert cells["A1"] == "stable_candidate_id"
    assert cells["A2"] == MAIN_CASE_ID
    assert cells["AK1"] == "reviewed_at"


def test_review_file_hash_and_status():
    manifest = load_json(MANIFEST)
    assert manifest["review_file_hash"] == file_hash(WORKBOOK)
    assert manifest["review_status"] == "WAITING_FOR_HUMAN_REVIEW"
    assert manifest["candidate_count"] == 9


def test_phase6_2_validation_passes():
    report = load_json(VALIDATION)
    assert report["status"] == "PASS"
    assert all(report["checks"].values())
