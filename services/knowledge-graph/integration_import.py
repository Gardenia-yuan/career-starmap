"""Import the repository-level graph payload without changing KG core algorithms."""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping

from graph_builder.neo4j_connector import Neo4jConnector


ALLOWED_LABELS = {
    "Domain",
    "Position",
    "JobPosting",
    "Job",
    "Company",
    "Skill",
    "Tool",
    "Framework",
    "Responsibility",
    "Scenario",
    "Evidence",
    "DataSource",
}
ALLOWED_RELATIONSHIPS = {
    "BELONGS_TO",
    "INSTANCE_OF",
    "SUPPORTED_BY",
    "REQUIRES",
    "USES_TOOL",
    "USES_FRAMEWORK",
    "FROM_SOURCE",
    "BONUS_SKILL",
    "CANDIDATE_REQUIRES",
    "CANDIDATE_USES_TOOL",
    "CANDIDATE_USES_FRAMEWORK",
    "CANDIDATE_BONUS_SKILL",
    "HAS_RESPONSIBILITY",
    "CANDIDATE_HAS_RESPONSIBILITY",
    "APPLIES_IN",
    "CANDIDATE_APPLIES_IN",
    "ABILITY_ADDED",
    "ABILITY_ENHANCED",
    "ABILITY_WEAKENED",
    "ABILITY_REMOVED",
    "ABILITY_STABLE",
    "CANDIDATE_ABILITY_ADDED",
    "CANDIDATE_ABILITY_ENHANCED",
    "CANDIDATE_ABILITY_WEAKENED",
    "CANDIDATE_ABILITY_REMOVED",
    "CANDIDATE_ABILITY_STABLE",
}
IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def _identifier(value: Any, *, allowed: set[str], kind: str) -> str:
    text = str(value or "")
    if text not in allowed or not IDENTIFIER.fullmatch(text):
        raise ValueError(f"unsupported {kind}: {text}")
    return text


def _property(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, list) and all(
        item is None or isinstance(item, (str, int, float, bool)) for item in value
    ):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class GraphPayloadImporter:
    def __init__(self, connector: Any) -> None:
        self.connector = connector

    def import_payload(self, payload: Mapping[str, Any]) -> dict[str, int]:
        if str(payload.get("schema_version")) != "1.0":
            raise ValueError("graph payload schema_version must be 1.0")
        nodes_by_label: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for node in payload.get("nodes") or []:
            label = _identifier(node.get("label"), allowed=ALLOWED_LABELS, kind="label")
            key = str(node.get("key") or "").strip()
            if not key:
                raise ValueError("graph node key must not be empty")
            properties = {
                str(name): _property(value)
                for name, value in (node.get("properties") or {}).items()
                if value is not None
            }
            properties["integration_key"] = key
            nodes_by_label[label].append({"key": key, "properties": properties})

        node_count = 0
        for label, rows in nodes_by_label.items():
            cypher = (
                f"UNWIND $batch AS row\n"
                f"MERGE (n:`{label}` {{integration_key: row.key}})\n"
                "SET n += row.properties\n"
                "RETURN count(n) AS processed"
            )
            result = self.connector.execute_write(cypher, {"batch": rows})
            if not result.success:
                raise RuntimeError(result.error or f"failed importing {label} nodes")
            if int(result.affected_count) != len(rows):
                raise RuntimeError(
                    f"incomplete {label} node import: expected={len(rows)} "
                    f"processed={result.affected_count}"
                )
            node_count += len(rows)

        relations_by_type: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
        for relation in payload.get("relationships") or []:
            relation_type = _identifier(
                relation.get("type"), allowed=ALLOWED_RELATIONSHIPS, kind="relationship"
            )
            source = relation.get("from") or {}
            target = relation.get("to") or {}
            source_label = _identifier(
                source.get("label"), allowed=ALLOWED_LABELS, kind="source label"
            )
            target_label = _identifier(
                target.get("label"), allowed=ALLOWED_LABELS, kind="target label"
            )
            source_key = str(source.get("key") or "").strip()
            target_key = str(target.get("key") or "").strip()
            if not source_key or not target_key:
                raise ValueError("relationship endpoints must have non-empty keys")
            properties = {
                str(name): _property(value)
                for name, value in (relation.get("properties") or {}).items()
                if value is not None
            }
            relations_by_type[(source_label, relation_type, target_label)].append(
                {"source_key": source_key, "target_key": target_key, "properties": properties}
            )

        relationship_count = 0
        for (source_label, relation_type, target_label), rows in relations_by_type.items():
            cypher = (
                "UNWIND $batch AS row\n"
                f"MATCH (source:`{source_label}` {{integration_key: row.source_key}})\n"
                f"MATCH (target:`{target_label}` {{integration_key: row.target_key}})\n"
                f"MERGE (source)-[relation:`{relation_type}`]->(target)\n"
                "SET relation += row.properties\n"
                "RETURN count(relation) AS processed"
            )
            result = self.connector.execute_write(cypher, {"batch": rows})
            if not result.success:
                raise RuntimeError(result.error or f"failed importing {relation_type}")
            if int(result.affected_count) != len(rows):
                raise RuntimeError(
                    f"incomplete {relation_type} relationship import: expected={len(rows)} "
                    f"processed={result.affected_count}"
                )
            relationship_count += len(rows)
        return {"nodes": node_count, "relationships": relationship_count}


class GraphExplorer:
    """Bounded read-only queries for the interactive graph canvas."""

    GRAPH_LABELS = tuple(sorted(ALLOWED_LABELS))

    def __init__(self, connector: Any) -> None:
        self.connector = connector

    @staticmethod
    def _key(variable: str) -> str:
        return (
            f"coalesce({variable}.integration_key, {variable}.job_id, "
            f"{variable}.skill_id, {variable}.name, {variable}.title)"
        )

    @staticmethod
    def _records(result: Any) -> list[dict[str, Any]]:
        if not result.success:
            raise RuntimeError(result.error or "graph query failed")
        return [dict(record) for record in (result.records or [])]

    def search(self, query: str, *, limit: int = 20) -> list[dict[str, Any]]:
        normalized = str(query or "").strip().casefold()
        if not normalized:
            raise ValueError("query must not be empty")
        if not 1 <= int(limit) <= 50:
            raise ValueError("limit must be between 1 and 50")
        node_key = self._key("n")
        cypher = (
            "MATCH (n)\n"
            "WHERE (n:Job OR n:Position OR n:Domain OR n:Skill OR n:Tool "
            "OR n:Framework OR n:Responsibility OR n:Scenario OR n:DataSource)\n"
            "AND toLower(coalesce(n.name, n.title, '')) CONTAINS $query\n"
            "RETURN {"
            f"label: head(labels(n)), key: {node_key}, properties: properties(n)"
            "} AS node\n"
            "ORDER BY CASE WHEN toLower(coalesce(n.name, n.title, '')) = $query "
            "THEN 0 ELSE 1 END, coalesce(n.name, n.title, '')\n"
            "LIMIT $limit"
        )
        records = self._records(
            self.connector.execute_read(cypher, {"query": normalized, "limit": int(limit)})
        )
        return [record["node"] for record in records if isinstance(record.get("node"), Mapping)]

    def explore(self, *, depth: int = 2, max_nodes: int = 80) -> dict[str, Any]:
        if depth not in {1, 2}:
            raise ValueError("depth must be 1 or 2")
        if not 2 <= int(max_nodes) <= 200:
            raise ValueError("max_nodes must be between 2 and 200")
        focus_key = self._key("focus")
        node_key = self._key("node")
        source_key = self._key("startNode(relation)")
        target_key = self._key("endNode(relation)")
        cypher = (
            "MATCH (focus)\n"
            "WHERE focus:Job OR focus:Position\n"
            "WITH focus ORDER BY COUNT { (focus)--() } DESC, "
            "coalesce(focus.name, focus.title, '') LIMIT 1\n"
            f"OPTIONAL MATCH path=(focus)-[*1..{depth}]-(neighbor)\n"
            "WITH focus, path LIMIT $max_nodes\n"
            f"RETURN {focus_key} AS focus_node_key, "
            "[node IN CASE WHEN path IS NULL THEN [focus] ELSE nodes(path) END | {"
            f"label: head(labels(node)), key: {node_key}, properties: properties(node)"
            "}] AS nodes, "
            "[relation IN CASE WHEN path IS NULL THEN [] ELSE relationships(path) END | {"
            "type: type(relation), "
            f"from: {{label: head(labels(startNode(relation))), key: {source_key}}}, "
            f"to: {{label: head(labels(endNode(relation))), key: {target_key}}}, "
            "properties: properties(relation)"
            "}] AS relationships"
        )
        records = self._records(
            self.connector.execute_read(cypher, {"max_nodes": int(max_nodes)})
        )
        payload = self._merge_records(records)
        payload["focus_node_key"] = next(
            (str(record.get("focus_node_key")) for record in records if record.get("focus_node_key")),
            None,
        )
        payload["depth"] = depth
        return payload

    @staticmethod
    def _merge_records(records: list[dict[str, Any]]) -> dict[str, Any]:
        nodes: dict[str, dict[str, Any]] = {}
        relationships: dict[tuple[str, str, str], dict[str, Any]] = {}
        for record in records:
            for node in record.get("nodes") or []:
                key = str(node.get("key") or "")
                if key:
                    nodes[key] = dict(node)
            for relation in record.get("relationships") or []:
                source = str((relation.get("from") or {}).get("key") or "")
                target = str((relation.get("to") or {}).get("key") or "")
                relation_type = str(relation.get("type") or "")
                if source and target and relation_type:
                    relationships[(source, relation_type, target)] = dict(relation)
        return {
            "schema_version": "1.0",
            "nodes": list(nodes.values()),
            "relationships": list(relationships.values()),
        }

    def neighbors(
        self,
        node_key: str,
        *,
        depth: int = 1,
        max_nodes: int = 80,
    ) -> dict[str, Any]:
        if depth not in {1, 2}:
            raise ValueError("depth must be 1 or 2")
        if not 2 <= int(max_nodes) <= 200:
            raise ValueError("max_nodes must be between 2 and 200")
        focus_key = self._key("focus")
        item_key = self._key("node")
        source_key = self._key("startNode(relation)")
        target_key = self._key("endNode(relation)")
        cypher = (
            "MATCH (focus)\n"
            f"WHERE {focus_key} = $node_key\n"
            f"OPTIONAL MATCH path=(focus)-[*1..{depth}]-(neighbor)\n"
            "WITH focus, path LIMIT $max_nodes\n"
            "RETURN "
            "[node IN CASE WHEN path IS NULL THEN [focus] ELSE nodes(path) END | {"
            f"label: head(labels(node)), key: {item_key}, properties: properties(node)"
            "}] AS nodes, "
            "[relation IN CASE WHEN path IS NULL THEN [] ELSE relationships(path) END | {"
            "type: type(relation), "
            f"from: {{label: head(labels(startNode(relation))), key: {source_key}}}, "
            f"to: {{label: head(labels(endNode(relation))), key: {target_key}}}, "
            "properties: properties(relation)"
            "}] AS relationships"
        )
        records = self._records(
            self.connector.execute_read(
                cypher,
                {"node_key": str(node_key), "max_nodes": int(max_nodes)},
            )
        )
        return self._merge_records(records)

    def paths(
        self,
        start_key: str,
        end_key: str,
        *,
        limit: int = 3,
    ) -> dict[str, Any]:
        if not 1 <= int(limit) <= 5:
            raise ValueError("limit must be between 1 and 5")
        start_key_expression = self._key("start")
        end_key_expression = self._key("end")
        node_key = self._key("node")
        source_key = self._key("startNode(relation)")
        target_key = self._key("endNode(relation)")
        cypher = (
            "MATCH (start), (end)\n"
            f"WHERE {start_key_expression} = $start_key AND {end_key_expression} = $end_key\n"
            "MATCH path = allShortestPaths((start)-[*..8]-(end))\n"
            "WITH path LIMIT $limit\n"
            "RETURN [node IN nodes(path) | {"
            f"label: head(labels(node)), key: {node_key}, properties: properties(node)"
            "}] AS nodes, [relation IN relationships(path) | {"
            "type: type(relation), "
            f"from: {{label: head(labels(startNode(relation))), key: {source_key}}}, "
            f"to: {{label: head(labels(endNode(relation))), key: {target_key}}}, "
            "properties: properties(relation)"
            "}] AS relationships"
        )
        records = self._records(
            self.connector.execute_read(
                cypher,
                {"start_key": str(start_key), "end_key": str(end_key), "limit": int(limit)},
            )
        )
        payload = self._merge_records(records)
        payload["path_count"] = len(records)
        return payload


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payload", type=Path)
    parser.add_argument("--uri", default="bolt://localhost:7687")
    parser.add_argument("--username", default="neo4j")
    parser.add_argument("--password", required=True)
    parser.add_argument("--database", default="neo4j")
    args = parser.parse_args()
    payload = json.loads(args.payload.read_text(encoding="utf-8"))
    connector = Neo4jConnector(
        uri=args.uri,
        username=args.username,
        password=args.password,
        database=args.database,
    )
    if not connector.connect():
        raise SystemExit("Neo4j connection failed")
    try:
        result = GraphPayloadImporter(connector).import_payload(payload)
    finally:
        connector.disconnect()
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
