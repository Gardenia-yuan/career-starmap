from __future__ import annotations

import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> int:
    facts = json.loads((ROOT / "competition_fact_sheet.json").read_text(encoding="utf-8"))
    assert facts["aidd"]["stable_candidate_id"] == "CAND_2023_D7080B349414"
    assert facts["aidd"]["publication_status"] == "NOT_PUBLISHED"
    assert facts["governance_distribution"] == {
        "NEW": 1, "UPDATE": 3, "DIRECTION": 3, "DEFER": 2, "REJECT": 0
    }
    from src.discovery.new_job_discovery import DiscoveryConfig, stable_candidate_fingerprint

    assert DiscoveryConfig().strict_historical_backtest is True
    assert stable_candidate_fingerprint(2023, ["A", "B"], "louvain")
    print("Career Starmap GitHub smoke: PASS (facts + core import, no raw data required)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
