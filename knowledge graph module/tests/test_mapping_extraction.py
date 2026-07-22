import json
import tempfile
import unittest
from pathlib import Path

import main
from data_processing.entity_mapping import EntityMapper, EntityType
from data_processing.relation_extraction import (
    ExtractionPipeline,
    RelationExtractor,
    RelationType,
    Triple,
)


class MappingTests(unittest.TestCase):
    def test_unmatched_entities_are_cached_and_counted_once_in_pending(self):
        mapper = EntityMapper(use_embedding_for=[])

        first = mapper.map_entity("新框架", EntityType.SKILL)
        second = mapper.map_entity("  新框架  ", EntityType.SKILL)

        self.assertEqual(first.standard, "新框架")
        self.assertEqual(second.standard, "新框架")
        stats = mapper.get_stats()
        self.assertEqual(stats["unmatched_occurrences"], 2)
        self.assertEqual(stats["unmapped_count"], 1)
        self.assertIs(type(stats["entity_type_stats"]["skill"]), dict)
        pending = mapper.get_pending_entities()["skill"]
        self.assertEqual(pending[0]["occurrence_count"], 2)

    def test_compound_keywords_are_split_mapped_and_deduplicated(self):
        mapper = EntityMapper(use_embedding_for=[])
        mapped = mapper.map_keywords_batch("深度学习，机器学习/云计算，机器学习")
        self.assertEqual(mapped, ["深度学习", "机器学习", "云计算"])

    def test_unknown_entity_spelling_does_not_depend_on_cache_order(self):
        mapper = EntityMapper(use_embedding_for=[])
        mapper.map_keyword("AI产品")
        self.assertEqual(mapper.map_keyword("ai产品"), "ai产品")


class RelationExtractionTests(unittest.TestCase):
    @staticmethod
    def _record(year=2022):
        return {
            "job_key": "Acme|算法工程师|2022-01-01",
            "job_name": "算法工程师",
            "company_name": "Acme",
            "ai_keywords": ["机器学习", "深度学习"],
            "city": "上海",
            "district": "浦东新区",
            "work_address": "世纪大道100号",
            "edu_require": "本科",
            "exp_require": "3-5年",
            "exp_min_year": "3",
            "skills": ["Python", "CI/CD"],
            "publish_year": year,
            "data_source": "平台2",
        }

    def test_job_key_and_node_compatible_workplace_are_used(self):
        extractor = RelationExtractor(track_entities=False)
        triples = extractor.extract_batch([self._record()])

        self.assertTrue(triples)
        job_key = self._record()["job_key"]
        job_endpoints = [
            endpoint
            for triple in triples
            for endpoint in (triple.head_entity, triple.tail_entity)
            if triple.relation != RelationType.RELEASE_JOB.value
        ]
        self.assertIn(job_key, job_endpoints)
        workplace = next(
            triple.tail_entity
            for triple in triples
            if triple.relation == RelationType.WORK_AT.value
        )
        self.assertEqual(workplace, "上海-浦东新区")
        skill_names = {
            triple.tail_entity
            for triple in triples
            if triple.relation == RelationType.REQUIRES.value
        }
        self.assertIn("CI/CD", skill_names)
        self.assertEqual(extractor.get_entities(), [])

    def test_batch_deduplicates_and_merges_latest_year(self):
        extractor = RelationExtractor(track_entities=False)
        triples = extractor.extract_batch([self._record(2022), self._record(2025)])

        keys = [(t.head_entity, t.relation, t.tail_entity) for t in triples]
        self.assertEqual(len(keys), len(set(keys)))
        release = next(t for t in triples if t.relation == RelationType.RELEASE_JOB.value)
        self.assertEqual(release.properties["publish_year"], 2025)
        self.assertGreater(extractor.get_stats()["duplicate_triples"], 0)

    def test_same_text_across_different_labels_is_not_a_self_loop(self):
        triple = Triple("人工智能", RelationType.RELEVANT_KEYWORD.value, "人工智能")
        self.assertTrue(triple.is_valid())

    def test_pipeline_save_serializes_existing_results_without_reset(self):
        pipeline = ExtractionPipeline()
        expected = pipeline.run([self._record()], output_format="dicts")
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "nested" / "triples.json"
            pipeline.save_to_json(str(output))
            actual = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(actual, expected)
        self.assertTrue(pipeline.extractor.triples)

    def test_main_streams_extraction_checkpoint_and_replay(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "triples.json"
            config = main.BuildConfig(
                output_dir=tmpdir,
                cypher_path=str(Path(tmpdir) / "cypher"),
                triples_path=str(output),
            )
            builder = main.KnowledgeGraphBuilder(config)
            builder.RelationExtractor = RelationExtractor
            builder.Triple = Triple

            replay = builder.step3_relation_extraction([self._record()])
            self.assertNotIsInstance(replay, list)
            triples = list(replay)

        self.assertEqual(len(triples), builder.state.extracted_triples)
        self.assertTrue(all(isinstance(triple, Triple) for triple in triples))


if __name__ == "__main__":
    unittest.main()
