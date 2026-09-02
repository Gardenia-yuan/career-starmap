import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from data_processing.data_cleaning import (
    MAX_ERROR_RECORDS,
    CSVDataLoader,
    DataCleaner,
)
from data_processing.entity_mapping import EmbeddingMatcher, EntityMapper, EntityType
from data_processing.relation_extraction import (
    CypherGenerator,
    EntityNode,
    EntityType as ExtractionEntityType,
)
from graph_builder.build_nodes import EntityDataConverter
from graph_builder.neo4j_connector import (
    ExecutionResult,
    Neo4jConnector,
    QueryBuilder,
    QueryType,
)
from schema.schema_definition import DataValidator, RecruitmentKnowledgeGraphSchema
from utils.config import Config


class CleaningPipelineAuditTests(unittest.TestCase):
    def test_impossible_calendar_dates_are_rejected(self):
        self.assertIsNone(DataCleaner.normalize_date("2026-02-31"))
        self.assertFalse(DataValidator.validate_date("2026-02-31", "date")[0])
        self.assertEqual(DataCleaner.normalize_date("2024-02-29"), "2024-02-29")

    def test_streaming_cleaner_drops_blank_jobs_and_preserves_dedup_state(self):
        rows = [
            {"company_name": "orphan"},
            {"company_name": "A", "job_name": "Engineer", "publish_date": "2026-01-01"},
            {"company_name": "A", "job_name": "Engineer", "publish_date": "2026-01-01"},
        ]
        cleaner = DataCleaner()
        cleaned = list(cleaner.iter_clean(iter(rows)))

        self.assertEqual(len(cleaned), 1)
        self.assertEqual(cleaner.stats.total_records, 3)
        self.assertEqual(cleaner.stats.duplicate_removed, 1)
        self.assertEqual(cleaner.stats.error_count, 1)

    def test_skill_tokenization_preserves_multiword_and_slash_names(self):
        cleaner = DataCleaner()
        self.assertEqual(
            cleaner.clean_skills("Spring AI, SQL Server, CI/CD, Python/Java"),
            ["Java", "Python", "Spring-AI", "CI/CD", "SQL Server"],
        )

    def test_salary_units_and_nonfinite_numbers_are_handled(self):
        self.assertEqual(DataCleaner.parse_salary("15.5K/月"), 15500)
        self.assertEqual(DataCleaner.parse_salary("1.8万元"), 18000)
        self.assertIsNone(DataCleaner.parse_salary(float("nan")))
        self.assertIsNone(DataCleaner.parse_salary("-1k"))

    def test_cleaning_error_previews_are_bounded(self):
        cleaner = DataCleaner()
        list(cleaner.iter_clean({"company_name": str(i)} for i in range(MAX_ERROR_RECORDS + 3)))
        self.assertEqual(cleaner.stats.error_count, MAX_ERROR_RECORDS + 3)
        self.assertEqual(len(cleaner.stats.error_records), MAX_ERROR_RECORDS)

    def test_streaming_csv_detects_fallback_encoding_and_ignores_surplus_columns(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "jobs.csv"
            path.write_bytes(
                "招聘岗位,企业名称,\n工程师,甲公司,surplus\n".encode("gb18030")
            )
            rows = list(CSVDataLoader.iter_csv(str(path)))

        self.assertEqual(rows, [{"job_name": "工程师", "company_name": "甲公司"}])

    def test_json_writer_creates_parent_and_replaces_atomically(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "nested" / "clean.json"
            CSVDataLoader.save_to_json([{"job_name": "Engineer"}], str(path))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))[0]["job_name"], "Engineer")
            self.assertFalse(Path(f"{path}.tmp").exists())


class MappingAndGraphAuditTests(unittest.TestCase):
    def test_embedding_fallback_has_no_optional_runtime_dependency(self):
        real_import = __import__

        def block_optional(name, globals=None, locals=None, fromlist=(), level=0):
            if name.split(".", 1)[0] in {"numpy", "sentence_transformers"}:
                raise ImportError(f"blocked optional dependency: {name}")
            return real_import(name, globals, locals, fromlist, level)

        with patch("builtins.__import__", side_effect=block_optional):
            matcher = EmbeddingMatcher(threshold=0.75)
            vector = matcher._fallback_embedding("CustomFramework")
            best, score = matcher.find_best_match(
                "CustomFramework", ["AnotherFramework", "CustomFramework"]
            )

        self.assertEqual(len(vector), 128)
        self.assertAlmostEqual(sum(value * value for value in vector), 1.0)
        self.assertEqual(best, "CustomFramework")
        self.assertAlmostEqual(score, 1.0)
        self.assertEqual(matcher.cosine_similarity([1.0], [1.0, 2.0]), 0.0)
        self.assertEqual(matcher.cosine_similarity([float("nan")], [1.0]), 0.0)

    def test_incremental_knowledge_update_invalidates_mapping_decisions(self):
        mapper = EntityMapper(use_embedding_for=[])
        self.assertEqual(mapper.map_skill("BrandNewAlias"), "BrandNewAlias")
        mapper.add_to_knowledge_base(EntityType.SKILL, "Known Skill", "BrandNewAlias")

        self.assertEqual(mapper.map_skill("BrandNewAlias"), "Known Skill")
        self.assertEqual(mapper.get_pending_entities().get("skill"), [])

    def test_converter_maps_locations_and_keeps_later_richer_metadata(self):
        mapped = EntityDataConverter.from_mapping_results([
            {"entity_type": "location", "standard": "上海"}
        ])
        self.assertEqual(mapped["WorkPlace"][0]["name"], "上海")

        entities = EntityDataConverter.from_cleaned_records([
            {"job_name": "A", "company_name": "Acme", "company_location": ""},
            {"job_name": "B", "company_name": "Acme", "company_location": "上海"},
        ])
        self.assertEqual(entities["Company"], [{"name": "Acme", "company_location": "上海"}])

    def test_node_cypher_merges_only_on_stable_name(self):
        node = EntityNode(
            "J1", ExtractionEntityType.JOB, "Engineer", {"publish_year": 2026}
        )
        cypher = CypherGenerator.generate_node_cypher(node)
        self.assertIn("MERGE (n:Job {name: 'Engineer'})", cypher)
        self.assertIn("SET n.publish_year = 2026", cypher)
        self.assertNotIn("{name: 'Engineer', publish_year", cypher)

        connector_cypher, _ = QueryBuilder.build_create_node(
            "Job", {"name": "Engineer", "publish_year": 2026}
        )
        self.assertIn("MERGE (n:`Job` {`name`: $match_0})", connector_cypher)
        self.assertIn("SET n.`publish_year` = $set_0", connector_cypher)


class SchemaAndConfigAuditTests(unittest.TestCase):
    def test_connector_creates_integration_key_constraints_for_graph_payload_labels(self):
        connector = object.__new__(Neo4jConnector)
        calls = []

        def ensure(label, property_name="name"):
            calls.append((label, property_name))
            return ExecutionResult(True, QueryType.SCHEMA)

        connector.ensure_unique_constraint = ensure

        result = connector.create_constraints()

        self.assertTrue(result.success)
        for label in (
            "Job", "Skill", "Domain", "Tool", "Framework",
            "Responsibility", "Scenario", "DataSource", "Evidence", "JobPosting",
        ):
            self.assertIn((label, "integration_key"), calls)
        self.assertNotIn(("JobPosting", "name"), calls)
        self.assertNotIn(("Responsibility", "name"), calls)

    def test_schema_matches_runtime_relationship_contract(self):
        schema = RecruitmentKnowledgeGraphSchema()
        self.assertTrue(
            {
                "Domain", "Job", "Skill", "Tool", "Framework",
                "Responsibility", "Scenario", "DataSource",
            }.issubset(schema.get_entity_types())
        )
        self.assertTrue(
            {
                "RELEVANT_KEYWORD", "RELEASE_JOB", "WORK_AT",
                "NEED_EDUCATION", "NEED_EXPERIENCE", "REQUIRES",
                "BELONGS_TO", "USES_TOOL", "USES_FRAMEWORK",
                "HAS_RESPONSIBILITY", "APPLIES_IN", "FROM_SOURCE",
            }.issubset(schema.get_relation_types())
        )
        self.assertEqual(schema.get_relation_pair("RELEVANT_KEYWORD"), ("Job", "Keyword"))
        self.assertEqual(schema.get_relation_pair("USES_FRAMEWORK"), ("Job", "Framework"))
        self.assertEqual(schema.get_relation_pair("FROM_SOURCE"), ("Job", "DataSource"))
        self.assertIn(
            "min_exp_year", schema.get_relation_definition("NEED_EXPERIENCE")["properties"]
        )

        valid, errors = schema.validate_entity_data(
            "Framework", {"integration_key": "framework:pytorch", "name": "PyTorch"}
        )
        self.assertTrue(valid, errors)

    def test_relation_required_properties_are_checked_for_empty_dict(self):
        schema = RecruitmentKnowledgeGraphSchema()
        schema.schema["relations"]["RELEASE_JOB"]["properties"]["publish_year"]["required"] = True
        valid, errors = schema.validate_relation_data(
            "RELEASE_JOB", "Company", "Job", {}
        )
        self.assertFalse(valid)
        self.assertTrue(any("publish_year" in error for error in errors))

    def test_json_config_applies_top_level_scalars_and_creates_export_parent(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            source = Path(tmpdir) / "config.json"
            source.write_text(json.dumps({"data_year_start": 2023}), encoding="utf-8")
            config = Config.from_json(str(source))
            target = Path(tmpdir) / "nested" / "export.json"
            config.to_json(str(target))
            self.assertTrue(target.exists())

        self.assertEqual(config.data_year_start, 2023)


if __name__ == "__main__":
    unittest.main()
