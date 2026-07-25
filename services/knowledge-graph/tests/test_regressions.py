import sys
import json
import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main
from data_processing.data_cleaning import CSVDataLoader, CleaningConfig, CleaningStats, DataCleaner
from query.cypher_templates import query_skill_growth_rate
from query.query_service import CONNECTOR_AVAILABLE, TEMPLATES_AVAILABLE, ResultCache


class ProjectRegressionTests(unittest.TestCase):
    def test_package_dependencies_resolve(self):
        self.assertTrue(TEMPLATES_AVAILABLE)
        self.assertTrue(CONNECTOR_AVAILABLE)

    def test_cli_values_reach_build_config(self):
        argv = ["main.py", "--uri", "bolt://db:7687", "--port", "9001", "--output-dir", "/tmp/build"]
        with patch.object(sys, "argv", argv):
            config = main.create_config_from_args(main.parse_args())
        self.assertEqual(config.neo4j_uri, "bolt://db:7687")
        self.assertEqual(config.api_port, 9001)
        self.assertEqual(config.cleaned_data_path, "/tmp/build/cleaned_data.json")

    def test_config_file_is_not_overwritten_by_parser_defaults(self):
        namespace = main.argparse.Namespace(
            config=None, uri=None, username=None, password=None, database=None,
            data_dir=None, output_dir=None, host=None, port=None, workers=None,
            reload=None, clear_db=None, skip_cleaning=None, skip_mapping=None,
            skip_extraction=None, skip_nodes=None, skip_relations=None,
            verbose=None, dry_run=None,
        )
        config = main.create_config_from_args(namespace)
        self.assertEqual(config.api_port, 8000)
        self.assertEqual(config.data_dir, "./data")

    def test_container_environment_seeds_neo4j_config(self):
        namespace = main.argparse.Namespace(
            config=None, uri=None, username=None, password=None, database=None,
            data_dir=None, output_dir=None, host=None, port=None, workers=None,
            reload=None, clear_db=None, skip_cleaning=None, skip_mapping=None,
            skip_extraction=None, skip_nodes=None, skip_relations=None,
            verbose=None, dry_run=None,
        )
        environment = {
            "NEO4J_URI": "bolt://neo4j:7687",
            "NEO4J_USERNAME": "compose-user",
            "NEO4J_PASSWORD": "compose-password",
            "NEO4J_DATABASE": "compose-db",
        }
        with patch.dict(main.os.environ, environment, clear=True):
            config = main.create_config_from_args(namespace)

        self.assertEqual(config.neo4j_uri, "bolt://neo4j:7687")
        self.assertEqual(config.neo4j_username, "compose-user")
        self.assertEqual(config.neo4j_password, "compose-password")
        self.assertEqual(config.neo4j_database, "compose-db")

    def test_config_file_output_dir_redirects_derived_artifacts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "build"
            config_path = Path(tmpdir) / "config.json"
            config_path.write_text(
                json.dumps({"output_dir": str(output)}), encoding="utf-8"
            )
            namespace = main.argparse.Namespace(config=str(config_path), output_dir=None)
            config = main.create_config_from_args(namespace)

        self.assertEqual(config.cleaned_data_path, str(output / "cleaned_data.json"))
        self.assertEqual(config.mapped_data_path, str(output / "mapped_data.json"))
        self.assertEqual(config.triples_path, str(output / "triples.json"))
        self.assertEqual(config.cypher_path, str(output / "cypher_scripts"))

    def test_config_file_preserves_explicit_artifact_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "build"
            custom = Path(tmpdir) / "checkpoints" / "clean.json"
            config_path = Path(tmpdir) / "config.json"
            config_path.write_text(json.dumps({
                "output_dir": str(output),
                "cleaned_data_path": str(custom),
            }), encoding="utf-8")
            namespace = main.argparse.Namespace(config=str(config_path), output_dir=None)
            config = main.create_config_from_args(namespace)

        self.assertEqual(config.cleaned_data_path, str(custom))
        self.assertEqual(config.triples_path, str(output / "triples.json"))

    def test_invalid_json_config_values_fail_early(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.json"
            config_path.write_text(
                json.dumps({"api_port": 70000, "processing_batch_size": 0}),
                encoding="utf-8",
            )
            namespace = main.argparse.Namespace(config=str(config_path), output_dir=None)
            with self.assertRaises(ValueError):
                main.create_config_from_args(namespace)

    def test_build_state_creates_parent_directory(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "nested" / "state.json"
            main.BuildState(total_records=3).save(str(state_path))
            self.assertEqual(
                main.BuildState.load(str(state_path)).total_records,
                3,
            )

    def test_failed_state_write_preserves_previous_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "state.json"
            main.BuildState(total_records=7).save(str(state_path))
            with patch.object(main.json, "dump", side_effect=RuntimeError("disk")):
                with self.assertRaises(RuntimeError):
                    main.BuildState(total_records=9).save(str(state_path))

            self.assertEqual(main.BuildState.load(str(state_path)).total_records, 7)
            self.assertFalse(Path(f"{state_path}.tmp").exists())

    def test_empty_graph_fails_verification(self):
        class EmptyStats:
            total_nodes = 0
            total_relations = 0
            node_labels = {}
            relation_types = {}

            def to_dict(self):
                return {"total_nodes": 0, "total_relations": 0}

        connector = type("Connector", (), {
            "get_graph_stats": staticmethod(lambda: EmptyStats())
        })()
        builder = main.KnowledgeGraphBuilder(main.BuildConfig())
        builder.connector = connector
        with self.assertRaises(RuntimeError):
            builder.step6_verify()
        self.assertNotIn("verification", builder.state.steps_completed)

    def test_csv_discovery_includes_root_and_nested_files(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            nested = root / "nested"
            nested.mkdir()
            (root / "root.csv").touch()
            (nested / "nested.csv").touch()
            builder = main.KnowledgeGraphBuilder(main.BuildConfig(
                data_dir=tmpdir,
                output_dir=str(root / "output"),
                cypher_path=str(root / "output" / "cypher"),
            ))
            discovered = [path.name for path in builder._source_csv_files()]

        self.assertEqual(discovered, ["nested.csv", "root.csv"])

    def test_builder_initialization_has_no_filesystem_side_effects(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "not-created"
            builder = main.KnowledgeGraphBuilder(main.BuildConfig(
                output_dir=str(output),
                cypher_path=str(output / "cypher"),
            ))
            self.assertIsNotNone(builder)
            self.assertFalse(output.exists())

    def test_raw_build_path_streams_cleaned_records_in_configured_batches(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            source = Path(tmpdir) / "jobs.csv"
            with source.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=["招聘岗位", "企业名称"])
                writer.writeheader()
                writer.writerows([
                    {"招聘岗位": "岗位一", "企业名称": "A"},
                    {"招聘岗位": "岗位二", "企业名称": "B"},
                    {"招聘岗位": "岗位三", "企业名称": "C"},
                    {"招聘岗位": "", "企业名称": "orphan"},
                ])

            builder = main.KnowledgeGraphBuilder(main.BuildConfig(
                output_dir=str(Path(tmpdir) / "output"),
                cypher_path=str(Path(tmpdir) / "output" / "cypher"),
                processing_batch_size=2,
            ))
            builder.CSVDataLoader = CSVDataLoader
            builder.DataCleaner = DataCleaner
            builder.CleaningConfig = CleaningConfig
            batches = []
            builder._process_record_batch = lambda records: batches.append(
                [record["job_name"] for record in records]
            )
            builder._build_from_raw_files([source])

        self.assertEqual(batches, [["岗位一", "岗位二"], ["岗位三"]])
        self.assertEqual(builder.state.total_records, 4)
        self.assertEqual(builder.state.cleaned_records, 3)

    def test_cache_update_does_not_evict_other_key(self):
        cache = ResultCache(max_size=2)
        cache.set("a", {}, 1)
        cache.set("b", {}, 2)
        cache.set("a", {}, 3)
        self.assertEqual(cache.get("a", {}), 3)
        self.assertEqual(cache.get("b", {}), 2)

    def test_growth_query_defines_previous_value(self):
        cypher = query_skill_growth_rate()
        self.assertIn("points[i - 1].demand", cypher)
        self.assertNotIn("prev_demand", cypher)

    def test_server_receives_effective_database_config(self):
        config = main.BuildConfig(
            neo4j_uri="bolt://db:7687", neo4j_username="tester",
            neo4j_password="secret", neo4j_database="jobs",
        )
        builder = main.KnowledgeGraphBuilder(config)
        fake_uvicorn = type("Uvicorn", (), {"run": staticmethod(lambda *args, **kwargs: None)})
        with patch.dict(sys.modules, {"uvicorn": fake_uvicorn}), patch.dict(main.os.environ, {}, clear=True):
            builder.run_serve()
            self.assertEqual(main.os.environ["NEO4J_PASSWORD"], "secret")
            self.assertEqual(main.os.environ["NEO4J_DATABASE"], "jobs")

    def test_chinese_source_headers_are_canonicalized(self):
        row = CSVDataLoader.normalize_row({"\ufeff人工智能关键词": "AI", "企业名称": "A", "招聘岗位": "B"})
        self.assertEqual(row, {"ai_keyword": "AI", "company_name": "A", "job_name": "B"})
        cleaned = DataCleaner().clean_batch([row])
        self.assertEqual(cleaned[0]["job_name"], "B")

    def test_cleaning_stats_serializes_defaultdict(self):
        stats = CleaningStats()
        stats.field_stats["city"]["missing"] = 2
        self.assertEqual(stats.to_dict()["field_stats"], {"city": {"missing": 2}})

    def test_skills_are_extracted_from_job_description(self):
        cleaner = DataCleaner(CleaningConfig(extract_skills_from_desc=True))
        cleaned = cleaner.clean_batch([{
            "company_name": "A", "job_name": "Engineer", "publish_date": "2026-01-01",
            "job_desc": "熟悉 Python、PyTorch, MySQL 和 Docker，不要将 JavaScript 识别为 Java。",
        }])
        self.assertEqual(
            cleaned[0]["skills"],
            ["Java", "JavaScript", "Python", "PyTorch", "MySQL", "Docker"],
        )

    def test_same_title_postings_have_distinct_stable_graph_keys(self):
        first = {"company_name": "A", "job_name": "算法工程师", "publish_date": "2026-01-01"}
        second = {"company_name": "B", "job_name": "算法工程师", "publish_date": "2026-01-01"}
        DataCleaner.ensure_job_identity(first)
        original_key = first["job_key"]
        DataCleaner.ensure_job_identity(first)
        DataCleaner.ensure_job_identity(second)
        self.assertEqual(first["job_key"], original_key)
        self.assertNotEqual(first["job_key"], second["job_key"])
        self.assertTrue(first["job_key"].startswith("算法工程师::J"))

    def test_streaming_old_checkpoint_backfills_job_identity(self):
        rows = [
            {"company_name": "A", "job_name": "算法工程师", "publish_date": "2026-01-01"},
            {"company_name": "B", "job_name": "算法工程师", "publish_date": "2026-01-01"},
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            artifact = Path(tmpdir) / "cleaned.json"
            artifact.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
            builder = main.KnowledgeGraphBuilder(
                main.BuildConfig(output_dir=tmpdir, processing_batch_size=1)
            )
            builder.DataCleaner = DataCleaner
            processed = []
            builder._process_record_batch = lambda batch: processed.extend(batch)
            builder._build_from_cleaned_stream(str(artifact))

        self.assertEqual(len(processed), 2)
        self.assertTrue(all(row.get("job_id") and row.get("job_key") for row in processed))
        self.assertNotEqual(processed[0]["job_key"], processed[1]["job_key"])


if __name__ == "__main__":
    unittest.main()
