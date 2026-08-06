#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cost-aware routing for large-scale skill extraction."""

from __future__ import annotations

import re
import hashlib
from collections import defaultdict
from typing import Any, Dict, List, Mapping, Optional, Sequence


TECHNICAL_HINTS = re.compile(
    r"算法|人工智能|机器学习|深度学习|大模型|数据|开发|架构|运维|测试|"
    r"机器人|自动驾驶|嵌入式|云计算|AI|LLM|RAG|Agent|Python|Java|"
    r"C\+\+|SQL|模型|视觉|信号处理",
    flags=re.IGNORECASE,
)


def route_skill_extraction(
    *,
    raw_title: str,
    jd_text: str,
    keyword_count: int,
    candidate_only_count: int,
    embedding_top_score: Optional[float] = None,
    normalization_disagreement: bool = False,
) -> Dict[str, Any]:
    """Choose the cheapest sufficient layer without silently dropping skills."""

    technical = bool(TECHNICAL_HINTS.search(f"{raw_title} {jd_text}"))
    run_embedding = candidate_only_count > 0 or (
        technical and keyword_count < 3
    )
    run_flash = (
        technical
        and (
            keyword_count == 0
            or (candidate_only_count > 0 and keyword_count < 3)
            or candidate_only_count >= 3
            or (
                embedding_top_score is not None
                and embedding_top_score < 0.72
            )
        )
    )
    run_pro = bool(normalization_disagreement)
    reasons = []
    if candidate_only_count:
        reasons.append("candidate_only_skill_present")
    if technical and keyword_count == 0:
        reasons.append("technical_jd_zero_direct_skill")
    elif technical and keyword_count < 3:
        reasons.append("technical_jd_sparse_direct_skill")
    if embedding_top_score is not None and embedding_top_score < 0.72:
        reasons.append("low_embedding_normalization_confidence")
    if normalization_disagreement:
        reasons.append("normalization_disagreement")
    if run_pro:
        stage = "pro_adjudication"
        priority = 100
    elif run_flash:
        stage = "flash_open_extraction"
        priority = 80 if keyword_count == 0 else 70
    elif run_embedding:
        stage = "local_embedding_review"
        priority = 50 + min(candidate_only_count, 10)
    else:
        stage = "keyword_complete"
        priority = 10
    return {
        "stage": stage,
        "run_keyword": True,
        "run_embedding": run_embedding,
        "run_flash": run_flash,
        "run_pro": run_pro,
        "technical_jd": technical,
        "keyword_count": int(keyword_count),
        "candidate_only_count": int(candidate_only_count),
        "review_priority": priority,
        "reasons": reasons,
        "budget_policy": {
            "embedding": "local_zero_api_cost",
            "flash": "priority_queue_with_global_rate_cap",
            "pro": "disagreement_only_with_global_rate_cap",
        },
    }


def _stable_exploration_rank(task_id: str, stratum: str) -> int:
    payload = f"{stratum}\x1f{task_id}".encode("utf-8")
    return int(hashlib.sha256(payload).hexdigest(), 16)


def select_flash_task_ids(
    tasks: Sequence[Mapping[str, Any]],
    *,
    total_rows: int,
    global_max_rate: float = 0.10,
    high_risk_max_rate: float = 0.08,
) -> Dict[str, Any]:
    """Select high-risk tasks, then fill the remaining cap by strata.

    This prevents a strict trigger from using only a tiny fraction of the
    available Flash budget while avoiding the opposite extreme of sending the
    entire embedding-review pool to an external model.
    """

    if not 0 <= high_risk_max_rate <= global_max_rate <= 1:
        raise ValueError(
            "Flash比例必须满足0 <= high_risk_max_rate <= global_max_rate <= 1"
        )
    global_limit = min(
        len(tasks),
        max(1, int(total_rows * global_max_rate))
        if tasks and global_max_rate > 0
        else 0,
    )
    high_risk_limit = min(
        global_limit,
        max(1, int(total_rows * high_risk_max_rate))
        if tasks and high_risk_max_rate > 0
        else 0,
    )
    high_risk = sorted(
        (
            task for task in tasks
            if bool(task.get("flash_high_risk"))
        ),
        key=lambda task: (
            -int(task.get("review_priority") or 0),
            str(task.get("task_id") or ""),
        ),
    )
    selected_high_risk = high_risk[:high_risk_limit]
    selected_ids = {
        str(task.get("task_id") or "") for task in selected_high_risk
    }

    groups: Dict[str, List[Mapping[str, Any]]] = defaultdict(list)
    for task in tasks:
        task_id = str(task.get("task_id") or "")
        if not task_id or task_id in selected_ids:
            continue
        if not bool(task.get("flash_exploration_eligible")):
            continue
        stratum = str(
            task.get("exploration_stratum")
            or task.get("raw_job_title")
            or "unknown"
        )
        groups[stratum].append(task)
    for stratum, values in groups.items():
        values.sort(
            key=lambda task: (
                _stable_exploration_rank(
                    str(task.get("task_id") or ""), stratum
                ),
                str(task.get("task_id") or ""),
            )
        )

    selected_exploration: List[Mapping[str, Any]] = []
    strata = sorted(groups)
    offsets = defaultdict(int)
    while len(selected_ids) < global_limit:
        progressed = False
        for stratum in strata:
            offset = offsets[stratum]
            values = groups[stratum]
            if offset >= len(values):
                continue
            task = values[offset]
            offsets[stratum] += 1
            task_id = str(task.get("task_id") or "")
            if task_id in selected_ids:
                continue
            selected_ids.add(task_id)
            selected_exploration.append(task)
            progressed = True
            if len(selected_ids) >= global_limit:
                break
        if not progressed:
            break
    ordered_ids = [
        str(task.get("task_id") or "") for task in selected_high_risk
    ] + [
        str(task.get("task_id") or "") for task in selected_exploration
    ]
    return {
        "selected_task_ids": ordered_ids,
        "selected_high_risk_task_ids": [
            str(task.get("task_id") or "") for task in selected_high_risk
        ],
        "selected_exploration_task_ids": [
            str(task.get("task_id") or "")
            for task in selected_exploration
        ],
        "global_limit": global_limit,
        "high_risk_limit": high_risk_limit,
        "high_risk_eligible": len(high_risk),
        "exploration_pool": sum(map(len, groups.values())),
    }
