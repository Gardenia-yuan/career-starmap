#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.append(str(ROOT / "src"))

from common.dictionary_paths import (  # noqa: E402
    REGISTRY_PATH,
    dictionary_dir,
    dictionary_paths,
    load_registry,
    resolve_version,
)
from tools.dictionary_maintenance.auto_dictionary_update import DEFAULT_SOURCES  # noqa: E402
from tools.dictionary_maintenance.prepare_2026_full_data import (  # noqa: E402
    DEFAULT_SKILL_DICT as DEFAULT_2026_SKILL,
)
from preprocessing.prepare_cross_year_data import DEFAULT_SKILL_DICT as DEFAULT_CROSS_YEAR_SKILL  # noqa: E402


class DictionaryRegistryTests(unittest.TestCase):
    def test_aliases_keep_production_and_candidate_separate(self) -> None:
        registry = load_registry()
        self.assertEqual(resolve_version("production"), "v3_frozen")
        self.assertEqual(resolve_version("candidate"), "v5.3_candidate")
        self.assertEqual(resolve_version("legacy_candidate"), "v4_pro_candidate")
        self.assertEqual(resolve_version("engineering_main"), "main_pipeline_candidate_v2")
        self.assertNotEqual(resolve_version("production"), resolve_version("engineering_main"))
        self.assertNotIn("latest", registry["aliases"])

    def test_each_registered_version_is_complete_and_hash_verified(self) -> None:
        registry = load_registry()
        self.assertEqual(
            set(registry["versions"]),
            {
                "v0_seed",
                "v1_bootstrap",
                "v2_bootstrap",
                "v3_frozen",
                "v4_candidate",
                "v4_pro_candidate",
                "v5MS",
                "v5.1_candidate",
                "v5.2_candidate",
                "v5.3_candidate",
                "main_pipeline_candidate_v1",
                "main_pipeline_candidate_v2",
            },
        )
        for version in registry["versions"]:
            paths = dictionary_paths(version)
            self.assertEqual(
                set(paths),
                {"position", "skill", "responsibility", "scenario"},
            )
            if registry["versions"][version].get("layout") == "split_components":
                version_root = dictionary_dir(version)
                self.assertTrue(all(path == version_root or version_root in path.parents for path in paths.values()))
            else:
                self.assertEqual({path.parent for path in paths.values()}, {dictionary_dir(version)})

    def test_v5_candidate_lineage_is_complete(self) -> None:
        registry = load_registry()
        versions = registry["versions"]
        self.assertEqual(versions["v5MS"]["parent"], "v4_pro_candidate")
        self.assertEqual(versions["v5.1_candidate"]["parent"], "v5MS")
        self.assertEqual(versions["v5.2_candidate"]["parent"], "v5.1_candidate")
        self.assertEqual(versions["v5.3_candidate"]["parent"], "v5.2_candidate")

    def test_hash_mismatch_is_rejected(self) -> None:
        registry = copy.deepcopy(load_registry())
        registry["versions"]["v3_frozen"]["files"]["skill"]["sha256"] = "0" * 64
        with tempfile.TemporaryDirectory(dir=ROOT) as temp_dir:
            registry_path = Path(temp_dir) / "registry.json"
            registry_path.write_text(
                json.dumps(registry, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "哈希"):
                dictionary_paths("production", registry_path)

    def test_path_outside_project_is_rejected(self) -> None:
        registry = copy.deepcopy(load_registry())
        registry["versions"]["v3_frozen"]["files"]["skill"]["path"] = "../outside.json"
        with tempfile.TemporaryDirectory(dir=ROOT) as temp_dir:
            registry_path = Path(temp_dir) / "registry.json"
            registry_path.write_text(
                json.dumps(registry, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "越出项目根目录"):
                dictionary_paths("production", registry_path)

    def test_formal_preprocessing_defaults_to_production(self) -> None:
        production_skill = dictionary_paths("production")["skill"]
        self.assertEqual(DEFAULT_2026_SKILL, production_skill)
        self.assertEqual(DEFAULT_CROSS_YEAR_SKILL, production_skill)

    def test_auto_update_defaults_only_to_development_partition(self) -> None:
        development = (ROOT / "data" / "evaluation" / "development").resolve()
        self.assertEqual(len(DEFAULT_SOURCES), 2)
        for path in DEFAULT_SOURCES:
            self.assertTrue(path.exists())
            self.assertEqual(path.resolve().parent, development)
            self.assertNotIn("blind", str(path).lower())


if __name__ == "__main__":
    unittest.main()
