# Changelog

## V2 - 2026-07-24

- Added multi-condition image filtering by class, grade, status, review state, and risk.
- Added batch reannotation with human annotation protection.
- Added batch reject review workflow.
- Added persistent policy history with JSON import/export, rollback, duplicate, and version comparison support.
- Added tile request planning and tile bbox mapping to original image coordinates.
- Expanded quality analysis metrics for class/grade distribution, empty annotations, manual edit rates, API/JSON failure rates, low sample classes, and blocking issues.
- Added export options for preview images, ZIP packaging, split ratios, and fixed random seed.
- Added V2 E2E regression tests.

## V2 QA Update - 2026-07-25

- Added market-informed quality issue queue for pending review, empty annotations, missing files, model risk flags, high-risk objects, low confidence, invalid bbox, unknown/disabled classes, missing grades, and duplicate overlapping boxes.
- Added QA summary grouped by severity and issue code.
- Added JSON and CSV QA report export.
- Added quality page issue table and report export action.
- Added regression tests for QA issue detection, export, and UI rendering.
