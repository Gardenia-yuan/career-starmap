#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读诊断：查看某个技能在历史遮罩技能图中的社区、邻居和过滤原因。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.discovery import new_job_discovery as discovery  # noqa: E402
from src.evaluation.historical_mask_backtest import DEFAULT_INPUT, load_masked_history, record_year  # noqa: E402


def diagnose(input_path: Path, year: int, skill_name: str) -> dict:
    history, _ = load_masked_history(input_path, year)
    target = [record for record in history if record_year(record) == year]
    skill_names, _, _ = discovery.build_vocab(history)
    graph = discovery.build_year_graph(
        target, discovery.idf_weights(history), skill_names, discovery.DiscoveryConfig()
    )
    matching_ids = [skill_id for skill_id, name in skill_names.items() if name.lower() == skill_name.lower()]
    communities = discovery.louvain_local_moving(graph["adjacency"])
    rows = []
    for skill_id in matching_ids:
        community = next((group for group in communities if skill_id in group), set())
        neighbors = sorted(
            graph["adjacency"].get(skill_id, {}).items(), key=lambda item: (-item[1], item[0])
        )
        support = discovery.supporting_records(target, set(community)) if community else []
        rows.append({
            "skill_id": skill_id,
            "skill_name": skill_names.get(skill_id, skill_id),
            "document_frequency": graph["skill_document_frequency"].get(skill_id, 0),
            "community_size": len(community),
            "community_names": [skill_names.get(item, item) for item in sorted(community)],
            "community_support_count": len(support),
            "passes_cluster_size_gate": 3 <= len(community) <= 30,
            "neighbors": [
                {"skill_name": skill_names.get(item, item), "weight": weight}
                for item, weight in neighbors
            ],
        })
    return {
        "year": year,
        "target_jd_count": len(target),
        "skill_query": skill_name,
        "matches": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default=str(DEFAULT_INPUT))
    parser.add_argument("--year", type=int, default=2024)
    parser.add_argument("--skill", default="Agent")
    args = parser.parse_args()
    print(json.dumps(diagnose(Path(args.input), args.year, args.skill), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
