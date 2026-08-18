from __future__ import annotations

import json
import sys
import tempfile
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
    from src.discovery.new_job_discovery import (
        DiscoveryConfig,
        run_pipeline,
        stable_candidate_fingerprint,
    )
    from src.pipeline.run_end_to_end import build_cross_year_smoke_export

    assert DiscoveryConfig().strict_historical_backtest is True
    assert stable_candidate_fingerprint(2023, ["A", "B"], "louvain")

    def record(jd_id: str, year: int, prefix: str, company: str) -> dict:
        skills = [(f"{prefix}{index}", f"{prefix}-skill-{index}") for index in range(1, 4)]
        return {
            "jd_id": jd_id,
            "year": year,
            "raw_job_title": f"{prefix}-role",
            "company": company,
            "standard_job_id": "JOB_OLD" if year == 2022 else "JOB_PENDING",
            "standard_job_name": "existing role" if year == 2022 else "pending role",
            "unique_skill_ids": [item[0] for item in skills],
            "unique_skill_names": [item[1] for item in skills],
            "normalized_skills": [
                {"skill_id": skill_id, "standard_name": name, "evidence": name, "confidence": 0.9}
                for skill_id, name in skills
            ],
            "unique_responsibility_ids": [f"D_{prefix}"],
            "unique_responsibility_names": [f"{prefix}-duty"],
            "normalized_responsibilities": [{
                "responsibility_id": f"D_{prefix}", "standard_name": f"{prefix}-duty",
                "evidence": f"{prefix}-duty", "confidence": 0.9,
            }],
            "unique_scenario_ids": ["SCENE_SYNTHETIC"],
            "normalized_scenarios": [{"scenario_id": "SCENE_SYNTHETIC", "standard_name": "synthetic scenario"}],
            "duplicate_cluster_id": jd_id,
        }

    with tempfile.TemporaryDirectory(prefix="career_starmap_smoke_") as temporary:
        temp = Path(temporary)
        raw_csv = temp / "synthetic_jobs.csv"
        raw_csv.write_text(
            "招聘岗位,企业名称,职位描述,招聘发布年份,招聘发布日期\n"
            "SyntheticRole,SyntheticCompany,Build synthetic systems.,2023,2023-01-02\n",
            encoding="utf-8-sig",
        )
        source_export = temp / "source_contract.jsonl"
        source_report = build_cross_year_smoke_export([str(raw_csv)], 1, source_export)
        assert source_report["rows"] == 1
        assert source_report["external_requests_made"] is False
        source_row = json.loads(source_export.read_text(encoding="utf-8").strip())
        assert source_row["candidate"]["fetch_status"] == "success"
        assert source_row["persisted"]["operation"] == "persisted"

        records = [record(f"H{index}", 2022, "OLD", f"OldCo{index}") for index in range(3)]
        records += [record(f"T{index}", 2023, "NEW", f"NewCo{index}") for index in range(4)]
        discovery_input = temp / "normalized_records.json"
        discovery_input.write_text(json.dumps({"records": records}, ensure_ascii=False), encoding="utf-8")
        discovery_output = temp / "discovery_output"
        config = DiscoveryConfig(
            min_window_jds=1, low_confidence_window_jds=1,
            min_skill_df=1, min_edge_cooccurrence=1,
            min_cluster_support=1, min_candidate_support=2,
            enable_emerging_seed_clusters=False,
        )
        summary = run_pipeline(
            discovery_input, discovery_output, config,
            target_year=2023, discovery_only=True,
        )
        candidates = json.loads((discovery_output / "候选新岗位发现结果表.json").read_text(encoding="utf-8"))
        assert summary["candidate_count"] >= 1
        assert any(row["stable_candidate_id"].startswith("CAND_2023_") for row in candidates)

    print("Career Starmap GitHub smoke: PASS (facts + source contract + synthetic candidate output; no raw data/API)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
