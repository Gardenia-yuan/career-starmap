from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.prepare_lightweight_5000_dataset import EXPECTED_COLUMNS


def _source_row(year: int, index: int) -> dict[str, str]:
    return {
        "人工智能关键词": "人工智能",
        "企业名称": f"测试企业{year}-{index}",
        "招聘岗位": "算法工程师" if index < 3 else "数据工程师",
        "工作城市": "北京",
        "工作区域": "海淀",
        "最低月薪": "10000",
        "最高月薪": "20000",
        "职位描述": f"负责人工智能平台开发，熟练掌握 Python、SQL 和 Git，样本{year}-{index}",
        "学历要求": "本科",
        "要求经验": "3-5年",
        "招聘人数": "1",
        "招聘类别": "人工智能",
        "初级分类": "算法工程师",
        "公司地点": "北京",
        "工作地点": "北京·海淀",
        "招聘发布日期": f"{year}-06-01",
        "招聘结束日期": f"{year}-12-01",
        "招聘发布年份": f"{year}.0" if year == 2025 else str(year),
        "招聘结束年份": str(year),
        "来源": "测试平台",
    }


class PrepareCrossYearLightweightDatasetTests(unittest.TestCase):
    def test_cli_builds_year_balanced_batches_with_unique_candidates(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sources = []
            for year in (2025, 2026):
                path = root / f"{year}.csv"
                with path.open("w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.DictWriter(handle, fieldnames=EXPECTED_COLUMNS)
                    writer.writeheader()
                    writer.writerows(_source_row(year, index) for index in range(4))
                sources.append(path)

            output = root / "output"
            completed = subprocess.run(
                [
                    sys.executable,
                    "scripts/prepare_cross_year_lightweight_dataset.py",
                    "--input-2025",
                    str(sources[0]),
                    "--input-2026",
                    str(sources[1]),
                    "--output",
                    str(output),
                    "--count-per-year",
                    "4",
                    "--batch-size",
                    "4",
                ],
                cwd=Path(__file__).resolve().parents[1],
                capture_output=True,
                text=True,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)

            batches = sorted((output / "closed_loop_batches").glob("batch_*_request.json"))
            self.assertEqual(len(batches), 2)
            identifiers: list[str] = []
            for batch in batches:
                payload = json.loads(batch.read_text(encoding="utf-8"))
                years = [item["publish_time_raw"][:4] for item in payload["candidates"]]
                self.assertEqual(years.count("2025"), 2)
                self.assertEqual(years.count("2026"), 2)
                identifiers.extend(item["source_job_id"] for item in payload["candidates"])
            self.assertEqual(len(identifiers), 8)
            self.assertEqual(len(set(identifiers)), 8)


if __name__ == "__main__":
    unittest.main()
