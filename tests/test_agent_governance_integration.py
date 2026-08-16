import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from src.agent_governance.schemas import EvidenceRecord, EvidenceType


ROOT = Path(__file__).resolve().parents[1]


def test_evidence_record_requires_exactly_one_subject() -> None:
    with pytest.raises(ValueError, match="必须且只能设置"):
        EvidenceRecord(
            evidence_id="ev_a",
            candidate_id="candidate_a",
            change_id="change_a",
            jd_id="jd_a",
            evidence_type=EvidenceType.SKILL,
            evidence_text="Python",
            duplicate_cluster_id="cluster_a",
        )


def test_runtime_dependency_contract_declares_langgraph_checkpoint() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dependencies = project["project"]["dependencies"]
    names = {value.split("[", 1)[0].split(">", 1)[0].split("<", 1)[0] for value in dependencies}
    assert "langgraph" in names
    assert "langgraph-checkpoint-sqlite" in names


def test_public_runtime_modules_are_importable_without_optional_checkpoint() -> None:
    command = [
        sys.executable,
        "-c",
        (
            "import src.agent_governance.graph; "
            "import src.agent_governance.shadow; "
            "import src.agent_governance.ability_shadow; "
            "import src.agent_governance.review.store; "
            "import src.agent_governance.v13_cli"
        ),
    ]
    completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    assert completed.returncode == 0, completed.stderr


def test_status_reports_missing_unported_inputs_without_crashing() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "src.agent_governance", "status"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    status = json.loads(completed.stdout)
    assert status["review_row_count"] == 0
    assert status["reviewed_memory_case_count"] == 0
    assert status["inputs"]["review_rows"]["available"] is False
    assert status["inputs"]["reviewed_cases"]["available"] is False
    assert status["formal_publication_allowed"] is False


def test_status_accepts_request_scoped_input_paths(tmp_path: Path) -> None:
    review_rows = tmp_path / "review_rows.json"
    reviewed_cases = tmp_path / "reviewed_cases.json"
    review_rows.write_text('[["candidate_id"],["CAND_A"]]', encoding="utf-8")
    reviewed_cases.write_text('[{"case_id":"CASE_A"},{"case_id":"CASE_B"}]', encoding="utf-8")
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.agent_governance",
            "status",
            "--review-rows",
            str(review_rows),
            "--reviewed-cases",
            str(reviewed_cases),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    status = json.loads(completed.stdout)
    assert status["review_row_count"] == 1
    assert status["reviewed_memory_case_count"] == 2
    assert status["inputs"]["review_rows"]["available"] is True
    assert status["inputs"]["reviewed_cases"]["available"] is True
