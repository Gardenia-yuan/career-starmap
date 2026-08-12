"""Stage-B plan entry: build governed evidence bundles without model calls."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable, Mapping

from .evidence.bundle_builder import (
    build_ability_change_bundles,
    build_new_job_bundles,
    canonical_hash,
)
from .evidence.claim_evidence_validator import validate_claim
from .evidence.scope_builder import build_evidence_scope
from .schemas import ClaimInput, DatasetRole, RunManifest, TaskType


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "config" / "agent_governance_v1.json"
ABSOLUTE_FORBIDDEN_MARKERS = {"gold", "raw-out", "blind", "holdout", "newtest", "盲测"}
SYNTHETIC_ALLOWED_MARKERS = {"test", "tests"}
PROTECTED_OUTPUT_PARTS = {
    ".git", "src", "config", "data", "career-starmap-agent-jd-data-acquisition"
}


def read_rows(path: Path) -> list[dict[str, Any]]:
    if path.suffix.casefold() == ".jsonl":
        rows = []
        with path.open("r", encoding="utf-8-sig") as handle:
            for line_no, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                value = json.loads(line)
                if not isinstance(value, dict):
                    raise ValueError(f"{path} 第{line_no}行必须是JSON对象")
                rows.append(value)
        return rows
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(value, dict) and isinstance(value.get("records"), list):
        value = value["records"]
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError(f"{path} 必须是JSON对象数组")
    return list(value)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_config(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("治理配置必须是JSON对象")
    if value.get("default_mode") != "plan" or value.get("api_enabled") is not False:
        raise ValueError("阶段B配置必须保持default_mode=plan且api_enabled=false")
    return value


def _path_markers(path: Path) -> set[str]:
    return {part.casefold() for part in path.resolve(strict=False).parts}


def assert_source_allowed(path: Path, dataset_role: str, config: Mapping[str, Any]) -> Path:
    resolved = path.resolve(strict=False)
    markers = _path_markers(resolved)
    forbidden = {
        str(value).casefold()
        for value in config["data_isolation"]["forbidden_path_components"]
    }
    active = forbidden - (SYNTHETIC_ALLOWED_MARKERS if dataset_role == "synthetic" else set())
    hit = sorted(markers & (active | ABSOLUTE_FORBIDDEN_MARKERS))
    lowered = str(resolved).casefold()
    substring_hit = sorted(marker for marker in ABSOLUTE_FORBIDDEN_MARKERS if marker in lowered)
    if hit or substring_hit:
        raise ValueError(f"拒绝治理输入路径（命中隔离标记）：{resolved}")
    if not resolved.is_file():
        raise FileNotFoundError(resolved)
    return resolved


def validate_upstream_manifest(path: Path, dataset_role: str) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("上游manifest必须是JSON对象")
    if value.get("gold_used") is not False:
        raise ValueError("上游manifest必须明确gold_used=false")
    for key in ("allow_restricted_input", "restricted_input", "evaluation_input"):
        if value.get(key):
            raise ValueError(f"上游manifest声明了受限输入：{key}")
    for key in ("input", "processing_input"):
        source = str(value.get(key) or "").casefold()
        if any(marker in source for marker in ABSOLUTE_FORBIDDEN_MARKERS):
            raise ValueError(f"上游manifest的{key}命中受限路径")
    declared_role = str(value.get("dataset_role") or "")
    if declared_role and declared_role != dataset_role:
        raise ValueError("上游manifest的数据角色与本次运行不一致")
    return value


def assert_output_allowed(output_dir: Path, inputs: Iterable[Path]) -> Path:
    resolved = output_dir.resolve(strict=False)
    input_paths = {path.resolve(strict=False) for path in inputs}
    if resolved in input_paths:
        raise ValueError("输出目录不能覆盖输入文件")
    try:
        relative = resolved.relative_to(ROOT)
    except ValueError:
        relative = None
    if relative and relative.parts and relative.parts[0].casefold() in PROTECTED_OUTPUT_PARTS:
        raise ValueError(f"治理输出不得写入受保护目录：{resolved}")
    return resolved


def write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(dict(row), ensure_ascii=False, separators=(",", ":")) + "\n")


def run_plan(
    task_type: TaskType,
    structured_input: Path,
    subject_file: Path,
    evidence_file: Path,
    output_dir: Path,
    config_path: Path = DEFAULT_CONFIG,
    cluster_file: Path | None = None,
    risk_signals_file: Path | None = None,
    claims_file: Path | None = None,
    upstream_manifest: Path | None = None,
    dataset_role: str = "development",
    max_candidates: int | None = None,
) -> RunManifest:
    config = load_config(config_path)
    allowed_roles = set(config["data_isolation"]["allowed_dataset_roles"])
    if dataset_role not in allowed_roles:
        raise ValueError(f"非法dataset_role：{dataset_role}")
    if dataset_role != "synthetic" and upstream_manifest is None:
        raise ValueError("development/production治理必须提供--upstream-manifest")
    source_paths = [structured_input, subject_file, evidence_file, config_path]
    if cluster_file:
        source_paths.append(cluster_file)
    if risk_signals_file:
        source_paths.append(risk_signals_file)
    if claims_file:
        source_paths.append(claims_file)
    if upstream_manifest:
        source_paths.append(upstream_manifest)
    resolved_sources = [assert_source_allowed(path, dataset_role, config) for path in source_paths]
    if upstream_manifest:
        validate_upstream_manifest(upstream_manifest, dataset_role)
    destination = assert_output_allowed(output_dir, resolved_sources)
    source_manifest = [
        {"path": str(path), "size_bytes": path.stat().st_size, "sha256": file_sha256(path)}
        for path in resolved_sources
    ]
    input_hash = canonical_hash(source_manifest)
    config_hash = file_sha256(config_path)
    structured = read_rows(structured_input)
    subjects = read_rows(subject_file)
    evidence = read_rows(evidence_file)
    clusters = read_rows(cluster_file) if cluster_file else []
    risks = read_rows(risk_signals_file) if risk_signals_file else []
    limit = int(max_candidates if max_candidates is not None else config["max_candidates"])
    if limit < 1 or limit > int(config["max_candidates"]):
        raise ValueError(f"max_candidates必须在1到{config['max_candidates']}之间")
    if task_type is TaskType.NEW_JOB:
        bundles = build_new_job_bundles(
            subjects, evidence, structured, clusters, config, input_hash, config_hash,
            risk_signals=risks, max_candidates=limit,
        )
    else:
        bundles = build_ability_change_bundles(
            subjects, evidence, structured, config, input_hash, config_hash,
            risk_signals=risks, max_candidates=limit,
        )
    role = DatasetRole(dataset_role)
    scopes = [
        build_evidence_scope(
            bundle,
            structured,
            clusters=clusters,
            dataset_role=role,
        )
        for bundle in bundles
    ]
    destination.mkdir(parents=True, exist_ok=True)
    write_jsonl(
        destination / "evidence_bundles.jsonl",
        (bundle.model_dump(mode="json") for bundle in bundles),
    )
    write_jsonl(
        destination / "evidence_scopes.jsonl",
        (scope.model_dump(mode="json") for scope in scopes),
    )
    bundle_by_subject = {bundle.subject_id: bundle for bundle in bundles}
    links = []
    for row in read_rows(claims_file) if claims_file else []:
        claim = ClaimInput.model_validate(row)
        bundle = bundle_by_subject.get(claim.subject_id)
        if bundle is None:
            raise ValueError(f"主张无法关联本次证据包：{claim.subject_id}")
        links.append(validate_claim(claim, bundle))
    write_jsonl(
        destination / "claim_evidence_links.jsonl",
        (link.model_dump(mode="json") for link in links),
    )
    manifest = RunManifest(
        workflow_version=str(config["workflow_version"]),
        schema_version=str(config["schema_version"]),
        mode="plan",
        task_type=task_type,
        dataset_role=dataset_role,
        api_called=False,
        source_manifest=source_manifest,
        bundle_count=len(bundles),
        evidence_scope_count=len(scopes),
        claim_link_count=len(links),
        output_dir=str(destination),
        formal_publication_allowed=False,
    )
    (destination / "run_manifest.json").write_text(
        json.dumps(manifest.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="生成岗位治理证据包（阶段B plan，不调用API）")
    parser.add_argument("plan", nargs="?", default="plan")
    parser.add_argument("--task-type", choices=[value.value for value in TaskType], required=True)
    parser.add_argument("--structured-input", required=True)
    parser.add_argument("--subject-file", required=True)
    parser.add_argument("--evidence-file", required=True)
    parser.add_argument("--cluster-file")
    parser.add_argument("--risk-signals-file")
    parser.add_argument("--claims-file")
    parser.add_argument("--upstream-manifest")
    parser.add_argument("--dataset-role", choices=["development", "production", "synthetic"], default="development")
    parser.add_argument("--max-candidates", type=int)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--output-dir", required=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    manifest = run_plan(
        TaskType(args.task_type),
        Path(args.structured_input),
        Path(args.subject_file),
        Path(args.evidence_file),
        Path(args.output_dir),
        config_path=Path(args.config),
        cluster_file=Path(args.cluster_file) if args.cluster_file else None,
        risk_signals_file=Path(args.risk_signals_file) if args.risk_signals_file else None,
        claims_file=Path(args.claims_file) if args.claims_file else None,
        upstream_manifest=Path(args.upstream_manifest) if args.upstream_manifest else None,
        dataset_role=args.dataset_role,
        max_candidates=args.max_candidates,
    )
    print(json.dumps(manifest.model_dump(mode="json"), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
