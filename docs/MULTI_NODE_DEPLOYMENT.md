# Cross-node collection: RTX4090, RTX5090 and GB10

This is preparation for future operators. Publication did not log in to another
host, run a workload, discover live counters or build an index. Run each section
on the explicitly named source/destination. Use an unprivileged Linux account;
only perf receives sudo. Never run Python or FAISS as root, change sysctl/sudoers,
or disable background services to bypass a gate.

1. Clone and discover the destination architecture.

```bash
git clone https://github.com/terrychen0803/faiss_runtime_prediction.git
cd faiss_runtime_prediction
git checkout v1.0.0-rtx3090-pilot
uname -m
lscpu
perf --version
python3.12 --version
python3 tools/node.py --help
```

Host GPU names are node labels; the experiment uses native CPU FAISS. GB10 is
ARM/aarch64, so do not transfer an x86 venv, AVX binary or Intel event list. A
Linux perf build supporting interval output, `--control=fifo`, `--delay=-1` and
`--no-scale`, bash, flock, sudo and enough storage/RAM are prerequisites. Record
actual versions in the local node environment; perf version need not equal the
RTX3090 host version, but its clock/control semantics must pass the F01 audit.

2. Create the workspace **on the destination** and install the exact lock.

```bash
node=rtx4090                         # use rtx5090 or gb10 on the corresponding host
workspace="$(pwd)/../task4-${node}"
python3 tools/node.py init --node "$node" --workspace "$workspace"
(cd "$workspace" && PYTHON=python3.12 bash scripts/bootstrap.sh)
```

`init` refuses an existing directory. It copies portable code, frozen protocol,
32 workload configurations, dependency lock and asset checksums; it copies no runs,
completed states, RTX3090 environment or RTX3090 PMU capability file. A hashed host
fingerprint, node label, architecture and source hashes bind resume identity.
Never create a workspace on one host then reuse it on another. Keep every node's
runs/exports independent. `rtx4090`, `rtx5090` and `gb10` are labels, not credentials.

The original lock requires Python 3.12-compatible wheels for faiss-cpu 1.13.2,
NumPy 2.2.6, packaging 26.4, psutil 7.2.1 and threadpoolctl 3.6.0. If ARM wheels,
compatible FAISS or dependencies are unavailable, stop and report the architecture,
installer error and versions. Do not silently change the lock/version/SIMD build.
A separately reviewed environment contract is necessary for such a change; do not
call it an identical environment. Each worker records actual FAISS compile options,
BLAS/OpenMP thread settings and library details.

3. On the RTX3090 source, make an **offline asset-only bundle**.

```bash
# Run from the published project root on the RTX3090 source.
df -h .
python3 tools/node.py export-assets --source . --output exports/task4-rtx3090-assets.tar
(cd exports && sha256sum -c task4-rtx3090-assets.tar.sha256)
# Set TRANSFER_DEST to the authorized USER@HOST:PATH before running this command.
scp exports/task4-rtx3090-assets.tar exports/task4-rtx3090-assets.tar.sha256 "${TRANSFER_DEST:?set transfer destination}"
```

This command reads existing assets, verifies the 61 original file hashes and writes
a new uncompressed offline tar; it never builds an index or queries FAISS. Reserve
at least the bundle size again for output storage. It refuses overwrite. Source
and payload SHA256 values come from the RTX3090 read-only final acceptance.
The bundle contains the exact 11 serialized indexes, database/query/warm-up/reference
files and original asset/dataset metadata, including original identity data. Keep
it private; never upload it to GitHub. The existing complete archive remains frozen.
For air-gapped transfer, copy the same tar and sidecar via approved offline media.

4. On the destination, verify and import the received bundle.

```bash
# Set TRANSFER_DIR to the local directory receiving the tar and sidecar.
transfer_dir="${TRANSFER_DIR:?set received bundle directory}"
(cd "$transfer_dir" && sha256sum -c task4-rtx3090-assets.tar.sha256)
bundle_sha="$(cut -d ' ' -f 1 "$transfer_dir/task4-rtx3090-assets.tar.sha256")"
python3 tools/node.py import-assets --workspace "$workspace" \
  --archive "$transfer_dir/task4-rtx3090-assets.tar" --sha256 "$bundle_sha"
python3 tools/node.py verify-assets --workspace "$workspace"
```

Import verifies the overall transfer hash **and** every file against the pinned
original manifest. It rejects unknown members, duplicates, missing files, links,
path traversal, size mismatch and existing assets, then atomically installs the
complete asset tree. Uncompressed tar only. Original metadata is retained byte for
byte; do not substitute redacted GitHub manifests. If assets are already imported,
use `verify-assets` rather than merging another tree. Reserve disk for received
bundle, extracted assets, temporary import and eventual run/archive outputs.

5. Discover the destination's own capabilities and sudo access.

```bash
(cd "$workspace" && bash scripts/check_pmu.sh)
cat "$workspace/PMU_CAPABILITIES.json"
cat "$workspace/environment_runtime.json"
```

The shell authenticates `sudo -v` in the current terminal; perf runs via `sudo -n`.
No password is saved. If permission expires, authenticate in that same terminal.
`node.py guard` checks the host binding, source hashes, exact installed dependency
versions and manifest hashes before discovery/collection. Missing permissions or
unsupported core events stop progress rather than authorizing telemetry-only runs.
Do not invoke another profiler or collect while discovery owns the PMU lock.

Portable discovery uses generic perf aliases for six core events. It probes Intel
IMC aliases only on GenuineIntel x86 with matching local sysfs definitions. **No
Intel-specific PMU event is issued on GB10 ARM.** Unsupported DRAM/stall metrics
remain missing; cache misses are never substituted for measured DRAM bandwidth.
Discovery records `perf list --details`, architecture, sysfs PMU inventory, event
definitions, scope, units, support/missingness, running ratios and combined-set
probe results. Production uses only the validated set. Generic cache event meaning
can still differ across CPUs; do not silently pool it across nodes.

A different node may choose supported counters, but a reviewed collector change
must retain counter definitions, scope, units, masks and reasons and receive a new
source/contract identity in a fresh workspace. This version deliberately stops if
any of the six mandatory core events cannot be observed. It does not silently
alias a different event to an existing feature name. Extended memory-stall/Backend
Bound feature extraction is not implemented. Review hardware manuals separately
before adding architecture-specific event definitions.

6. Run the **formal F01 configuration** as the minimum measurement gate.

```bash
python3 tools/node.py run --workspace "$workspace" --only F01
```

This is the manifest F01, not a reduced synthetic workload: three complete GT
searches and one profiled dry run. It includes the original warm-up/recall, memory
reserve, FIFO boundary and raw-hash audit. It reuses only assets matching the
RTX3090 checksums. FAISS loads the imported serialized index in the worker. If an
architecture/version cannot load it, the worker failure is retained and collection
stops. Report the index SHA256, FAISS version/compile options, architecture and
error. **Do not rebuild or train an alternative index and label it the same asset.**
No later configuration is allowed before a valid F01 gate on this node.

7. Resume the remaining matrix.

```bash
python3 tools/node.py run --workspace "$workspace"
```

The collector revalidates and reuses accepted F01 cells, then follows the original
asset-reuse ordering for all 32 configurations. Each valid attempt must have the
same complete node/configuration/protocol/asset/environment identity and verified
raw hashes. Invalid attempts are retained and new attempts have unique directories.
A warning such as GT CV >10% does not automatically recollect data. The portable
asset preparation path can only verify imported data; it cannot construct indexes.

8. Run read-only engineering acceptance, then package and transfer privately.

```bash
"$workspace/.venv/collector/bin/python" tools/node.py accept --workspace "$workspace"
cat "$workspace/analysis/NODE_ACCEPTANCE.json"
"$workspace/.venv/collector/bin/python" tools/node.py package --workspace "$workspace"
cat "$workspace/exports/LATEST_ARCHIVE.json"
# After setting ARCHIVE to the exact tar basename reported above:
archive="${ARCHIVE:?set archive basename}"
(cd "$workspace/exports" && sha256sum -c "$archive.sha256")
scp "$workspace/exports/$archive" "$workspace/exports/$archive.sha256" "${TRANSFER_DEST:?set transfer destination}"
# On the receiving host, in the archive directory:
# sha256sum -c the-exact-received-archive.tar.sha256
```

Acceptance verifies original asset files, 128 unique accepted cells, raw hashes,
node identity, GT/profiler separation, correctness flags, boundaries and prefix
containment; it reports CV warnings, failed attempts, effective window coverage and
counter definitions. It imports no FAISS worker and executes no searches. The
collector's correctness checks are included in hash-verified result records; this
portable gate does not independently recompute every saved distance/ID/recall as
the historical full RTX3090 research review did. New-node research status remains
REVIEW_REQUIRED until manual semantic/coverage review. Packaging refreshes this
read-only gate and stores assets, runs, scripts, node contract, exact lock,
environment/capability records and acceptance output. Environments and FIFO/lock
files are excluded. Tar and checksum stay private and may be large.

Before comparing nodes, confirm serialized-index load compatibility, actual CPU
architecture/FAISS/BLAS/SIMD, supported core events, socket/PMU topology, counter
scope/unit/definition, perf control/clock behavior, memory reserve and actual
window coverage. Keep unsupported metrics null and distinguish shorter task
completion from missing PMU samples. The same 32 configurations and serialized
assets alone do not guarantee equivalent counter semantics or research acceptance.
