# Experiment protocol and freeze contract

The authoritative, byte-identical contract is [PROTOCOL.json](../PROTOCOL.json),
version `pre6g-faiss-native-clean-v1`. This document explains it; no workload,
manifest parameter or protocol value was changed for publication.

`configs/search.csv` has 32 configurations; SHA256
`8b17ab40a0be96e117ebd460445698c67db25834ca526c679944c642d275d0d1`.
`configs/assets.csv` has 11 asset definitions; SHA256
`eb1bd05d874f1b6f012c30c21aca8e294ec24beed2943b97a5042e82bc8fd7df`.
The protocol pins both. Every serialized asset is independently pinned by its
original byte SHA256 in `manifests/offline_assets.json`. HNSW construction can be
nondeterministic even with fixed seeds, so reconstructing from a seed is not
asset equivalence. Cross-node deployment must reuse the RTX3090 serialized bytes.

Workloads use CPU FAISS 1.13.2, squared L2, FP32, database seed 20261130 and query
seed 20261201. C is 256-center clustered Gaussian, G is standard Gaussian and S is
SIFT1M. C/G have fixed shared 100,000-query pools, and S retains the original
10,000 SIFT test queries. Warm-up uses independent generated vectors or SIFT learn
vectors, 256 queries; exact top-50 references validate 256 fixed queries. Reference
creation, index building and loading are outside Search Phase. Build threads were
8; BLAS threads are 1; OMP dynamic/nested parallelism are disabled. Search threads,
query count, top-k, batch, efSearch and nprobe come directly from the manifest.

A worker loads the serialized index, applies search parameters, loads a constant
resident query pool, warms up, allocates in-memory result buffers and signals
readiness. The parent gates the formal loop. `search_start` and `search_end` are
CLOCK_MONOTONIC timestamps immediately bracketing the batch loop. Runtime labels
use the loop wall clock, including API calls and in-memory accumulation; they
exclude loading, warm-up, serialization, recall and profiler shutdown. Batch
latency is API batch latency. Only batch size 1 measures single-query API latency;
amortized query time is not response latency.

Each configuration has three complete unprofiled GT searches and one separate
dry run. GT labels never come from profiled search. Runtime, QPS, load runtime and
recall summaries use GT medians. CV is sample SD (ddof=1) / mean of the three GT
runtimes. A CV over 10% is `warning_accepted`, not an automatic recollection.
Peak RSS is the maximum lifetime process peak among GT repeats; it includes
loading, buffers and recall. PSS sampled before/after search is a lower bound,
not a substitute for search-only peak or an exclusive cgroup measurement.

Dry runs end naturally or at a batch boundary once the 20 s limit is reached;
no looping, padding, extrapolation or repeated profiling creates a longer task.
Prefixes 0.5/1/2/5/10/20 s all use the same raw dry trace. Hardware-only features
include only observed PMU/OS intervals wholly inside the actual prefix. Query
progress, GT labels, recall, total query count and internal index parameters
are excluded. The schema keeps these namespaces separate.

The production backend was Linux perf 7.0.14, `perf stat -a -I 100 --no-scale`,
with acknowledged control FIFOs. Enable ACK precedes search_start; disable follows
search_end. The cooperative boundary is explicit; marker-free deployment is not
implemented. Epoch lower/upper bounds had about 81–86 ms uncertainty; a further
2 ms edge margin is applied. Only fully contained intervals are accepted.
`results/RTX3090_native_clean/profiling_commands.json` preserves the real per-cell
argv with local paths redacted. Nsight was attempted during capability discovery
and failed the valid core-time-series/clock gate; it was not used in production.

Six core events (cycles, instructions, cache-references, cache-misses, branches,
branch-misses) are system-wide across 16 logical CPUs and include background
services. `uncore_imc/data_reads/` and `data_writes/` cover one socket-wide IMC PMU
instance. Process CPU/RSS/faults are process-scoped; frequency and memory PSI are
host-scoped. Scope cannot be silently relabeled as target-process bandwidth.

Perf's printed IMC MiB already includes sysfs scale 6.103515625e-5 MiB/count.
Bandwidth is sum(valid printed MiB) / sum(nominal valid interval seconds); multiply
MiB/s by 1048576 for bytes/s. Do not multiply printed MiB by 64 again or infer
measured DRAM traffic from generic cache misses. Core counts are not normalized
for multiplexing. Actual valid running ratios were 1.0; raw startup/disabled
`not counted` rows are distinguished from search-phase missingness.

Coverage is valid nominal interval time divided by actual prefix duration,
weighted by perf running ratio for effective coverage, taking the minimum across
six core events. A complete usable requested window requires actual search duration
at least the requested window and effective coverage ≥70%. A valid short actual
prefix is a different property. F21 is short and approximately 67.1%; only 27/32
complete 2 s windows and 2/32 complete 0.5 s windows meet the threshold.

The collector waits for a quiet host and reserves max(12 GiB, 20% physical RAM).
Background services remain running. Contamination, counter failure, correctness
failure, memory guard and natural completion remain distinct. Failed/OOM runtime
is null; SIGKILL alone does not prove OOM. Valid raw hashes and identities gate
resume; attempts are retained, never overwritten.

Engineering acceptance is PASS; research acceptance is PASS_WITH_WARNINGS. Missing
memory-stall/Backend Bound/L1/L2/L3 production metrics, system-wide scope, short
windows, recall limited to 256 queries and single-build asset differences prevent
strong bottleneck or causal claims. Memory-bound behavior is not established.
Warnings do not authorize recollection. This publication executed no experiments.
