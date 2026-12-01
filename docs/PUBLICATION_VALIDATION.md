# Publication validation

Validation is intentionally lightweight. No workload, PMU discovery/profiling,
index construction, model training or remote-node experiment is part of publication.

- All 15 historical Python/shell source files match the corresponding members in
  the frozen complete archive. All 12 Python source hashes recorded in 125 cell
  audits match the retained source. Three early GT audits lack the source-hash
  field; the frozen archive and acceptance inventory provide source evidence.
- Every public provenance mapping is verified against staged bytes. The protocol,
  workload/asset definition manifests, dependency lock, feature schema and research
  CSV files retain their original byte hashes. Redacted copies have separate hashes.
- The original acceptance inventory's file size/mtime snapshot is unchanged for
  all original assets, runs, logs, code and metadata; only the authorized root
  README publication update differs. Original acceptance output remains untouched.
- `python3 -m unittest discover -s tests -v` passes four no-workload tests covering
  exact import, overwrite refusal, corrupted hashes/payloads, path traversal,
  workspace isolation/host binding and no implicit rebuild.
- `tools/check_publication.py` checks staged Python/shell syntax, UTF-8, blob sizes,
  forbidden raw artifacts, common secrets/private addresses/user directories,
  optional private terms, public provenance hashes and staged whitespace errors.
- After commit/push, verify all historical blobs, remote main/HEAD/tag, exact
  local/remote commit and tree SHA, repository file count and Git object size.

Run the staged gate before a new publication:

```bash
python3 tools/check_publication.py
git diff --check
git diff --cached --check
```

The portable collector has not yet been validated by a real F01 run on another
architecture. That explicit deployment gate remains future experimental work.
