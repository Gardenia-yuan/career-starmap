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
    "Position",
    "JobPosting",
    "Job",
    "Company",
    "Skill",
    "Responsibility",
    "Scenario",
    "Evidence",
}
ALLOWED_RELATIONSHIPS = {
    "INSTANCE_OF",
    "SUPPORTED_BY",
    "REQUIRES",
    "BONUS_SKILL",
    "CANDIDATE_REQUIRES",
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
