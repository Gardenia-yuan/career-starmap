from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.prepare_sourcehub_six_year_test_data import (
    build_yearly_records,
    write_bundle,
)


def templates(count: int) -> list[dict]:
    return [
        {
            "company_raw": f"模板公司{index}",
            "title_raw": "AI工程师",
            "location_raw": "北京·海淀",
            "full_text": f"负责 Python 与机器学习平台研发，模板{index}。",
            "publish_time_raw": "2025-03-15",
            "structured_data": {
                "education": "本科",
                "experience": "3-5年",
                "industry": "人工智能",
                "min_salary": "15000",
                "max_salary": "30000",
            },
        }
        for index in range(count)
    ]


class SixYearSourceHubDataTests(unittest.TestCase):
    def test_replaces_non_numeric_salary_values_with_null(self) -> None:
        rows = templates(6)
        rows[0]["structured_data"]["min_salary"] = "面议"
        rows[0]["structured_data"]["max_salary"] = "-"

        records = build_yearly_records(
            rows,
            years=[2021],
            count_per_year=6,
        )[2021]

        invalid_salary_record = next(
            item for item in records if item["企业名称"] == "合成测试·模板公司0"
        )
        self.assertIsNone(invalid_salary_record["最低月薪"])
        self.assertIsNone(invalid_salary_record["最高月薪"])

    def test_builds_exact_balanced_years_with_unique_source_ids(self) -> None:
        records = build_yearly_records(
            templates(12),
            years=range(2021, 2027),
            count_per_year=2,
        )

        self.assertEqual({year: len(items) for year, items in records.items()}, {
            2021: 2,
            2022: 2,
            2023: 2,
            2024: 2,
            2025: 2,
            2026: 2,
        })
        source_ids = {
            item["source_job_id"] for items in records.values() for item in items
        }
        self.assertEqual(len(source_ids), 12)
        for year, items in records.items():
            self.assertTrue(
                all(item["招聘发布年份"] == year for item in items)
            )
            self.assertTrue(
                all(item["招聘发布日期"].startswith(str(year)) for item in items)
            )
            self.assertTrue(
                all(item["数据标记"] == "synthetic_test" for item in items)
            )

    def test_writes_one_sourcehub_jsonl_per_year_and_manifest(self) -> None:
        records = build_yearly_records(
            templates(12),
            years=range(2021, 2027),
            count_per_year=2,
        )
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            manifest = write_bundle(output, records)

            self.assertEqual(manifest["total_count"], 12)
            self.assertEqual(
                manifest["year_distribution"],
                {str(year): 2 for year in range(2021, 2027)},
            )
            for year in range(2021, 2027):
                path = output / f"sourcehub_synthetic_jds_{year}_500.jsonl"
                rows = [json.loads(line) for line in path.read_text().splitlines()]
                self.assertEqual(len(rows), 2)
                self.assertEqual({row["招聘发布年份"] for row in rows}, {year})


if __name__ == "__main__":
    unittest.main()
