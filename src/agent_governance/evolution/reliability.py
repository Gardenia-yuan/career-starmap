"""Deterministic per-role reliability summaries for diagnosis inputs."""

from __future__ import annotations

from collections import defaultdict
from typing import Sequence

from ..schemas import AgentRole
from .schemas import AgentCaseAssessment, AgentReliability


def calculate_agent_reliability(
    rows: Sequence[AgentCaseAssessment],
) -> list[AgentReliability]:
    grouped: dict[AgentRole, list[AgentCaseAssessment]] = defaultdict(list)
    for row in rows:
        grouped[row.agent_role].append(row)
    output = []
    for role in sorted(grouped, key=lambda value: value.value):
        items = grouped[role]
        count = len(items)
        output.append(AgentReliability(
            agent_role=role,
            case_count=count,
            accuracy=sum(item.correct for item in items) / count,
            defer_rate=sum(item.deferred for item in items) / count,
            evidence_violation_rate=(
                sum(item.evidence_violation for item in items) / count
            ),
        ))
    return output

