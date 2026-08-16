"""Whitelisted dispatcher for deterministic Stage-C0 governance tools."""

from __future__ import annotations

import json
import time
from typing import Any, Mapping, Sequence

from pydantic import BaseModel, ValidationError

from ..evidence.scope_builder import evidence_scope_hash
from ..schemas import (
    AgentRole,
    EvidenceRecord,
    EvidenceScope,
    GovernanceBundle,
    ToolCall,
    ToolObservation,
    ToolStatus,
)
from .cache import ToolCache
from .candidate_tools import (
    SubjectInput,
    get_candidate_profile,
    get_cross_company_support,
    get_skill_structure,
    get_time_distribution,
)
from .evidence_tools import (
    CandidateEvidenceInput,
    DuplicateClusterInput,
    EvidenceIdInput,
    build_evidence_catalog,
    get_duplicate_cluster,
    get_evidence,
    search_candidate_evidence,
)
from .position_tools import (
    ComparePositionInput,
    PositionIdInput,
    PositionRepository,
    PositionSearchInput,
    compare_candidate_position,
    get_position_aliases,
    get_position_boundary,
    get_position_definition,
    get_position_skill_profile,
    search_existing_positions,
)
from .reviewed_case_tools import (
    ReviewedCaseRepository,
    ReviewedCaseSearchInput,
    search_similar_reviewed_cases,
)
from .source_tools import get_independent_support, get_source_metadata


TOOL_VERSION = "c0.v1"

ROLE_TOOLS: dict[AgentRole, frozenset[str]] = {
    AgentRole.NOVELTY_ADVOCATE: frozenset({
        "get_candidate_profile",
        "get_skill_structure",
        "get_cross_company_support",
        "get_time_distribution",
        "search_candidate_evidence",
        "get_evidence",
    }),
    AgentRole.EXISTING_POSITION_FALSIFIER: frozenset({
        "get_candidate_profile",
        "search_existing_positions",
        "get_position_definition",
        "get_position_aliases",
        "get_position_boundary",
        "get_position_skill_profile",
        "compare_candidate_position",
        "search_candidate_evidence",
        "get_evidence",
        "search_similar_reviewed_cases",
    }),
    AgentRole.EVIDENCE_AUDITOR: frozenset({
        "get_evidence",
        "search_candidate_evidence",
        "get_source_metadata",
        "get_duplicate_cluster",
        "get_time_distribution",
        "get_independent_support",
    }),
    AgentRole.ABILITY_INTERPRETER: frozenset({
        "get_candidate_profile",
        "get_skill_structure",
        "get_cross_company_support",
        "get_time_distribution",
        "search_candidate_evidence",
        "get_evidence",
    }),
    AgentRole.TEMPORAL_AUDITOR: frozenset({
        "get_evidence",
        "search_candidate_evidence",
        "get_source_metadata",
        "get_duplicate_cluster",
        "get_time_distribution",
        "get_independent_support",
    }),
}

RECORD_BEARING_TOOLS = frozenset({
    "get_evidence",
    "search_candidate_evidence",
    "get_duplicate_cluster",
})


def _json_value(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    return value


def _parse(model: type[BaseModel], arguments: Mapping[str, Any]) -> BaseModel:
    """Apply strict contracts with JSON semantics, as tool arguments arrive as JSON."""
    return model.model_validate_json(json.dumps(arguments, ensure_ascii=False))


class ToolRuntime:
    """Execute only named local tools inside one bundle and evidence scope."""

    def __init__(
        self,
        bundle: GovernanceBundle,
        scope: EvidenceScope,
        structured_records: Sequence[Mapping[str, Any]],
        position_repository: PositionRepository | None = None,
        reviewed_case_repository: ReviewedCaseRepository | None = None,
        cache: ToolCache | None = None,
        timeout_ms: int = 1000,
    ) -> None:
        if bundle.subject_id != scope.subject_id:
            raise ValueError("GovernanceBundle and EvidenceScope subjects differ")
        self.bundle = bundle
        self.scope = scope
        self.scope_hash = evidence_scope_hash(scope)
        self.catalog = build_evidence_catalog(bundle, scope, structured_records)
        self.position_repository = position_repository
        self.reviewed_case_repository = reviewed_case_repository
        self.cache = cache or ToolCache()
        if timeout_ms < 1 or timeout_ms > 60_000:
            raise ValueError("timeout_ms must be between 1 and 60000")
        self.timeout_ms = timeout_ms
        self.returned_record_count = 0

    def _deny(self, call: ToolCall, code: str) -> ToolObservation:
        return ToolObservation(
            call_id=call.call_id,
            tool_name=call.tool_name,
            status=ToolStatus.DENIED,
            result=None,
            result_count=0,
            error_code=code,
        )

    def _validate_boundary(self, call: ToolCall) -> str | None:
        expected = {
            "subject_id": self.bundle.subject_id,
            "bundle_hash": self.bundle.bundle_hash,
            "evidence_scope_hash": self.scope_hash,
            "workflow_version": self.bundle.workflow_version,
            "schema_version": self.bundle.schema_version,
        }
        for field, value in expected.items():
            if getattr(call, field) != value:
                return f"BOUNDARY_MISMATCH_{field.upper()}"
        if call.tool_name not in ROLE_TOOLS[call.agent_role]:
            return "TOOL_NOT_ALLOWED_FOR_ROLE"
        if call.tool_version != TOOL_VERSION:
            return "TOOL_VERSION_MISMATCH"
        if call.tool_name in RECORD_BEARING_TOOLS:
            if self.returned_record_count >= self.scope.max_total_records:
                return "EVIDENCE_RECORD_QUOTA_EXHAUSTED"
        return None

    def _require_positions(self) -> PositionRepository:
        if self.position_repository is None:
            raise RuntimeError("POSITION_REPOSITORY_UNAVAILABLE")
        return self.position_repository

    def _dispatch(self, call: ToolCall) -> Any:
        name = call.tool_name
        args = call.arguments
        if name == "get_candidate_profile":
            return get_candidate_profile(self.bundle, self.scope, _parse(SubjectInput, args))
        if name == "get_skill_structure":
            return get_skill_structure(self.bundle, self.scope, _parse(SubjectInput, args))
        if name == "get_cross_company_support":
            return get_cross_company_support(self.bundle, self.scope, _parse(SubjectInput, args))
        if name == "get_time_distribution":
            return get_time_distribution(
                self.bundle, self.scope, _parse(SubjectInput, args), self.catalog
            )
        if name == "search_candidate_evidence":
            return search_candidate_evidence(
                self.catalog, self.scope, _parse(CandidateEvidenceInput, args)
            )
        if name == "get_evidence":
            return get_evidence(self.catalog, _parse(EvidenceIdInput, args))
        if name == "get_duplicate_cluster":
            return get_duplicate_cluster(
                self.catalog, _parse(DuplicateClusterInput, args)
            )
        if name == "get_source_metadata":
            return get_source_metadata(self.catalog, _parse(EvidenceIdInput, args))
        if name == "get_independent_support":
            _parse(SubjectInput, args)
            return get_independent_support(self.bundle)
        if name == "search_existing_positions":
            return search_existing_positions(
                self._require_positions(), _parse(PositionSearchInput, args)
            )
        if name == "get_position_definition":
            return get_position_definition(
                self._require_positions(), _parse(PositionIdInput, args)
            )
        if name == "get_position_aliases":
            return get_position_aliases(
                self._require_positions(), _parse(PositionIdInput, args)
            )
        if name == "get_position_boundary":
            return get_position_boundary(
                self._require_positions(), _parse(PositionIdInput, args)
            )
        if name == "get_position_skill_profile":
            return get_position_skill_profile(
                self._require_positions(), _parse(PositionIdInput, args)
            )
        if name == "compare_candidate_position":
            return compare_candidate_position(
                self._require_positions(), self.bundle, _parse(ComparePositionInput, args)
            )
        if name == "search_similar_reviewed_cases":
            return search_similar_reviewed_cases(
                _parse(ReviewedCaseSearchInput, args),
                self.reviewed_case_repository,
                self.bundle.source_candidate,
            )
        raise KeyError("UNKNOWN_TOOL")

    def execute(self, call: ToolCall) -> ToolObservation:
        boundary_error = self._validate_boundary(call)
        if boundary_error:
            return self._deny(call, boundary_error)
        cache_key = self.cache.make_key(call, self.scope.dataset_role)
        cached = self.cache.get(cache_key, call)
        if cached is not None:
            if call.tool_name in RECORD_BEARING_TOOLS:
                remaining = self.scope.max_total_records - self.returned_record_count
                if cached.result_count > remaining:
                    return self._deny(call, "EVIDENCE_RECORD_QUOTA_EXHAUSTED")
                self.returned_record_count += cached.result_count
            return cached
        try:
            started = time.monotonic()
            result = self._dispatch(call)
            if (time.monotonic() - started) * 1000 > self.timeout_ms:
                observation = ToolObservation(
                    call_id=call.call_id,
                    tool_name=call.tool_name,
                    status=ToolStatus.ERROR,
                    result=None,
                    result_count=0,
                    error_code="TOOL_TIMEOUT",
                )
                self.cache.put(cache_key, observation)
                return observation
            if call.tool_name in RECORD_BEARING_TOOLS and isinstance(result, list):
                remaining = self.scope.max_total_records - self.returned_record_count
                result = result[:remaining]
            if result is None:
                status = ToolStatus.NOT_FOUND
                result_count = 0
            elif isinstance(result, list):
                status = ToolStatus.OK if result else ToolStatus.NOT_FOUND
                result_count = len(result)
            elif isinstance(result, EvidenceRecord):
                status = ToolStatus.OK
                result_count = 1
            elif isinstance(result, dict) and result.get("status") == "TOOL_UNAVAILABLE":
                status = ToolStatus.UNAVAILABLE
                result_count = 0
            else:
                status = ToolStatus.OK
                result_count = 1
            if call.tool_name in RECORD_BEARING_TOOLS:
                self.returned_record_count += result_count
            observation = ToolObservation(
                call_id=call.call_id,
                tool_name=call.tool_name,
                status=status,
                result=_json_value(result),
                result_count=result_count,
                cache_hit=False,
            )
        except ValidationError as exc:
            observation = ToolObservation(
                call_id=call.call_id,
                tool_name=call.tool_name,
                status=ToolStatus.DENIED,
                result=None,
                result_count=0,
                error_code=f"INVALID_ARGUMENTS:{exc.errors()[0]['type']}",
            )
        except PermissionError:
            observation = self._deny(call, "SUBJECT_OUTSIDE_SCOPE")
        except (KeyError, RuntimeError) as exc:
            code = str(exc).strip("'")
            status = ToolStatus.UNAVAILABLE if code.endswith("_UNAVAILABLE") else ToolStatus.ERROR
            observation = ToolObservation(
                call_id=call.call_id,
                tool_name=call.tool_name,
                status=status,
                result=None,
                result_count=0,
                error_code=code,
            )
        self.cache.put(cache_key, observation)
        return observation
