# Data schema and public evidence

[features/schema.json](../features/schema.json) is the original namespace contract.

| Namespace | Meaning / permitted use |
|---|---|
| x_hw_ | Observed PMU/process/host telemetry wholly within the prefix |
| x_device_ | Static CPU/cache/RAM/NUMA/SIMD descriptors |
| x_resource_ | Assigned resources; separate resource-aware analysis |
| m_work_ | Supplied total query count; separate workload-aware analysis |
| m_internal_ | N/d/M/efSearch/nprobe/batch/index identity; excluded from hardware-only inputs |
| oracle_ | Query progress and application truth; audit/oracle only |
| y_ | Complete unprofiled GT labels |
| audit_ | Identity, boundaries, provenance, correctness, recall, coverage |
| mask_ | true means missing; unsupported values remain null |

The hardware-only allowlist is x_hw_ and x_device_. A configuration ID is a join
key, not a predictor. Public descriptive CSV uses readable column names; that does
not permit joining GT or internal configuration into a hardware-only feature set.

`results/RTX3090_native_clean/` copies the actual final review:

| File | Contents |
|---|---|
| FINAL_ACCEPTANCE.json | Counts, validation checks, scope, definitions, per-window eligibility, warnings/errors |
| RESEARCH_SUMMARY.md | Descriptive results, formulas and interpretation limits |
| configuration_summary.csv | 32 configuration rows with unprofiled GT statistics and parameters |
| hardware_feature_summary.csv | 32 independent dry-run summaries, preferably 2 s or actual short prefix |
| observation_window_coverage.csv | 192 configuration/window rows, completeness, coverage and sample counts |
| pmu_counter_quality.csv | Counter summaries and configuration quality, units, ratios and missingness |
| COLLECTION_SUMMARY.json | Original completed-cell and collection inventory summary |
| research_comparisons.csv | Saved descriptive comparisons; no new experiment or model |

CSV missing values are literal `null`. JSON-valued CSV cells retain masks/reasons.
IPC sums instructions/cycles at common valid timestamps. Generic cache MPKI is
1000 × cache-misses / instructions; it must not be renamed LLC MPKI. Branch MPKI
uses branch-misses. Rates divide by observed valid intervals, never missing-time
zeros. A complete requested window, actual observed prefix, nominal valid interval
duration and effective running-ratio-weighted coverage are distinct fields.

`source_inventory_sha256.json` pins original offline files, including binaries,
without publishing their payloads. `asset_verification.json`,
`cell_verification.json` and `archive_verification.json` are historical read-only
verification evidence. `review_archive_manifest.json` pins members of the original
review archive. These are references to offline originals; they are not a checksum
list for public redactions. Use `provenance/PUBLICATION_MAP.json` for the explicit
original-to-public mapping. Protocol, configuration manifests, dependency lock,
feature schema and all four required research CSV files are byte-identical.

`manifests/RTX3090/` holds redacted capability/environment/device/asset snapshots.
Hardware model, dependency versions, definitions, scope, units, timestamps and all
measured numbers remain; local identity/path strings are placeholders. No original
asset JSON should be reconstructed from a public redaction: obtain the original
metadata in the verified offline transfer. Its bytes participate in identity.

A new node workspace stores fresh `environment_runtime.json`, `features/device.json`,
`PMU_CAPABILITIES.json` and `node_contract.json`. Each counter definition records
its architecture context, definition, scope, unit, support, missingness and probe
evidence. Unsupported Intel IMC on ARM remains missing. Portable resume identity
includes the node contract and source hashes in addition to the frozen experiment,
asset and dependency lock. `analysis/NODE_ACCEPTANCE.json` is a new-node engineering
gate with coverage audit and RESEARCH_REVIEW_REQUIRED semantics; it never rewrites
the RTX3090 final acceptance or silently declares cross-architecture equivalence.
