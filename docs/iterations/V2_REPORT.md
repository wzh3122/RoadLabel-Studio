# V2 Report

## Goal

Expand RoadLabel Studio from a stable V1 closed loop into a usable V2 workflow for review efficiency, data quality analysis, slicing, strategy versioning, and export packaging.

## Changed Files

- `src/roadlabel/workflow.py`
- `src/roadlabel/ui/workflow_pages.py`
- `tests/e2e/test_v2_workflow_features.py`
- `README.md`
- `CHANGELOG.md`

## New Functions

- Multi-condition image filtering by text, status, review status, class, grade, and risk.
- Batch reannotation that removes model boxes while preserving human-created boxes.
- Batch reject workflow that marks image and object review state as rejected/high risk.
- Persistent policy history with publish, duplicate, rollback, JSON import/export, and version comparison.
- Tile request planning and normalized tile bbox mapping back to original image coordinates.
- Expanded quality summary: class counts, image/object grade counts, empty annotations, manual add/delete/edit rates, API failure rate, JSON failure rate, low-sample class hints, imbalance ratio, and blocking issue list.
- Export options for preview images, ZIP packaging, split ratios, and fixed random seed.
- Desktop entry points for the V2 image, policy, review, and export workflows.

## Fixed Issues

## ISSUE-V2-001: Batch reannotation could overwrite human work

### Problem
The desktop workflow had no explicit batch reannotation operation that protected manual annotations.

### Reproduction
1. Add one model bbox and one human bbox.
2. Queue the image for reannotation.
3. Verify model results are cleared and human work remains.

### Impact
Image management and batch annotation retry flows.

### Root Cause
Workflow state did not distinguish reannotation cleanup from ordinary status changes.

### Changed Files
`src/roadlabel/workflow.py`, `src/roadlabel/ui/workflow_pages.py`, `tests/e2e/test_v2_workflow_features.py`

### Fix
Added `batch_reannotate()` and a desktop button. It preserves `source == "human"` objects and records the operation in review history.

### Tests
`python -m pytest tests\e2e\test_v2_workflow_features.py -q`

### Regression Result
Passed.

### Status
FIXED

## ISSUE-V2-002: V2 strategy lifecycle missing

### Problem
Users could edit and publish a strategy but could not import, export, compare, duplicate, or rollback versions from workflow state.

### Fix
Added policy snapshots and JSON import/export, comparison, duplication, and rollback methods. The desktop strategy page exposes JSON import/export and rollback.

### Tests
`test_v2_policy_json_compare_and_rollback`

### Status
FIXED

## ISSUE-V2-003: Slicing capability not exposed to workflow

### Problem
Image tiling existed in image processing, but the project workflow had no request estimate or tile bbox mapping API.

### Fix
Added `tile_plan()` and `map_tile_bbox()` on `WorkflowState`.

### Tests
`test_v2_tiling_mapping_and_export_zip_preview`

### Status
FIXED

## Test Results

- Targeted V2 tests: `python -m pytest tests\e2e\test_v2_workflow_features.py -q`
- Desktop workflow smoke subset: `python -m pytest tests\e2e\test_desktop_workflow.py tests\unit\test_main.py -q`

Full regression is recorded in the final task response.

## Compatibility

- Existing `.roadlabel-workflow.json` files remain loadable. New fields default to empty values when old projects are opened.
- API keys remain outside workflow state and exports.
- Default workflow export remains all-train for small local projects; users can explicitly configure train/val/test splits.

## Remaining Limits

- Real third-party multimodal API behavior still requires user credentials and provider availability.
- Large-scale 100-image and 1000-image manual acceptance needs real image corpora; automated tests cover synthetic images and deterministic logic.

## Git Commit Message

`feat(v2): expand review quality and export workflows`

