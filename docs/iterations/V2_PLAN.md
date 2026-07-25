# V2 Plan

## Scope

Deliver functional V2 updates on top of the existing V1 loop:

- Image management: multi-condition filtering and batch reannotation.
- Strategy center: version snapshots, JSON import/export, rollback, comparison API.
- Slicing: tile request estimation and tile bbox mapping back to original image coordinates.
- Review: high-risk queue and batch reject.
- Quality analysis: expanded metrics and blocking issue reporting.
- Export: preview format, ZIP packaging, deterministic split ratio and seed options.

## Out Of Scope

- No local model runtime, model weight download, PyTorch, Transformers, or CUDA dependency.
- No `gh` commands.
- No PR or release publishing.
- No fake model output in production code.

## Verification

- Add E2E tests for V2 workflow functions.
- Run targeted desktop smoke tests.
- Run full pytest regression before commit.

