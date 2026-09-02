import unittest

from graph_builder.neo4j_connector import ExecutionResult, QueryType
from integration_import import GraphExplorer, GraphPayloadImporter


class FakeConnector:
    def __init__(self, *, fail: bool = False, records=None):
        self.fail = fail
        self.records = records or []
        self.writes = []
        self.reads = []

    def execute_write(self, cypher, params=None):
        self.writes.append((cypher, params or {}))
        return ExecutionResult(
            not self.fail,
            QueryType.WRITE,
            error="simulated failure" if self.fail else None,
            affected_count=len((params or {}).get("batch", [])),
        )

    def execute_read(self, cypher, params=None):
        self.reads.append((cypher, params or {}))
        return ExecutionResult(
            not self.fail,
            QueryType.READ,
            records=self.records,
            error="simulated failure" if self.fail else None,
        )


class GraphPayloadImporterTests(unittest.TestCase):
    def test_import_accepts_the_extended_job_ability_schema(self):
        connector = FakeConnector()
        payload = {
            "schema_version": "1.0",
            "nodes": [
                {"label": "Job", "key": "job_1", "properties": {"name": "RAG工程师"}},
                {"label": "Domain", "key": "domain_1", "properties": {"name": "大模型应用"}},
                {"label": "Framework", "key": "framework_1", "properties": {"name": "PyTorch"}},
                {"label": "DataSource", "key": "source_1", "properties": {"name": "公开招聘平台A"}},
            ],
            "relationships": [
                {
                    "type": "BELONGS_TO",
                    "from": {"label": "Job", "key": "job_1"},
                    "to": {"label": "Domain", "key": "domain_1"},
                    "properties": {},
                },
                {
                    "type": "USES_FRAMEWORK",
                    "from": {"label": "Job", "key": "job_1"},
                    "to": {"label": "Framework", "key": "framework_1"},
                    "properties": {"evidence_ids": ["JD_1"]},
                },
                {
                    "type": "FROM_SOURCE",
                    "from": {"label": "Job", "key": "job_1"},
                    "to": {"label": "DataSource", "key": "source_1"},
                    "properties": {"source_url": "https://example.test/jobs/1"},
                },
            ],
        }

        result = GraphPayloadImporter(connector).import_payload(payload)

        self.assertEqual(result, {"nodes": 4, "relationships": 3})
        queries = "\n".join(query for query, _params in connector.writes)
        self.assertIn("`Domain`", queries)
        self.assertIn("`Framework`", queries)
        self.assertIn("`DataSource`", queries)
        self.assertIn("`USES_FRAMEWORK`", queries)
    def test_import_uses_parameterized_batches_and_candidate_edge(self):
        connector = FakeConnector()
        payload = {
            "schema_version": "1.0",
            "nodes": [
                {
                    "label": "Position",
                    "key": "position_1",
                    "properties": {"name": "知识库工程师", "metadata": {"year": 2026}},
                },
                {
                    "label": "Skill",
                    "key": "skill_1",
                    "properties": {"name": "Kubernetes"},
                },
            ],
            "relationships": [
                {
                    "type": "CANDIDATE_REQUIRES",
                    "from": {"label": "Position", "key": "position_1"},
                    "to": {"label": "Skill", "key": "skill_1"},
                    "properties": {"status": "待审核", "evidence_ids": ["jd_1"]},
                }
            ],
        }

        result = GraphPayloadImporter(connector).import_payload(payload)

        self.assertEqual(result, {"nodes": 2, "relationships": 1})
        self.assertEqual(len(connector.writes), 3)
        self.assertTrue(all("$batch" in query for query, _ in connector.writes))
        self.assertIn("CANDIDATE_REQUIRES", connector.writes[-1][0])
        position = connector.writes[0][1]["batch"][0]
        self.assertEqual(position["properties"]["metadata"], '{"year": 2026}')

    def test_dynamic_identifiers_are_rejected_before_query_execution(self):
        connector = FakeConnector()
        with self.assertRaises(ValueError):
            GraphPayloadImporter(connector).import_payload(
                {
                    "schema_version": "1.0",
                    "nodes": [
                        {
                            "label": "Skill`) DETACH DELETE n //",
                            "key": "skill_1",
                            "properties": {},
                        }
                    ],
                }
            )
        self.assertEqual(connector.writes, [])

    def test_connector_failure_is_not_reported_as_success(self):
        connector = FakeConnector(fail=True)
        with self.assertRaisesRegex(RuntimeError, "simulated failure"):
            GraphPayloadImporter(connector).import_payload(
                {
                    "schema_version": "1.0",
                    "nodes": [
                        {"label": "Skill", "key": "skill_1", "properties": {"name": "RAG"}}
                    ],
                }
            )

    def test_zero_matched_relationships_are_reported_as_incomplete(self):
        connector = FakeConnector()
        original = connector.execute_write

        def zero_relationships(cypher, params=None):
            result = original(cypher, params)
            if "MERGE (source)-[relation" in cypher:
                result.affected_count = 0
            return result

        connector.execute_write = zero_relationships
        with self.assertRaisesRegex(RuntimeError, "incomplete REQUIRES"):
            GraphPayloadImporter(connector).import_payload(
                {
                    "schema_version": "1.0",
                    "nodes": [
                        {"label": "Position", "key": "p1", "properties": {}},
                        {"label": "Skill", "key": "s1", "properties": {}},
                    ],
                    "relationships": [
                        {
                            "type": "REQUIRES",
                            "from": {"label": "Position", "key": "p1"},
                            "to": {"label": "Skill", "key": "s1"},
                            "properties": {},
                        }
                    ],
                }
            )


class GraphExplorerTests(unittest.TestCase):
    def test_initial_view_prefers_a_job_focus_and_returns_two_hops(self):
        connector = FakeConnector(
            records=[
                {
                    "focus_node_key": "job_1",
                    "nodes": [{"label": "Job", "key": "job_1", "properties": {"name": "RAG工程师"}}],
                    "relationships": [],
                }
            ]
        )

        payload = GraphExplorer(connector).explore(depth=2, max_nodes=60)

        self.assertEqual(payload["focus_node_key"], "job_1")
        cypher, params = connector.reads[0]
        self.assertIn("focus:Job OR focus:Position", cypher)
        self.assertIn("COUNT { (focus)--() }", cypher)
        self.assertIn("[*1..2]", cypher)
        self.assertEqual(params["max_nodes"], 60)

    def test_search_reads_job_and_legacy_position_without_mutation(self):
        connector = FakeConnector(
            records=[
                {
                    "node": {
                        "label": "Job",
                        "key": "job_1",
                        "properties": {"name": "RAG工程师"},
                    }
                }
            ]
        )

        result = GraphExplorer(connector).search("RAG", limit=8)

        self.assertEqual(result[0]["key"], "job_1")
        cypher, params = connector.reads[0]
        self.assertIn("n:Job OR n:Position", cypher)
        self.assertIn("coalesce(n.integration_key, n.job_id, n.skill_id, n.name, n.title)", cypher)
        self.assertEqual(params, {"query": "rag", "limit": 8})

    def test_neighborhood_merges_paths_into_a_graph_payload(self):
        connector = FakeConnector(
            records=[
                {
                    "nodes": [
                        {"label": "Job", "key": "job_1", "properties": {"name": "RAG工程师"}},
                        {"label": "Skill", "key": "skill_1", "properties": {"name": "Python"}},
                    ],
                    "relationships": [
                        {
                            "type": "REQUIRES",
                            "from": {"label": "Job", "key": "job_1"},
                            "to": {"label": "Skill", "key": "skill_1"},
                            "properties": {"confidence": 0.9},
                        }
                    ],
                }
            ]
        )

        payload = GraphExplorer(connector).neighbors("job_1", depth=2, max_nodes=40)

        self.assertEqual(len(payload["nodes"]), 2)
        self.assertEqual(len(payload["relationships"]), 1)
        cypher, params = connector.reads[0]
        self.assertIn("[*1..2]", cypher)
        self.assertIn(
            "coalesce(focus.integration_key, focus.job_id, focus.skill_id, focus.name, focus.title) = $node_key",
            cypher,
        )
        self.assertEqual(params["node_key"], "job_1")
        self.assertEqual(params["max_nodes"], 40)

    def test_neighborhood_rejects_depth_outside_supported_bound(self):
        with self.assertRaisesRegex(ValueError, "depth"):
            GraphExplorer(FakeConnector()).neighbors("job_1", depth=3)


if __name__ == "__main__":
    unittest.main()
