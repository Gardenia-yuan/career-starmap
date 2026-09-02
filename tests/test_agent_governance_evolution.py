from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from src.agent_governance.evolution import (
    build_challenger,
    build_promotion_proposal,
    build_reviewed_cases,
    calculate_agent_reliability,
    compare_replay_results,
    default_genome,
    diagnose_error_patterns,
)
from src.agent_governance.evolution.schemas import (
    AgentCaseAssessment,
    PromotionRecommendation,
    ReplayCaseResult,
)
from src.agent_governance.review import MemoryReviewMaterial, ReviewStore, make_review_thread_id
from src.agent_governance.schemas import (
    AgentRole,
    BranchStatus,
    ConflictReport,
    DatasetRole,
    EvidenceAuditReport,
    GovernanceCandidateDecision,
    GovernanceDecision,
    HumanCorrection,
    HumanReviewItem,
    ReviewAction,
    ReviewErrorType,
)


def _material(dataset_role: DatasetRole = DatasetRole.DEVELOPMENT) -> MemoryReviewMaterial:
    now = datetime.now(timezone.utc)
    bundle_hash = "a" * 64
    workflow_version = "agent_governance_stage_c2_v1"
    item = HumanReviewItem(
        review_id="REVIEW_1",
        thread_id=make_review_thread_id("REVIEW_1", bundle_hash, workflow_version),
        subject_id="CAND_1",
        dataset_role=dataset_role,
        bundle_hash=bundle_hash,
        evidence_scope_hash="b" * 64,
        workflow_version=workflow_version,
        candidate_snapshot={"tentative_name": "LangGraph工程师"},
        decision=GovernanceCandidateDecision(
            subject_id="CAND_1",
            decision=GovernanceDecision.NEW_POSITION_CANDIDATE,
            requires_arbitrator=False,
            requires_human_review=True,
            formal_publication_allowed=False,
        ),
        conflict=ConflictReport(
            subject_id="CAND_1",
            conflict_types=[],
            requires_arbitrator=False,
            requires_human_review=True,
        ),
        audit_report=EvidenceAuditReport(
            subject_id="CAND_1",
            branch_status=BranchStatus.COMPLETED,
            links=[],
        ),
        agent_trajectories=[],
        created_at=now,
        formal_publication_allowed=False,
    )
    correction = HumanCorrection(
        correction_id="CORR_1",
        review_id="REVIEW_1",
        action=ReviewAction.EDIT,
        corrected_decision=GovernanceDecision.DIRECTION_OR_VARIANT,
        target_position_id="POS_AI_APP",
        field_edits={"tentative_name": "LangGraph技术方向"},
        rationale="属于AI应用工程师的技术方向",
        reviewer_id="reviewer-pseudonym-1",
        reviewed_at=now,
        error_type=ReviewErrorType.TECH_SPECIALIZATION_AS_POSITION,
        major_error=True,
        approved_for_memory=True,
    )
    return MemoryReviewMaterial(item=item, correction=correction)


class ReviewedCaseAndDiagnosisTests(unittest.TestCase):
    def test_only_human_approved_development_material_becomes_reviewed_case(self) -> None:
        result = build_reviewed_cases([
            _material(DatasetRole.DEVELOPMENT),
            _material(DatasetRole.SYNTHETIC),
        ])
        self.assertEqual(len(result.cases), 1)
        case = result.cases[0]
        self.assertEqual(case.human_decision, GovernanceDecision.DIRECTION_OR_VARIANT)
        self.assertFalse(case.source_is_synthetic)
        self.assertEqual(len(result.exclusions), 1)
        self.assertIn("DATASET_ROLE_NOT_DEVELOPMENT", result.exclusions[0])

    def test_review_store_exposes_only_explicit_memory_material(self) -> None:
        material = _material()
        with tempfile.TemporaryDirectory() as temporary:
            with ReviewStore(Path(temporary) / "review.sqlite") as store:
                store.enqueue(material.item)
                store.submit_correction(material.correction)
                rows = store.list_memory_material()
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0].correction.approved_for_memory)

    def test_diagnosis_and_genome_mutation_are_deterministic_and_whitelisted(self) -> None:
        case = build_reviewed_cases([_material()]).cases[0]
        diagnoses = diagnose_error_patterns([case, case.model_copy(update={"case_id": "CASE_2"})])
        self.assertEqual(len(diagnoses), 1)
        diagnosis = diagnoses[0]
        self.assertEqual(diagnosis.frequency, 2)
        self.assertEqual(diagnosis.affected_agent, AgentRole.EXISTING_POSITION_FALSIFIER)
        champion = default_genome()
        challenger = build_challenger(champion, diagnosis)
        self.assertLessEqual(len(challenger.diff), 2)
        self.assertTrue(all(
            row.path in diagnosis.suggested_strategy_dimensions
            for row in challenger.diff
        ))
        self.assertEqual(
            challenger.genome.immutable_safety_rules_hash,
            champion.immutable_safety_rules_hash,
        )
        self.assertFalse(challenger.automatic_promotion_allowed)


def _replay_rows(count: int, violation: bool = False) -> list[ReplayCaseResult]:
    return [ReplayCaseResult(
        case_id=f"CASE_{index}",
        human_decision=GovernanceDecision.DIRECTION_OR_VARIANT,
        champion_decision=GovernanceDecision.NEW_POSITION_CANDIDATE,
        challenger_decision=GovernanceDecision.DIRECTION_OR_VARIANT,
        champion_major_error=True,
        challenger_major_error=False,
        challenger_evidence_violation=(violation and index == 0),
        champion_tool_calls=3,
        challenger_tool_calls=4,
        champion_cost_cny=0.01,
        challenger_cost_cny=0.02,
    ) for index in range(count)]


def _reviewed_cases(count: int):
    base = build_reviewed_cases([_material()]).cases[0]
    return [base.model_copy(update={"case_id": f"CASE_{index}"}) for index in range(count)]


class ReplayPromotionAndReliabilityTests(unittest.TestCase):
    def _challenger(self):
        case = build_reviewed_cases([_material()]).cases[0]
        diagnosis = diagnose_error_patterns([case])[0]
        return build_challenger(default_genome(), diagnosis)

    def test_sample_thresholds_block_promotion_below_fifty(self) -> None:
        challenger = self._challenger()
        nineteen = build_promotion_proposal(
            challenger,
            compare_replay_results(
                _replay_rows(19), _reviewed_cases(19), independent_holdout=True
            ),
        )
        twenty = build_promotion_proposal(
            challenger,
            compare_replay_results(
                _replay_rows(20), _reviewed_cases(20), independent_holdout=True
            ),
        )
        self.assertEqual(nineteen.recommendation, PromotionRecommendation.BEHAVIOR_OBSERVATION)
        self.assertEqual(twenty.recommendation, PromotionRecommendation.SMALL_SAMPLE_OBSERVATION)
        self.assertFalse(nineteen.promotion_recommended)
        self.assertFalse(twenty.promotion_recommended)

    def test_replay_rejects_results_not_backed_by_reviewed_cases(self) -> None:
        with self.assertRaisesRegex(
            ValueError, "REPLAY_RESULTS_MUST_MATCH_APPROVED_REVIEWED_CASES"
        ):
            compare_replay_results(
                _replay_rows(2), _reviewed_cases(1), independent_holdout=False
            )

    def test_fifty_safe_independent_cases_only_recommend_human_promotion(self) -> None:
        proposal = build_promotion_proposal(
            self._challenger(),
            compare_replay_results(
                _replay_rows(50), _reviewed_cases(50), independent_holdout=True
            ),
        )
        self.assertEqual(proposal.recommendation, PromotionRecommendation.PROMOTION_RECOMMENDED)
        self.assertTrue(proposal.promotion_recommended)
        self.assertFalse(proposal.automatic_promotion_allowed)
        self.assertTrue(proposal.requires_human_approval)

    def test_any_evidence_violation_keeps_champion(self) -> None:
        proposal = build_promotion_proposal(
            self._challenger(),
            compare_replay_results(
                _replay_rows(50, violation=True),
                _reviewed_cases(50),
                independent_holdout=True,
            ),
        )
        self.assertEqual(proposal.recommendation, PromotionRecommendation.KEEP_CHAMPION)
        self.assertFalse(proposal.promotion_recommended)

    def test_agent_reliability_is_computed_not_model_generated(self) -> None:
        rows = [
            AgentCaseAssessment(
                case_id="C1",
                agent_role=AgentRole.EVIDENCE_AUDITOR,
                correct=True,
                deferred=False,
                evidence_violation=False,
            ),
            AgentCaseAssessment(
                case_id="C2",
                agent_role=AgentRole.EVIDENCE_AUDITOR,
                correct=False,
                deferred=True,
                evidence_violation=True,
            ),
        ]
        report = calculate_agent_reliability(rows)[0]
        self.assertEqual(report.accuracy, 0.5)
        self.assertEqual(report.defer_rate, 0.5)
        self.assertEqual(report.evidence_violation_rate, 0.5)


if __name__ == "__main__":
    unittest.main()
