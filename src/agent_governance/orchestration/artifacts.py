"""Write a complete opt-in demo package without overwriting prior artifacts."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from ..cli import assert_output_allowed
from ..schemas import DatasetRole
from .schemas import DemoArtifacts, DemoMode, DemoRunManifest


JSONL_FIELDS = {
    "evidence_bundles": "evidence_bundles.jsonl",
    "evidence_scopes": "evidence_scopes.jsonl",
    "claim_evidence_links": "claim_evidence_links.jsonl",
    "agent_outputs": "agent_outputs.jsonl",
    "conflicts": "conflicts.jsonl",
    "governance_decisions": "governance_decisions.jsonl",
    "human_review_queue": "human_review_queue.jsonl",
    "candidate_versions": "candidate_versions.jsonl",
    "agent_trajectories": "agent_trajectories.jsonl",
    "tool_calls": "tool_calls.jsonl",
    "errors": "errors.jsonl",
}

JSON_FIELDS = {
    "evolution_diagnosis": "evolution_diagnosis.json",
    "governance_genome": "governance_genome.json",
    "challenger_config": "challenger_config.json",
    "champion_challenger_diff": "champion_challenger_diff.json",
    "promotion_proposal": "promotion_proposal.json",
    "ablation_report": "ablation_report.json",
}

FORBIDDEN_TRUE_KEYS = {
    "api_called",
    "shadow_executed",
    "formal_publication_allowed",
    "registry_write_allowed",
    "automatic_promotion_allowed",
    "formal_evaluation_claim_allowed",
}


def _assert_safe_payload(value: Any, path: str = "root") -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in FORBIDDEN_TRUE_KEYS and item is True:
                raise ValueError(f"FORBIDDEN_TRUE_FLAG:{path}.{key}")
            _assert_safe_payload(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _assert_safe_payload(item, f"{path}[{index}]")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class DemoArtifactWriter:
    def __init__(self, output_dir: Path) -> None:
        self.output_dir = assert_output_allowed(output_dir, [])

    def write(
        self,
        artifacts: DemoArtifacts,
        workflow_version: str,
        schema_version: str,
        mode: DemoMode,
        dataset_role: DatasetRole,
        bundle_hashes: list[str],
        evidence_scope_hashes: list[str],
    ) -> DemoRunManifest:
        if dataset_role not in {DatasetRole.DEVELOPMENT, DatasetRole.SYNTHETIC}:
            raise ValueError("DEMO_DATASET_ROLE_NOT_ALLOWED")
        if self.output_dir.exists() and any(self.output_dir.iterdir()):
            raise FileExistsError("DEMO_OUTPUT_DIRECTORY_MUST_BE_EMPTY")
        payload = artifacts.model_dump(mode="json")
        _assert_safe_payload(payload)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for field, filename in JSONL_FIELDS.items():
            path = self.output_dir / filename
            with path.open("x", encoding="utf-8", newline="\n") as handle:
                for row in payload[field]:
                    handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
            written.append(path)
        for field, filename in JSON_FIELDS.items():
            path = self.output_dir / filename
            path.write_text(
                json.dumps(payload[field], ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            written.append(path)
        summary = {
            "mode": mode.value,
            "dataset_role": dataset_role.value,
            "api_called": False,
            "shadow_executed": False,
            "formal_publication_allowed": False,
            "formal_evaluation_claim_allowed": False,
            "counts": {field: len(payload[field]) for field in JSONL_FIELDS},
        }
        summary_path = self.output_dir / "summary.json"
        summary_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        written.append(summary_path)
        hashes = {path.name: _sha256(path) for path in sorted(written)}
        manifest = DemoRunManifest(
            workflow_version=workflow_version,
            schema_version=schema_version,
            mode=mode,
            dataset_role=dataset_role,
            bundle_hashes=bundle_hashes,
            evidence_scope_hashes=evidence_scope_hashes,
            artifact_sha256=hashes,
            artifact_count=len(hashes),
            created_at=datetime.now(timezone.utc),
            api_called=False,
            shadow_executed=False,
            formal_publication_allowed=False,
            formal_evaluation_claim_allowed=False,
        )
        manifest_path = self.output_dir / "run_manifest.json"
        manifest_path.write_text(
            json.dumps(manifest.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return manifest

