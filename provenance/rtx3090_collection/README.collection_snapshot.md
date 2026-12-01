# Pre-6G Task 4 — FAISS Native Clean Pilot

Working directory: `<PROJECT_ROOT>`.
Only this independent project and its Python venv are modified. There are no GitHub changes, model training, loaded environments, Kubernetes integration, service stops, sysctl changes, governor changes or sudoers changes.

## Current execution status

Actual measurements and outstanding cells are in `COLLECTION_SUMMARY.json`.
The first A03 index has been built and its F01 ground-truth searches completed three times. The saved PMU capability check has passed: perf supplies 12 valid samples per core event with 100% running ratio; Nsight supplies 160 samples per core event across 16 logical CPUs. Full collection has not started and requires sudo authentication in its own Terminal. The remaining 31 configurations must wait for an accepted F01 dry run. No telemetry-only dry run is counted as valid.

Actual F01 results from this execution:

| Item | Result |
| --- | --- |
| A03 construction, 8 threads | 95.007123 s |
| Index size | 1,808,129,506 bytes |
| Asset preparation process peak RSS | 3,413,573,632 bytes |
| GT search times | 5.924833 / 5.882018 / 5.891287 s |
| GT QPS | 8439.056 / 8500.484 / 8487.109 |
| Recall@10, 256 fixed queries | 0.91484375 |
| GT runtime CV | 0.0038183 |
| GT worker peak RSS | 2,164,060,160–2,164,428,800 bytes |
| PMU coverage | capability verified; F01 dry-run coverage pending |

The asset-preparation peak includes database/reference preparation and index construction in that process. GT peak RSS is the worker process peak including loading and search; PSS is sampled before and after search, so its reported peak is a lower bound. Shared cgroup memory telemetry is audit data and is never labeled as target-process memory peak.

## Continue collection

Run in a normal interactive Terminal as **operator**:

```bash
cd <PROJECT_ROOT>
bash scripts/run_collection.sh
```

Enter the sudo password in that Terminal when prompted. Do not run the script or Python with sudo. Only `nsys` and `perf` receive root privileges. No password is saved. Sudo credentials are terminal-scoped: authenticating in another Terminal does not necessarily authorize this agent's noninteractive commands.

This command discovers actual PMU support, reuses the valid F01 GT records, executes its single required dry run, validates raw core samples and search boundaries, then collects all remaining configurations in asset-reuse order. Each later configuration receives three full GT searches and one dry run. It summarizes and packages after completion. A failed mandatory gate stops the command and preserves all artifacts.

For a capability check alone:

```bash
bash scripts/check_pmu.sh
```

For F01 only, then resume the full matrix with the first command:

```bash
bash scripts/run_collection.sh --only F01
```

Without sudo, the allowed initial stage is:

```bash
.venv/pre6g-faiss-3090/bin/python scripts/collector.py --only F01 --gt-only
```

This verifies and reuses already valid GT results. GT-only mode is restricted to F01. Do not install packages, compress archives or start other CPU/memory workloads during measurement. The collector waits for a quiet host and enforces `max(12 GiB, 20% RAM)` available-memory reserve. Normal Netdata, DCGM, containerd and Kubernetes services remain running.

## Environment and fixed inputs

- Python 3.12.3 venv: `.venv/pre6g-faiss-3090`; actual Python binary SHA256 and FAISS/BLAS/SIMD details: `environment_runtime.json` and each run's `ready.json`.
- All installed versions: `environment.lock`. Install into this isolated venv using `bash scripts/bootstrap.sh` if recreating it; the original base environments are untouched.
- CPU FAISS 1.13.2, NumPy 2.2.6, psutil 7.2.1, threadpoolctl 3.6.0.
- Fixed manifests: `configs/assets.csv` (11) and `configs/search.csv` (32). Their SHA256 values are recorded in `PROTOCOL.json`; drift is rejected.
- CPU squared-L2 FP32; database/query seeds 20261130/20261201; build threads 8; BLAS threads 1; OMP dynamic and nested parallelism disabled.
- C/G generation is chunked into FP32 memmaps. Cluster centers use the database seed; query noise and assignments use the separate query seed. Warm-up uses seed 20261202. Every database uses one resident 100,000-query pool, regardless of configured total query count.
- A02/A09/A10/A11 share the same database, queries and reference; A03/A07 share theirs. Exact top-50 for 256 fixed validation queries is computed once per database group, outside runtime labels.
- SIFT1M original archive source: `ftp://ftp.irisa.fr/local/texmex/corpus/sift.tar.gz`; FTP SIZE successfully checked (168,280,445 bytes). HTTPS on ftp.irisa.fr currently has a certificate name mismatch, so the official FTP endpoint is used. Original 1M base and 10K test vectors are retained; warm-up uses 256 independent learn vectors. SIFT has not yet been downloaded or built. Source archive and generated arrays receive checksums in asset metadata; no TLS verification is disabled.
- HNSW multithreaded construction can vary despite fixed input seeds. Each resulting serialized index is constructed once and fixed by its SHA256 for all searches.

## Measurements and profilers

Each worker runs as operator and separates index loading, independent warm-up, one formal batch loop, output serialization and recall validation. The runtime label includes API calls, loop overhead and in-memory output accumulation. File writes and recall are outside the timed loop. Batch latency is labeled as API batch latency; only batch size 1 has single-query API latency. Amortized query time is a separate field.

GT never starts hardware profilers. Buffered lightweight telemetry runs at approximately 1 s; PSS is not sampled at high frequency. Dry-run telemetry is approximately 100 ms. Unsupported data remains null with missingness masks.

Nsight is attempted first with this machine's named events, `--event-sample=system-wide`, `--event-sampling-interval=100`, no application launcher, and interactive start/stop. The installed 2026.5 schema is parsed from `PERF_EVENT_SOC_OR_CPU_RAW_EVENT` and `TARGET_INFO_PERF_METRIC`. Capture UTC is mapped to monotonic time using `TARGET_INFO_SESSION_START_TIME`; clock drift is audited. A successful capability check requires all six core counter time series. Raw `.nsys-rep`, SQLite, profiler commands and logs are retained. Nsight running ratios are unavailable in its raw-event schema and remain null with masks.

If that probe cannot supply valid core time series and clock mapping, the fallback is `perf stat -a -I 100 --no-scale` with acknowledged control FIFOs and all six core counters. Raw CSV includes event runtime and running ratio. A second disable command calibrates a bounded monotonic epoch against its immediate CSV interval. Shutdown after disable uses a fixed interval count and stays outside the search phase. Optional IMC read/write events use their own PMU, avoiding extra multiplexing on core registers; other extended counters are capability-tested and recorded as supported/missing without additional configuration profiling passes.

IMC scale/unit are discovered from local sysfs. On this host the scale is 6.103515625e-5 MiB per count (64 bytes). Perf's printed MiB value is already unit-scaled: **do not multiply it by 64 again**. Reconstructed raw IMC counts are marked as reconstructed from rounded output. Core perf counts use `--no-scale` to preserve unnormalized values. System-wide counters include normal services, and socket-wide IMC is never described as target-process bandwidth. Both scopes include all FAISS native worker threads. Nsight and perf never run concurrently.

The boundary is explicitly **cooperative_boundary**. After loading and warm-up, the parent starts the profiler, waits for readiness, and releases a worker gate. The worker records the actual monotonic search start/end. The worker waits after search for profiler shutdown before serialization/recall. Marker-free deployment is not implemented.

One dry search pass ends naturally or at the first batch boundary after 20 seconds. A single batch may extend the observation beyond 20 s; the actual duration and overrun are saved. Finished tasks are never looped or padded. Six prefixes use the same raw trace; only full intervals conservatively inside the search/prefix boundary are included. The timestamp bounds include a 2 ms edge allowance. OS CPU/fault/context-switch features use differences of adjacent samples whose interval lies entirely inside the prefix. Application progress and internal parameters remain audit/internal metadata, separate from hardware-only inputs. Very short tasks without a valid complete PMU interval fail the core gate; their raw data remains available for investigation.

## Artifacts, resume and failure handling

- `assets/datasets/`: original generated arrays, fixed query pools, warm-up, exact references and checksums.
- `assets/Axx/`: serialized index plus build time, memory, compile options and manifest.
- `runs/Fxx/{gt_01,gt_02,gt_03,dry_01}/attempt_*/`: worker output, latencies, boundary, process identity, telemetry, profiler data, audits and logs.
- `features/schema.json`: x_hw_, x_device_, x_resource_, m_work_, m_internal_, oracle_, y_, audit_, mask_ namespaces; `features/device.json` holds static hardware descriptors.
- `analysis/labels.json`: complete GT labels, separately from hardware prefixes.
- `ASSETS.json`, `PMU_CAPABILITIES.json`, `COLLECTION_SUMMARY.json`: inventory, capability result, completed/failed configuration lists, warnings and storage size.

A resume key includes the complete configuration, serialized asset/dataset hashes, protocol and installed dependency lock. Raw result hashes are verified before reuse. Valid runs are never overwritten; failures get separate attempt directories. Locks prevent competing collectors, discovery during collection and packaging during collection. Natural completion, observation limit, memory guard, counter failure, correctness failure, background contamination and other failures remain distinct. Runtime of failed/OOM attempts is null; SIGKILL alone is not called proven OOM. The memory reserve is intended to prevent host OOM, not deliberately trigger it. GT CV >10% becomes `warning_accepted`, without automatic recollection.

Critical parsing, missingness, clock mapping, prefix and resume invariants can be checked without running extra FAISS searches:

```bash
.venv/pre6g-faiss-3090/bin/python scripts/verify_contract.py
```

The ground-truth path has been exercised on the real F01. The saved real Nsight report now verifies raw event parsing and native clock correlation. Interactive start/stop and the production F01 dry run still await the full collection command. Synthetic parsing checks do not substitute for the mandatory real F01 dry-run audit.

## Summary, archive and transfer

After measurement is stopped:

```bash
.venv/pre6g-faiss-3090/bin/python scripts/summarize.py
.venv/pre6g-faiss-3090/bin/python scripts/package.py
cat exports/LATEST_ARCHIVE.json
```

Packaging uses an uncompressed tar to avoid unnecessary CPU work and includes assets, datasets, raw runs, code, logs and metadata. The reproducible Python environment is represented by its lock/runtime metadata; `.venv` is excluded. Archive SHA256 is saved next to the tar. The current existing archive is a historical snapshot from before this reconciliation; the full collection command creates a fresh archive on completion. A partial archive is explicitly labeled `partial` in its embedded summary and `LATEST_ARCHIVE.json`.

Replace the destination placeholders before running SCP:

```bash
scp exports/faiss_native_clean_*.tar exports/faiss_native_clean_*.tar.sha256 USER@DESTINATION:/DESTINATION/
# On destination, in the archive directory:
sha256sum -c faiss_native_clean_YYYYMMDDTHHMMSSZ.tar.sha256
```
