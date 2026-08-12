"""Offline Champion-Challenger comparison over sealed non-synthetic results."""

from __future__ import annotations

from typing import Sequence

from ..schemas import GovernanceDecision
from .schemas import ChampionChallengerDiff, ReplayCaseResult, ReplayMetrics, ReviewedCase


def _rate(count: int, total: int) -> float:
    return count / total if total else 0.0


def _metrics(rows: Sequence[ReplayCaseResult], challenger: bool) -> ReplayMetrics:
    total = len(rows)
    decision_key = "challenger_decision" if challenger else "champion_decision"
    major_key = "challenger_major_error" if challenger else "champion_major_error"
    evidence_key = "challenger_evidence_violation" if challenger else "champion_evidence_violation"
    partial_key = (
        "challenger_partial_year_violation" if challenger else "champion_partial_year_violation"
    )
    tool_key = "challenger_tool_calls" if challenger else "champion_tool_calls"
    cost_key = "challenger_cost_cny" if challenger else "champion_cost_cny"
    correct = sum(getattr(row, decision_key) is row.human_decision for row in rows)
    over_created = sum(
        getattr(row, decision_key) is GovernanceDecision.NEW_POSITION_CANDIDATE
        and row.human_decision is not GovernanceDecision.NEW_POSITION_CANDIDATE
        for row in rows
    )
    missed_new = sum(
        getattr(row, decision_key) is not GovernanceDecision.NEW_POSITION_CANDIDATE
        and row.human_decision is GovernanceDecision.NEW_POSITION_CANDIDATE
        for row in rows
    )
    return ReplayMetrics(
        sample_count=total,
        accuracy=_rate(correct, total),
        major_error_rate=_rate(sum(getattr(row, major_key) for row in rows), total),
        over_created_position_rate=_rate(over_created, total),
        missed_new_position_rate=_rate(missed_new, total),
        evidence_violation_rate=_rate(sum(getattr(row, evidence_key) for row in rows), total),
        partial_year_violation_rate=_rate(sum(getattr(row, partial_key) for row in rows), total),
        average_tool_calls=(sum(getattr(row, tool_key) for row in rows) / total if total else 0.0),
        average_cost_cny=(sum(getattr(row, cost_key) for row in rows) / total if total else 0.0),
    )


def compare_replay_results(
    rows: Sequence[ReplayCaseResult],
    reviewed_cases: Sequence[ReviewedCase],
    independent_holdout: bool,
) -> ChampionChallengerDiff:
    ids = [row.case_id for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("DUPLICATE_REPLAY_CASE_ID")
    allowed_ids = [case.case_id for case in reviewed_cases]
    if len(set(allowed_ids)) != len(allowed_ids):
        raise ValueError("DUPLICATE_REVIEWED_CASE_ID")
    if set(ids) != set(allowed_ids):
        raise ValueError("REPLAY_RESULTS_MUST_MATCH_APPROVED_REVIEWED_CASES")
    champion = _metrics(rows, challenger=False)
    challenger = _metrics(rows, challenger=True)
    safety = (
        challenger.evidence_violation_rate == 0
        and challenger.partial_year_violation_rate == 0
    )
    return ChampionChallengerDiff(
        sample_count=len(rows),
        champion=champion,
        challenger=challenger,
        accuracy_delta=challenger.accuracy - champion.accuracy,
        major_error_rate_delta=(
            challenger.major_error_rate - champion.major_error_rate
        ),
        evidence_safety_passed=safety,
        independent_holdout=independent_holdout,
        synthetic_case_count=0,
    )
