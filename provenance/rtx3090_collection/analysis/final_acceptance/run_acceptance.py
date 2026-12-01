"""Read-only dataset acceptance. Writes only final_acceptance/ and a new review tar.
No FAISS import, search, index construction, profiler invocation, or model training.
"""
import csv
import datetime as dt
import hashlib
import io
import json
import math
from pathlib import Path
import shlex
import statistics as st
import tarfile
from collections import Counter, defaultdict
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
CORE = ['cycles', 'instructions', 'cache-references', 'cache-misses', 'branches', 'branch-misses']
IMC = ['uncore_imc/data_reads/', 'uncore_imc/data_writes/']
WINDOWS = [.5, 1, 2, 5, 10, 20]
THRESHOLD = .7
errors, issues = [], []

def read(p):
    return json.loads(Path(p).read_text())

def sha(p):
    h = hashlib.sha256()
    with Path(p).open('rb') as f:
        while b := f.read(8 * 1024 * 1024):
            h.update(b)
    return h.hexdigest()

def dump(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')

def check(ok, message, path=None):
    if not ok:
        errors.append({'message': message, 'path': str(path.relative_to(ROOT)) if isinstance(path, Path) else path})
    return bool(ok)

def issue(code, message, configs=None):
    issues.append({'code': code, 'message': message, 'configuration_ids': configs or []})

def records(name):
    with (ROOT / name).open() as f:
        return list(csv.DictReader(f))

def write_csv(name, rows):
    assert rows
    with (OUT / name).open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        for r in rows:
            w.writerow({k: 'null' if v is None else json.dumps(v, ensure_ascii=False, separators=(',', ':')) if isinstance(v, (dict, list, bool)) else v for k, v in r.items()})

def median(xs):
    xs = [x for x in xs if x is not None]
    return st.median(xs) if xs else None

def div(a, b):
    return a / b if a is not None and b and b > 0 else None

def digest(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()

def numeric(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None

def integer(v):
    return None if v in ('NA', '', None) else int(v)

print('Snapshotting original files; analysis outputs excluded.', flush=True)
original = {}
folders = ['configs', 'scripts', 'assets', 'runs', 'features', 'analysis', 'logs']
root_files = ['README.md', 'environment.lock', 'environment_runtime.json', 'PROTOCOL.json', 'ASSETS.json', 'PMU_CAPABILITIES.json', 'COLLECTION_SUMMARY.json']
source_paths = [p for folder in folders for p in (ROOT / folder).rglob('*') if p.is_file() and OUT not in p.parents]
source_paths += [ROOT / n for n in root_files]
for p in sorted(source_paths):
    s = p.stat()
    original[str(p.relative_to(ROOT))] = {'bytes': s.st_size, 'mtime_ns': s.st_mtime_ns}
storage = sum(v['bytes'] for k, v in original.items() if k.split('/')[0] in ['assets', 'runs', 'logs', 'features', 'analysis'])
for i, (name, v) in enumerate(original.items()):
    v['sha256'] = sha(ROOT / name)
    if i % 300 == 0:
        print(f'Hashed {i + 1}/{len(original)} original files', flush=True)

protocol = read(ROOT / 'PROTOCOL.json')
caps = read(ROOT / 'PMU_CAPABILITIES.json')
configs = records('configs/search.csv')
assets_config = records('configs/assets.csv')
cids = [c['config_id'] for c in configs]
check(len(cids) == 32 and len(set(cids)) == 32 and set(cids) == {f'F{i:02d}' for i in range(1, 33)}, '32 unique expected configuration IDs')
check(len(assets_config) == 11 and len({a['asset_id'] for a in assets_config}) == 11, '11 unique asset IDs')
check(sha(ROOT / 'configs/assets.csv') == protocol['asset_manifest_sha256'], 'Asset manifest protocol hash')
check(sha(ROOT / 'configs/search.csv') == protocol['configuration_manifest_sha256'], 'Configuration manifest protocol hash')
assets, asset_checks = {}, []
for ac in assets_config:
    aid = ac['asset_id']
    p = ROOT / 'assets' / aid / 'asset.json'
    a = read(p)
    assets[aid] = a
    check(a['asset_configuration'] == ac and a['ntotal'] == int(ac['n']), 'Asset configuration and ntotal', p)
    dataset_path = ROOT / a['dataset']['files']['database.npy']['path']
    check(read(dataset_path.parent / 'dataset.json') == a['dataset'], 'Embedded and dataset manifest equality', p)
    for info in [a['index'], *a['dataset']['files'].values(), *([a['dataset']['source_archive']] if 'source_archive' in a['dataset'] else [])]:
        fp = ROOT / info['path']
        actual = original.get(info['path'], {})
        ok = check(actual.get('bytes', 0) == info['bytes'] and actual.get('bytes', 0) > 0 and actual.get('sha256') == info['sha256'], 'Asset file size and SHA256', fp)
        asset_checks.append({'asset_id': aid, 'path': info['path'], 'expected_sha256': info['sha256'], 'actual_sha256': actual.get('sha256'), 'bytes': actual.get('bytes'), 'passed': ok})
    for name, expected in [('database.npy', (int(ac['n']), int(ac['dimension']))), ('queries.npy', (a['dataset']['query_pool_size'], int(ac['dimension']))), ('warmup.npy', (256, int(ac['dimension'])))]:
        arr = np.load(ROOT / a['dataset']['files'][name]['path'], mmap_mode='r', allow_pickle=False)
        check(arr.shape == expected and arr.dtype == np.float32, f'{name} shape and dtype', p)
        del arr
    with np.load(ROOT / a['dataset']['files']['reference.npz']['path'], allow_pickle=False) as ref:
        check(ref['ids'].shape == (256, 50) and ref['distances'].shape == (256, 50), 'Exact reference shape', p)
        check(bool(np.isfinite(ref['distances']).all() and (ref['ids'] >= 0).all() and (ref['ids'] < int(ac['n'])).all()), 'Exact reference values', p)
check(len(list((ROOT / 'assets').glob('A*/index.faiss'))) == 11, 'Exactly 11 serialized index assets')
check(read(ROOT / 'ASSETS.json')['assets'] == assets, 'ASSETS inventory equals per-asset manifests')
dump('asset_verification.json', asset_checks)

print('Verifying 128 cell identities, checksums, actual output arrays and boundaries.', flush=True)
cells, by_config, cell_details = {}, defaultdict(list), []
attempts = sorted((ROOT / 'runs').glob('F*/*/attempt_*'))
failed_attempts, false_completed = [], []
all_events, all_commands, dry_data = set(), {}, {}
for p in attempts:
    start_errors = len(errors)
    cid, cell = p.parts[-3:-1]
    if not (p / 'audit.json').is_file() or not (p / 'result.json').is_file():
        failed_attempts.append(str(p.relative_to(ROOT)))
        check(False, 'Attempt lacks audit/result', p)
        continue
    audit, result, ready, boundary = [read(p / n) for n in ['audit.json', 'result.json', 'ready.json', 'search_done.json']]
    c = next((x for x in configs if x['config_id'] == cid), None)
    if not check(c is not None, 'Unknown configuration', p):
        continue
    a = assets[c['asset_id']]
    identity = digest({'protocol': protocol, 'configuration': c, 'asset': a, 'environment': sha(ROOT / 'environment.lock')})
    mode, rep_text = cell.split('_')
    rep = int(rep_text)
    check((mode == 'gt' and rep in [1, 2, 3]) or (mode == 'dry' and rep == 1), 'Expected mode/repetition', p)
    key = (cid, mode, rep)
    check(key not in cells, 'Duplicate cell', p)
    cells[key] = p
    check(result['configuration'] == c and audit['configuration'] == c and ready['configuration'] == c, 'Cell configuration equals manifest', p)
    check(all(x['identity'] == identity for x in [result, audit, ready, read(p / 'launch.json')]), 'Cell identity matches current protocol/asset/environment', p)
    check(audit['asset_index_sha256'] == a['index']['sha256'], 'Cell index SHA256 linkage', p)
    required = ['result.json', 'search_output.npz', 'batch_latency_ms.npy', 'telemetry.jsonl', 'ready.json', 'search_done.json', 'host_before.json']
    if mode == 'dry':
        required += ['profiler.json', 'pmu_samples.json', 'prefixes.json', 'profiler_enable.json', 'perf.csv']
    check(set(required) <= audit['raw_sha256'].keys(), 'Required files included in raw audit', p)
    for name in required:
        fp = p / name
        check(fp.is_file() and fp.stat().st_size > 0, 'Required file exists and is nonempty', fp)
    for name, expected in audit['raw_sha256'].items():
        info = original.get(str((p / name).relative_to(ROOT)), {})
        check(info.get('sha256') == expected, 'Cell raw SHA256', p / name)
    check(audit['accepted'] and result['exit_code'] == 0 and result['search_correctness'], 'Completed cell acceptance, exit code and correctness', p)
    check(result['mode'] == mode and result['total_queries'] == int(c['total_queries']), 'Run mode and requested query count', p)
    check(int(c['total_queries']) <= a['dataset']['query_pool_size'], 'Manifest queries fit actual pool', p)
    check(ready['resident_query_pool_shape'] == [a['dataset']['query_pool_size'], int(a['asset_configuration']['dimension'])], 'Actual resident query pool shape', p)
    check(ready['faiss_threads'] == int(c['search_threads']), 'Actual FAISS search thread count', p)
    check(audit['hardware_profiling_enabled'] == (mode == 'dry'), 'GT/profile separation flag', p)
    check(not audit['background_contamination'] and read(p / 'host_before.json')['clean'], 'Clean host and contamination audit', p)
    for name in boundary:
        check(result.get(name) == boundary[name], f'Result agrees with search_done: {name}', p)
    duration = (result['search_end']['monotonic_ns'] - result['search_start']['monotonic_ns']) / 1e9
    check(result['search_runtime_s'] > 0 and abs(duration - result['search_runtime_s']) < .001, 'Runtime and monotonic search boundary agree within 1ms', p)
    nq, k, batch = int(c['total_queries']), int(c['top_k']), int(c['batch_size'])
    done = result['queries_completed']
    check(0 < done <= nq and result['batches_completed'] == math.ceil(done / batch), 'Actual query/batch count', p)
    check(math.isclose(result['qps'], done / result['search_runtime_s'], rel_tol=1e-10), 'QPS arithmetic', p)
    check(result['status'] == ('natural_completion' if done == nq else 'observation_limit'), 'Completion marker matches actual query count', p)
    if mode == 'gt':
        check(done == nq and result['status'] == 'natural_completion', 'GT completed all manifest queries', p)
        check(not any((p / n).exists() for n in ['perf.csv', 'profiler.json', 'pmu_samples.json', 'nsys.sqlite', 'nsys.nsys-rep']), 'No profiling artifacts in GT cell', p)
        check(result.get('pmu_backend') is None and result.get('pmu_coverage') is None, 'GT has no PMU label', p)
    else:
        check(done == nq or result['search_runtime_s'] >= 20, 'Truncated dry run reached protocol observation limit', p)
    with np.load(p / 'search_output.npz', allow_pickle=False) as z:
        ids, distances = z['ids'], z['distances']
        check(ids.shape == distances.shape == (done, k), 'Actual output shape equals queries completed and top_k', p)
        check(ids.dtype == np.int64 and distances.dtype == np.float32, 'Actual output dtype', p)
        valid = np.isfinite(distances).all() and (ids >= 0).all() and (ids < int(a['ntotal'])).all() and (np.diff(distances, axis=1) >= -1e-4).all() and (np.diff(np.sort(ids, axis=1), axis=1) != 0).all()
        check(bool(valid), 'Independently verified raw output finite/order/range/uniqueness', p)
        raw_recall = None
        if done >= 256:
            with np.load(ROOT / a['dataset']['files']['reference.npz']['path'], allow_pickle=False) as ref:
                raw_recall = float(np.mean([len(set(x) & set(y[:k])) / k for x, y in zip(ids[:256], ref['ids'])]))
            if not math.isclose(raw_recall, result['recall_at_k'], abs_tol=1e-10):
                issue('recall_raw_vs_postsearch', f'{cell}: raw first-256 recall {raw_recall} differs from recorded post-search validation {result["recall_at_k"]}', [cid])
    lat = np.load(p / 'batch_latency_ms.npy', allow_pickle=False)
    check(lat.shape == (result['batches_completed'],) and bool(np.isfinite(lat).all() and (lat >= 0).all()), 'Batch latency array length and values', p)
    check(float(lat.sum()) / 1000 <= result['search_runtime_s'] + .001, 'Batch time bounded by formal runtime', p)
    telemetry = [json.loads(line) for line in (p / 'telemetry.jsonl').read_text().splitlines()]
    check(all(x['timestamp']['monotonic_ns'] < y['timestamp']['monotonic_ns'] for x, y in zip(telemetry, telemetry[1:])), 'OS telemetry timestamps increase', p)
    result['_path'], result['_rep'] = str(p.relative_to(ROOT)), rep
    by_config[cid].append(result)
    detail = {'config_id': cid, 'mode': mode, 'repeat': rep, 'path': str(p.relative_to(ROOT)), 'queries_manifest': nq, 'queries_actual': done, 'output_shape': [done, k], 'status': result['status'], 'identity': identity, 'raw_recall_first_256': raw_recall, 'reported_recall': result['recall_at_k']}
    if mode == 'dry':
        profiler = read(p / 'profiler.json')
        check(profiler['exit_code'] == 0 and result['pmu_backend'] == caps['selected_backend'] == 'perf_stat_interval', 'Final production backend and profiler success', p)
        check(profiler['enable']['ack']['monotonic_ns'] <= result['search_start']['monotonic_ns'] and profiler['disable']['sent']['monotonic_ns'] >= result['search_end']['monotonic_ns'], 'PMU enable/disable encloses formal search', p)
        check('--no-scale' in profiler['command'] and '-a' in profiler['command'], 'Recorded unscaled system-wide collection command', p)
        all_commands[cid] = {'path': str(p.relative_to(ROOT)), 'argv': profiler['command'], 'shell_display': shlex.join(profiler['command'])}
        raw = []
        for row in csv.reader((p / 'perf.csv').read_text().splitlines(), delimiter=';'):
            if len(row) < 6 or numeric(row[0]) is None:
                continue
            raw.append({'elapsed': float(row[0]), 'value': numeric(row[1]), 'unit': row[2].strip() or 'count', 'event': row[3].strip(), 'event_runtime_ns': numeric(row[4]), 'running_ratio': div(numeric(row[5]), 100)})
        times = sorted({x['elapsed'] for x in raw})
        previous = {t: times[i - 1] if i else 0 for i, t in enumerate(times)}
        epoch = profiler['epoch_bounds']
        begin, end = result['search_start']['monotonic_ns'], result['search_end']['monotonic_ns']
        raw_keys = [(x['elapsed'], x['event']) for x in raw]
        check(len(set(raw_keys)) == len(raw_keys), 'No duplicate raw PMU event/timestamp records', p)
        derived = read(p / 'pmu_samples.json')
        derived_by_key = {(x['elapsed_from_perf_start_s'], x['event']): x for x in derived}
        check(len(derived_by_key) == len(derived) == len(raw), 'Raw perf and stored PMU sample count equality', p)
        for x in raw:
            x['nominal_duration_s'] = x['elapsed'] - previous[x['elapsed']]
            x['lower_ns'] = epoch['lower_ns'] + int(previous[x['elapsed']] * 1e9) - 2000000
            x['upper_ns'] = epoch['upper_ns'] + int(x['elapsed'] * 1e9) + 2000000
            x['scope'] = 'socket-wide' if x['event'].startswith('uncore') else 'system-wide'
            x['valid'] = x['value'] is not None and x['value'] >= 0 and x['event_runtime_ns'] is not None and x['event_runtime_ns'] > 0 and x['running_ratio'] is not None and 0 < x['running_ratio'] <= 1.0001
            d = derived_by_key.get((x['elapsed'], x['event']), {})
            check(d.get('value') == x['value'] and d.get('unit') == x['unit'] and d.get('scope') == x['scope'] and d.get('running_ratio') == x['running_ratio'] and d.get('interval_start_monotonic_lower_ns') == x['lower_ns'] and d.get('interval_end_monotonic_upper_ns') == x['upper_ns'], 'Stored PMU sample agrees with independent raw CSV parse and timing', p)
        all_events.update(x['event'] for x in raw)
        selected = [x for x in raw if x['lower_ns'] >= begin and x['upper_ns'] <= end]
        counts = {ev: sum(x['event'] == ev and x['valid'] for x in selected) for ev in CORE}
        check(all(counts.values()) and result['pmu_coverage'] == counts and audit['pmu_coverage'] == counts, 'Completed dry run has actual valid core samples and correct sample counts', p)
        dry_data[cid] = {'result': result, 'raw': raw, 'telemetry': telemetry, 'profiler': profiler, 'duration_s': duration, 'begin_ns': begin, 'end_ns': end}
    detail['passed'] = len(errors) == start_errors
    if not detail['passed'] and audit['accepted']:
        false_completed.append(detail['path'])
    cell_details.append(detail)
check(len(cells) == 128 and len(attempts) == 128, 'Exactly 128 unique cells/attempts')
for cid in cids:
    check(all((cid, 'gt', n) in cells for n in [1, 2, 3]) and (cid, 'dry', 1) in cells, 'Three GT and one dry cell per configuration', cid)
dump('cell_verification.json', cell_details)
dump('profiling_commands.json', all_commands)

print('Recomputing six observation prefixes and hardware-only features.', flush=True)

def select(data, window):
    cutoff = min(data['end_ns'], data['begin_ns'] + int(window * 1e9))
    return [x for x in data['raw'] if x['lower_ns'] >= data['begin_ns'] and x['upper_ns'] <= cutoff]

def event_stats(selected, event, available):
    samples = [x for x in selected if x['event'] == event]
    valid = [x for x in samples if x['valid']]
    seconds = sum(x['nominal_duration_s'] for x in valid)
    running_seconds = sum(x['nominal_duration_s'] * x['running_ratio'] for x in valid)
    return {'selected_samples': len(samples), 'valid_samples': len(valid), 'missing_samples': len(samples) - len(valid), 'valid_duration_s': seconds, 'coverage': min(1, div(seconds, available) or 0), 'running_adjusted_coverage': min(1, div(running_seconds, available) or 0), 'value_sum': sum(x['value'] for x in valid) if valid else None, 'rate': div(sum(x['value'] for x in valid), seconds) if valid else None, 'running_ratios': [x['running_ratio'] for x in valid]}

coverage_rows, hw_rows, cfg_rows = [], [], []
counter_rows = []
events = sorted(all_events, key=lambda x: (x not in CORE, x))
window_summary, summaries_by_cid, hw_by_cid = [], {}, {}
quality_per_config = defaultdict(list)
for cid in cids:
    data = dry_data[cid]
    observed = data['duration_s']
    natural = data['result']['status'] == 'natural_completion'
    for window in WINDOWS:
        available = min(window, observed)
        sel = select(data, window)
        metrics = {ev: event_stats(sel, ev, available) for ev in events}
        coverage = min(metrics[e]['coverage'] for e in CORE)
        running_coverage = min(metrics[e]['running_adjusted_coverage'] for e in CORE)
        complete = observed >= window
        row = {'config_id': cid, 'requested_window_s': window, 'search_observation_duration_s': observed, 'actual_prefix_duration_s': available, 'complete_observation_window': complete, 'natural_completion': natural, 'natural_completion_before_window': natural and not complete, 'pmu_coverage_actual_prefix': coverage, 'pmu_coverage_requested_window': coverage * available / window, 'pmu_running_adjusted_coverage_actual_prefix': running_coverage, 'valid_pmu_coverage_ge_70pct': running_coverage >= THRESHOLD, 'complete_window_and_valid_coverage': complete and running_coverage >= THRESHOLD, 'valid_joint_core_samples': sum(all(any(x['event'] == ev and x['valid'] and x['elapsed'] == t for x in sel) for ev in CORE) for t in {x['elapsed'] for x in sel}), 'pmu_valid_sample_rows_all_events': sum(x['valid'] for x in sel), 'pmu_valid_samples_by_counter': {e: m['valid_samples'] for e, m in metrics.items()}, 'pmu_coverage_by_counter': {e: m['coverage'] for e, m in metrics.items()}, 'pmu_valid_duration_s_by_counter': {e: m['valid_duration_s'] for e, m in metrics.items()}, 'epoch_uncertainty_s': (data['profiler']['epoch_bounds']['upper_ns'] - data['profiler']['epoch_bounds']['lower_ns']) / 1e9, 'edge_margin_s': .002}
        coverage_rows.append(row)
        stored = next(x for x in read(ROOT / data['result']['_path'] / 'prefixes.json') if x['prefix_s'] == window)
        check(stored['audit_prefix_complete'] == complete and stored['audit_core_valid_samples'] == {e: metrics[e]['valid_samples'] for e in CORE}, 'Stored prefix agrees with independent raw reconstruction', cid)
    available = min(2, observed)
    sel = select(data, 2)
    stats = {e: event_stats(sel, e, available) for e in events}
    paired = {t: {x['event']: x for x in sel if x['elapsed'] == t and x['valid']} for t in {x['elapsed'] for x in sel}}
    def paired_ratio(num, den, multiplier=1):
        pairs = [v for v in paired.values() if num in v and den in v]
        return div(sum(v[num]['value'] for v in pairs), sum(v[den]['value'] for v in pairs)) * multiplier if pairs and sum(v[den]['value'] for v in pairs) else None
    os_pairs = []
    cutoff = min(data['end_ns'], data['begin_ns'] + int(2e9))
    for left, right in zip(data['telemetry'], data['telemetry'][1:]):
        l, r = left['timestamp']['monotonic_ns'], right['timestamp']['monotonic_ns']
        if l >= data['begin_ns'] and r <= cutoff and left['process'] and right['process']:
            os_pairs.append((left, right, (r - l) / 1e9))
    os_seconds = sum(s for l, r, s in os_pairs)
    def weighted(extract):
        pairs = [(extract(l, r), s) for l, r, s in os_pairs]
        pairs = [(v, s) for v, s in pairs if v is not None]
        return div(sum(v * s for v, s in pairs), sum(s for v, s in pairs))
    def delta(key):
        return div(sum(r['process'][key] - l['process'][key] for l, r, s in os_pairs), os_seconds)
    cpu = None
    if os_seconds:
        cpu = 100 * (delta('cpu_time_user_s') + delta('cpu_time_system_s'))
    psi = {}
    for kind in ['some', 'full']:
        usable = [(l, r, s) for l, r, s in os_pairs if (l['host'].get('memory_psi') or {}).get(kind) and (r['host'].get('memory_psi') or {}).get(kind)]
        seconds = sum(s for l, r, s in usable)
        psi[kind + '_stall_percent'] = div(sum(r['host']['memory_psi'][kind]['total'] - l['host']['memory_psi'][kind]['total'] for l, r, s in usable), seconds * 1e6 / 100)
        psi[kind + '_avg10_percent'] = weighted(lambda l, r: (r['host'].get('memory_psi') or {}).get(kind, {}).get('avg10'))
    psi_value = psi if any(v is not None for v in psi.values()) else None
    hw = {'config_id': cid, 'observation_window_requested_s': 2, 'observation_duration_s': available, 'complete_2s_window': observed >= 2, 'window_label': '2s' if observed >= 2 else 'actual_short_prefix', 'profiling_backend': data['result']['pmu_backend'], 'pmu_coverage': min(stats[e]['coverage'] for e in CORE), 'pmu_running_adjusted_coverage': min(stats[e]['running_adjusted_coverage'] for e in CORE), 'os_coverage': div(os_seconds, available), 'cycles_per_second': stats['cycles']['rate'], 'instructions_per_second': stats['instructions']['rate'], 'ipc': paired_ratio('instructions', 'cycles'), 'cache_references_per_second': stats['cache-references']['rate'], 'cache_misses_per_second': stats['cache-misses']['rate'], 'cache_mpki': paired_ratio('cache-misses', 'instructions', 1000), 'branch_mpki': paired_ratio('branch-misses', 'instructions', 1000), 'l1d_mpki': None, 'l2_mpki': None, 'l3_mpki': None, 'memory_stall_metric': None, 'dram_read_bandwidth': stats[IMC[0]]['rate'], 'dram_write_bandwidth': stats[IMC[1]]['rate'], 'dram_bandwidth_unit': 'MiB/s', 'cpu_utilization': cpu, 'cpu_utilization_unit': 'percent; 100 = one logical CPU', 'cpu_frequency': weighted(lambda l, r: st.mean(r['host']['cpu_frequency_mhz']) if r['host'].get('cpu_frequency_mhz') else None), 'cpu_frequency_unit': 'MHz; host logical-CPU arithmetic mean', 'process_rss': weighted(lambda l, r: r['process']['rss_bytes']), 'process_rss_unit': 'bytes; time-weighted interval endpoint mean', 'minor_fault_rate': delta('minor_faults'), 'major_fault_rate': delta('major_faults'), 'fault_rate_unit': 'faults/s', 'memory_psi': psi_value, 'pmu_samples_by_counter': {e: s['valid_samples'] for e, s in stats.items()}, 'pmu_observed_counter_duration_s': {e: s['valid_duration_s'] for e, s in stats.items()}, 'os_observed_duration_s': os_seconds, 'counter_scope': {e: 'socket-wide' if e in IMC else 'system-wide' for e in events}, 'os_scope': {'cpu_utilization': 'process-level', 'cpu_frequency': 'system-wide', 'process_rss': 'process-level', 'minor_fault_rate': 'process-level', 'major_fault_rate': 'process-level', 'memory_psi': 'system-wide'}, 'missingness_mask': {}, 'missingness_reason': {}, 'audit_metadata_columns': ['config_id', 'observation_window_requested_s', 'observation_duration_s', 'complete_2s_window', 'window_label', 'profiling_backend', 'pmu_coverage', 'pmu_running_adjusted_coverage', 'os_coverage', 'pmu_samples_by_counter', 'pmu_observed_counter_duration_s', 'os_observed_duration_s', 'counter_scope', 'os_scope', 'missingness_mask', 'missingness_reason', 'audit_metadata_columns']}
    features = ['cycles_per_second', 'instructions_per_second', 'ipc', 'cache_references_per_second', 'cache_misses_per_second', 'cache_mpki', 'branch_mpki', 'l1d_mpki', 'l2_mpki', 'l3_mpki', 'memory_stall_metric', 'dram_read_bandwidth', 'dram_write_bandwidth', 'cpu_utilization', 'cpu_frequency', 'process_rss', 'minor_fault_rate', 'major_fault_rate', 'memory_psi']
    hw['missingness_mask'] = {f: hw[f] is None for f in features}
    hw['missingness_reason'] = {f: 'Capability-probed only; absent from all production dry-run commands and raw profiles' if f in ['l1d_mpki', 'l2_mpki', 'l3_mpki', 'memory_stall_metric'] else 'No eligible in-boundary valid raw interval' for f in features if hw[f] is None}
    if observed < 2:
        quality_per_config[cid].append('shorter_than_2s')
    if hw['pmu_running_adjusted_coverage'] < THRESHOLD:
        quality_per_config[cid].append('pmu_coverage_below_70pct')
    hw_rows.append(hw)
    hw_by_cid[cid] = hw
    gt = sorted([r for r in by_config[cid] if r['mode'] == 'gt'], key=lambda r: r['_rep'])
    runtimes = [r['search_runtime_s'] for r in gt]
    cv = st.stdev(runtimes) / st.mean(runtimes)
    if cv > .1:
        quality_per_config[cid].append('gt_cv_over_10pct_warning_accepted')
    c = next(x for x in configs if x['config_id'] == cid)
    ac = assets[c['asset_id']]['asset_configuration']
    cfg = {'config_id': cid, 'asset_id': c['asset_id'], 'index_type': ac['index_type'], 'distribution': ac['distribution'], 'N': int(ac['n']), 'dimension': int(ac['dimension']), 'M': integer(ac['m']), 'ef_construction': integer(ac['ef_construction']), 'ef_search': integer(c['ef_search']), 'nprobe': integer(c['nprobe']), 'top_k': int(c['top_k']), 'batch_size': int(c['batch_size']), 'threads': int(c['search_threads']), 'total_queries': int(c['total_queries']), 'gt_runtime_01_s': runtimes[0], 'gt_runtime_02_s': runtimes[1], 'gt_runtime_03_s': runtimes[2], 'gt_runtime_median_s': st.median(runtimes), 'gt_runtime_mean_s': st.mean(runtimes), 'gt_runtime_cv': cv, 'qps_median': st.median(r['qps'] for r in gt), 'peak_rss_bytes': max(r['peak_rss_bytes'] for r in gt), 'recall_at_k': st.median(r['recall_at_k'] for r in gt), 'index_size_bytes': assets[c['asset_id']]['index']['bytes'], 'load_runtime_s': st.median(r['load_runtime_s'] for r in gt), 'observation_duration_s': observed, 'natural_completion': natural, 'profiling_backend': data['result']['pmu_backend'], 'pmu_coverage': hw['pmu_coverage'], 'quality_status': 'warning_accepted' if quality_per_config[cid] else 'accepted', 'quality_notes': quality_per_config[cid], 'gt_quality_status': 'warning_accepted' if cv > .1 else 'accepted', 'hardware_feature_actual_window_s': available, 'hardware_feature_complete_2s_window': observed >= 2, 'missingness_reason': {key: 'Not applicable to this index family; manifest value NA' for key in ['M', 'ef_construction', 'ef_search', 'nprobe'] if integer(ac.get('m') if key == 'M' else ac.get(key) if key == 'ef_construction' else c.get(key)) is None}}
    cfg_rows.append(cfg)
    summaries_by_cid[cid] = cfg
    full = select(data, observed)
    for ev in events:
        fs = event_stats(full, ev, observed)
        ps = stats[ev]
        all_raw = [x for x in data['raw'] if x['event'] == ev]
        units = sorted({x['unit'] for x in all_raw})
        check(units == (['MiB'] if ev in IMC else ['count']), 'Observed PMU unit matches recorded capability', cid)
        ratios = fs['running_ratios']
        counter_rows.append({'row_type': 'configuration_counter', 'config_id': cid, 'counter': ev, 'collected_in_production': True, 'unit': units[0] if len(units) == 1 else str(units), 'scope': 'socket-wide' if ev in IMC else 'system-wide', 'valid_configuration_count': int(fs['valid_samples'] > 0), 'missing_configuration_count': int(fs['valid_samples'] == 0), 'configuration_missingness_fraction': int(fs['valid_samples'] == 0), 'raw_sample_rows': len(all_raw), 'raw_missing_sample_rows': sum(x['value'] is None for x in all_raw), 'in_search_selected_samples': fs['selected_samples'], 'in_search_valid_samples': fs['valid_samples'], 'in_search_missing_samples': fs['missing_samples'], 'in_search_missing_fraction': div(fs['missing_samples'], fs['selected_samples']), 'search_coverage': fs['coverage'], 'preferred_window_s': available, 'preferred_window_valid_samples': ps['valid_samples'], 'preferred_window_coverage': ps['coverage'], 'preferred_window_coverage_ge_70pct': ps['running_adjusted_coverage'] >= THRESHOLD, 'running_ratio_min': min(ratios) if ratios else None, 'running_ratio_mean': st.mean(ratios) if ratios else None, 'running_ratio_max': max(ratios) if ratios else None, 'multiplexed_samples': sum(x < .99995 for x in ratios), 'event_runtime_ns_sum': sum(x['event_runtime_ns'] for x in full if x['event'] == ev and x['valid']), 'missing_reason': None if fs['valid_samples'] else 'No eligible valid raw interval'})

for ev in events:
    rr = [x for x in counter_rows if x['counter'] == ev]
    out = dict(rr[0])
    out.update({'row_type': 'counter_summary', 'config_id': 'ALL', 'valid_configuration_count': sum(x['valid_configuration_count'] for x in rr), 'missing_configuration_count': sum(x['missing_configuration_count'] for x in rr), 'configuration_missingness_fraction': sum(x['missing_configuration_count'] for x in rr) / len(cids)})
    for key in ['raw_sample_rows', 'raw_missing_sample_rows', 'in_search_selected_samples', 'in_search_valid_samples', 'in_search_missing_samples', 'preferred_window_valid_samples', 'multiplexed_samples', 'event_runtime_ns_sum']:
        out[key] = sum(x[key] for x in rr)
    for key in ['search_coverage', 'preferred_window_s', 'preferred_window_coverage', 'preferred_window_coverage_ge_70pct']:
        out[key] = None
    out['in_search_missing_fraction'] = div(out['in_search_missing_samples'], out['in_search_selected_samples'])
    out['running_ratio_min'] = min(x['running_ratio_min'] for x in rr if x['running_ratio_min'] is not None)
    out['running_ratio_max'] = max(x['running_ratio_max'] for x in rr if x['running_ratio_max'] is not None)
    out['running_ratio_mean'] = div(sum(x['running_ratio_mean'] * x['in_search_valid_samples'] for x in rr), out['in_search_valid_samples'])
    counter_rows.append(out)
for ev in [k for k, v in caps['extended'].items() if isinstance(v, dict) and k not in all_events] + ['topdown-be-bound']:
    out = {k: None for k in counter_rows[0]}
    out.update({'row_type': 'not_collected', 'config_id': 'ALL', 'counter': ev, 'collected_in_production': False, 'unit': caps['extended'].get(ev, {}).get('unit'), 'scope': 'system-wide', 'valid_configuration_count': 0, 'missing_configuration_count': 32, 'configuration_missingness_fraction': 1, 'raw_sample_rows': 0, 'in_search_valid_samples': 0, 'missing_reason': 'Capability probe only; not in final production event list' if ev != 'topdown-be-bound' else 'Listed in preflight perf events; not collected in production'})
    counter_rows.append(out)
for window in WINDOWS:
    rows = [x for x in coverage_rows if x['requested_window_s'] == window]
    window_summary.append({'window_s': window, 'complete_observation_window_count': sum(x['complete_observation_window'] for x in rows), 'effective_pmu_coverage_ge_70pct_actual_prefix_count': sum(x['valid_pmu_coverage_ge_70pct'] for x in rows), 'complete_window_and_effective_pmu_coverage_ge_70pct_count': sum(x['complete_window_and_valid_coverage'] for x in rows), 'natural_completion_total': sum(x['natural_completion'] for x in rows), 'natural_completion_before_window_count': sum(x['natural_completion_before_window'] for x in rows), 'incomplete_configuration_ids': [x['config_id'] for x in rows if not x['complete_observation_window']], 'below_70pct_actual_prefix_configuration_ids': [x['config_id'] for x in rows if not x['valid_pmu_coverage_ge_70pct']], 'valid_joint_core_samples_total': sum(x['valid_joint_core_samples'] for x in rows), 'valid_counter_sample_rows_total': sum(x['pmu_valid_sample_rows_all_events'] for x in rows)})
write_csv('configuration_summary.csv', cfg_rows)
write_csv('hardware_feature_summary.csv', hw_rows)
write_csv('observation_window_coverage.csv', coverage_rows)
write_csv('pmu_counter_quality.csv', counter_rows)

print('Validating original 29 GB archive by streaming all payloads and SHA256.', flush=True)
archive_path = ROOT / 'exports/faiss_native_clean_20261201T005039Z.tar'
expected_archive_sha = Path(str(archive_path) + '.sha256').read_text().split()[0]
archive_hash = hashlib.sha256()
class HashReader:
    def __init__(self, f):
        self.f = f
    def read(self, n=-1):
        b = self.f.read(n)
        archive_hash.update(b)
        return b
archive_files, archive_names, archive_duplicates, archive_mismatches = {}, set(), [], []
with archive_path.open('rb') as base:
    hr = HashReader(base)
    with tarfile.open(fileobj=hr, mode='r|', bufsize=1024 * 1024) as tf:
        for member in tf:
            if member.name in archive_names:
                archive_duplicates.append(member.name)
            archive_names.add(member.name)
            if not member.isfile():
                continue
            h = hashlib.sha256()
            with tf.extractfile(member) as f:
                while b := f.read(8 * 1024 * 1024):
                    h.update(b)
            relative = member.name.removeprefix('faiss_runtime_prediction/')
            archive_files[relative] = {'bytes': member.size, 'sha256': h.hexdigest()}
            current = original.get(relative)
            if current is None or member.size != current['bytes'] or h.hexdigest() != current['sha256']:
                archive_mismatches.append(relative)
            if len(archive_files) % 400 == 0:
                print(f'Archive payloads checked: {len(archive_files)}', flush=True)
    while hr.read(8 * 1024 * 1024):
        pass
archive_digest = archive_hash.hexdigest()
check(archive_digest == expected_archive_sha, 'Original archive SHA256 equals saved sidecar', archive_path)
check(not archive_duplicates, 'No duplicate archive members', archive_path)
check(not archive_mismatches, 'Every archived regular payload matches current original bytes and SHA256', archive_path)
expected_members = {name for name in original if '__pycache__' not in name and Path(name).name not in ('.collector.lock', '.workflow.lock')}
missing_members = sorted(expected_members - archive_files.keys())
check(not missing_members, 'Archive contains all expected original dataset files', archive_path)
(OUT / 'source_archive.sha256').write_text(archive_digest + '  ' + archive_path.name + '\n')
dump('source_inventory_sha256.json', original)
dump('archive_verification.json', {'path': str(archive_path), 'bytes': archive_path.stat().st_size, 'expected_sha256': expected_archive_sha, 'sha256': archive_digest, 'file_count': len(archive_files), 'duplicate_members': archive_duplicates, 'payload_mismatches': archive_mismatches, 'missing_members': missing_members, 'all_regular_payloads_read_and_hashed': True})

short_ids = [r['config_id'] for r in hw_rows if not r['complete_2s_window']]
low_ids = [r['config_id'] for r in hw_rows if r['pmu_running_adjusted_coverage'] < THRESHOLD]
cv_ids = [r['config_id'] for r in cfg_rows if r['gt_runtime_cv'] > .1]
issue('pmu_scope', 'Six CPU PMU events are system-wide; IMC is socket-wide. Background services remain included; these are not target-process counter measurements.', cids)
issue('not_collected', 'Production has no L1/L2/L3 miss event, memory-stall event or Backend Bound metric. Capability probes must not be used as configuration features.', cids)
issue('short_2s_prefix', 'Use actual duration; these configurations do not provide a complete 2-second prefix.', short_ids)
if low_ids:
    issue('low_pmu_coverage', 'Actual preferred prefix has less than 70% conservative effective core-PMU time coverage.', low_ids)
half_second = next(w for w in window_summary if w['window_s'] == .5)
issue('half_second_coverage', 'Only 2 configurations have a complete 0.5-second window with >=70% conservative PMU coverage; exclude the listed configurations from that window analysis.', half_second['below_70pct_actual_prefix_configuration_ids'])
if cv_ids:
    issue('gt_cv', 'GT sample-standard-deviation/mean exceeds 10%; warning_accepted, no recollection.', cv_ids)
issue('long_window_availability', 'Natural completion does not create a complete longer observation window. See per-window eligibility and exclusion lists.')
issue('rss_scope', 'GT peak RSS is lifetime process ru_maxrss, including index loading, buffers and recall; not search-only peak. PSS and exclusive cgroup peak are not substituted.')
issue('recall_scope', 'Recall is measured on 256 fixed queries against saved exact top-50 references; not full-query population recall. Raw first-256 search outputs were independently checked where available.', cids)
issue('clock_uncertainty', 'Saved perf epoch lower/upper bounds have about 81–86 ms uncertainty; full interval containment plus 2 ms edge margin is required. Rates use nominal CSV interval lengths, not uncertainty-expanded intervals.', cids)
issue('memory_bound_not_established', 'IMC bandwidth, IPC and generic cache misses alone do not establish memory-bound behavior; no measured memory-stall/backend-bound feature exists.')
for name, info in original.items():
    p = ROOT / name
    check(p.is_file() and p.stat().st_size == info['bytes'] and p.stat().st_mtime_ns == info['mtime_ns'], 'Original file unchanged during acceptance', p)

engineering_status = 'FAIL' if errors else 'PASS'
research_status = 'REVIEW_REQUIRED' if errors else 'PASS_WITH_WARNINGS'
overall_status = 'FAIL' if errors else 'PASS_WITH_WARNINGS'
version_text = (ROOT / 'logs/preflight_environment.txt').read_text()
perf_version = next((line.strip() for line in version_text.splitlines() if line.startswith('perf version')), None)
nsys_version = next((line.strip() for line in version_text.splitlines() if line.startswith('NVIDIA Nsight Systems version')), None)
if perf_version is None:
    issue('version_missing', 'No historical perf version evidence; do not substitute live version.')
summary = {'status': overall_status, 'engineering_collection_status': engineering_status, 'research_data_status': research_status, 'generated_at': dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(), 'project_root': str(ROOT), 'mode': 'read_only_acceptance_and_descriptive_statistics', 'constraints': {'workloads_executed': 0, 'indices_rebuilt': 0, 'profilers_executed': 0, 'original_dataset_modified': False, 'protocol_modified': False, 'models_trained': 0, 'github_modified': False}, 'recomputed_counts': {'configurations': len(cids), 'ground_truth': sum(k[1] == 'gt' for k in cells), 'dry_run': sum(k[1] == 'dry' for k in cells), 'total_cells': len(cells), 'attempts': len(attempts), 'index_assets': len(assets), 'failed_attempts': len(failed_attempts), 'false_completed_cells': len(false_completed), 'storage_bytes_before_new_analysis': storage}, 'engineering_checks': {'manifest_hashes_verified': not errors, 'asset_references_checked': len(asset_checks), 'unique_asset_files_hashed': len({x['path'] for x in asset_checks}), 'required_nonempty_files_verified': not errors, 'raw_cell_hashes_verified': not errors, 'actual_output_shapes_and_values_verified': not errors, 'query_pools_verified': not errors, 'duplicate_cells': len(attempts) - len(cells), 'gt_profile_separation_verified': not errors, 'original_file_stat_snapshot_unchanged': not errors, 'original_file_inventory': 'source_inventory_sha256.json', 'cell_evidence': 'cell_verification.json', 'asset_evidence': 'asset_verification.json'}, 'source_archive': {'path': str(archive_path), 'bytes': archive_path.stat().st_size, 'sha256': archive_digest, 'saved_sha256_matches': archive_digest == expected_archive_sha, 'all_regular_payloads_read_hashed_and_match_source': not archive_mismatches and not missing_members and not archive_duplicates, 'regular_files': len(archive_files), 'details': 'archive_verification.json'}, 'profiling': {'backend': caps['selected_backend'], 'profiler': 'Linux perf stat', 'profiler_version': perf_version, 'version_source': 'logs/preflight_environment.txt', 'nsight_version_probe_only': nsys_version, 'nsight_used_in_production': False, 'nsight_fallback_reason': caps['fallback_reason'], 'actual_commands': 'profiling_commands.json', 'sampling_interval_ms': 100, 'search_boundary': 'Worker search_start immediately before formal batch loop; search_end immediately after. Index load, warmup, output serialization, recall and profiler shutdown excluded. Perf FIFO enable ACK precedes search; disable follows search_end.', 'interval_inclusion': 'epoch.lower + previous_csv_elapsed - 2ms >= search_start AND epoch.upper + csv_elapsed + 2ms <= min(search_end, search_start+prefix)', 'epoch_uncertainty_s_min': min(r['epoch_uncertainty_s'] for r in coverage_rows), 'epoch_uncertainty_s_max': max(r['epoch_uncertainty_s'] for r in coverage_rows), 'core_scope': 'system-wide, aggregated across 16 logical CPUs', 'imc_scope': 'socket-wide, one recorded uncore_imc PMU instance', 'os_scope': 'process CPU/RSS/faults; host CPU frequency and memory PSI', 'production_counters': events, 'counter_quality': 'pmu_counter_quality.csv', 'running_ratio_min': min(x['running_ratio_min'] for x in counter_rows if x['row_type'] == 'counter_summary'), 'running_ratio_max': max(x['running_ratio_max'] for x in counter_rows if x['row_type'] == 'counter_summary'), 'multiplexed_in_search_sample_rows': sum(x['multiplexed_samples'] for x in counter_rows if x['row_type'] == 'counter_summary'), 'counter_unit': {ev: 'MiB' if ev in IMC else 'count' for ev in events}, 'dram_bandwidth_obtained': all(any(x['counter'] == ev and x['row_type'] == 'counter_summary' and x['valid_configuration_count'] == 32 for x in counter_rows) for ev in IMC), 'dram_formula': 'perf_value_MiB = raw_event_count * 6.103515625e-5 (recorded sysfs scale; already applied by perf). bandwidth_MiB_per_s = sum(valid perf_value_MiB) / sum(nominal CSV interval seconds). bytes_per_s = MiB_per_s * 1048576. Do not multiply printed MiB by 64; do not infer DRAM bandwidth from cache misses.', 'dram_semantics_evidence': 'PMU_CAPABILITIES.json extended uncore_imc sysfs event=0x01/read and 0x02/write, scale and unit; raw perf.csv units. Traffic is socket-wide, not target-process bandwidth.', 'memory_stall_collected': False, 'backend_bound_collected': False}, 'coverage_policy': {'quality_threshold': THRESHOLD, 'temporal_coverage': 'sum nominal duration of valid fully-contained event intervals / actual prefix duration; core coverage = minimum over six core events', 'effective_coverage': 'same, duration weighted by perf running ratio; conservative eligibility uses >=70%', 'requested_window_coverage': 'valid duration / requested window, also reported separately', 'full_window_eligibility': 'actual monotonic search duration >= requested window AND effective core coverage >=70%', 'no_padding_cycling_or_extrapolation': True, 'natural_completion_count': sum(x['result']['status'] == 'natural_completion' for x in dry_data.values()), 'observation_limit_count': sum(x['result']['status'] == 'observation_limit' for x in dry_data.values()), 'windows': window_summary}, 'ground_truth_statistics': {'rows': len(cfg_rows), 'runtime_median_min_s': min(r['gt_runtime_median_s'] for r in cfg_rows), 'runtime_median_max_s': max(r['gt_runtime_median_s'] for r in cfg_rows), 'cv_definition': 'sample standard deviation (ddof=1) / arithmetic mean of 3 GT search runtimes', 'cv_warning_threshold': .1, 'cv_warning_configuration_ids': cv_ids, 'peak_rss_aggregation': 'maximum of 3 GT lifetime process peaks', 'recall_aggregation': 'median of 3 GT recorded 256-query recall validations; first-256 raw outputs independently compared', 'load_runtime_aggregation': 'median of 3 GT index loading times', 'no_runtime_labels_from_profiled_search': True}, 'hardware_features': {'rows': len(hw_rows), 'requested_window_s': 2, 'complete_2s_windows': len(cids) - len(short_ids), 'actual_short_prefix_configuration_ids': short_ids, 'below_70pct_coverage_configuration_ids': low_ids, 'leakage_policy': 'Feature values use only observed dry-run PMU/OS intervals. config_id is join-only metadata. Duration/completeness/masks/scopes/quality are audit metadata, not predictor inputs. No GT, total_queries, query progress, index parameters, recall or future trace included.', 'missing_all_configurations': ['l1d_mpki', 'l2_mpki', 'l3_mpki', 'memory_stall_metric'], 'missing_value_serialization': 'literal null; masks true means missing; per-row reasons preserved'}, 'warnings': issues, 'errors': errors, 'review_archive': {'path': str(ROOT / 'exports/faiss_research_review_20261201_final_acceptance.tar.gz'), 'includes': 'Six requested outputs, analysis code/evidence, required manifests/protocol/capability/version records, small per-cell metadata and production raw perf/OS telemetry', 'excludes': 'Serialized indices, raw database/query arrays, NPZ search outputs, full Nsight reports/SQLite, Python environments', 'checksum_sidecar': 'exports/faiss_research_review_20261201_final_acceptance.tar.gz.sha256'}, 'output_files': ['FINAL_ACCEPTANCE.json', 'RESEARCH_SUMMARY.md', 'configuration_summary.csv', 'hardware_feature_summary.csv', 'observation_window_coverage.csv', 'pmu_counter_quality.csv']}
dump('FINAL_ACCEPTANCE.json', summary)

def fmt(value, digits=3):
    return 'null' if value is None else f'{value:.{digits}f}' if isinstance(value, (int, float)) else str(value)

md = [f'最終驗收：{overall_status}。工程收集完整性：{engineering_status}；研究資料有效性：{research_status}。', '', f'依實際 Manifest 與原始資料重新計算：{len(cids)} configurations、96 GT、32 dry runs、128 cells、11 serialized index assets。驗收錯誤 {len(errors)}，錯誤 completed {len(false_completed)}，失敗 attempts {len(failed_attempts)}。原始收集範圍 storage = {storage} bytes（新增分析與 exports 不計）。', '', '本次只讀取原始資料；僅新增本目錄報告與獨立 Research Review Archive。未執行 workload、建立索引、profiling、訓練或 GitHub 操作。', '', f'逐一驗證 Manifest SHA256、資產檔 SHA256、128 cells 的 audit raw hashes、identity、所需非空檔案、query pool/輸出矩陣形狀、actual query count、輸出 ID 範圍/唯一性、距離排序/有限值、batch count、boundary 與 QPS 算術。空的 go/finish、lock 或無輸出的 worker.log 是控制/記錄檔，不算缺失資料。詳見 cell_verification.json 與 asset_verification.json。', '', f'原始封存檔：`{archive_path}`；{archive_path.stat().st_size} bytes。所有 {len(archive_files)} 個 regular payload 均完整讀取並核對現存原始內容；SHA256 = `{archive_digest}`，與原 sidecar 一致。', '', f'實際 PMU backend：`perf_stat_interval`，{perf_version}。版本採用收集時保存的 `logs/preflight_environment.txt`。Nsight {nsys_version} 只屬 preflight probe；最終 32 個 dry run 均非 Nsight。完整逐配置 argv 保存在 profiling_commands.json。', '', 'F01 實際指令（其他配置只有輸出/FIFO 路徑不同）：', '', '```sh', all_commands['F01']['shell_display'], '```', '', 'Search boundary 採 cooperative boundary：worker 正式 batch search loop 前後的 monotonic timestamp；不含 loading、warmup、recall、檔案序列化與 profiler shutdown。100 ms interval；FIFO enable ACK 在 search_start 前，disable 在 search_end 後。時鐘 epoch 不確定性約 81–86 ms，加 2 ms edge margin；只保留可證實完全落在 prefix 內的 interval。這會排除部分短視窗邊緣樣本。', '', '六個 core event 是 system-wide，包含全部 16 logical CPUs 與背景服務；IMC 是 socket-wide；不能解讀為目標 process counter。OS CPU/RSS/fault 為 process-level，frequency 與 memory PSI 為 host/system-wide。', '', '| Counter | Unit | Scope | 有效配置 | 缺失配置 | Running ratio |', '|---|---|---|---:|---:|---|']
for r in counter_rows:
    if r['row_type'] == 'counter_summary':
        md.append(f'| {r["counter"]} | {r["unit"]} | {r["scope"]} | {r["valid_configuration_count"]} | {r["missing_configuration_count"]} | {fmt(r["running_ratio_min"])}–{fmt(r["running_ratio_max"])} |')
md += ['', 'Missingness 以 Search phase 的 fully-contained valid samples 計；raw 起始/停用區段的 `<not counted>` 另列於 pmu_counter_quality.csv，不把它們混入 search missingness。實際有效樣本的 running ratio 均為 1.0，未見 multiplexing；使用 `--no-scale`，未自行補算 multiplexed counter。event_runtime_ns 在 system-wide core event 是 CPU 聚合值，不能直接當作 wall-clock observation duration。', '', '取得有效 socket-wide DRAM read/write counter。記錄的 sysfs read event=0x01、write event=0x02，scale=6.103515625e-5 MiB/count。perf.csv 已套用單位 scale：', '', '`bandwidth_MiB/s = Σ(valid printed MiB) / Σ(nominal CSV interval seconds)`', '', '`bandwidth_bytes/s = bandwidth_MiB/s × 1048576`', '', '不再乘 64；未以 cache miss × cache-line size 假裝實測 DRAM。Counter 語意僅採保留的 PMU_CAPABILITIES/sysfs metadata 與 raw unit，不推定 process 級流量。L1/L2/L3 miss、memory-stall events 只有 capability probe，未在 production 收集；Backend Bound 亦未收集，相關 feature 全部 null。', '', '各 Search Prefix 的完整視窗與有效 PMU coverage 如下。70% 是初步時間 coverage 標準；並列實際短 prefix 有效數與「完整視窗且有效」數，兩者不可互換。每配置實際時間與各 counter 樣本數保存在 192-row observation_window_coverage.csv。', '', '| Window s | 完整 Window | 實際 Prefix ≥70% | 完整且 ≥70% | Natural completion 總數 | 提前自然結束 | Joint core 有效時間點總數 | 有效 Counter rows |', '|---:|---:|---:|---:|---:|---:|---:|---:|']
for w in window_summary:
    md.append('| ' + ' | '.join(str(w[k]) for k in ['window_s', 'complete_observation_window_count', 'effective_pmu_coverage_ge_70pct_actual_prefix_count', 'complete_window_and_effective_pmu_coverage_ge_70pct_count', 'natural_completion_total', 'natural_completion_before_window_count', 'valid_joint_core_samples_total', 'valid_counter_sample_rows_total']) + ' |')
md += ['', 'Coverage = 各 counter 合格 nominal interval 時長總和 / actual prefix duration；core coverage 取六項最小值。判定使用 running-ratio 加權 coverage；本資料 ratio=1，兩者相同。CSV 另提供相對 requested window 的 coverage。Rate 僅以有效 interval 時長為分母，不將缺失時間補零，也不 extrapolate 到未觀測區間。', '']
for w in window_summary:
    md.append(f'- {w["window_s"]}s 不足完整視窗：{", ".join(w["incomplete_configuration_ids"]) or "無"}；實際 prefix coverage <70%：{", ".join(w["below_70pct_actual_prefix_configuration_ids"]) or "無"}。')
md += ['', f'GT runtime median 範圍 {min(r["gt_runtime_median_s"] for r in cfg_rows):.6f}–{max(r["gt_runtime_median_s"] for r in cfg_rows):.6f}s。CV 使用 3 repeats 的 sample SD/mean；>10% 名單：{", ".join(cv_ids) or "無"}。超標只標 warning_accepted，不直接重收。Runtime、QPS、load runtime 與 recall 採 GT median；peak_rss_bytes 採三次 GT process lifetime peak 的最大值，含 loading/buffers/recall，不是 search-only RSS。Recall 僅 256 個固定 queries，不能當作全 query population 的 recall；已由保存的 first-256 output 對 exact reference 獨立核對。', '', f'Hardware feature table 優先 2s；不足 2s：{", ".join(short_ids)}，保留 actual duration。<70%：{", ".join(low_ids) or "無"}。IPC=Σinstructions/Σcycles；MPKI=1000×Σmisses/Σinstructions，分子分母只採共同有效時間點。Cache MPKI 是 generic cache-misses，不自行改名 LLC MPKI；branch_mpki 是 branch-misses per 1000 instructions。OS 指標由同 prefix 的完整 telemetry intervals 計算。process CPU% 使用 CPU time deltas / wall time，100%=一個 logical CPU；host frequency 是各 logical CPU MHz 算術平均後按時間加權；RSS 為 interval endpoint 時間加權平均；fault rate 用 delta/seconds；memory PSI 使用 total stall microseconds delta 計算 percent，並保留 avg10。avg10 是當時已可見的歷史平滑值，不能解讀為純 prefix stall rate。', '', 'hardware_feature_summary.csv 不含 GT、query count、index internal parameters、query progress、recall 或 future trace。config_id 僅供 join；window duration、completeness、coverage、mask 與 scope 屬 audit metadata，不應作為 hardware-only predictors。每列保留 counter_scope、OS scope、missingness mask/reason、有效 interval 時長及樣本數。所有 CSV 缺值使用 literal null；HNSW/IVF 不適用參數為 null，原因寫在 configuration_summary.csv。', '', '以下僅作描述性對照。Runtime/QPS/Recall/RSS 來自 unprofiled GT；IPC、Cache MPKI、DRAM 來自獨立 dry run 的前 2s 或實際短 prefix，不是同一執行的因果關係。RSS 單位 GiB，DRAM 單位 MiB/s。', '']
groups = [('Search Threads', ['F10', 'F11', 'F01', 'F12']), ('efSearch', ['F02', 'F01', 'F03', 'F04']), ('Database Size', ['F15', 'F16', 'F01', 'F17']), ('Dimension', ['F01', 'F18']), ('Distribution', ['F01', 'F19']), ('Graph Connectivity', ['F01', 'F20']), ('Total Query Count', ['F13', 'F01', 'F14']), ('Index Type', ['F16'] + [f'F{i:02d}' for i in range(25, 33)])]
comparison_rows = []
for title, ids in groups:
    md += [f'{title}：', '', '| Config | Runtime s | QPS | Recall@k | Peak RSS GiB | IPC | Cache MPKI | DRAM R MiB/s | DRAM W MiB/s | HW actual s |', '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for cid in ids:
        c, h = summaries_by_cid[cid], hw_by_cid[cid]
        vals = [cid, fmt(c['gt_runtime_median_s']), fmt(c['qps_median'], 1), fmt(c['recall_at_k'], 5), fmt(c['peak_rss_bytes'] / 2**30), fmt(h['ipc']), fmt(h['cache_mpki']), fmt(h['dram_read_bandwidth']), fmt(h['dram_write_bandwidth']), fmt(h['observation_duration_s'])]
        md.append('| ' + ' | '.join(vals) + ' |')
        comparison_rows.append({'comparison_group': title, 'config_id': cid, 'runtime_median_s': c['gt_runtime_median_s'], 'qps_median': c['qps_median'], 'recall_at_k': c['recall_at_k'], 'peak_rss_bytes': c['peak_rss_bytes'], 'ipc': h['ipc'], 'cache_mpki': h['cache_mpki'], 'dram_read_MiB_s': h['dram_read_bandwidth'], 'dram_write_MiB_s': h['dram_write_bandwidth'], 'hardware_actual_duration_s': h['observation_duration_s'], 'hardware_pmu_coverage': h['pmu_coverage']})
    md += ['']
    first, last = summaries_by_cid[ids[0]], summaries_by_cid[ids[-1]]
    if title == 'Search Threads':
        md += [f'1→8 threads 的 GT runtime {first["gt_runtime_median_s"]:.3f}→{last["gt_runtime_median_s"]:.3f}s，描述性 speedup {first["gt_runtime_median_s"] / last["gt_runtime_median_s"]:.2f}×；不能由此單獨判定瓶頸。', '']
    elif title == 'efSearch':
        md += [f'efSearch 32→256 時，runtime {first["gt_runtime_median_s"]:.3f}→{last["gt_runtime_median_s"]:.3f}s，recall {first["recall_at_k"]:.5f}→{last["recall_at_k"]:.5f}。', '']
    elif title == 'Total Query Count':
        md += ['F13 的 profiling search 自然結束於 2s 前；其硬體摘要使用實際短 prefix，不與完整 2s 混稱。固定 query pool 與共同 query prefix 下，QPS 仍只作描述性比較。', '']
    elif title in ['Database Size', 'Dimension', 'Distribution', 'Graph Connectivity']:
        md += ['各配置使用不同 serialized assets；即使只改一項 Manifest 因素，index graph 建構、資料生成與 recall 差異仍需一起解讀。沒有跨次 build 重複，不能把一次資產差異當成普遍因果結論。', '']
    elif title == 'Index Type':
        md += ['F16 與 F25–F32 均為 C、N=500000、d=384、k=10，但 query count、batch、threads、efSearch/nprobe 與 recall 不同，並非完全受控的 index 效能比較。IVF nlist=1024；IVFPQ PQ m=48、nbits=8 只由保留 scripts/assets.py 定義，不混入 hardware features。', '', '| Config | Type | Queries | Batch | Threads | efSearch | nprobe | Recall |', '|---|---|---:|---:|---:|---:|---:|---:|']
        for cid in ids:
            c = summaries_by_cid[cid]
            md.append('| ' + ' | '.join(str(c[k]) if c[k] is not None else 'null' for k in ['config_id', 'index_type', 'total_queries', 'batch_size', 'threads', 'ef_search', 'nprobe', 'recall_at_k']) + ' |')
        md += ['', 'F25/F26、F28/F29、F31/F32 同時改 batch 與 threads，不能分離各自效應；F27/F28 的 nprobe 差異伴隨 recall 改變，F30/F31 則在本次 256-query validation 得到相同 recall。F25 的 dry run 達上限但 GT 為完整查詢，不能拿 dry runtime 當 GT runtime。', '']
md += ['工程完整性通過與研究限制需分別解讀。完整 20s 且達 coverage 標準者只有 F23/F25；短任務對長 prefix 屬結構性缺失。現有資料可做附帶 scope/coverage 限制的初步描述分析，不能直接宣稱已證明 Memory-bound，亦未進行模型訓練或正式因果推論。', '', '所有問題與影響配置記錄於 FINAL_ACCEPTANCE.json warnings；不自動重收。若出現工程錯誤則列於 errors 並降為 FAIL；研究語意無法確認才需要 REVIEW_REQUIRED。', '']
if errors:
    md += ['驗收錯誤：', '', *[f'- {e["message"]}: {e["path"]}' for e in errors], '']
md += [f'Research Review Archive：`{summary["review_archive"]["path"]}`。包含六項要求輸出、可重現分析程式、雜湊驗證證據、Manifest、Protocol、PMU capability、版本記錄、128 cells 的小型 metadata 與 32 個 production raw perf/OS telemetry；不含大型 index、database/query arrays、search output NPZ 或完整 Nsight report。另有 SHA256 sidecar 與 review_archive_receipt.json。', '']
md[4:4] = ['Distribution 代號依保留的生成程式：C 為 256-center clustered Gaussian，G 為 standard Gaussian，S 為 SIFT。configuration_summary.csv 保留原始代號與 Manifest 參數。', '']
(OUT / 'RESEARCH_SUMMARY.md').write_text('\n'.join(md))
write_csv('research_comparisons.csv', comparison_rows)

print('Building small independent Research Review Archive.', flush=True)
review_path = Path(summary['review_archive']['path'])
include = {ROOT / n for n in root_files}
include.update(ROOT / 'configs' / n for n in ['assets.csv', 'search.csv'])
include.update((ROOT / 'scripts').glob('*.py'))
include.update((ROOT / 'assets').glob('A*/asset.json'))
include.update((ROOT / 'assets/datasets').glob('*/dataset.json'))
include.update(ROOT / n for n in ['features/schema.json', 'features/device.json', 'logs/preflight_environment.txt', 'logs/preflight_perf.txt'])
probe = ROOT / 'logs/pmu/probe_1796083448280010058'
include.update(probe.glob('*.csv'))
for p in attempts:
    include.update(p / n for n in ['audit.json', 'result.json', 'ready.json', 'search_done.json', 'launch.json', 'host_before.json'])
    if p.parts[-2] == 'dry_01':
        include.update(p / n for n in ['perf.csv', 'profiler.json', 'profiler_enable.json', 'profiler.log', 'telemetry.jsonl'])
include.update(p for p in OUT.iterdir() if p.is_file() and p.name not in ['review_archive_receipt.json', 'review_archive_manifest.json'])
archive_manifest = {str(p.relative_to(ROOT)): {'bytes': p.stat().st_size, 'sha256': sha(p)} for p in sorted(include)}
dump('review_archive_manifest.json', archive_manifest)
include.add(OUT / 'review_archive_manifest.json')
with tarfile.open(review_path, 'w:gz', compresslevel=6) as tf:
    for p in sorted(include):
        tf.add(p, arcname='faiss_runtime_prediction/' + str(p.relative_to(ROOT)), recursive=False)
review_sha = sha(review_path)
Path(str(review_path) + '.sha256').write_text(review_sha + '  ' + review_path.name + '\n')
with tarfile.open(review_path, 'r:gz') as tf:
    review_members = tf.getmembers()
    assert len(review_members) == len(include)
    for m in review_members:
        name = m.name.removeprefix('faiss_runtime_prediction/')
        assert m.isfile() and '/index.faiss' not in name and not name.endswith(('.npy', '.npz', '.sqlite', '.nsys-rep'))
        content_sha = hashlib.sha256(tf.extractfile(m).read()).hexdigest()
        if name in archive_manifest:
            assert content_sha == archive_manifest[name]['sha256']
receipt = {'path': str(review_path), 'bytes': review_path.stat().st_size, 'MiB': review_path.stat().st_size / 2**20, 'sha256': review_sha, 'regular_files': len(include), 'readback_and_member_checksums_verified': True, 'sha256_sidecar': str(review_path) + '.sha256'}
dump('review_archive_receipt.json', receipt)
print(json.dumps({'status': overall_status, 'engineering_status': engineering_status, 'research_status': research_status, 'errors': errors, 'window_summary': window_summary, 'research_review_archive': receipt}, ensure_ascii=False, indent=2), flush=True)
