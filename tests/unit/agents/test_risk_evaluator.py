import pytest

from roadlabel.agents.contracts import RiskSignals
from roadlabel.agents.risk_evaluator import RiskEvaluator


@pytest.mark.parametrize(
    ("signals", "level", "reason"),
    [
        (RiskSignals(parseable=False), "blocked", "unparseable"),
        (RiskSignals(classes_valid=False), "high", "unknown_class"),
        (RiskSignals(confidence=0.2), "medium", "low_self_reported_confidence"),
        (RiskSignals(), "low", "valid_candidate"),
    ],
)
def test_risk_levels(signals: RiskSignals, level: str, reason: str) -> None:
    result = RiskEvaluator().evaluate(signals)
    assert result.level == level
    assert reason in result.reason_codes


def test_confidence_alone_never_blocks() -> None:
    assert RiskEvaluator().evaluate(RiskSignals(confidence=0.0)).level == "medium"
