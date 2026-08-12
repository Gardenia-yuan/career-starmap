"""Human-gated promotion recommendation with fixed sample and safety thresholds."""

from __future__ import annotations

from ..evidence.bundle_builder import canonical_hash
from .schemas import (
    ChallengerConfig,
    ChampionChallengerDiff,
    PromotionProposal,
    PromotionRecommendation,
)


def build_promotion_proposal(
    challenger: ChallengerConfig,
    replay: ChampionChallengerDiff,
) -> PromotionProposal:
    reasons: list[str] = []
    count = replay.sample_count
    if count < 10:
        recommendation = PromotionRecommendation.FLOW_ONLY
        reasons.append("FEWER_THAN_10_REVIEWED_CASES")
    elif count < 20:
        recommendation = PromotionRecommendation.BEHAVIOR_OBSERVATION
        reasons.append("10_TO_19_CASES_BEHAVIOR_ONLY")
    elif count < 50:
        recommendation = PromotionRecommendation.SMALL_SAMPLE_OBSERVATION
        reasons.append("20_TO_49_CASES_NO_PROMOTION")
    else:
        safety_reasons = []
        if not replay.independent_holdout:
            safety_reasons.append("INDEPENDENT_OR_TIME_SPLIT_REQUIRED")
        if not replay.evidence_safety_passed:
            safety_reasons.append("EVIDENCE_OR_PARTIAL_YEAR_VIOLATION")
        if replay.challenger.major_error_rate > replay.champion.major_error_rate:
            safety_reasons.append("MAJOR_ERROR_RATE_WORSE")
        if (
            replay.challenger.missed_new_position_rate
            > replay.champion.missed_new_position_rate
        ):
            safety_reasons.append("MISSED_NEW_POSITION_RATE_WORSE")
        if replay.challenger.accuracy < replay.champion.accuracy:
            safety_reasons.append("ACCURACY_WORSE")
        if safety_reasons:
            recommendation = PromotionRecommendation.KEEP_CHAMPION
            reasons.extend(safety_reasons)
        else:
            recommendation = PromotionRecommendation.PROMOTION_RECOMMENDED
            reasons.append("ALL_OFFLINE_PROMOTION_GATES_PASSED")
    payload = {
        "challenger_id": challenger.challenger_id,
        "sample_count": count,
        "recommendation": recommendation.value,
        "reasons": reasons,
    }
    return PromotionProposal(
        proposal_id="PROMO_" + canonical_hash(payload)[:24].upper(),
        challenger_id=challenger.challenger_id,
        recommendation=recommendation,
        sample_count=count,
        reasons=reasons,
        promotion_recommended=(
            recommendation is PromotionRecommendation.PROMOTION_RECOMMENDED
        ),
        automatic_promotion_allowed=False,
        requires_human_approval=True,
    )

