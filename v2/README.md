# FAISS V2 Batch Scaling and High-resolution PMU Pilot

## Experimental design

- 15 workload configurations across four workload groups.
- 45 complete ground-truth runs and 15 profiled runs.
- Frozen V1 index assets and query pools.
- Batch size scaling from 1 to 2048.
- Requested PMU interval: 1 ms.
- Observed median PMU interval: approximately 3-5 ms.
- Batch timestamps retained as oracle labels.

## RTX3090 results

- Accepted cells: 60/60.
- Engineering collection: complete.
- Core PMU coverage: 96.94-99.54%.
- Observed profiling overhead: 0.88-5.06%.

## Limitations

The original 1 ms sampling gate did not pass.
Collection continued under the reviewed batch-scaling
pilot procedure, without altering the original gate.

The original wrapper's --stage full command remains
blocked by the strict sampling gate. The tested
continuation used scripts/collector.py directly after
workspace integrity and batch-scaling review.

Absolute batch alignment, periodicity detection and
runtime prediction accuracy remain unvalidated.

Raw data and original assets are stored offline.
