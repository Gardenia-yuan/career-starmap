import unittest

from data_processing.relation_extraction import Triple as ExtractionTriple
from graph_builder.build_nodes import EntityDataConverter, NodeBuilder, NodeCypherBuilder
from graph_builder.build_relations import RelationBuilder, RelationCypherBuilder
from graph_builder.neo4j_connector import ExecutionResult, Neo4jConnector, QueryBuilder, QueryType


class FakeConnector:
    def __init__(self, *, created_nodes=0, created_relations=0, processed=None):
        self.created_nodes = created_nodes
        self.created_relations = created_relations
        self.processed = processed
        self.writes = []

    def execute(self, cypher, params=None, query_type=None):
        return ExecutionResult(True, query_type or QueryType.SCHEMA)

    def execute_write(self, cypher, params=None):
        params = params or {}
        batch_size = len(params.get("batch", []))
        processed = batch_size if self.processed is None else self.processed
        self.writes.append((cypher, params))
        return ExecutionResult(
            True,
            QueryType.WRITE,
            records=[{"processed": processed}],
            summary={
                "counters": {
                    "nodes_created": self.created_nodes,
                    "relationships_created": self.created_relations,
                }
            },
            affected_count=processed,
        )


class GraphBuilderRegressionTests(unittest.TestCase):
    def test_upstream_extraction_triple_is_accepted(self):
        connector = FakeConnector(created_relations=1)
        stats = RelationBuilder(connector).build_relations(
            [ExtractionTriple("算法工程师", "REQUIRES", "Python")]
        )
        self.assertEqual(stats.total_input_triples, 1)
        self.assertEqual(stats.relations_created, 1)
        self.assertEqual(len(connector.writes), 1)

    def test_single_relation_cypher_has_valid_match_predicates(self):
        cypher, params = RelationCypherBuilder.build_merge_relation_simple(
            "Job", "算法工程师", "Skill", "Python", "REQUIRES"
        )
        self.assertIn("MATCH (h:`Job`) WHERE h.`name` = $head_0", cypher)
        self.assertNotIn("{h.name =", cypher)
        self.assertEqual(params["head_0"], "算法工程师")

    def test_connector_relation_builder_does_not_merge_on_mutable_properties(self):
        cypher, _ = QueryBuilder.build_create_relation(
            "Job", {"name": "A"}, "Skill", {"name": "B"},
            "REQUIRES", {"post_year": 2026},
        )
        self.assertIn("MERGE (h)-[r:`REQUIRES`]->(t)", cypher)
        self.assertIn("SET r.`post_year`", cypher)

    def test_workplace_node_name_matches_relation_extractor(self):
        entities = EntityDataConverter.from_cleaned_records([{
            "job_name": "算法工程师",
            "city": "深圳",
            "district": "南山区",
            "work_address": "科技园",
        }])
        self.assertEqual(
            entities["WorkPlace"][0]["name"], "深圳-南山区"
        )
        self.assertNotIn("work_address", entities["WorkPlace"][0])

    def test_job_node_uses_internal_posting_key_and_keeps_title(self):
        entities = EntityDataConverter.from_cleaned_records([{
            "job_key": "job:abc123",
            "job_name": "算法工程师",
            "publish_year": 2026,
        }])
        job = entities["Job"][0]
        self.assertEqual(job["name"], "job:abc123")
        self.assertEqual(job["job_id"], "job:abc123")
        self.assertEqual(job["title"], "算法工程师")

    def test_node_stats_distinguish_created_and_updated(self):
        connector = FakeConnector(created_nodes=1)
        stats = NodeBuilder(connector).build_and_execute(
            {"Skill": [{"name": "Python"}, {"name": "SQL"}]}, batch_size=10
        )
        self.assertEqual(stats.nodes_created, 1)
        self.assertEqual(stats.nodes_updated, 1)

    def test_reversed_salary_is_repaired_without_losing_job_node(self):
        connector = FakeConnector(created_nodes=1)
        stats = NodeBuilder(connector).build_and_execute({
            "Job": [{"name": "数据工程师", "min_salary": 45000, "max_salary": 9000}]
        })
        self.assertEqual(stats.errors, 0)
        batch = connector.writes[-1][1]["batch"]
        self.assertEqual((batch[0]["min_salary"], batch[0]["max_salary"]), (9000, 45000))

    def test_missing_relation_endpoints_are_reported(self):
        connector = FakeConnector(processed=0)
        stats = RelationBuilder(connector).build_relations([
            ("不存在岗位", "REQUIRES", "Python")
        ])
        self.assertEqual(stats.relations_skipped, 1)
        self.assertEqual(stats.errors, 1)

    def test_schema_query_is_classified_before_create_write(self):
        connector = Neo4jConnector()
        self.assertEqual(
            connector._infer_query_type("CREATE INDEX x IF NOT EXISTS FOR (n:X) ON (n.x)"),
            QueryType.SCHEMA,
        )

    def test_dynamic_identifier_is_escaped(self):
        cypher, _ = NodeCypherBuilder.build_batch_merge_nodes(
            "Skill`) MATCH (x) //", [{"name": "Python"}]
        )
        self.assertIn("`Skill``) MATCH (x) //`", cypher)

    def test_clear_database_deletes_relationships_then_nodes_in_batches(self):
        connector = Neo4jConnector()
        relationship_counts = iter([5, 2, 0])
        node_counts = iter([3, 0])
        calls = []

        def execute_write(cypher, params=None):
            calls.append(cypher)
            counts = relationship_counts if "MATCH ()-[r]" in cypher else node_counts
            return ExecutionResult(
                True,
                QueryType.WRITE,
                records=[{"deleted": next(counts)}],
            )

        connector.execute_write = execute_write
        result = connector.clear_database(confirm=True, batch_size=100)
        self.assertTrue(result.success)
        self.assertEqual(result.affected_count, 10)
        self.assertTrue(all("MATCH ()-[r]" in query for query in calls[:3]))
        self.assertTrue(all("MATCH (n)" in query for query in calls[3:]))


if __name__ == "__main__":
    unittest.main()
