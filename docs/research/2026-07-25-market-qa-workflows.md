# Market QA Workflow Notes - 2026-07-25

## Sources Reviewed

- Label Studio: data management, filtering, and ML-assisted labeling workflows.
- CVAT: annotation task management, issue workflows, and quality control concepts.
- Roboflow: review-oriented annotation, dataset versioning, and export workflows.
- Encord: annotation review and quality assurance workflows.

## Product Implication

RoadLabel Studio should keep its local desktop and single user-configured multimodal API constraints, while adding the practical quality-control behavior common in mature annotation tools:

- a deterministic issue queue,
- per-image and per-object actionable QA messages,
- blocking versus warning severity,
- exportable QA reports,
- direct UI visibility from the quality page.

## Implemented Scope

- Added `WorkflowState.quality_issues()`.
- Added `WorkflowState.qa_summary()`.
- Added `WorkflowState.export_qa_report()`.
- Added a quality page issue table and QA report export button.
- Added regression coverage for duplicate boxes, low confidence, risk flags, missing grades, unknown classes, JSON and CSV QA export, and UI rendering.

## Evidence Boundaries

The research used public product documentation and feature pages as market signals. The implementation intentionally avoids cloud account integration, hosted labeling workflows, local model deployment, or multi-user SaaS assumptions because they conflict with the local desktop RoadLabel Studio scope.

