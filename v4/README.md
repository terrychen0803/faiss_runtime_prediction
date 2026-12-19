# FAISS V4 — fixed-N multi-node collection

V4 changes total queries only, at four reference lengths per workload. Native
CPU FAISS (host GPU names are node labels). RTX3090 completed 96/96 runs.
The analysis supports known-workload-size progress-based prediction on that one
host, not cross-node or loaded performance prediction. The new-node wrapper
has been source/plan tested, not executed on a destination host.

## Frozen workload

Use [configs/search.csv](configs/search.csv) verbatim on every node. The T010,
T030, T060 and T120 suffixes are **RTX3090 reference durations**, not deadlines.
Do not recompute N on each destination. All searches must naturally complete N.

| Base configuration | Asset | Batch | Search threads | T010 | T030 | T060 | T120 |
|---|---|---:|---:|---:|---:|---:|---:|
| F01_B0256 | A03 | 256 | 4 | 87296 | 261632 | 523264 | 1046272 |
| F28_B0256 | A10 | 256 | 4 | 18944 | 56576 | 113152 | 226048 |
| F30_B0512 | A11 | 512 | 4 | 466944 | 1400320 | 2801152 | 5602304 |
| F22_B0256 | A08 | 256 | 1 | 45568 | 136448 | 272640 | 545536 |

Other FAISS search parameters come from the published V2 matrix. N was
reconstructed from the RTX3090 V3 GT medians in the collection log, rounding to
the nearest whole batch using the original V4 rule. All rounded median intervals
produce the same N, except F30 T030, which is fixed by the actual V4 pilot
runtime × QPS (1,400,320 queries). F30 T010 and T120 are also confirmed by
actual run logs. **Before a new node's formal collection, compare the manifest
to the actual RTX3090 V4 workspace**:

    diff -u ~/RTchen/faiss-v4-3090-nscaling/configs/search.csv v4/configs/search.csv
    sha256sum ~/RTchen/faiss-v4-3090-nscaling/configs/search.csv v4/configs/search.csv

Expected published SHA256:
`1914cd27442866745e83394c67ac43f85c5a4d38d535b5047d6542af38322ae4`.
If the diff is nonempty, stop and reconcile the actual reference matrix first.

## On the destination (RTX4090 / RTX5090 / GB10)

Clone this branch and use a fresh workspace. Obtain the original private
serialized assets from the RTX3090 data custodian or the existing offline
asset bundle. See [the V1 asset-transfer guide](../docs/MULTI_NODE_DEPLOYMENT.md).
Do not rebuild indexes or regenerate query pools; the preprocessor verifies
only the required assets and all their dataset payloads against the frozen
original hashes. `ASSET_ROOT` is a directory **containing** `assets/`, not
the assets directory itself. Original V2/V3 measurement workspaces are not needed.

    git clone -b experiment/v4-nscaling https://github.com/terrychen0803/faiss_runtime_prediction.git faiss-v4-repo
    cd faiss-v4-repo
    NODE=rtx4090                        # select rtx5090 or gb10 on those hosts
    ASSET_ROOT=/absolute/path/to/original_asset_workspace
    OUT="$HOME/RTchen/faiss-v4-${NODE}-nscaling"
    python3.12 -m venv .venv-v4
    .venv-v4/bin/python -m pip install -r environment.lock
    PY="$PWD/.venv-v4/bin/python"
    RUN="$PWD/v4/collect_cross_node.py"

Use the exact Python dependency lock. If a compatible wheel or serialized index
cannot load (e.g. ARM build), stop and report the environment/worker error; no
silent rebuild or version change. A platform-specific FAISS build is itself a
performance factor. Reserve sufficient RAM and disk (approximately 10 GB of
uncompressed result arrays for full collection, plus assets, profiler output
and export storage; at least 20–30 GB additional free space recommended).

### Intel host with the original DRAM PMU events

    "$PY" "$RUN" prepare --out "$OUT" --node "$NODE" --asset-root "$ASSET_ROOT"
    sudo -v
    "$PY" "$RUN" preflight --out "$OUT"
    "$PY" "$RUN" pilot --out "$OUT" 2>&1 | tee "$OUT/pilot_collection.log"
    cat "$OUT/PILOT_REVIEW.json"

Verify that the 4 pilot runs complete, the 1 ms IMC interval/coverage and
background residual core count are reasonable and early/late round QPS is
stable. Review actual event definitions, scope, units and the perf clock
mapping from capability logs. Raw event presence is not equivalence across
architectures. If the probe fails, do not bypass it or substitute counters.

After review:

    sudo -v
    set -o pipefail
    "$PY" "$RUN" formal --out "$OUT" --approve-pilot 2>&1 | tee -a "$OUT/full_collection.log"
    "$PY" "$RUN" report --out "$OUT"

Expected: 96/96 (48 GT + 48 IMC). Pilot runs are reused; remaining cells follow
the fixed randomized schedule. Successful hash-verified attempts are reused on
resume. Background host gate and memory reserve are unchanged. The search
watchdog is 420 s and the profiler target fallback 600 s; if a slower host
cannot finish within these limits, stop and request a reviewed extension, never
label truncated results as complete.

### Non-Intel or unsupported IMC (including GB10)

The progress-based path and GT comparison do not require IMC counters. Use a
separate GT-only workspace on any host without validated original aliases:

    OUT="$HOME/RTchen/faiss-v4-${NODE}-gt-only"
    "$PY" "$RUN" prepare --out "$OUT" --node "$NODE" --asset-root "$ASSET_ROOT" --gt-only
    "$PY" "$RUN" pilot --out "$OUT"
    cat "$OUT/PILOT_REVIEW.json"
    "$PY" "$RUN" formal --out "$OUT" --approve-pilot
    "$PY" "$RUN" report --out "$OUT"

Expected: 48/48 GT, two pilot runs. The per-batch progress oracle is retained.
This is **not** a 96-cell V4 IMC dataset. No DRAM, cache-miss or other counter is
silently substituted. To add AMD/ARM IMC, separately review the host's PMU,
event/units/scope, implementation and actual sampling quality in a new protocol.

## Data and analysis

Original [RTX3090 collector](faiss_v4_nscaling.py) is preserved byte for byte
as provenance. It requires its historical local V2/V3 contracts; **do not**
run its prepare entry point on a destination. The new collector is
[collect_cross_node.py](collect_cross_node.py), which reuses the V4 engine and
the pinned V1/V2 worker patches, with a separate host-bound contract. It
preserves cyclic query selection, output accumulation, oracle, 1 Hz host audit,
IMC-only sampling and natural completion. No Nsight collection is introduced.

Save the node contract, schedule, configs, scripts, V4_REPORT.json, capability
logs, accepted and failed attempts, oracle/PMU files and raw SHA256 evidence.
Keep original assets and raw datasets offline; never commit them to GitHub.
Data from GT-only and IMC modes must retain missingness and distinct labels.
Cross-node comparisons use the same N, index, batch and search threads; the
observed runtime, instruction set, memory system and PMU support may differ.
Use search-time labels separately from index loading/warm-up/serialization.
