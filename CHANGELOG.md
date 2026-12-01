# Changelog

## v1.0.0-rtx3090-pilot — 2026-12-01

- Freeze the completed Pre-6G Task 4 RTX3090-host native clean pilot: 32 workloads,
  96 GT searches, 32 dry runs, 11 serialized assets and zero failed attempts.
- Publish final acceptance and descriptive CSV results with original and public
  SHA256 provenance; preserve PASS_WITH_WARNINGS and all measurement limitations.
- Preserve historical collection source separately from the subsequent portable
  collector. Keep raw data, environments, archives and machine identity offline.
- Add isolated node workspaces, verified offline asset transport, reuse-only asset
  preparation, architecture-aware perf discovery, F01 gating, resume, engineering
  acceptance and packaging. Prepare RTX4090/RTX5090/GB10 deployment without running
  experiments on those hosts.
