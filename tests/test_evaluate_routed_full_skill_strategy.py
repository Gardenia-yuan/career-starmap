from __future__ import annotations

import unittest

from src.preprocessing.skill_extraction_router import (
    select_flash_task_ids,
)


class RoutedFullSkillStrategyTests(unittest.TestCase):
    def test_flash_selection_obeys_cap_and_priority(self):
        routes = [
            {"run_flash": True, "review_priority": value}
            for value in range(30)
        ] + [
            {"run_flash": False, "review_priority": 100}
            for _ in range(70)
        ]
        tasks = [
            {
                "task_id": f"T{index:03d}",
                "review_priority": route["review_priority"],
                "flash_high_risk": route["run_flash"],
                "flash_exploration_eligible": True,
                "exploration_stratum": f"family-{index % 5}",
            }
            for index, route in enumerate(routes)
        ]
        selected = select_flash_task_ids(
            tasks,
            total_rows=100,
            global_max_rate=0.10,
            high_risk_max_rate=0.08,
        )
        self.assertEqual(len(selected["selected_task_ids"]), 10)
        self.assertEqual(
            selected["selected_high_risk_task_ids"],
            [f"T{index:03d}" for index in range(29, 21, -1)],
        )
        self.assertEqual(
            len(selected["selected_exploration_task_ids"]),
            2,
        )


if __name__ == "__main__":
    unittest.main()
