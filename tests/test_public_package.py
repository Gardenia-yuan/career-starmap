from __future__ import annotations

import json
from pathlib import Path

import pytest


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
        "handoff/ppt/v3_2_core_slides_final.md",
        "handoff/CURRENT_DELIVERY.md",
        "handoff/defense/v3_2_final_q_and_a.md",
    ]
    assert all((ROOT / path).is_file() for path in required)


def test_public_core_imports():
    import src.discovery.new_job_discovery  # noqa: F401
    import src.agent_governance  # noqa: F401
    import src.competition.p8_evidence  # noqa: F401


@pytest.mark.public_export
def test_public_export_does_not_bundle_private_outputs():
    assert not (ROOT / "outputs").exists()
    assert not (ROOT / "data/raw").exists()
