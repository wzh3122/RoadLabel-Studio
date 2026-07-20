"""Deterministic risk evaluation; model confidence is only one signal."""

from __future__ import annotations

from dataclasses import dataclass

from roadlabel.domain.dto import RiskLevel
from .contracts import RiskResult as ContractRiskResult, RiskSignals


@dataclass(frozen=True)
class RiskResult:
    level: RiskLevel
    reason_codes: tuple[str, ...]


def evaluate_risk(*, schema_valid: bool, classes_valid: bool, bbox_valid: bool, confidence: float | None, review_agrees: bool | None) -> RiskResult:
    reasons: list[str] = []
    if not schema_valid or not bbox_valid:
        return RiskResult(RiskLevel.BLOCKED, ("SCHEMA_INVALID" if not schema_valid else "BBOX_INVALID",))
    if not classes_valid:
        return RiskResult(RiskLevel.HIGH, ("CLASS_UNKNOWN",))
    if review_agrees is False:
        reasons.append("REVIEW_DISAGREES")
    if confidence is not None and confidence < 0.5:
        reasons.append("MODEL_LOW_CONFIDENCE")
    if "REVIEW_DISAGREES" in reasons:
        return RiskResult(RiskLevel.HIGH, tuple(reasons))
    if reasons:
        return RiskResult(RiskLevel.MEDIUM, tuple(reasons))
    return RiskResult(RiskLevel.LOW, ())


class RiskEvaluator:
    """P0 deterministic evaluator with all required local signals."""

    def evaluate(self, signals: RiskSignals) -> ContractRiskResult:
        blocked = []
        if not signals.parseable: blocked.append("unparseable")
        if not signals.vision_capable: blocked.append("vision_capability_missing")
        if not signals.policy_valid: blocked.append("policy_reference_invalid")
        if not signals.coordinates_valid: blocked.append("coordinates_unrecoverable")
        if blocked: return ContractRiskResult(level="blocked", reason_codes=blocked)
        high = []
        if not signals.classes_valid: high.append("unknown_class")
        if signals.severe_out_of_bounds: high.append("severe_out_of_bounds")
        if signals.review_consistent is False: high.append("review_inconsistent")
        if high: return ContractRiskResult(level="high", reason_codes=high)
        medium = []
        if signals.coordinate_difference >= 100.0: medium.append("coordinate_difference")
        if signals.confidence is not None and signals.confidence < 0.5: medium.append("low_self_reported_confidence")
        if signals.image_quality_poor: medium.append("poor_image_quality")
        if signals.override_risk: medium.append("risk_override")
        return ContractRiskResult(level="medium" if medium else "low", reason_codes=medium or ["valid_candidate"])
