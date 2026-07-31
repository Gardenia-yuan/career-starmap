from pathlib import Path

import yaml


def test_source_catalog_covers_all_categories_and_keeps_restricted_sites_disabled() -> None:
    root = Path(__file__).resolve().parents[2]
    catalog = yaml.safe_load((root / "configs" / "source_catalog.yaml").read_text())
    categories = catalog["categories"]

    assert len(categories) == 15
    assert {category["pipeline_target"] for category in categories} >= {
        "jd_cleaning",
        "taxonomy_reference",
        "trend_analysis",
        "learning_path",
    }
    commercial = next(
        category for category in categories if category["id"] == "commercial_recruitment"
    )
    assert all(source["status"] == "authorization_required" for source in commercial["sources"])
    assert catalog["default_policy"]["enabled"] is False
