from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.competition.p8_evidence import (  # noqa: E402
    build_p8_assets,
    frozen_asset_paths,
    snapshot_hashes,
    write_json,
)
from src.discovery.new_job_discovery import DiscoveryConfig, run_pipeline  # noqa: E402


P4_ROOT = ROOT / "outputs/discovery_phase0_to4_v3/validation_run_bge"
P4_FROZEN = P4_ROOT / "p4_aidd_strict_replay_2023"
P4_INPUT = P4_ROOT / "p4_discovery_input_2022_2023_t15.jsonl"
OUTPUT = ROOT / "outputs/p8_competition_evidence_v1"
WORK = ROOT / "outputs/p8_competition_experiment_work_v1"


def main() -> int:
    parser = argparse.ArgumentParser(description="Close Experiments A-F and freeze P8 inputs.")
    parser.add_argument(
        "--reuse-ablation-runs",
        action="store_true",
        help="Reuse already generated raw/deduplicated experiment runs after validating they exist.",
    )
    args = parser.parse_args()

    metadata = json.loads((P4_FROZEN / "运行元数据.json").read_text(encoding="utf-8"))
    config = DiscoveryConfig(**metadata["config"])
    deduplicated_dir = WORK / "duplicate_aware_run"
    raw_dir = WORK / "raw_jd_run"
    frozen_before = snapshot_hashes(frozen_asset_paths(ROOT))
    OUTPUT.mkdir(parents=True, exist_ok=True)
    write_json(OUTPUT / "frozen_assets_before.json", frozen_before)

    if not args.reuse_ablation_runs:
        print("[1/2] Running current duplicate-aware discovery replay...", flush=True)
        run_pipeline(
            P4_INPUT,
            deduplicated_dir,
            config,
            target_year=2023,
            discovery_only=True,
            duplicate_aware_statistics=True,
        )
        print("[2/2] Running raw-JD statistical ablation...", flush=True)
        run_pipeline(
            P4_INPUT,
            raw_dir,
            config,
            target_year=2023,
            discovery_only=True,
            duplicate_aware_statistics=False,
        )
    else:
        if not deduplicated_dir.is_dir() or not raw_dir.is_dir():
            raise FileNotFoundError("Ablation output is incomplete; rerun without --reuse-ablation-runs")

    manifest = build_p8_assets(
        ROOT,
        OUTPUT,
        deduplicated_dir,
        raw_dir,
        frozen_before,
    )
    print(json.dumps({
        "overall_status": manifest["overall_status"],
        "p7_status": manifest["p7_status"],
        "experiments_status": manifest["experiments_status"],
        "traceability_coverage": manifest["traceability_coverage"],
        "frozen_asset_count": manifest["frozen_asset_count"],
        "frozen_hash_changes": len(manifest["frozen_hash_changes"]),
        "external_api_calls": 0,
        "external_llm_calls": 0,
        "cost_cny": 0.0,
    }, ensure_ascii=False, indent=2), flush=True)
    return 0 if manifest["overall_status"] == "P8_INPUT_READY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
