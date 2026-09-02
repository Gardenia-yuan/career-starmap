from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_v3_2_current_delivery_contract():
    facts = json.loads((ROOT / "competition_fact_sheet_v3_2.json").read_text(encoding="utf-8"))
    assert facts["readiness_label"] == "JD_DISCOVERY_V3_2_FINAL_EXTERNAL_DELIVERY_READY"
    assert facts["graph_and_candidates"]["candidate_count"] == 164
    assert facts["community_human_review"]["decision"] == "NO_CLEAR_WINNER_KEEP_BASELINE"
    assert facts["autonomous_evolution"]["promotion_decision"] == "KEEP_CHAMPION"


@pytest.mark.public_export
def test_v3_2_public_scope_is_safe():
    assert not (ROOT / "outputs").exists()
    assert not (ROOT / "data/raw").exists()
    video_dir = ROOT / "handoff/video"
    if video_dir.exists():
        assert all(path.suffix.lower() == ".md" for path in video_dir.rglob("*") if path.is_file())
    assert not list(ROOT.rglob("*.inspect.ndjson"))
    assert (ROOT / "handoff/ppt/Career_Starmap_v3.2_核心展示页终稿.pptx").is_file()
