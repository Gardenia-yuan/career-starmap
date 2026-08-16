"""Phase 6 frozen-evidence Candidate governance.

The runtime consumes only Phase 5 bundles, frozen Phase 4 candidate rows, and
pre-target historical role profiles.  It has no filesystem, network, corpus
search, discovery, mutation, publication, or registry tool exposed to agents.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence


DIMENSIONS = (
    "existing_role_coverage",
    "duty_closure_difference",
    "output_difference",
    "cross_company_boundary_repeat",
)
LEVELS = {"LOW", "MEDIUM", "HIGH", "UNKNOWN"}
AUDIT_STATUSES = {"SUPPORTED", "PARTIAL", "UNSUPPORTED", "CONFLICT", "OUT_OF_SCOPE"}
DECISIONS = {
    "PROPOSE_NEW_POSITION",
    "UPDATE_EXISTING_POSITION",
    "DIRECTION_OR_VARIANT",
    "DEFER",
    "REJECT",
}
RUNTIME_MODE = "DETERMINISTIC_VALIDATION"
AGENT_POLICY_VERSION = "phase6_frozen_agents_v5_trace_persistence"


ROLE_TOOLS: dict[str, frozenset[str]] = {
    "NoveltyAdvocate": frozenset({
        "get_candidate_bundle", "get_evidence", "get_supporting_jd_context",
        "search_existing_role_baselines", "compare_candidate_to_role",
        "get_evidence_statistics",
    }),
    "ExistingPositionFalsifier": frozenset({
        "get_candidate_bundle", "get_evidence", "get_supporting_jd_context",
        "search_existing_role_baselines", "compare_candidate_to_role",
        "get_evidence_statistics",
    }),
    "EvidenceAuditor": frozenset({
        "get_candidate_bundle", "get_evidence", "compare_candidate_to_role",
        "get_evidence_statistics", "check_claim_support",
    }),
    "Arbitrator": frozenset({
        "get_candidate_bundle", "get_evidence", "compare_candidate_to_role",
        "get_evidence_statistics", "check_claim_support",
    }),
}


def canonical_hash(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def normalize_title(value: str) -> str:
    text = re.sub(r"[\s()（）/\\+&·._-]+", "", value.lower())
    for prefix in ("高级", "资深", "初级", "中级", "首席", "助理"):
        text = text.replace(prefix, "")
    for suffix in ("工程师", "研究员", "科学家", "教师", "老师", "负责人", "主管"):
        if text.endswith(suffix):
            text = text[: -len(suffix)]
    return text


def title_matches(raw_title: str, role_name: str) -> bool:
    left, right = normalize_title(raw_title), normalize_title(role_name)
    return bool(left and right and (left in right or right in left))


def _evidence_company(bundle: Mapping[str, Any], evidence_id: str) -> str:
    for item in bundle.get("evidence") or []:
        if item.get("evidence_id") == evidence_id:
            return str(item.get("company") or "")
    return ""


def _evidence_jd(bundle: Mapping[str, Any], evidence_id: str) -> str:
    for item in bundle.get("evidence") or []:
        if item.get("evidence_id") == evidence_id:
            return str(item.get("jd_id") or "")
    return ""


@dataclass
class ToolTrace:
    calls: list[dict[str, Any]] = field(default_factory=list)

    def record(self, role: str, tool: str, stable_id: str, arguments: Mapping[str, Any], result: Any) -> None:
        self.calls.append({
            "role": role,
            "tool": tool,
            "stable_candidate_id": stable_id,
            "arguments_hash": canonical_hash(arguments),
            "result_hash": canonical_hash(result),
        })


class FrozenEvidenceToolLayer:
    """Whitelisted, candidate-scoped, read-only Phase 6 tool layer."""

    def __init__(
        self,
        bundles: Mapping[str, Mapping[str, Any]],
        frozen_candidates: Mapping[str, Mapping[str, Any]],
        historical_roles: Sequence[Mapping[str, Any]],
    ) -> None:
        self._bundles = copy.deepcopy(dict(bundles))
        self._candidates = copy.deepcopy(dict(frozen_candidates))
        self._roles = [copy.deepcopy(dict(row)) for row in historical_roles]
        self._evidence_owner: dict[str, set[str]] = defaultdict(set)
        self._historical: dict[str, dict[str, Any]] = {}
        self.trace = ToolTrace()
        for stable_id, bundle in self._bundles.items():
            for evidence in bundle.get("evidence") or []:
                evidence_id = str(evidence.get("evidence_id") or "")
                if evidence_id:
                    self._evidence_owner[evidence_id].add(stable_id)

    @property
    def allowed_candidate_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._bundles))

    def _require_candidate(self, stable_id: str) -> Mapping[str, Any]:
        if stable_id not in self._bundles:
            raise PermissionError("CANDIDATE_OUTSIDE_FROZEN_PHASE5_SCOPE")
        return self._bundles[stable_id]

    def call(self, role: str, tool: str, stable_id: str, arguments: Mapping[str, Any] | None = None) -> Any:
        arguments = dict(arguments or {})
        if role not in ROLE_TOOLS or tool not in ROLE_TOOLS[role]:
            raise PermissionError("TOOL_NOT_ALLOWED_FOR_ROLE")
        dispatch: dict[str, Callable[..., Any]] = {
            "get_candidate_bundle": self.get_candidate_bundle,
            "get_evidence": self.get_evidence,
            "get_supporting_jd_context": self.get_supporting_jd_context,
            "search_existing_role_baselines": self.search_existing_role_baselines,
            "compare_candidate_to_role": self.compare_candidate_to_role,
            "get_evidence_statistics": self.get_evidence_statistics,
            "check_claim_support": self.check_claim_support,
        }
        if tool not in dispatch:
            raise PermissionError("OPEN_OR_FULL_CORPUS_TOOL_FORBIDDEN")
        result = dispatch[tool](stable_id=stable_id, **arguments)
        self.trace.record(role, tool, stable_id, arguments, result)
        return copy.deepcopy(result)

    def get_candidate_bundle(self, stable_id: str) -> dict[str, Any]:
        bundle = self._require_candidate(stable_id)
        candidate = self._candidates.get(stable_id, {})
        return copy.deepcopy({
            "stable_candidate_id": stable_id,
            "tentative_name": bundle.get("tentative_name"),
            "discovery_snapshot": bundle.get("discovery_snapshot"),
            "candidate_skills": bundle.get("candidate_skills"),
            "selected_supporting_jds": [
                {
                    "jd_id": item.get("jd_id"), "company": item.get("company"),
                    "raw_job_title": item.get("raw_job_title"),
                    "duplicate_cluster_id": item.get("duplicate_cluster_id"),
                    "semantic_counts": item.get("semantic_counts"),
                }
                for item in bundle.get("selected_supporting_jds") or []
            ],
            "responsibilities": bundle.get("responsibilities"),
            "scenarios": bundle.get("scenarios"),
            "business_outputs": bundle.get("business_outputs"),
            "skill_contexts": bundle.get("skill_contexts"),
            "cross_jd_patterns": bundle.get("cross_jd_patterns"),
            "evidence_quality": bundle.get("evidence_quality"),
            "historical_baseline_candidates": candidate.get("baseline_candidates") or [],
            "nearest_existing_job": candidate.get("nearest_existing_job"),
            "frozen_aliases": candidate.get("aliases") or [],
        })

    def _historical_id(self, stable_id: str, row: Mapping[str, Any]) -> str:
        return f"HIST_{stable_id}_{row.get('year')}_{row.get('standard_job_id')}"

    def get_evidence(self, stable_id: str, evidence_ids: Sequence[str]) -> list[dict[str, Any]]:
        bundle = self._require_candidate(stable_id)
        by_id = {str(item["evidence_id"]): item for item in bundle.get("evidence") or []}
        result: list[dict[str, Any]] = []
        for evidence_id in evidence_ids:
            evidence_id = str(evidence_id)
            owners = self._evidence_owner.get(evidence_id, set())
            if owners and stable_id not in owners:
                raise PermissionError("CROSS_CANDIDATE_EVIDENCE_DENIED")
            if evidence_id in by_id:
                item = by_id[evidence_id]
                result.append({
                    "evidence_id": evidence_id,
                    "jd_id": item.get("jd_id"),
                    "company": item.get("company"),
                    "raw_job_title": item.get("raw_job_title"),
                    "evidence_type": item.get("evidence_type"),
                    "evidence_text": item.get("evidence_text"),
                    "evidence_span": item.get("evidence_span"),
                    "duplicate_cluster_id": item.get("duplicate_cluster_id"),
                })
            elif evidence_id in self._historical and self._historical[evidence_id]["stable_candidate_id"] == stable_id:
                result.append(copy.deepcopy(self._historical[evidence_id]))
            else:
                raise KeyError(f"INVALID_EVIDENCE_ID:{evidence_id}")
        return result

    def get_supporting_jd_context(self, stable_id: str, jd_id: str) -> dict[str, Any]:
        bundle = self._require_candidate(stable_id)
        for item in bundle.get("selected_supporting_jds") or []:
            if item.get("jd_id") == jd_id:
                return {
                    "jd_id": jd_id,
                    "company": item.get("company"),
                    "raw_job_title": item.get("raw_job_title"),
                    "duplicate_cluster_id": item.get("duplicate_cluster_id"),
                    "jd_text": (item.get("raw_evidence_view") or {}).get("jd_text"),
                }
        raise PermissionError("JD_OUTSIDE_SELECTED_SUPPORTING_SCOPE")

    def search_existing_role_baselines(self, stable_id: str, top_k: int = 5) -> list[dict[str, Any]]:
        bundle = self._require_candidate(stable_id)
        target_year = int(bundle.get("target_year") or 0)
        candidate = self._candidates.get(stable_id, {})
        candidate_skill_ids = {str(item.get("skill_id")) for item in bundle.get("candidate_skills") or [] if item.get("skill_id")}
        frozen_order = {
            str(item.get("job_id")): offset
            for offset, item in enumerate(candidate.get("baseline_candidates") or [])
        }
        selected = bundle.get("selected_supporting_jds") or []
        scored: list[dict[str, Any]] = []
        for row in self._roles:
            year = int(row.get("year") or 0)
            if not year or year >= target_year:
                continue
            role_skills = set(row.get("skill_ids") or [])
            shared = candidate_skill_ids & role_skills
            skill_coverage = len(shared) / len(candidate_skill_ids) if candidate_skill_ids else 0.0
            matched = [item for item in selected if title_matches(str(item.get("raw_job_title") or ""), str(row.get("standard_job_name") or ""))]
            matched_companies = {str(item.get("company") or "") for item in matched if item.get("company")}
            frozen_rank = frozen_order.get(str(row.get("standard_job_id")), 999)
            if not shared and not matched and frozen_rank == 999:
                continue
            hist_id = self._historical_id(stable_id, row)
            record = {
                "historical_evidence_id": hist_id,
                "standard_job_id": row.get("standard_job_id"),
                "standard_job_name": row.get("standard_job_name"),
                "baseline_year": year,
                "historical_support": int(row.get("support_jd_count") or 0),
                "shared_skill_ids": sorted(shared),
                "skill_coverage": round(skill_coverage, 6),
                "responsibility_coverage": None if not row.get("responsibility_names") else 0.0,
                "historical_responsibility_evidence_available": bool(row.get("responsibility_names")),
                "available_output_evidence": False,
                "candidate_title_match_jd_count": len(matched),
                "candidate_title_match_company_count": len(matched_companies),
                "frozen_baseline_rank": None if frozen_rank == 999 else frozen_rank + 1,
            }
            self._historical[hist_id] = {
                "evidence_id": hist_id,
                "evidence_type": "HISTORICAL_ROLE_BASELINE",
                "stable_candidate_id": stable_id,
                **record,
            }
            scored.append(record)
        scored.sort(key=lambda item: (
            -item["candidate_title_match_company_count"],
            -item["skill_coverage"],
            item["frozen_baseline_rank"] if item["frozen_baseline_rank"] is not None else 999,
            -item["historical_support"],
            str(item["standard_job_id"]),
        ))
        return scored[: max(1, min(int(top_k), 20))]

    def compare_candidate_to_role(self, stable_id: str, standard_job_id: str) -> dict[str, Any]:
        bundle = self._require_candidate(stable_id)
        baselines = self.search_existing_role_baselines(stable_id, top_k=20)
        baseline = next((item for item in baselines if item["standard_job_id"] == standard_job_id), None)
        if baseline is None:
            raise KeyError("ROLE_NOT_IN_PRE_TARGET_BASELINE")
        role = next(row for row in self._roles if row.get("standard_job_id") == standard_job_id and int(row.get("year") or 0) == baseline["baseline_year"])
        candidate_skills = {str(item.get("skill_id")): str(item.get("skill_name")) for item in bundle.get("candidate_skills") or [] if item.get("skill_id")}
        role_skills = set(role.get("skill_ids") or [])
        selected = bundle.get("selected_supporting_jds") or []
        matched_jd_ids = {
            str(item.get("jd_id")) for item in selected
            if title_matches(str(item.get("raw_job_title") or ""), str(role.get("standard_job_name") or ""))
        }
        matched_companies = {
            str(item.get("company") or "") for item in selected
            if str(item.get("jd_id")) in matched_jd_ids and item.get("company")
        }
        responsibilities = bundle.get("responsibilities") or []
        outputs = bundle.get("business_outputs") or []
        resp_matched = [item for item in responsibilities if item.get("jd_id") in matched_jd_ids]
        out_matched = [item for item in outputs if item.get("jd_id") in matched_jd_ids]
        return {
            "stable_candidate_id": stable_id,
            "standard_job_id": standard_job_id,
            "standard_job_name": role.get("standard_job_name"),
            "historical_evidence_id": baseline["historical_evidence_id"],
            "historical_year": baseline["baseline_year"],
            "historical_support": baseline["historical_support"],
            "shared_skills": [candidate_skills[value] for value in sorted(set(candidate_skills) & role_skills)],
            "candidate_only_skills": [candidate_skills[value] for value in sorted(set(candidate_skills) - role_skills)],
            "skill_coverage": baseline["skill_coverage"],
            "shared_responsibilities": sorted({str(item.get("normalized_name")) for item in resp_matched}),
            "candidate_only_responsibilities": sorted({str(item.get("normalized_name")) for item in responsibilities if item not in resp_matched}),
            "responsibility_role_labeled_coverage": round(len(resp_matched) / len(responsibilities), 6) if responsibilities else 0.0,
            "historical_responsibility_evidence_available": baseline["historical_responsibility_evidence_available"],
            "shared_business_outputs": sorted({str(item.get("output_name")) for item in out_matched}),
            "candidate_only_business_outputs": sorted({str(item.get("output_name")) for item in outputs if item not in out_matched}),
            "output_role_labeled_coverage": round(len(out_matched) / len(outputs), 6) if outputs else 0.0,
            "historical_output_evidence_available": False,
            "scenario_overlap": None,
            "candidate_title_match_jd_ids": sorted(matched_jd_ids),
            "candidate_title_match_company_count": len(matched_companies),
            "limitations": [
                "HISTORICAL_RESPONSIBILITY_PROFILE_EMPTY" if not baseline["historical_responsibility_evidence_available"] else "",
                "HISTORICAL_OUTPUT_PROFILE_UNAVAILABLE",
                "ROLE_LABELED_COVERAGE_USES_TARGET_YEAR_CANDIDATE_JDS",
            ],
        }

    def get_evidence_statistics(self, stable_id: str) -> dict[str, Any]:
        bundle = self._require_candidate(stable_id)
        evidence_by_id = {str(item["evidence_id"]): item for item in bundle.get("evidence") or []}

        def pattern_stats(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
            result = []
            for row in rows:
                evidence = [evidence_by_id[value] for value in row.get("evidence_ids") or [] if value in evidence_by_id]
                result.append({
                    "pattern_name": row.get("pattern_name"),
                    "independent_jd_count": len({item.get("jd_id") for item in evidence}),
                    "company_count": len({item.get("company") for item in evidence if item.get("company")}),
                    "evidence_ids": list(row.get("evidence_ids") or []),
                })
            return result

        patterns = bundle.get("cross_jd_patterns") or {}
        quality = bundle.get("evidence_quality") or {}
        return {
            "independent_jd_count": quality.get("independent_jd_count"),
            "company_count": quality.get("company_count"),
            "effective_company_support": (bundle.get("discovery_snapshot") or {}).get("effective_company_support"),
            "source_distribution": quality.get("source_distribution"),
            "duplicate_risk": quality.get("duplicate_risk"),
            "quality_flags": (bundle.get("discovery_snapshot") or {}).get("quality_flags"),
            "responsibility_patterns": pattern_stats(patterns.get("repeated_responsibilities") or []),
            "output_patterns": pattern_stats(patterns.get("repeated_outputs") or []),
            "scenario_patterns": pattern_stats(patterns.get("repeated_scenarios") or []),
        }

    def check_claim_support(
        self,
        stable_id: str,
        claim: str,
        evidence_ids: Sequence[str],
        claim_type: str,
    ) -> dict[str, Any]:
        self._require_candidate(stable_id)
        if claim_type not in {"RESPONSIBILITY", "OUTPUT", "SCENARIO", "ROLE_COVERAGE", "CROSS_COMPANY"}:
            return {"audit_status": "OUT_OF_SCOPE", "audit_reason": "UNKNOWN_CLAIM_TYPE", "verified_evidence_ids": [], "independent_jd_count": 0, "company_count": 0, "copy_risk": False}
        if not claim.strip() or not evidence_ids:
            return {"audit_status": "UNSUPPORTED", "audit_reason": "CLAIM_OR_EVIDENCE_EMPTY", "verified_evidence_ids": [], "independent_jd_count": 0, "company_count": 0, "copy_risk": False}
        try:
            records = self.get_evidence(stable_id, evidence_ids)
        except (KeyError, PermissionError) as exc:
            return {"audit_status": "UNSUPPORTED", "audit_reason": str(exc), "verified_evidence_ids": [], "independent_jd_count": 0, "company_count": 0, "copy_risk": False}
        phase5 = [row for row in records if row.get("evidence_type") != "HISTORICAL_ROLE_BASELINE"]
        historical = [row for row in records if row.get("evidence_type") == "HISTORICAL_ROLE_BASELINE"]
        expected = {
            "RESPONSIBILITY": {"RESPONSIBILITY"},
            "OUTPUT": {"BUSINESS_OUTPUT"},
            "SCENARIO": {"SCENARIO"},
        }
        wrong_type = claim_type in expected and any(row.get("evidence_type") not in expected[claim_type] for row in phase5)
        if wrong_type or (claim_type in expected and not phase5):
            status, reason = "UNSUPPORTED", "EVIDENCE_TYPE_MISMATCH"
        elif claim_type == "ROLE_COVERAGE" and not historical:
            status, reason = "UNSUPPORTED", "HISTORICAL_ROLE_EVIDENCE_REQUIRED"
        else:
            status, reason = "SUPPORTED", "EVIDENCE_IDS_AND_TYPES_VERIFIED"
        clusters = [str(row.get("duplicate_cluster_id") or row.get("jd_id") or "") for row in phase5]
        jds = {str(row.get("jd_id")) for row in phase5 if row.get("jd_id")}
        companies = {str(row.get("company")) for row in phase5 if row.get("company")}
        cluster_jds: dict[str, set[str]] = defaultdict(set)
        for row in phase5:
            cluster = str(row.get("duplicate_cluster_id") or row.get("jd_id") or "")
            jd_id = str(row.get("jd_id") or "")
            if cluster and jd_id:
                cluster_jds[cluster].add(jd_id)
        copy_risk = len(evidence_ids) != len(set(evidence_ids)) or any(
            len(cluster_members) > 1 for cluster_members in cluster_jds.values()
        )
        if claim_type == "CROSS_COMPANY":
            if len(companies) < 2 or len(set(clusters)) < 2:
                status, reason = "UNSUPPORTED", "CROSS_COMPANY_REQUIRES_TWO_INDEPENDENT_COMPANIES"
            elif copy_risk:
                status, reason = "CONFLICT", "DUPLICATE_EVIDENCE_IN_CROSS_COMPANY_CLAIM"
        if status == "SUPPORTED" and claim_type in {"RESPONSIBILITY", "OUTPUT", "SCENARIO"} and len(jds) < 2:
            status, reason = "PARTIAL", "SINGLE_JD_OBSERVATION_ONLY"
        return {
            "audit_status": status,
            "audit_reason": reason,
            "verified_evidence_ids": [str(row.get("evidence_id")) for row in records],
            "independent_jd_count": len(set(clusters)),
            "company_count": len(companies),
            "copy_risk": copy_risk,
            "source_concentrated": "SOURCE_CONCENTRATED" in ((self._bundles[stable_id].get("discovery_snapshot") or {}).get("quality_flags") or []),
            "single_company_support": len(companies) == 1,
        }


class GovernanceTaskCache:
    def __init__(self, path: Path):
        self.path = path
        self.items: dict[str, Any] = {}
        if path.exists():
            self.items = json.loads(path.read_text(encoding="utf-8"))

    def get_or_run(self, key: str, runner: Callable[[], Any]) -> tuple[Any, bool]:
        if key in self.items:
            return copy.deepcopy(self.items[key]), True
        value = runner()
        self.items[key] = copy.deepcopy(value)
        write_json(self.path, self.items)
        return copy.deepcopy(value), False


@dataclass
class AgentCostAudit:
    runtime_mode: str = RUNTIME_MODE
    model: str = "deterministic_frozen_evidence_policy_v1"
    real_llm_experiment: bool = False
    task_count: int = 0
    api_call_count: int = 0
    cache_hits: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    retry_count: int = 0
    estimated_cost_cny: float = 0.0
    actual_cost_cny: float = 0.0
    traces: list[dict[str, Any]] = field(default_factory=list)

    def record(self, agent: str, stable_id: str, prompt_hash: str, bundle_hash: str, response: Mapping[str, Any], input_payload: Mapping[str, Any], hit: bool) -> None:
        response_hash = canonical_hash(response)
        input_tokens = max(1, len(json.dumps(input_payload, ensure_ascii=False)) // 4)
        output_tokens = max(1, len(json.dumps(response, ensure_ascii=False)) // 4)
        self.task_count += 1
        self.cache_hits += int(hit)
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.traces.append({
            "agent": agent, "stable_candidate_id": stable_id,
            "prompt_hash": prompt_hash, "bundle_hash": bundle_hash,
            "response_hash": response_hash, "input_tokens": input_tokens,
            "output_tokens": output_tokens, "cache_hit": hit, "retry_count": 0,
            "actual_cost_cny": 0.0,
        })

    def as_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self.__dict__)


def _pattern_evidence(stats: Mapping[str, Any], key: str, limit: int = 12) -> list[str]:
    rows = stats.get(key) or []
    result: list[str] = []
    for row in rows:
        result.extend(str(value) for value in row.get("evidence_ids") or [])
    return list(dict.fromkeys(result))[:limit]


def _skill_evidence(bundle: Mapping[str, Any], shared_skills: Sequence[str], limit: int = 8) -> list[str]:
    result = []
    shared = set(shared_skills)
    for item in bundle.get("skill_contexts") or []:
        if item.get("skill_name") in shared:
            result.extend(str(value) for value in item.get("evidence_ids") or [])
    return list(dict.fromkeys(result))[:limit]


def _strongest_pattern(stats: Mapping[str, Any], key: str) -> Mapping[str, Any] | None:
    rows = stats.get(key) or []
    return max(rows, key=lambda row: (int(row.get("company_count") or 0), int(row.get("independent_jd_count") or 0)), default=None)


def _level_existing(compare: Mapping[str, Any], thresholds: Mapping[str, Any]) -> str:
    if compare["candidate_title_match_company_count"] >= thresholds["existing_role_high_title_companies"] or compare["skill_coverage"] >= thresholds["existing_role_high_skill_coverage"]:
        return "HIGH"
    if compare["candidate_title_match_company_count"] >= thresholds["existing_role_medium_title_companies"] or compare["skill_coverage"] >= thresholds["existing_role_medium_skill_coverage"]:
        return "MEDIUM"
    return "LOW"


def _audited_dimensions(compare: Mapping[str, Any], stats: Mapping[str, Any], thresholds: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    existing = _level_existing(compare, thresholds)
    resp_coverage = float(compare.get("responsibility_role_labeled_coverage") or 0.0)
    output_coverage = float(compare.get("output_role_labeled_coverage") or 0.0)
    strongest_resp = _strongest_pattern(stats, "responsibility_patterns")
    strongest_output = _strongest_pattern(stats, "output_patterns")
    if resp_coverage >= thresholds["duty_low_role_labeled_coverage"]:
        duty = "LOW"
    elif resp_coverage >= thresholds["duty_medium_role_labeled_coverage"]:
        duty = "MEDIUM"
    elif existing == "LOW" and strongest_resp and strongest_resp["company_count"] >= thresholds["cross_company_medium"]:
        duty = "HIGH"
    else:
        duty = "UNKNOWN"
    if not stats.get("output_patterns"):
        output = "UNKNOWN"
    elif output_coverage >= thresholds["output_low_role_labeled_coverage"]:
        output = "LOW"
    elif output_coverage >= thresholds["output_medium_role_labeled_coverage"]:
        output = "MEDIUM"
    elif existing == "LOW" and strongest_output and strongest_output["company_count"] >= thresholds["cross_company_high"]:
        output = "HIGH"
    elif existing == "LOW" and strongest_output and strongest_output["company_count"] >= thresholds["cross_company_medium"]:
        output = "MEDIUM"
    else:
        output = "UNKNOWN"
    boundary_companies = int(strongest_resp.get("company_count") or 0) if strongest_resp else 0
    cross = "HIGH" if boundary_companies >= thresholds["cross_company_high"] else "MEDIUM" if boundary_companies >= thresholds["cross_company_medium"] else "LOW"
    return {
        "existing_role_coverage": {"level": existing, "verified_independent_jd_count": compare["candidate_title_match_company_count"], "verified_company_count": compare["candidate_title_match_company_count"], "conflicts": []},
        "duty_closure_difference": {"level": duty, "verified_independent_jd_count": int(strongest_resp.get("independent_jd_count") or 0) if strongest_resp else 0, "verified_company_count": int(strongest_resp.get("company_count") or 0) if strongest_resp else 0, "conflicts": ["HISTORICAL_RESPONSIBILITY_PROFILE_EMPTY"] if not compare["historical_responsibility_evidence_available"] else []},
        "output_difference": {"level": output, "verified_independent_jd_count": int(strongest_output.get("independent_jd_count") or 0) if strongest_output else 0, "verified_company_count": int(strongest_output.get("company_count") or 0) if strongest_output else 0, "conflicts": ["HISTORICAL_OUTPUT_PROFILE_UNAVAILABLE"]},
        "cross_company_boundary_repeat": {"level": cross, "verified_independent_jd_count": int(strongest_resp.get("independent_jd_count") or 0) if strongest_resp else 0, "verified_company_count": boundary_companies, "conflicts": []},
    }


def _claim(agent: str, stable_id: str, dimension: str, level: str, text: str, evidence_ids: Sequence[str], claim_type: str, reason: str) -> dict[str, Any]:
    return {
        "claim_id": f"{agent[:3].upper()}_{canonical_hash([stable_id, dimension, text])[:12].upper()}",
        "source_agent": agent, "dimension": dimension, "level": level,
        "claim": text, "evidence_ids": list(dict.fromkeys(evidence_ids)),
        "claim_type": claim_type, "reason": reason,
    }


def run_novelty_advocate(tools: FrozenEvidenceToolLayer, stable_id: str, thresholds: Mapping[str, Any]) -> dict[str, Any]:
    bundle = tools.call("NoveltyAdvocate", "get_candidate_bundle", stable_id)
    baselines = tools.call("NoveltyAdvocate", "search_existing_role_baselines", stable_id, {"top_k": 5})
    if not baselines:
        raise RuntimeError("NO_PRE_TARGET_EXISTING_ROLE_BASELINE")
    compare = tools.call("NoveltyAdvocate", "compare_candidate_to_role", stable_id, {"standard_job_id": baselines[0]["standard_job_id"]})
    stats = tools.call("NoveltyAdvocate", "get_evidence_statistics", stable_id)
    dims = _audited_dimensions(compare, stats, thresholds)
    resp_ids = _pattern_evidence(stats, "responsibility_patterns")
    output_ids = _pattern_evidence(stats, "output_patterns") or [
        str(value)
        for item in bundle.get("business_outputs") or []
        for value in item.get("evidence_ids") or []
    ][:12]
    shared_ids = _skill_evidence(bundle, compare["shared_skills"])
    hist = [compare["historical_evidence_id"]]
    strongest_resp = _strongest_pattern(stats, "responsibility_patterns")
    strongest_output = _strongest_pattern(stats, "output_patterns")
    dimension_claims = [
        _claim("NoveltyAdvocate", stable_id, "existing_role_coverage", dims["existing_role_coverage"]["level"], f"最强历史岗位{compare['standard_job_name']}的技能覆盖为{compare['skill_coverage']:.1%}，Candidate-only技能为{len(compare['candidate_only_skills'])}项。", [*hist, *shared_ids], "ROLE_COVERAGE", "仅比较目标年前历史岗位基线与冻结技能语境。"),
        _claim("NoveltyAdvocate", stable_id, "duty_closure_difference", dims["duty_closure_difference"]["level"], f"冻结证据形成{len(stats['responsibility_patterns'])}类跨JD重复职责；最强模式覆盖{(strongest_resp or {}).get('company_count', 0)}家企业。", resp_ids, "RESPONSIBILITY", "只陈述Phase 5重复职责，历史职责为空时不补造差异。"),
        _claim("NoveltyAdvocate", stable_id, "output_difference", dims["output_difference"]["level"], f"冻结证据形成{len(stats['output_patterns'])}类重复业务输出；最强输出覆盖{(strongest_output or {}).get('company_count', 0)}家企业。", output_ids, "OUTPUT", "业务输出只来自BUSINESS_OUTPUT证据。"),
        _claim("NoveltyAdvocate", stable_id, "cross_company_boundary_repeat", dims["cross_company_boundary_repeat"]["level"], f"最强重复职责模式来自{(strongest_resp or {}).get('company_count', 0)}家独立企业。", (strongest_resp or {}).get("evidence_ids", []), "CROSS_COMPANY", "SOURCE_CONCENTRATED不等于单企业支持。"),
    ]
    claims = [claim for claim in dimension_claims if claim["evidence_ids"]]
    return {
        "agent": "NoveltyAdvocate", "stable_candidate_id": stable_id,
        **{dimension: {**dims[dimension], "claim": dimension_claims[offset]["claim"], "evidence_ids": dimension_claims[offset]["evidence_ids"], "reason": dimension_claims[offset]["reason"]} for offset, dimension in enumerate(DIMENSIONS)},
        "claims": claims,
        "strongest_argument": max(claims[1:] or claims, key=lambda row: len(row["evidence_ids"]))["claim"],
        "uncertainties": list(dict.fromkeys(compare["limitations"])),
        "governance_decision": None,
    }


def run_existing_position_falsifier(tools: FrozenEvidenceToolLayer, stable_id: str, thresholds: Mapping[str, Any]) -> dict[str, Any]:
    bundle = tools.call("ExistingPositionFalsifier", "get_candidate_bundle", stable_id)
    baselines = tools.call("ExistingPositionFalsifier", "search_existing_role_baselines", stable_id, {"top_k": 5})
    if not baselines:
        raise RuntimeError("NO_PRE_TARGET_EXISTING_ROLE_BASELINE")
    compare = tools.call("ExistingPositionFalsifier", "compare_candidate_to_role", stable_id, {"standard_job_id": baselines[0]["standard_job_id"]})
    stats = tools.call("ExistingPositionFalsifier", "get_evidence_statistics", stable_id)
    dims = _audited_dimensions(compare, stats, thresholds)
    shared_ids = _skill_evidence(bundle, compare["shared_skills"])
    role_ids = [compare["historical_evidence_id"], *shared_ids]
    matched_jds = set(compare["candidate_title_match_jd_ids"])
    resp_ids = [value for item in bundle.get("responsibilities") or [] if item.get("jd_id") in matched_jds for value in item.get("evidence_ids") or []][:12]
    resp_ids = resp_ids or [value for item in bundle.get("responsibilities") or [] for value in item.get("evidence_ids") or []][:12]
    output_ids = [value for item in bundle.get("business_outputs") or [] if item.get("jd_id") in matched_jds for value in item.get("evidence_ids") or []][:12]
    output_ids = output_ids or [value for item in bundle.get("business_outputs") or [] for value in item.get("evidence_ids") or []][:12]
    strongest_resp = _strongest_pattern(stats, "responsibility_patterns")
    dimension_claims = [
        _claim("ExistingPositionFalsifier", stable_id, "existing_role_coverage", dims["existing_role_coverage"]["level"], f"最强已有岗位解释为{compare['standard_job_name']}：目标年前支持{compare['historical_support']}条，目标年冻结样本有{compare['candidate_title_match_company_count']}家企业使用相符岗位标题。", role_ids, "ROLE_COVERAGE", "历史岗位身份与Candidate技能语境同时入证。"),
        _claim("ExistingPositionFalsifier", stable_id, "duty_closure_difference", dims["duty_closure_difference"]["level"], f"Candidate职责 observation 中{compare['responsibility_role_labeled_coverage']:.1%}出现在与{compare['standard_job_name']}相符的冻结标题下。", resp_ids, "RESPONSIBILITY", "这是已有岗位解释强度，不替代缺失的历史职责profile。"),
        _claim("ExistingPositionFalsifier", stable_id, "output_difference", dims["output_difference"]["level"], f"Candidate业务输出 observation 中{compare['output_role_labeled_coverage']:.1%}出现在相符已有岗位标题下。", output_ids, "OUTPUT", "历史业务输出profile不可用时保持UNKNOWN。"),
        _claim("ExistingPositionFalsifier", stable_id, "cross_company_boundary_repeat", dims["cross_company_boundary_repeat"]["level"], f"跨企业重复存在，但它同时可能分布在已有岗位标题下；最强职责模式覆盖{(strongest_resp or {}).get('company_count', 0)}家企业。", (strongest_resp or {}).get("evidence_ids", []), "CROSS_COMPANY", "跨企业重复不自动等于独立岗位。"),
    ]
    claims = [claim for claim in dimension_claims if claim["evidence_ids"]]
    return {
        "agent": "ExistingPositionFalsifier", "stable_candidate_id": stable_id,
        **{dimension: {**dims[dimension], "claim": dimension_claims[offset]["claim"], "evidence_ids": dimension_claims[offset]["evidence_ids"], "reason": dimension_claims[offset]["reason"]} for offset, dimension in enumerate(DIMENSIONS)},
        "claims": claims,
        "strongest_existing_role_alternative": {
            "standard_job_id": compare["standard_job_id"], "standard_job_name": compare["standard_job_name"],
            "reason": dimension_claims[0]["claim"], "evidence_ids": role_ids,
        },
        "strongest_argument": dimension_claims[0]["claim"],
        "uncertainties": list(dict.fromkeys(compare["limitations"])),
        "governance_decision": None,
    }


def run_evidence_auditor(tools: FrozenEvidenceToolLayer, stable_id: str, claims: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    audits = []
    for claim in claims:
        result = tools.call("EvidenceAuditor", "check_claim_support", stable_id, {
            "claim": claim["claim"], "evidence_ids": claim["evidence_ids"], "claim_type": claim["claim_type"],
        })
        audits.append({
            "claim_id": claim["claim_id"], "source_agent": claim["source_agent"],
            "claim": claim["claim"], "dimension": claim["dimension"],
            "proposed_level": claim["level"], "audit_status": result["audit_status"],
            "verified_evidence_ids": result["verified_evidence_ids"],
            "independent_jd_count": result["independent_jd_count"],
            "company_count": result["company_count"], "audit_reason": result["audit_reason"],
        })
    return {
        "agent": "EvidenceAuditor", "stable_candidate_id": stable_id,
        "claims": audits,
        "is_voting_agent": False,
        "supported_count": sum(row["audit_status"] == "SUPPORTED" for row in audits),
        "partial_count": sum(row["audit_status"] == "PARTIAL" for row in audits),
        "unsupported_count": sum(row["audit_status"] == "UNSUPPORTED" for row in audits),
    }


def detect_real_conflict(advocate: Mapping[str, Any], falsifier: Mapping[str, Any], audit: Mapping[str, Any], config: Mapping[str, Any]) -> tuple[bool, str, list[str]]:
    audited = {row["claim_id"]: row for row in audit["claims"]}
    supported_adv = [claim for claim in advocate["claims"] if audited[claim["claim_id"]]["audit_status"] == "SUPPORTED"]
    supported_fal = [claim for claim in falsifier["claims"] if audited[claim["claim_id"]]["audit_status"] == "SUPPORTED"]
    pairs = set(tuple(pair) for pair in config["arbitration"]["conflict_pairs"])
    for left in supported_adv:
        for right in supported_fal:
            pair = (f"{left['dimension']}:{left['level']}", f"{right['dimension']}:{right['level']}")
            if pair in pairs:
                return True, f"REAL_SUPPORTED_CONFLICT:{pair[0]}_VS_{pair[1]}", [left["claim_id"], right["claim_id"]]
    return False, "NO_REAL_SUPPORTED_KEY_DIMENSION_CONFLICT", []


def run_arbitrator(tools: FrozenEvidenceToolLayer, stable_id: str, claim_ids: Sequence[str], audit: Mapping[str, Any]) -> dict[str, Any]:
    audited = {row["claim_id"]: row for row in audit["claims"]}
    relied = [audited[value] for value in claim_ids if value in audited and audited[value]["audit_status"] == "SUPPORTED"]
    return {
        "agent": "Arbitrator", "stable_candidate_id": stable_id,
        "result": "KEEP_PROGRAM_AUDITED_DIMENSIONS",
        "reason": "双方关键主张均有证据，仲裁保留程序统计并把未解决语义冲突交给规则的DEFER保护。",
        "relied_claim_ids": [row["claim_id"] for row in relied],
        "governance_decision": None,
    }


def apply_governance_rule(
    stable_id: str,
    audited_dimensions: Mapping[str, Mapping[str, Any]],
    audit: Mapping[str, Any],
    stats: Mapping[str, Any],
    alternative: Mapping[str, Any],
    rules: Mapping[str, Any],
    arbitration_triggered: bool,
) -> dict[str, Any]:
    levels = {key: audited_dimensions[key]["level"] for key in DIMENSIONS}
    unsupported = [row for row in audit["claims"] if row["audit_status"] in {"UNSUPPORTED", "CONFLICT"}]
    companies = int(stats.get("company_count") or 0)
    stable_bundle = len(stats.get("responsibility_patterns") or []) >= rules["thresholds"]["stable_bundle_min_responsibility_patterns"]
    decision = "DEFER"
    if (
        not arbitration_triggered and not unsupported and companies > 1
        and levels["existing_role_coverage"] == "LOW"
        and levels["duty_closure_difference"] == "HIGH"
        and levels["output_difference"] in {"MEDIUM", "HIGH"}
        and levels["cross_company_boundary_repeat"] in {"MEDIUM", "HIGH"}
    ):
        decision = "PROPOSE_NEW_POSITION"
    elif (
        not arbitration_triggered and not unsupported and stable_bundle
        and levels["existing_role_coverage"] == "HIGH"
        and levels["duty_closure_difference"] == "MEDIUM"
        and levels["cross_company_boundary_repeat"] in {"MEDIUM", "HIGH"}
    ):
        decision = "UPDATE_EXISTING_POSITION"
    elif (
        not arbitration_triggered and not unsupported
        and levels["existing_role_coverage"] == "HIGH"
        and levels["duty_closure_difference"] == "LOW"
        and levels["cross_company_boundary_repeat"] in {"MEDIUM", "HIGH"}
    ):
        decision = "DIRECTION_OR_VARIANT"
    elif (
        not arbitration_triggered and not unsupported and not stable_bundle
        and levels["existing_role_coverage"] == "HIGH"
        and levels["duty_closure_difference"] == "LOW"
        and levels["output_difference"] == "LOW"
    ):
        decision = "REJECT"
    target_required = decision in {"UPDATE_EXISTING_POSITION", "DIRECTION_OR_VARIANT"}
    evidence_ids = list(dict.fromkeys(
        evidence_id
        for row in audit["claims"]
        if row["audit_status"] in {"SUPPORTED", "PARTIAL"}
        for evidence_id in row["verified_evidence_ids"]
    ))
    return {
        "decision": decision,
        "target_existing_role_id": alternative.get("standard_job_id") if target_required else "",
        "target_existing_role_name": alternative.get("standard_job_name") if target_required else "",
        "ability_change_summary": (
            f"建议人工审核将稳定重复能力bundle纳入{alternative.get('standard_job_name')}能力边界；本轮不写回。"
            if decision == "UPDATE_EXISTING_POSITION" else ""
        ),
        "reason": f"配置化规则映射：{levels}；stable_bundle={stable_bundle}；arbitration_triggered={arbitration_triggered}。",
        "evidence_ids": evidence_ids,
        "quality_flags": list(stats.get("quality_flags") or []),
        "rule_version": rules["schema_version"],
        "majority_vote_used": False,
        "formal_dictionary_write": False,
        "registry_write": False,
        "review_status": "PENDING_HUMAN_REVIEW",
    }


def validate_agent_output(output: Mapping[str, Any], expected_agent: str, stable_id: str) -> None:
    if output.get("agent") != expected_agent or output.get("stable_candidate_id") != stable_id:
        raise ValueError("AGENT_IDENTITY_OR_SUBJECT_MISMATCH")
    if output.get("governance_decision") is not None:
        raise ValueError("STANCE_AGENT_CANNOT_OUTPUT_GOVERNANCE_DECISION")
    if expected_agent in {"NoveltyAdvocate", "ExistingPositionFalsifier"}:
        for dimension in DIMENSIONS:
            item = output.get(dimension) or {}
            if item.get("level") not in LEVELS:
                raise ValueError(f"INVALID_AGENT_DIMENSION:{dimension}")
            if not item.get("evidence_ids") and item.get("level") != "UNKNOWN":
                raise ValueError(f"INVALID_AGENT_DIMENSION:{dimension}")
        for claim in output.get("claims") or []:
            if not claim.get("evidence_ids"):
                raise ValueError("AGENT_CLAIM_REQUIRES_EVIDENCE_IDS")
    if expected_agent == "ExistingPositionFalsifier":
        alternative = output.get("strongest_existing_role_alternative") or {}
        if not alternative.get("standard_job_id") or not any(str(value).startswith("HIST_") for value in alternative.get("evidence_ids") or []):
            raise ValueError("FALSIFIER_REQUIRES_EXISTING_ROLE_EVIDENCE")


def validate_governance_result(result: Mapping[str, Any]) -> None:
    governance = result.get("governance") or {}
    if governance.get("decision") not in DECISIONS:
        raise ValueError("INVALID_GOVERNANCE_DECISION")
    if governance.get("majority_vote_used") is not False:
        raise ValueError("GOVERNANCE_CANNOT_USE_MAJORITY_VOTE")
    if governance.get("review_status") != "PENDING_HUMAN_REVIEW":
        raise ValueError("HUMAN_REVIEW_STATUS_REQUIRED")
    if governance.get("formal_dictionary_write") or governance.get("registry_write"):
        raise ValueError("FORMAL_WRITE_FORBIDDEN")
    if not governance.get("evidence_ids"):
        raise ValueError("FINAL_DECISION_REQUIRES_AUDITED_EVIDENCE")


def run_candidate_governance(
    tools: FrozenEvidenceToolLayer,
    stable_id: str,
    rules: Mapping[str, Any],
    cache: GovernanceTaskCache,
    cost: AgentCostAudit,
) -> dict[str, Any]:
    bundle = tools.get_candidate_bundle(stable_id)
    bundle_hash = canonical_hash(bundle)
    thresholds = rules["thresholds"]

    def cached_agent(agent: str, runner: Callable[[], dict[str, Any]], input_payload: Mapping[str, Any]) -> dict[str, Any]:
        prompt_hash = canonical_hash({"policy": AGENT_POLICY_VERSION, "agent": agent, "rules": rules["schema_version"]})
        key = canonical_hash({"agent": agent, "stable_candidate_id": stable_id, "prompt_hash": prompt_hash, "bundle_hash": bundle_hash})
        response, hit = cache.get_or_run(key, runner)
        cost.record(agent, stable_id, prompt_hash, bundle_hash, response, input_payload, hit)
        return response

    advocate = cached_agent("NoveltyAdvocate", lambda: run_novelty_advocate(tools, stable_id, thresholds), {"bundle": bundle, "role": "NoveltyAdvocate"})
    falsifier = cached_agent("ExistingPositionFalsifier", lambda: run_existing_position_falsifier(tools, stable_id, thresholds), {"bundle": bundle, "role": "ExistingPositionFalsifier"})
    validate_agent_output(advocate, "NoveltyAdvocate", stable_id)
    validate_agent_output(falsifier, "ExistingPositionFalsifier", stable_id)
    all_claims = [*advocate["claims"], *falsifier["claims"]]
    audit = cached_agent("EvidenceAuditor", lambda: run_evidence_auditor(tools, stable_id, all_claims), {"bundle": bundle, "claims": all_claims})
    baselines = tools.search_existing_role_baselines(stable_id, top_k=1)
    compare = tools.compare_candidate_to_role(stable_id, baselines[0]["standard_job_id"])
    stats = tools.get_evidence_statistics(stable_id)
    audited_dimensions = _audited_dimensions(compare, stats, thresholds)
    for dimension in DIMENSIONS:
        audited_dimensions[dimension]["audited_evidence_ids"] = list(dict.fromkeys(
            evidence_id
            for row in audit["claims"]
            if row["dimension"] == dimension and row["audit_status"] in {"SUPPORTED", "PARTIAL"}
            for evidence_id in row["verified_evidence_ids"]
        ))
    triggered, conflict_reason, conflict_claims = detect_real_conflict(advocate, falsifier, audit, rules)
    arbitration = {"triggered": triggered, "reason": conflict_reason, "result": None}
    if triggered:
        arbitration["result"] = cached_agent("Arbitrator", lambda: run_arbitrator(tools, stable_id, conflict_claims, audit), {"bundle": bundle, "claims": conflict_claims})
    governance = apply_governance_rule(
        stable_id, audited_dimensions, audit, stats,
        falsifier["strongest_existing_role_alternative"], rules, triggered,
    )
    result = {
        "schema_version": "phase6_candidate_governance_v1",
        "runtime_mode": RUNTIME_MODE,
        "real_llm_experiment": False,
        "stable_candidate_id": stable_id,
        "candidate_bundle_hash": bundle_hash,
        "novelty_advocate": advocate,
        "existing_position_falsifier": falsifier,
        "evidence_audit": audit,
        "audited_dimensions": audited_dimensions,
        "arbitration": arbitration,
        "governance": governance,
        "review_status": "PENDING_HUMAN_REVIEW",
        "phase7_executed": False,
    }
    validate_governance_result(result)
    return result


def summarize_governance(result: Mapping[str, Any], phase5_summary: Mapping[str, Any]) -> dict[str, Any]:
    audit = result["evidence_audit"]
    dims = result["audited_dimensions"]
    governance = result["governance"]
    return {
        "stable_candidate_id": result["stable_candidate_id"],
        "discovery_rank": phase5_summary["frozen_candidate_rank"],
        "discovery_score": phase5_summary["discovery_score"],
        "existing_role_coverage": dims["existing_role_coverage"]["level"],
        "duty_closure_difference": dims["duty_closure_difference"]["level"],
        "output_difference": dims["output_difference"]["level"],
        "cross_company_boundary_repeat": dims["cross_company_boundary_repeat"]["level"],
        "advocate_claim_count": len(result["novelty_advocate"]["claims"]),
        "falsifier_claim_count": len(result["existing_position_falsifier"]["claims"]),
        "auditor_supported": audit["supported_count"],
        "auditor_partial": audit["partial_count"],
        "auditor_unsupported": audit["unsupported_count"],
        "arbitrator_triggered": result["arbitration"]["triggered"],
        "governance_decision": governance["decision"],
        "target_existing_role": governance["target_existing_role_name"],
        "quality_flags": governance["quality_flags"],
        "human_review_status": result["review_status"],
    }
