#!/usr/bin/env python3
"""Prepare and run a separate, unvalidated FAISS high-resolution pilot.
Uses the pinned public V1 portable collector and the original read-only assets.
No GitHub writes. Run as the RTX3090 operator; only perf uses sudo.
"""
import argparse, csv, hashlib, importlib.metadata, json, math, os, platform, shutil, statistics, subprocess, sys
from pathlib import Path

BASE = '9d036f67d9158d3256a399b68c4aca81cd8b86ab'
VERSION = 'pre6g-faiss-batch-pmu-v2-pilot-r1'
GROUPS = {'F01': [64,256,512,1024], 'F22': [1,64,256,1024], 'F28': [64,128,256], 'F30': [64,512,1024,2048]}
CORE = ['cycles','instructions','cache-references','cache-misses','branches','branch-misses']

def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for b in iter(lambda:f.read(8*1024*1024),b''): h.update(b)
    return h.hexdigest()
def read(p): return json.loads(Path(p).read_text())
def dump(p,x):
    p=Path(p); tmp=p.with_suffix(p.suffix+'.tmp'); tmp.write_text(json.dumps(x,indent=2,allow_nan=False)+'\n'); tmp.replace(p)
def rows(p):
    with Path(p).open() as f: return list(csv.DictReader(f))
def matrix(source):
    base={x['config_id']:x for x in source}; out=[]
    for parent,batches in GROUPS.items():
        for batch in batches:
            c=dict(base[parent]); c['config_id']='F01' if parent=='F01' and batch==64 else f'{parent}_B{batch:04d}'
            c['batch_size']=str(batch)
            # Keep each family's query count fixed. F30 100K gives >=48 full batches
            # even at B2048, using the original frozen 100K query pool.
            if parent=='F30': c['total_queries']='100000'
            out.append(c)
    assert len(out)==15 and len({x['config_id'] for x in out})==15
    return out

def change(path,old,new):
    s=path.read_text()
    if s.count(old)!=1: raise RuntimeError(f'Expected exactly one source anchor in {path.name}: {old[:90]!r}; refusing drift')
    path.write_text(s.replace(old,new,1))

def patch(w):
    s=w/'scripts'
    change(s/'common.py',"VERSION = 'pre6g-faiss-native-clean-v1'",f"VERSION = '{VERSION}'")
    p=s/'worker.py'
    change(p,"lat=np.empty(math.ceil(nq/batch),dtype='float64')","lat=np.empty(math.ceil(nq/batch),dtype='float64'); oracle=np.empty((math.ceil(nq/batch),4),dtype='int64')")
    change(p,"end=min(nq,off+batch); tick=time.perf_counter()\n        D,I=idx.search(q[off:end],k)\n        lat[batches]=(time.perf_counter()-tick)*1000\n        distances[off:end]=D; ids[off:end]=I; done=end; batches+=1", "end=min(nq,off+batch); tick=time.monotonic_ns()\n        D,I=idx.search(q[off:end],k)\n        api_end=time.monotonic_ns(); lat[batches]=(api_end-tick)/1e6\n        distances[off:end]=D; ids[off:end]=I; done=end\n        oracle[batches]=(tick,api_end,time.monotonic_ns(),end-off); batches+=1")
    change(p,"np.save(out/'batch_latency_ms.npy',lat[:batches]);", "np.save(out/'batch_latency_ms.npy',lat[:batches]); np.save(out/'batch_oracle_ns.npy',oracle[:batches]);")
    p=s/'pmu.py'
    change(p,"'-I','100'","'-I','1'")
    # Use a real-time bounded sleep target, not a fixed sample count that could
    # take far longer than 23 s with actual high-frequency read overhead.
    change(p,"'--interval-count','230']","'--','sleep','25']")
    old="""        self.control('disable')  # ack proves perf opened events and is ready
        time.sleep(.02)
        old={x['elapsed_from_perf_start_s'] for x in parse_perf(self.dest/'perf.csv')}
        anchor=self.control('disable')
        until=time.monotonic()+2
        while time.monotonic()<until:
            fresh=[x for x in parse_perf(self.dest/'perf.csv') if x['elapsed_from_perf_start_s'] not in old]
            if fresh: break
            time.sleep(.001)
        if not fresh: raise RuntimeError('Cannot calibrate perf monotonic epoch')
        received=time.monotonic_ns(); elapsed=int(fresh[0]['elapsed_from_perf_start_s']*1e9)
        self.epoch={'lower_ns':anchor['sent']['monotonic_ns']-elapsed,'upper_ns':received-elapsed,'source':'second disable control command and its immediate CSV interval; CLOCK_MONOTONIC verified against perf source'}"""
    new="""        self.control('disable')  # ack proves perf opened events and is ready
        # Conservative epoch bracket. Do not equate FIFO ACK with a specific CSV
        # interval at 1 ms: a periodic interval may have been printed beforehand.
        # Based on V1's verified perf elapsed CLOCK_MONOTONIC semantics.
        until=time.monotonic()+2; fresh=[]
        while time.monotonic()<until:
            fresh=parse_perf(self.dest/'perf.csv'); received=time.monotonic_ns()
            if fresh: break
            if self.proc.poll() is not None: raise RuntimeError('perf exited before clock calibration')
            time.sleep(.001)
        if not fresh: raise RuntimeError('Cannot bound perf monotonic epoch')
        latest=max(x['elapsed_from_perf_start_s'] for x in fresh)
        lower=self.launched['monotonic_ns']; upper=received-int(latest*1e9)
        if upper<lower: raise RuntimeError('Invalid perf epoch bracket; verify elapsed clock semantics')
        self.epoch={'lower_ns':lower,'upper_ns':upper,'source':'launch lower bound and observed CSV elapsed upper bound; conservative, not sub-ms synchronization'}"""
    change(p,old,new)
    change(p,"'interval-count termination after disable; shutdown excluded from search'","'bounded sleep termination after disable; shutdown excluded from search'")
    # Startup failure must not leak an active root profiler; sleep is bounded.
    p=s/'collector.py'
    change(p,"files=['result.json','search_output.npz','batch_latency_ms.npy','telemetry.jsonl'","files=['result.json','search_output.npz','batch_latency_ms.npy','batch_oracle_ns.npy','telemetry.jsonl'")
    change(p,"next_sample=0; start=time.monotonic(); guard=False","next_sample=0; start=time.monotonic(); guard=False; profiler_pids=set()")
    change(p,"now=time.monotonic()\n            if now>=next_sample:","now=time.monotonic()\n            if profiler is not None and hasattr(profiler,'proc') and now>=next_sample:\n                try:\n                    pp=psutil.Process(profiler.proc.pid); profiler_pids.add(pp.pid); profiler_pids.update(x.pid for x in pp.children(recursive=True))\n                except psutil.Error: pass\n            if now>=next_sample:")
    change(p,"busy={p['pid'] for p in r.get('audit_external_busy_processes',[])}","busy={p['pid'] for p in r.get('audit_external_busy_processes',[]) if p['pid'] not in profiler_pids}")
    change(p,"'background_contamination':contaminated,'pmu_coverage':coverage","'background_contamination':contaminated,'profiler_process_ids_excluded_from_external_gate':sorted(profiler_pids),'pmu_coverage':coverage")
    p=s/'discover_pmu.py'
    change(p,"'interval_ms':100,","'interval_ms':1,")
    change(p,"'-I','100'","'-I','1'")
    change(p,"'--interval-count','12'","'--interval-count','1200'")
    p=s/'summarize.py'
    change(p,"'status':'complete' if len(results)==128 and len(assets)==11 else 'partial'","'status':'complete' if len(results)==4*len(rows('search.csv')) else 'partial'")
    change(p,"'planned':{'configurations':32,'ground_truth':96,'dry_run':32,'total_cells':128,'index_assets':11}","'planned':{'configurations':len(rows('search.csv')),'ground_truth':3*len(rows('search.csv')),'dry_run':len(rows('search.csv')),'total_cells':4*len(rows('search.csv')),'index_assets':len({c['asset_id'] for c in rows('search.csv')})}")
    change(p,"'planned':11,'ready':len(assets)","'planned':len({c['asset_id'] for c in rows('search.csv')}),'ready':len(assets)")
    change(p,"'resume_command':'bash scripts/run_collection.sh',\n             'packaging_command':'.venv/collector/bin/python scripts/package.py',\n             'scp_command':'scp exports/faiss_native_clean_*.tar exports/faiss_native_clean_*.tar.sha256 USER@DESTINATION:/DESTINATION/'", "'resume_command':'Use faiss_v2_pilot.py run --stage full',\n             'packaging_command':'Use faiss_v2_pilot.py report; V1 package/accept tools not valid',\n             'scp_command':'Keep raw data offline; send pilot_report.json and collection summary for review'")

def prepare(a):
    repo=a.repo.resolve(); source=a.source.resolve(); w=a.workspace.resolve()
    if w.exists(): raise RuntimeError('Choose a NEW workspace; refusing overwrite')
    if subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()!=BASE: raise RuntimeError('Checkout pinned base '+BASE)
    if subprocess.check_output(['git','-C',str(repo),'status','--porcelain','--untracked-files=no'],text=True).strip(): raise RuntimeError('Tracked repository changes; use a clean pinned clone')
    manifest=read(repo/'manifests/offline_assets.json'); cs=matrix(rows(repo/'configs/search.csv'))
    needed={c['asset_id'] for c in cs}; verify={}
    for aid in needed:
        rel=f'assets/{aid}/asset.json'; m=manifest['files'][rel]; f=source/rel
        if not f.is_file() or sha(f)!=m['sha256']: raise RuntimeError('Frozen asset metadata mismatch: '+str(f))
        verify[rel]=m; asset=read(f)
        for item in [asset['index'],*asset['dataset']['files'].values()]:
            rel=item['path']; m=manifest['files'][rel]; verify[rel]=m
    for rel,m in sorted(verify.items()):
        f=source/rel
        if not f.is_file() or f.stat().st_size!=m['bytes'] or sha(f)!=m['sha256']: raise RuntimeError('Missing or changed frozen asset: '+str(f))
    w.mkdir(parents=True); shutil.copytree(repo/'toolkit/collector',w/'scripts',ignore=shutil.ignore_patterns('__pycache__'))
    for d in ['configs','logs','runs','features','analysis','exports']: (w/d).mkdir()
    # Read-only-by-design link: portable asset verifier and worker only read it.
    (w/'assets').symlink_to(source/'assets',target_is_directory=True)
    for rel in ['configs/assets.csv','environment.lock','features/schema.json']: shutil.copy2(repo/rel,w/rel)
    shutil.copy2(repo/'manifests/offline_assets.json',w/'offline_assets.json')
    with (w/'configs/search.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(cs[0]),lineterminator='\n'); writer.writeheader(); writer.writerows(cs)
    protocol=read(repo/'PROTOCOL.json'); protocol.update(protocol_version=VERSION,configuration_manifest_sha256=sha(w/'configs/search.csv'),pmu_interval_ms=1,planned_configurations=15,oracle_columns=['batch_start_monotonic_ns','api_end_monotonic_ns','accumulation_end_monotonic_ns','query_count'],clock_policy='conservative perf launch/observed elapsed bracket; validate actual interval; no sub-ms alignment claim',base_commit=BASE)
    dump(w/'PROTOCOL.json',protocol); patch(w)
    for p in (w/'scripts').glob('*.py'): compile(p.read_text(),str(p),'exec')
    files={str(p.relative_to(w)):sha(p) for p in [*sorted((w/'scripts').glob('*.py')),w/'PROTOCOL.json',w/'configs/assets.csv',w/'configs/search.csv',w/'environment.lock',w/'offline_assets.json']}
    dump(w/'node_contract.json',{'version':VERSION,'base_commit':BASE,'source_asset_root':str(source),'node_label':'rtx3090','machine':platform.machine(),'machine_id_sha256':sha('/etc/machine-id'),'source_sha256':files,'selected_asset_files':verify,'pilot_script_sha256':sha(__file__)})
    print(f'PREPARED {w}: 15 configs / 45 GT / 15 dry. No workload executed.')

def guard(w):
    c=read(w/'node_contract.json')
    if c['version']!=VERSION or c['machine_id_sha256']!=sha('/etc/machine-id') or c['pilot_script_sha256']!=sha(__file__): raise RuntimeError('Workspace identity changed')
    if (w/'assets').resolve()!=Path(c['source_asset_root'],'assets').resolve(): raise RuntimeError('Asset root changed')
    for rel,digest in c['source_sha256'].items():
        if sha(w/rel)!=digest: raise RuntimeError('Source or manifest drift: '+rel)
    for line in (w/'environment.lock').read_text().splitlines():
        if not line: continue
        name,version=line.split('==')
        if importlib.metadata.version(name)!=version: raise RuntimeError('Dependency mismatch: '+name+'; use the original V1 environment')
    return c

def accepted(w,cid,mode,rep):
    for p in sorted((w/'runs'/cid/f'{mode}_{rep:02d}').glob('attempt_*'),reverse=True):
        try:
            a=read(p/'audit.json'); r=read(p/'result.json')
            if a['accepted'] and r['search_correctness'] and r['protocol_version']==VERSION and all(sha(p/k)==v for k,v in a['raw_sha256'].items()): return p,r
        except (OSError,ValueError,KeyError): pass
    return None,None

def percentile(x,q):
    if not x:return None
    x=sorted(x); i=(len(x)-1)*q; l=int(i); return x[l]+(x[min(l+1,len(x)-1)]-x[l])*(i-l)

def report(w):
    import numpy as np
    out=[]
    for c in rows(w/'configs/search.csv'):
        cid=c['config_id']; gt=[accepted(w,cid,'gt',i)[1] for i in (1,2,3)]; p,r=accepted(w,cid,'dry',1)
        g=[x['search_runtime_s'] for x in gt if x]; med=statistics.median(g) if g else None
        row={'id':cid,'asset':c['asset_id'],'batch':int(c['batch_size']),'queries':int(c['total_queries']),'gt_completed':len(g),'dry_completed':bool(r),'gt_runtime_median_s':med,'gt_cv':statistics.stdev(g)/statistics.mean(g) if len(g)==3 else None,'gt_qps_median':statistics.median(x['qps'] for x in gt if x) if g else None,'warnings':[]}
        if r:
            samples=read(p/'pmu_samples.json'); profile=read(p/'profiler.json'); epoch=profile['epoch_bounds']; start=r['search_start']['monotonic_ns']; end=r['search_end']['monotonic_ns']; duration=(end-start)/1e9
            ts=sorted({s['elapsed_from_perf_start_s'] for s in samples}); prev={t:(ts[i-1] if i else 0) for i,t in enumerate(ts)}
            selected=[s for s in samples if start<=s['interval_start_monotonic_lower_ns'] and s['interval_end_monotonic_upper_ns']<=end and not s['missing'] and s['event'] in CORE]
            times={}; coverage={e:0. for e in CORE}
            for s in selected:
                t=s['elapsed_from_perf_start_s']; e=s['event']; ratio=s.get('running_ratio')
                if ratio is not None and ratio>0:
                    times.setdefault(t,set()).add(e); coverage[e]+=(t-prev[t])*ratio/duration
            joint=sorted(t for t,v in times.items() if set(CORE)<=v)
            dts=[1000*(b-a) for a,b in zip(joint,joint[1:])]; p50=percentile(dts,.5); p95=percentile(dts,.95)
            oracle=np.load(p/'batch_oracle_ns.npy',allow_pickle=False); # [start, api_end, accumulation_end, queries]
            periods=np.diff(oracle[:,0])/1e6; period=float(np.median(periods)) if len(periods) else None
            row.update(dry_runtime_s=r['search_runtime_s'],natural_completion=r['status']=='natural_completion',observed_batches=len(oracle),full_sized_batches=int(np.sum(oracle[:,3]==int(c['batch_size']))),actual_interval_p50_ms=p50,actual_interval_p95_ms=p95,effective_core_coverage=min(coverage.values()),coverage_by_event=coverage,clock_epoch_uncertainty_ms=(epoch['upper_ns']-epoch['lower_ns'])/1e6,oracle_batch_period_p50_ms=period,nominal_samples_per_batch=period/p50 if period and p50 and p50>0 else None,profile_overhead_pct=100*(r['search_runtime_s']/med-1) if med and r['status']=='natural_completion' else None,recall_at_k=r['recall_at_k'],dry_path=str(p.relative_to(w)))
            if row['effective_core_coverage']<.7: row['warnings'].append('effective_core_coverage_below_70pct')
            if p50 is None or p50>2 or p95 is None or p95>5: row['warnings'].append('actual_interval_gate_failed')
            if row['clock_epoch_uncertainty_ms']>2: row['warnings'].append('absolute_batch_alignment_not_established')
            if row['full_sized_batches']<30: row['warnings'].append('fewer_than_30_complete_full_batches')
            if row['nominal_samples_per_batch'] is None or row['nominal_samples_per_batch']<20: row['warnings'].append('fewer_than_20_estimated_samples_per_batch')
            if row['profile_overhead_pct'] is not None and row['profile_overhead_pct']>10: row['warnings'].append('overhead_above_10pct')
        if row['gt_cv'] is not None and row['gt_cv']>.1:row['warnings'].append('gt_cv_above_10pct')
        out.append(row)
    gate=out[0]; gate_ok=gate['gt_completed']==3 and gate['dry_completed'] and not any(x in gate['warnings'] for x in ('effective_core_coverage_below_70pct','actual_interval_gate_failed'))
    count=sum(x['gt_completed']+int(x['dry_completed']) for x in out)
    data={'protocol':VERSION,'planned_cells':60,'accepted_cells':count,'engineering_complete':count==60,'f01_sampling_gate':'PASS' if gate_ok else 'FAIL_OR_PENDING','research_status':'REVIEW_REQUIRED','note':'No periodicity or prediction accuracy established. Oracle and PMU clock alignment are separate; effective coverage includes conservative phase bounds. F22 SIFT uses only original 10K queries; F30 uses original 100K pool. System-wide core / socket-wide IMC.','configurations':out}
    dump(w/'pilot_report.json',data)
    # Small review artifact; no raw paths from outside the workspace.
    print(json.dumps({k:v for k,v in data.items() if k!='configurations'},indent=2)); print(json.dumps(gate,indent=2))
    return data

def run(a):
    w=a.workspace.resolve(); guard(w)
    subprocess.run(['sudo','-n','-v'],check=True)
    if not (w/'PMU_CAPABILITIES.json').exists(): subprocess.run([sys.executable,str(w/'scripts/discover_pmu.py')],check=True)
    caps=read(w/'PMU_CAPABILITIES.json')
    if caps.get('selected_backend')!='perf_stat_interval' or caps.get('interval_ms')!=1: raise RuntimeError('1 ms perf discovery did not pass; inspect logs')
    subprocess.run([sys.executable,str(w/'scripts/collector.py'),'--only','F01'],check=True)
    d=report(w)
    if d['f01_sampling_gate']!='PASS': raise RuntimeError('F01 actual sampling/coverage gate failed; review pilot_report.json before collecting remaining cells')
    if a.stage=='full':
        subprocess.run([sys.executable,str(w/'scripts/collector.py')],check=True)
        d=report(w)
        if not d['engineering_complete']: raise RuntimeError('Pilot incomplete; inspect report')

def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='cmd',required=True)
    q=sub.add_parser('plan');q.add_argument('--repo',type=Path,required=True)
    q=sub.add_parser('prepare');q.add_argument('--repo',type=Path,required=True);q.add_argument('--source',type=Path,required=True);q.add_argument('--workspace',type=Path,required=True)
    q=sub.add_parser('run');q.add_argument('--workspace',type=Path,required=True);q.add_argument('--stage',choices=['gate','full'],default='gate')
    q=sub.add_parser('report');q.add_argument('--workspace',type=Path,required=True)
    a=p.parse_args()
    if a.cmd=='plan': print(json.dumps(matrix(rows(a.repo/'configs/search.csv')),indent=2));return
    if os.geteuid()==0: raise RuntimeError('Run as an unprivileged operator, not root')
    if a.cmd=='prepare':prepare(a)
    elif a.cmd=='run':run(a)
    else:guard(a.workspace.resolve());report(a.workspace.resolve())
if __name__=='__main__':main()
