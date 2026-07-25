# V2 Audit

## Conclusion

RoadLabel Studio already had the V1 closed loop in place: project creation, image import, model configuration, policy editing, auto annotation, manual review, quality summary, and YOLO/VOC/JSONL export. V2 work therefore focused on real workflow expansion rather than another detection-only pass.

## Current Runnable State

- `python -m pytest` passed before V2 changes: 163 passed, 1 skipped.
- Desktop entry point remains `python -m roadlabel.main`.
- The project remains Python 3.11, PySide6, SQLite-oriented, and local source runnable.

## Implemented Before V2

- Persistent JSON workflow state for desktop pages.
- Default six road classes.
- Manual bbox editing with undo and redo.
- Model profile UI and API diagnostics.
- YOLO, VOC XML, JSONL, preview-capable export coordinator.

## V2 Gaps Found

- Image management had filename/status filters only; class, grade, and risk filters were missing from the desktop workflow.
- Policy version history was not user-addressable through import, export, compare, or rollback workflows.
- Batch reannotation did not expose an explicit human-annotation protection operation.
- Quality summary lacked V2 data quality rates such as empty annotations, manual edit rates, API failure rate, JSON failure rate, grade distribution, and class imbalance hints.
- High-resolution tile request planning and tile-to-original bbox mapping were available in image processing but not exposed through workflow state.
- Export page did not expose preview image, ZIP, split ratios, or fixed random seed controls.

## Priority

- P1: Extend functional workflows needed for V2 acceptance.
- P1: Preserve manual annotations during batch reannotation.
- P2: Add quality and risk summary fields for review efficiency.
- P2: Add user-facing controls for export enhancements.

