# RTX3090 native clean frozen research results

These are public copies of the existing `analysis/final_acceptance/` outputs plus
`COLLECTION_SUMMARY.json`. No descriptive measurements were regenerated. The four
required research CSV files and `research_comparisons.csv` are byte-identical;
identity/path strings in JSON and Markdown are redacted where needed. Consult
[PUBLICATION_MAP.json](../../provenance/PUBLICATION_MAP.json) for original/public
SHA256 and exact transformation status for every evidence file.

Engineering: PASS. Research: PASS_WITH_WARNINGS. Complete: 32 configurations,
96 GT, 32 dry runs, 128 cells, 11 index assets, zero failed attempts. No GT CV
exceeds 10%. Complete effective PMU windows: 27/32 at 2 s, 2/32 at 0.5 s.
F21 actual short-prefix coverage is approximately 67.1%.

Production used Linux perf 7.0.14. Core counters are system-wide; IMC DRAM
read/write is socket-wide. Memory-stall and Backend Bound are missing. These
results do not establish memory-bound behavior. Preserve missingness and actual
prefix duration when analyzing the CSV; see RESEARCH_SUMMARY.md for details.

Evidence references to raw cell payloads, archive members, metadata and logs point
to the offline dataset. Publication intentionally does not include these raw files.
The complete archive SHA256 is
`57864a014e262c3828fc4bddd7ffd92277bc41672482a8962992f5cea2927a07`.
The review archive receipt and source inventory retain their original hashes.
The historical `constraints.github_modified=false` describes the acceptance run,
not the subsequent publication operation.
