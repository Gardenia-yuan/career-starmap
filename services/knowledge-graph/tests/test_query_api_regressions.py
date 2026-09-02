import inspect
import re
import time
import unittest
from types import SimpleNamespace

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from api import app as api_module
from query.cypher_templates import (
    QUERY_TEMPLATES,
    query_full_text_search,
    query_new_skills_by_year,
    query_salary_by_job,
)
from query.query_service import QueryExecutionError, QueryService


class RecordingConnector:
    def __init__(self, *, success=True, records=None, error=None, connected=True):
        self.success = success
        self.records = records or []
        self.error = error
        self.connected = connected
        self.calls = []

    def execute_read(self, cypher, params):
        self.calls.append((cypher, params))
        return SimpleNamespace(
            success=self.success,
            records=self.records,
            error=self.error,
        )

    def is_connected(self):
        return self.connected

    def connect(self):
        return self.connected

    def disconnect(self):
        self.connected = False


class QueryAndApiRegressionTests(unittest.TestCase):
    def test_optional_filters_are_forwarded_to_cypher(self):
        connector = RecordingConnector()
        service = QueryService(connector, enable_cache=False)

        service.get_jobs_by_skill("Python", year=2025, limit=7)
        cypher, params = connector.calls[-1]
        self.assertIn("$year IS NULL", cypher)
        self.assertEqual(params, {"skill_name": "Python", "year": 2025, "limit": 7})

        service.get_jobs_by_experience(2, max_exp=None, limit=8)
        cypher, params = connector.calls[-1]
        self.assertIn("$max_exp IS NULL", cypher)
        self.assertIsNone(params["max_exp"])

    def test_job_queries_use_public_title_with_legacy_fallback(self):
        cypher = query_salary_by_job()
        self.assertIn("j.title = $job_name OR j.name = $job_name", cypher)
        self.assertIn("count(j) AS posting_count", cypher)
        self.assertIn("avg(", cypher)

    def test_new_skill_query_uses_optional_history_match(self):
        self.assertIn("OPTIONAL MATCH (prev_j:Job)", query_new_skills_by_year())

    def test_search_has_one_global_limit_and_returns_all_job_skills(self):
        cypher = query_full_text_search()
        self.assertNotIn("UNION", cypher)
        self.assertEqual(cypher.count("LIMIT $limit"), 1)
        self.assertIn("matched_skill", cypher)
        self.assertIn("collect(DISTINCT s.name)", cypher)

    def test_strict_query_service_raises_instead_of_returning_false_success(self):
        connector = RecordingConnector(success=False, error="bad query")
        service = QueryService(
            connector,
            enable_cache=False,
            raise_on_error=True,
        )
        with self.assertRaises(QueryExecutionError):
            service.get_skill_trend("Python")

    def test_request_models_trim_and_deduplicate_names(self):
        request = api_module.SkillCombinationRequest(
            skills=[" Python ", "Python", "SQL"]
        )
        self.assertEqual(request.skills, ["Python", "SQL"])

        with self.assertRaises(ValidationError):
            api_module.SkillCombinationRequest(skills=["x" * 201])

    def test_rate_limiter_uses_a_sliding_window(self):
        limiter = api_module.InMemoryRateLimiter(max_requests=2, window_seconds=10)
        self.assertEqual(limiter.check("client", now=0), (True, 1, 0))
        self.assertEqual(limiter.check("client", now=1), (True, 0, 0))
        allowed, remaining, retry_after = limiter.check("client", now=2)
        self.assertFalse(allowed)
        self.assertEqual(remaining, 0)
        self.assertEqual(retry_after, 8)
        self.assertEqual(limiter.check("client", now=11), (True, 1, 0))

    def test_rate_limiter_removes_stale_client_keys(self):
        limiter = api_module.InMemoryRateLimiter(max_requests=2, window_seconds=10)
        limiter.check("stale", now=0)
        limiter.check("active", now=9)

        limiter.check("new", now=11)

        self.assertNotIn("stale", limiter._requests)
        self.assertIn("active", limiter._requests)
        self.assertIn("new", limiter._requests)

    def test_route_text_is_trimmed_bounded_and_non_blank(self):
        class SearchService:
            def __init__(self):
                self.terms = []

            def search(self, term, limit):
                self.terms.append((term, limit))
                return []

        service = SearchService()
        original_factory = api_module.get_query_service
        original_rate_limit = api_module.config.RATE_LIMIT_ENABLED
        try:
            api_module.get_query_service = lambda *args, **kwargs: service
            api_module.config.RATE_LIMIT_ENABLED = False
            client = TestClient(api_module.app)

            response = client.get("/search", params={"keyword": "  Python  "})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(service.terms, [("Python", 50)])
            self.assertEqual(response.json()["data"]["keyword"], "Python")

            blank = client.get("/search", params={"keyword": "   "})
            oversized = client.get("/search", params={"keyword": "x" * 201})
            self.assertEqual(blank.status_code, 422)
            self.assertEqual(oversized.status_code, 422)
            self.assertEqual(blank.json()["code"], 422)
        finally:
            api_module.get_query_service = original_factory
            api_module.config.RATE_LIMIT_ENABLED = original_rate_limit

    def test_framework_http_errors_use_the_api_error_shape_and_headers(self):
        original_rate_limit = api_module.config.RATE_LIMIT_ENABLED
        try:
            api_module.config.RATE_LIMIT_ENABLED = False
            client = TestClient(api_module.app)

            missing = client.get("/does-not-exist")
            wrong_method = client.post("/health")

            self.assertEqual(missing.status_code, 404)
            self.assertEqual(missing.json()["code"], 404)
            self.assertEqual(wrong_method.status_code, 405)
            self.assertEqual(wrong_method.json()["code"], 405)
            self.assertEqual(wrong_method.headers["Allow"], "GET")
        finally:
            api_module.config.RATE_LIMIT_ENABLED = original_rate_limit

    def test_integration_graph_payload_import_is_token_guarded(self):
        class Importer:
            def __init__(self, connector):
                self.connector = connector

            def import_payload(self, payload):
                return {
                    "nodes_merged": len(payload["nodes"]),
                    "relationships_merged": len(payload["relationships"]),
                }

        service = SimpleNamespace(
            connector=object(),
            clear_cache=lambda: None,
        )
        payload = {
            "schema_version": "1.0",
            "nodes": [
                {"label": "Position", "key": "position_demo", "properties": {"name": "演示岗位"}},
                {"label": "Skill", "key": "skill_demo", "properties": {"name": "Python"}},
            ],
            "relationships": [
                {
                    "type": "REQUIRES",
                    "from": {"label": "Position", "key": "position_demo"},
                    "to": {"label": "Skill", "key": "skill_demo"},
                    "properties": {"evidence_ids": ["JD_DEMO"]},
                }
            ],
        }
        originals = (
            api_module.get_query_service,
            api_module.GraphPayloadImporter,
            api_module.GRAPH_IMPORT_AVAILABLE,
            api_module.config.GRAPH_IMPORT_TOKEN,
            api_module.config.RATE_LIMIT_ENABLED,
        )
        try:
            api_module.get_query_service = lambda *args, **kwargs: service
            api_module.GraphPayloadImporter = Importer
            api_module.GRAPH_IMPORT_AVAILABLE = True
            api_module.config.GRAPH_IMPORT_TOKEN = "demo-token"
            api_module.config.RATE_LIMIT_ENABLED = False
            client = TestClient(api_module.app)

            rejected = client.post("/integration/graph-payloads", json=payload)
            accepted = client.post(
                "/integration/graph-payloads",
                json=payload,
                headers={"X-Graph-Import-Token": "demo-token"},
            )

            self.assertEqual(rejected.status_code, 401)
            self.assertEqual(accepted.status_code, 201)
            self.assertEqual(accepted.json()["data"]["nodes_merged"], 2)
            self.assertTrue(accepted.json()["data"]["idempotent"])
        finally:
            (
                api_module.get_query_service,
                api_module.GraphPayloadImporter,
                api_module.GRAPH_IMPORT_AVAILABLE,
                api_module.config.GRAPH_IMPORT_TOKEN,
                api_module.config.RATE_LIMIT_ENABLED,
            ) = originals

    def test_graph_exploration_routes_use_bounded_read_only_queries(self):
        class Explorer:
            def __init__(self, connector):
                self.connector = connector

            def search(self, query, limit=20):
                return [{"label": "Job", "key": "job_1", "properties": {"name": query}}]

            def explore(self, depth=2, max_nodes=80):
                return {
                    "schema_version": "1.0",
                    "focus_node_key": "job_1",
                    "nodes": [{"label": "Job", "key": "job_1", "properties": {"name": "RAG工程师"}}],
                    "relationships": [],
                }

            def neighbors(self, node_key, depth=1, max_nodes=80):
                return {
                    "schema_version": "1.0",
                    "nodes": [{"label": "Job", "key": node_key, "properties": {"name": "RAG工程师"}}],
                    "relationships": [],
                }

            def paths(self, start_key, end_key, limit=3):
                return {"schema_version": "1.0", "nodes": [], "relationships": [], "path_count": 0}

        service = SimpleNamespace(connector=object())
        originals = (
            api_module.get_query_service,
            api_module.GraphExplorer,
            api_module.config.RATE_LIMIT_ENABLED,
        )
        try:
            api_module.get_query_service = lambda *args, **kwargs: service
            api_module.GraphExplorer = Explorer
            api_module.config.RATE_LIMIT_ENABLED = False
            client = TestClient(api_module.app)

            explored = client.get("/integration/graph/explore")
            searched = client.get("/integration/graph/search", params={"query": "RAG", "limit": 8})
            neighbors = client.get("/integration/graph/neighbors/job_1", params={"depth": 2})
            paths = client.get(
                "/integration/graph/paths",
                params={"start_key": "job_1", "end_key": "skill_1"},
            )

            self.assertEqual(explored.status_code, 200, explored.text)
            self.assertEqual(explored.json()["data"]["focus_node_key"], "job_1")
            self.assertEqual(searched.status_code, 200, searched.text)
            self.assertEqual(searched.json()["data"][0]["key"], "job_1")
            self.assertEqual(neighbors.status_code, 200, neighbors.text)
            self.assertEqual(neighbors.json()["data"]["focus_node_key"], "job_1")
            self.assertEqual(paths.status_code, 200, paths.text)
            self.assertEqual(paths.json()["data"]["path_count"], 0)
        finally:
            (
                api_module.get_query_service,
                api_module.GraphExplorer,
                api_module.config.RATE_LIMIT_ENABLED,
            ) = originals

    def test_query_routes_are_sync_for_fastapi_threadpool_execution(self):
        self.assertFalse(inspect.iscoroutinefunction(api_module.get_skill_trend))
        self.assertFalse(inspect.iscoroutinefunction(api_module.search))

    def test_registered_template_metadata_matches_cypher_parameters(self):
        for name, template in QUERY_TEMPLATES.items():
            with self.subTest(template=name):
                references = set(re.findall(r"\$([A-Za-z_]\w*)", template.cypher_template))
                self.assertEqual(references, set(template.parameters))

    def test_all_public_query_functions_are_registered(self):
        from query import cypher_templates

        query_functions = {
            name
            for name, value in inspect.getmembers(
                cypher_templates, predicate=inspect.isfunction
            )
            if name.startswith("query_")
        }
        self.assertEqual(query_functions, set(QUERY_TEMPLATES))

    def test_disconnected_query_service_returns_503(self):
        original_service = api_module.query_service
        original_attempt = api_module._last_connection_attempt
        try:
            api_module.query_service = QueryService(
                RecordingConnector(connected=False),
                enable_cache=False,
                raise_on_error=True,
            )
            api_module._last_connection_attempt = time.monotonic()
            with self.assertRaises(HTTPException) as context:
                api_module.get_query_service(require_connection=True)
            self.assertEqual(context.exception.status_code, 503)
        finally:
            api_module.query_service = original_service
            api_module._last_connection_attempt = original_attempt

    def test_dashboard_uses_the_actual_search_parameter(self):
        body = api_module.dashboard().body.decode("utf-8")
        self.assertIn("/search?keyword=", body)
        self.assertNotIn("search_term=", body)


if __name__ == "__main__":
    unittest.main()
