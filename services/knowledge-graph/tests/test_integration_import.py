import unittest

from graph_builder.neo4j_connector import ExecutionResult, QueryType
from integration_import import GraphPayloadImporter


class FakeConnector:
    def __init__(self, *, fail: bool = False):
        self.fail = fail
        self.writes = []

    def execute_write(self, cypher, params=None):
        self.writes.append((cypher, params or {}))
        return ExecutionResult(
            not self.fail,
            QueryType.WRITE,
            error="simulated failure" if self.fail else None,
            affected_count=len((params or {}).get("batch", [])),
        )


class GraphPayloadImporterTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
