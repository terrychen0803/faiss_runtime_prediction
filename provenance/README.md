# RTX3090 collection provenance

`PUBLICATION_MAP.json` records original byte SHA256, public byte SHA256, size and
transformation for each source/evidence copy. `rtx3090_collection/scripts/` contains
the actual collection source with only identity/path text redacted. These copies
are historical evidence, not the portable launcher. Their original SHA256 values
are also corroborated by the unchanged acceptance source inventory. The original
scripts, manifests, assets, runs and acceptance directory remain local.

The historical README is deliberately frozen and contains obsolete progress
statements. The root README describes final results. To reconstruct the historical
layout offline, place snapshot scripts in `scripts/`, root manifests/protocol/lock
at the project root, and obtain original assets, runs and metadata privately.
Public redacted copies cannot reproduce original byte hashes or resume identities.

`toolkit/collector/` is a subsequent portable version, not RTX3090 collection
source. It uses the active interpreter, requires imported assets, adds a node
contract to resume identity, selects perf only with architecture-aware discovery,
and leaves measurement boundaries/workload configurations/protocol unchanged.
The historical acceptance script is preserved at its original relative depth;
it assumes the original archive name and Intel IMC events. Use `tools/node.py
accept` for portable engineering acceptance. Research equivalence on other nodes
requires explicit review of counter definitions, scopes, units and missingness.
