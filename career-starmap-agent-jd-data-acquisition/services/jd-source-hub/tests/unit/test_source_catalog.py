from pathlib import Path

import yaml

from scripts.seed_sources import SOURCES


def test_source_catalog_covers_all_categories_and_keeps_restricted_sites_disabled() -> None:
    root = Path(__file__).resolve().parents[2]
    catalog = yaml.safe_load((root / "configs" / "source_catalog.yaml").read_text(encoding="utf-8"))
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
    statuses = {source["name"]: source["status"] for source in commercial["sources"]}
    assert statuses["BOSS直聘"] == "executable_authorized_public_url_required"
    assert all(
        status == "authorization_required"
        for name, status in statuses.items()
        if name not in {"BOSS直聘", "本地上传"}
    )
    assert catalog["default_policy"]["enabled"] is False


def test_all_approved_channels_have_executable_catalog_and_seed_definitions() -> None:
    root = Path(__file__).resolve().parents[2]
    catalog = yaml.safe_load((root / "configs" / "source_catalog.yaml").read_text(encoding="utf-8"))
    text = (root / "configs" / "source_catalog.yaml").read_text(encoding="utf-8")
    for source in ("Greenhouse", "Lever", "Ashby", "BOSS直聘", "GitHub", "arXiv", "OpenAlex"):
        assert source in text

    overseas = next(
        category for category in catalog["categories"] if category["id"] == "overseas_ats"
    )
    statuses = {item["name"]: item["status"] for item in overseas["sources"]}
    assert statuses["Greenhouse"] == "executable"
    assert statuses["Lever"] == "executable"
    assert statuses["Ashby"] == "executable"

    seeded = {item["source_name"]: item for item in SOURCES}
    required = {
        "figure_ai_greenhouse_public": "jd",
        "rivr_lever_public": "jd",
        "ashby_configured_public": "jd",
        "boss_public": "jd",
        "local_upload": "jd",
        "github": "trend_signal",
        "arxiv": "trend_signal",
        "openalex": "trend_signal",
    }
    assert {name: seeded[name]["data_kind"] for name in required} == required
    assert seeded["local_upload"]["enabled"] is True
    assert seeded["boss_public"]["enabled"] is False
    assert "per_page=50" in seeded["openalex"]["base_url"]
    assert all("token" not in str(item.get("config", {})).lower() for item in SOURCES)
