"""Mode-gated adapter around the existing cached DeepSeek JSON client."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from pydantic import Field

from src.common.deepseek_client import DeepSeekJsonClient, JsonlCache, run_cached_tasks

from .preflight import BudgetPolicy, GovernanceRunMode, preflight_model_budget
from .schemas import AgentRole, StrictModel


class ModelTask(StrictModel):
    task_id: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    agent_role: AgentRole
    bundle_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_scope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    workflow_version: str = Field(min_length=1)
    schema_version: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    payload: dict[str, Any]


class ModelRunReport(StrictModel):
    mode: GovernanceRunMode
    api_called: bool
    api_attempted_count: int = Field(ge=0)
    cache_hit_count: int = Field(ge=0)
    estimated_or_actual_spent_cny: float = Field(ge=0)
    results: list[dict[str, Any]]
    missing_task_ids: list[str]


class GovernanceModelGateway:
    """Keep model execution opt-in while reusing the existing client and cache."""

    def __init__(
        self,
        mode: GovernanceRunMode,
        cache_path: Path,
        client: DeepSeekJsonClient | None = None,
        explicit_execute: bool = False,
        budget_policy: BudgetPolicy | None = None,
        expected_output_tokens: int = 800,
        concurrency: int = 1,
    ) -> None:
        self.mode = mode
        self.cache_path = cache_path
        self.client = client
        self.explicit_execute = explicit_execute
        self.budget_policy = budget_policy or BudgetPolicy()
        self.expected_output_tokens = int(expected_output_tokens)
        self.concurrency = int(concurrency)
        if self.expected_output_tokens < 1:
            raise ValueError("expected_output_tokens must be positive")
        if self.concurrency < 1:
            raise ValueError("concurrency must be positive")

    def _require_client(self) -> DeepSeekJsonClient:
        if self.client is None:
            raise RuntimeError(f"MODEL_CLIENT_REQUIRED_FOR_{self.mode.value.upper()}")
        return self.client

    @staticmethod
    def _task_payload(task: ModelTask) -> dict[str, Any]:
        # Boundary metadata becomes part of the existing client's task hash.
        return task.model_dump(mode="json")

    def run(
        self,
        system_prompt: str,
        tasks: Sequence[ModelTask],
        mock_outputs: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> ModelRunReport:
        if not tasks:
            return ModelRunReport(
                mode=self.mode,
                api_called=False,
                api_attempted_count=0,
                cache_hit_count=0,
                estimated_or_actual_spent_cny=0.0,
                results=[],
                missing_task_ids=[],
            )
        if self.mode is GovernanceRunMode.MOCK:
            outputs = mock_outputs or {}
            missing = [task.task_id for task in tasks if task.task_id not in outputs]
            return ModelRunReport(
                mode=self.mode,
                api_called=False,
                api_attempted_count=0,
                cache_hit_count=0,
                estimated_or_actual_spent_cny=0.0,
                results=[
                    {"task_id": task.task_id, "result": dict(outputs[task.task_id]), "mock": True}
                    for task in tasks if task.task_id in outputs
                ],
                missing_task_ids=missing,
            )

        client = self._require_client()
        payloads = [self._task_payload(task) for task in tasks]
        hashes = [client.task_hash(system_prompt, payload) for payload in payloads]
        cache = JsonlCache(self.cache_path)
        cached_rows = [cache.get(task_hash) for task_hash in hashes]

        if self.mode is GovernanceRunMode.REPLAY:
            results = [dict(row) for row in cached_rows if row and not row.get("error")]
            missing = [
                task.task_id
                for task, row in zip(tasks, cached_rows)
                if not row or row.get("error")
            ]
            return ModelRunReport(
                mode=self.mode,
                api_called=False,
                api_attempted_count=0,
                cache_hit_count=len(results),
                estimated_or_actual_spent_cny=0.0,
                results=results,
                missing_task_ids=missing,
            )

        task_estimates = [
            0.0 if row and not row.get("error") else client.estimate_request_cost_cny(
                system_prompt, payload, self.expected_output_tokens
            )
            for payload, row in zip(payloads, cached_rows)
        ]
        estimated_cost = sum(task_estimates)
        if self.mode is GovernanceRunMode.PLAN:
            return ModelRunReport(
                mode=self.mode,
                api_called=False,
                api_attempted_count=0,
                cache_hit_count=sum(bool(row and not row.get("error")) for row in cached_rows),
                estimated_or_actual_spent_cny=round(estimated_cost, 6),
                results=[
                    {
                        "task_id": task.task_id,
                        "task_hash": task_hash,
                        "cached": bool(row and not row.get("error")),
                        "estimated_cost_cny": 0.0 if row and not row.get("error") else round(estimate, 8),
                    }
                    for task, task_hash, row, estimate in zip(
                        tasks, hashes, cached_rows, task_estimates
                    )
                ],
                missing_task_ids=[],
            )

        if self.mode is not GovernanceRunMode.SHADOW:
            raise RuntimeError("UNSUPPORTED_GOVERNANCE_RUN_MODE")
        candidate_count = len({task.subject_id for task in tasks})
        preflight = preflight_model_budget(
            GovernanceRunMode.SHADOW,
            candidate_count=candidate_count,
            estimated_cost_cny=estimated_cost,
            explicit_execute=self.explicit_execute,
            policy=self.budget_policy,
        )
        if not preflight.api_execution_allowed:
            raise RuntimeError("SHADOW_PREFLIGHT_REJECTED:" + ",".join(preflight.reasons or ["EXECUTE_NOT_APPROVED"]))
        pending_count = sum(not row or row.get("error") for row in cached_rows)
        report = run_cached_tasks(
            client=client,
            system_prompt=system_prompt,
            tasks=payloads,
            cache_path=self.cache_path,
            execute=True,
            max_tasks=len(tasks),
            budget_cny=self.budget_policy.hard_budget_cny,
            expected_output_tokens=self.expected_output_tokens,
            concurrency=self.concurrency,
        )
        returned_ids = {
            str(row.get("task_id")) for row in report["results"] if row.get("task_id")
        }
        return ModelRunReport(
            mode=self.mode,
            api_called=pending_count > 0,
            api_attempted_count=pending_count,
            cache_hit_count=int(report["cached_count"]),
            estimated_or_actual_spent_cny=float(report["estimated_or_actual_spent_cny"]),
            results=[dict(row) for row in report["results"]],
            missing_task_ids=[task.task_id for task in tasks if task.task_id not in returned_ids],
        )
