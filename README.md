# Pre-6G Task 4 — FAISS Native Clean Pilot

This repository releases the **Pre-6G Task 4** RTX3090-host native CPU FAISS pilot
and prepares the same 32 workloads for RTX4090, RTX5090 and GB10 hosts. It is an
independent project, separate from **WCNC GPU Operator Prediction Research**.
Host GPU names identify collection nodes; these measurements use `faiss-cpu`,
not GPU FAISS kernels. No prediction model has been trained in this release.

The RTX3090 dataset is frozen. Publication did not rerun searches, profiling,
index construction or training. Raw datasets and serialized assets remain offline.

| Frozen result | Actual value |
|---|---:|
| Configurations | 32/32 |
| Unprofiled ground-truth searches | 96/96 |
| Profiled dry runs | 32/32 |
| Total cells / serialized index assets | 128/128 / 11/11 |
| Failed attempts | 0 |
| Engineering acceptance | PASS |
| Research acceptance | PASS_WITH_WARNINGS |
| GT CV >10% | None |
| Complete 2 s windows with effective PMU coverage ≥70% | 27/32 |
| Complete 0.5 s windows with effective PMU coverage ≥70% | 2/32 |

Production profiling used **Linux perf 7.0.14**, 100 ms intervals. The F21 actual
short prefix has approximately 67.1% conservative effective core coverage.
Socket-wide DRAM read/write bandwidth was obtained. Memory-stall and Backend Bound
were not collected; **memory-bound behavior has not been established**. Nsight was
probed but did not supply the production measurements.

The formal Search Phase is the batch search loop, including API calls, loop
overhead and in-memory output accumulation. Loading, warm-up, file serialization,
recall and profiler shutdown are excluded. Labels come from three complete,
unprofiled GT searches per configuration; the separate dry run is observed once
until natural completion or the first batch boundary at the 20 s limit.
System-wide core counters include all host services and socket-wide IMC traffic
is not attributable to the FAISS process. See
[experiment protocol](docs/EXPERIMENT_PROTOCOL.md) and [data schema](docs/DATA_SCHEMA.md).

Published evidence is in [results/RTX3090_native_clean](results/RTX3090_native_clean/README.md):
final acceptance, research summary, configuration/feature/window/counter CSV,
collection summary, descriptive comparisons and checksum-verification evidence.
All CSV numeric cells are copied unchanged from the final acceptance outputs.
Missing features remain null with masks/reasons; short windows are never padded.

Frozen inputs are `PROTOCOL.json`, `configs/search.csv`, `configs/assets.csv`,
`environment.lock` and `features/schema.json`. Original collector code is retained
as separately identified public copies under
[provenance/rtx3090_collection](provenance/README.md). Identity text and local paths
are redacted in public copies. [PUBLICATION_MAP.json](provenance/PUBLICATION_MAP.json)
records both original and public SHA256 values. Public hashes never stand in for
original hashes. [offline_assets.json](manifests/offline_assets.json) pins all 61
original asset files, including metadata, arrays, references and the 11 indexes.

The original complete archive is `exports/faiss_native_clean_20261201T005039Z.tar`,
29,002,629,120 bytes, SHA256:

```text
57864a014e262c3828fc4bddd7ffd92277bc41672482a8962992f5cea2927a07
```

The research review archive is
`exports/faiss_research_review_20261201_final_acceptance.tar.gz`, 1,314,895 bytes,
SHA256 `a130210b7ff8d9917d94082db3b0801964e81b91ab215f46cdb8977ac999cc59`.
Both archives are offline and were previously read back and verified; publication
uses the preserved acceptance evidence rather than repackaging the frozen dataset.
GitHub contains neither archive nor the approximately 27 GiB asset tree. Git LFS is
not required. Obtain the authorized offline bundle from the dataset custodian.

Cross-node entry point (prepare on each destination host):

```bash
git clone https://github.com/terrychen0803/faiss_runtime_prediction.git
cd faiss_runtime_prediction
python3 tools/node.py --help
python3 tools/node.py init --node rtx4090 --workspace ../task4-rtx4090
(cd ../task4-rtx4090 && bash scripts/bootstrap.sh)
```

Follow [MULTI_NODE_DEPLOYMENT.md](docs/MULTI_NODE_DEPLOYMENT.md) for offline asset
transfer/import, architecture and PMU discovery, the formal F01 gate, automatic
resume, acceptance, packaging and SCP. The subsequent portable source lives in
`toolkit/collector/`; it has never collected the historical RTX3090 dataset.
Do not invoke historical collection scripts against the frozen source tree.
No remote node was contacted or measured during publication.

Portability is prepared and checked without executing searches. Other nodes must
still verify Python/package availability, FAISS serialized-index compatibility,
memory reserve, perf permissions and counter definitions. An unsupported event or
index load stops the workflow; no silent index rebuild is permitted. GB10 ARM does
not receive Intel-specific PMU events. Cross-node research acceptance requires
review after collection; portable engineering acceptance does not imply comparable
PMU semantics or proof of a performance bottleneck.
