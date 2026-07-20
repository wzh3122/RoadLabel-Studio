from __future__ import annotations

from roadlabel.services.quality_service import QualityService


class Source:
    def aggregate(self, project_id):
        return {
            "class_counts": {"crack": 2},
            "manual_edit_rate": 0.5,
            "api_failure_rate": 0.01,
            "json_failure_rate": 0.01,
        }


def test_quality_recommendations_are_deterministic() -> None:
    report = QualityService(Source()).get_quality_report("project").value
    assert report.recommendations == (
        "类别 crack 样本过少",
        "人工修改率偏高，请检查策略或模型能力",
    )
