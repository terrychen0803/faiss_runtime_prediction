#!/usr/bin/env python3
"""V4 N-scaling collector. Linux RTX3090, existing verified V2/V3 environment.
Run unprivileged; only perf uses sudo. No mutation of V2/V3 source or data.
"""
import argparse, csv, fcntl, hashlib, json, math, os, random, runpy, shutil
import statistics, subprocess, sys, threading, time, traceback
from contextlib import ExitStack
from pathlib import Path

VERSION = "pre6g-faiss-v4-nscaling-r1"
PARENTS = ["F01_B0256", "F28_B0256", "F30_B0512", "F22_B0256"]
LEVELS = [10, 30, 60, 120]
MODES = ["gt", "perf_imc"]
IMC = ["uncore_imc/data_reads/", "uncore_imc/data_writes/"]
SEED = 20261218

def read(p): return json.loads(Path(p).read_text())
def dump(p, x):
    p = Path(p); t = p.with_name(p.name+".tmp")
    t.write_text(json.dumps(x, indent=2, default=str, allow_nan=False)+"\n")
    t.replace(p)
def sha(p):
    h = hashlib.sha256()
    with Path(p).open("rb") as f:
        for b in iter(lambda: f.read(8*1024*1024), b""): h.update(b)
    return h.hexdigest()
def stamp():
    return {"monotonic_ns":time.monotonic_ns(), "realtime_ns":time.time_ns()}
def rows(p):
    with Path(p).open() as f: return list(csv.DictReader(f))
def write_csv(p, rr):
    with Path(p).open("w", newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rr[0]),lineterminator="\n");w.writeheader();w.writerows(rr)
def change(p, old, new):
    s=p.read_text()
    if s.count(old)!=1: raise RuntimeError(f"Unexpected frozen source {p}: {old[:100]!r}")
    p.write_text(s.replace(old,new,1))

def patch(w):
    d=w/'scripts'
    change(d/'common.py', "VERSION = 'pre6g-faiss-batch-pmu-v2-pilot-r1'", f"VERSION = '{VERSION}'")
    p=d/'worker.py'
    change(p, "if len(q)<nq or idx.ntotal", "if len(q)<256 or idx.ntotal")
    change(p, "deadline=t0+20 if mode=='dry' else float('inf')", "deadline=float('inf')")
    change(p, "D,I=idx.search(q[off:end],k)", """pos=off%len(q); size=end-off
        if pos+size<=len(q):
            qb=q[pos:pos+size]
        else:
            qb=np.concatenate((q[pos:],q[:size-(len(q)-pos)]),axis=0)
        D,I=idx.search(qb,k)""")
    # Keep the original search loop, output accumulation and oracle. Validate
    # one output batch at a time outside the timed region to bound memory.
    change(p, "correctness=valid(distances[:done],ids[:done]) and valid(RD,RI)", """correctness=all(valid(distances[i:min(i+batch,done)],ids[i:min(i+batch,done)]) for i in range(0,done,batch)) and valid(RD,RI)""")
    p=d/'pmu.py'
    change(p, "'--','sleep','25']", """'--','timeout','600','sh','-c','exec 3< "$1"; : > "$2"; IFS= read -r line <&3','sh',str(self.dest/'perf.finish'),str(self.dest/'perf.target_ready')]""")
    change(p, "self.log=(self.dest/'profiler.log').open('w')", """self.finish=self.dest/'perf.finish'
        os.mkfifo(self.finish,0o600); self.ff=os.open(self.finish,os.O_RDWR|os.O_NONBLOCK)
        self.log=(self.dest/'profiler.log').open('w')""")
    change(p, "self.stopped={'method':'bounded sleep termination after disable; shutdown excluded from search'}", """self.stopped={'method':'FIFO target release after disable; bounded 600s fallback; shutdown excluded from search'}
        os.write(self.ff,b'finish\\n')""")
    change(p, "self.proc.wait(timeout=30); self.log.close(); os.close(self.cf); os.close(self.af)", "self.proc.wait(timeout=30); self.log.close(); os.close(self.cf); os.close(self.af); os.close(self.ff); self.ff=None")
    # No 25-second artificial wait after each run.

def input_contract(v2,v3,v2_script,v3_script):
    c=runpy.run_path(str(v2_script))['guard'](v2)
    c3=read(v3/'V3_CONTRACT.json')
    if c3['wrapper_sha256']!=sha(v3_script) or c3['v2_contract_sha256']!=sha(v2/'node_contract.json'):
        raise RuntimeError("V3 source/contract mismatch")
    return c

def build_plan(v2,v3):
    configs={r['config_id']:r for r in rows(v2/'configs/search.csv')}
    rr=read(v3/'V3_REPORT.json')
    plan=[]; cs=[]; baseline=[]
    for parent in PARENTS:
        rs=[r for r in rr if r['config']==parent and r['mode']=='gt' and r['accepted']]
        if len(rs)!=3 or any(not r['natural_completion'] for r in rs): raise RuntimeError("Missing unique V3 GT: "+parent)
        if len({r['repeat'] for r in rs})!=3: raise RuntimeError("Duplicate V3 GT")
        b=configs[parent]; bsize=int(b['batch_size']); n0=int(b['total_queries'])
        gt=statistics.median(r['runtime_s'] for r in rs); qps=n0/gt
        baseline.append(dict(config=parent,N=n0,gt_median_s=gt,qps=qps,source="V3 historical baseline; not pooled with V4 repeats"))
        for target in LEVELS:
            n=max(bsize,int(round(target*qps/bsize))*bsize)
            if n<=n0: raise RuntimeError("New N not greater than V3 N")
            cid=f"{parent}_T{target:03d}"
            c=dict(b,config_id=cid,total_queries=str(n))
            cs.append(c)
            for mode in MODES:
                for rep in (1,2,3):
                    plan.append(dict(config=cid,parent=parent,target_s=target,N=n,batch=bsize,mode=mode,repeat=rep))
    random.Random(SEED).shuffle(plan)
    return cs,plan,baseline

def prepare(a):
    w=a.out; v2=a.v2; v3=a.v3
    if w.exists(): raise RuntimeError("Output exists; use run/report, or a new path")
    if w.is_relative_to(v2) or w.is_relative_to(v3): raise RuntimeError("Separate workspace required")
    c=input_contract(v2,v3,a.v2_script,a.v3_script)
    cs,plan,base=build_plan(v2,v3)
    w.mkdir(); (w/'runs').mkdir(); (w/'configs').mkdir(); (w/'scripts').mkdir()
    for f in ['common.py','worker.py','pmu.py','telemetry.py']: shutil.copy2(v2/'scripts'/f,w/'scripts'/f)
    for f in ['environment.lock','offline_assets.json']: shutil.copy2(v2/f,w/f)
    shutil.copy2(v2/'configs/assets.csv',w/'configs/assets.csv')
    (w/'assets').symlink_to((v2/'assets').resolve(),target_is_directory=True)
    write_csv(w/'configs/search.csv',cs); write_csv(w/'schedule.csv',plan)
    dump(w/'V3_BASELINE.json',base)
    p=read(v2/'PROTOCOL.json')
    p.update(protocol_version=VERSION, configuration_manifest_sha256=sha(w/'configs/search.csv'),
             planned_configurations=len(cs),ground_truth_repeats=3,dry_run_repeats=3,
             maximum_observation_s=None, pmu_interval_ms=1,
             query_pool="cyclic frozen V2 pool; batch size preserved across wrap; natural completion",
             runtime_label="formal search loop incl. in-memory output accumulation and cyclic query selection; excludes loading, warmup, serialization and profiler setup",
             telemetry_policy="1Hz /proc/stat + worker CPU ticks, in memory during search; audit only")
    dump(w/'PROTOCOL.json',p); patch(w)
    for f in (w/'scripts').glob('*.py'): compile(f.read_text(),str(f),'exec')
    tracked=[*sorted((w/'scripts').glob('*.py')),w/'PROTOCOL.json',w/'configs/search.csv',w/'configs/assets.csv',w/'schedule.csv',w/'V3_BASELINE.json',w/'environment.lock',w/'offline_assets.json']
    contract=dict(version=VERSION,wrapper_sha256=sha(__file__),v2_workspace=str(v2),v3_workspace=str(v3),
                  v2_contract_sha256=sha(v2/'node_contract.json'),v3_contract_sha256=sha(v3/'V3_CONTRACT.json'),
                  v3_report_sha256=sha(v3/'V3_REPORT.json'),v2_script_sha256=sha(a.v2_script),v3_script_sha256=sha(a.v3_script),
                  asset_root=str((v2/'assets').resolve()),machine_id_sha256=sha('/etc/machine-id'),
                  source_sha256={str(f.relative_to(w)):sha(f) for f in tracked},pilot="F30_B0512 at 30 and 120 seconds, gt+perf_imc rep1; formal reuses these four",
                  planned_runs=len(plan),seed=SEED)
    dump(w/'node_contract.json',contract)
    print("Prepared",w,"planned",len(plan))
    for b in base: print(b)
    for c in cs: print(c['config_id'],c['total_queries'])
    print("Estimated raw output arrays GB:",round(sum(int(x['N'])*120 for x in plan)/1e9,2))

def guard(a):
    w=a.out; c=read(w/'node_contract.json')
    if c['version']!=VERSION or c['wrapper_sha256']!=sha(__file__) or c['machine_id_sha256']!=sha('/etc/machine-id'):
        raise RuntimeError("V4 wrapper/machine identity changed")
    input_contract(a.v2,a.v3,a.v2_script,a.v3_script)
    for k,p in [('v2_contract_sha256',a.v2/'node_contract.json'),('v3_contract_sha256',a.v3/'V3_CONTRACT.json'),
                ('v3_report_sha256',a.v3/'V3_REPORT.json'),('v2_script_sha256',a.v2_script),('v3_script_sha256',a.v3_script)]:
        if c[k]!=sha(p): raise RuntimeError("Source drift: "+k)
    if str((w/'assets').resolve())!=c['asset_root']: raise RuntimeError("Asset root changed")
    for f,h in c['source_sha256'].items():
        if sha(w/f)!=h: raise RuntimeError("V4 source drift: "+f)
    sys.path.insert(0,str(w/'scripts'))
    return c

def host_point(pid):
    x=stamp()
    x['cpu_stat']=[int(v) for v in Path('/proc/stat').read_text().splitlines()[0].split()[1:]]
    try:
        p=Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()
        x['worker_cpu_ticks']=int(p[11])+int(p[12])
    except (OSError,ValueError,IndexError): x['worker_cpu_ticks']=None
    x['clock_ticks_per_second']=os.sysconf('SC_CLK_TCK')
    return x

class Monitor:
    def __init__(self,pid): self.pid=pid; self.points=[]; self.event=threading.Event(); self.thread=None
    def start(self):
        self.points.append(host_point(self.pid))
        def tick():
            while not self.event.wait(1): self.points.append(host_point(self.pid))
        self.thread=threading.Thread(target=tick,daemon=True);self.thread.start()
    def stop(self):
        self.event.set()
        if self.thread:self.thread.join()
        self.points.append(host_point(self.pid))

def valid_attempt(base):
    for p in sorted(base.glob("attempt_*"),reverse=True):
        f=p/'V4_AUDIT.json'
        if not f.exists():continue
        x=read(f)
        if x.get('accepted'):
            if not all((p/k).is_file() and sha(p/k)==v for k,v in x['raw_sha256'].items()):
                raise RuntimeError("Accepted run corrupted: "+str(p))
            return p
    return None

def background_summary(points,result):
    values=[]
    lo=result['search_start']['monotonic_ns'];hi=result['search_end']['monotonic_ns']
    for a,b in zip(points,points[1:]):
        t0=a['monotonic_ns'];t1=b['monotonic_ns']
        if t0<lo or t1>hi or t1<=t0:continue
        if a['worker_cpu_ticks'] is None or b['worker_cpu_ticks'] is None:continue
        # /proc/stat guest counters are already included in user/nice.
        d=[y-x for x,y in zip(a['cpu_stat'][:8],b['cpu_stat'][:8])]
        if len(d)<8 or min(d)<0:continue
        busy=sum(d)-d[3]-d[4]
        worker=b['worker_cpu_ticks']-a['worker_cpu_ticks']
        scale=(t1-t0)/1e9*a['clock_ticks_per_second']
        if scale>0 and worker>=0:values.append((busy-worker)/scale)
    return dict(whole_intervals=len(values),median_residual_busy_cores=statistics.median(values) if values else None,
                max_residual_busy_cores=max(values) if values else None,
                residual_over_2_cores=sum(v>2 for v in values),
                note="Residual includes profiler, monitor and all other host activity; not exact attribution; audit only.")

def conservative_coverage(path,epoch,r):
    from pmu import parse_perf
    rr=parse_perf(path); ts=sorted({x['elapsed_from_perf_start_s'] for x in rr})
    prev={t:ts[i-1] if i else 0 for i,t in enumerate(ts)}
    lo=r['search_start']['monotonic_ns'];hi=r['search_end']['monotonic_ns'];dur=(hi-lo)/1e9
    counts={e:0.0 for e in IMC};seen=set()
    for x in rr:
        t=x['elapsed_from_perf_start_s'];e=x['event']
        if e not in counts or (e,t) in seen or x['missing'] or not x.get('running_ratio'):continue
        if epoch['lower_ns']+int(prev[t]*1e9)-2_000_000>=lo and epoch['upper_ns']+int(t*1e9)+2_000_000<=hi:
            counts[e]+=max(0,t-prev[t]);seen.add((e,t))
    return {e:min(1.0,v/dur) if dur>0 else 0.0 for e,v in counts.items()}

def pool_rounds(oracle,pool,n):
    import numpy as np
    ends=np.cumsum(oracle[:,3]); out=[]
    for startq in range(0,n,pool):
        endq=min(n,startq+pool)
        i=int(np.searchsorted(ends,startq,side='right'))
        j=int(np.searchsorted(ends,endq,side='left'))
        out.append(dict(round=startq//pool+1,query_start=startq,query_end=endq,
            first_batch_start_ns=int(oracle[i,0]),last_batch_end_ns=int(oracle[j,2]),
            first_batch=i,last_batch=j,start_crosses_batch=bool(i>0 and ends[i-1]!=startq),
            end_crosses_batch=bool(ends[j]!=endq),boundary_note="batch brackets; shared crossing batch may overlap adjacent rounds"))
    return out

def collect(a,s,lib):
    from common import THREAD_ENV,config
    from telemetry import clean_host
    from pmu import Perf
    import psutil, numpy as np
    w=a.out; cid=s['config']; mode=s['mode']; rep=int(s['repeat']); n=int(s['N'])
    base=w/'runs'/cid/mode/f'rep_{rep:02d}';base.mkdir(parents=True,exist_ok=True)
    prev=valid_attempt(base)
    if prev: print("REUSE",prev,flush=True);return
    run=base/f'attempt_{time.time_ns()}';run.mkdir()
    host_history=[]
    for i in range(25):
        h=clean_host();host_history.append(h);dump(run/'host_before.json',h);dump(run/'host_wait.json',host_history)
        if h['clean']:break
        if i<24:time.sleep(5)
    if not h['clean']:raise RuntimeError("Host not clean; no services stopped: "+str(run))
    if mode=='perf_imc':subprocess.run(['sudo','-n','-v'],check=True)
    proc=prof=monitor=watch=None
    try:
        watch=lib['FileWatch'](run)
        with (run/'worker.log').open('w') as log:
            proc=subprocess.Popen([sys.executable,str(w/'scripts/worker.py'),cid,'gt' if mode=='gt' else 'dry',str(run)],env={**os.environ,**THREAD_ENV},stdout=log,stderr=log)
            watch.wait(run/'ready.json',proc,600)
            ready=read(run/'ready.json'); v=psutil.virtual_memory()
            reserve=max(12*1024**3,int(.2*v.total)); output_bytes=n*int(config(cid)['top_k'])*12
            dump(run/'memory_before_search.json',dict(available_bytes=v.available,reserve_bytes=reserve,estimated_output_bytes=output_bytes,timestamp=stamp()))
            if v.available<reserve+output_bytes:raise RuntimeError("Insufficient memory reserve including output")
            if shutil.disk_usage(w).free<2*output_bytes+2*1024**3:raise RuntimeError("Insufficient disk reserve")
            if mode=='perf_imc':
                prof=Perf(run,IMC);prof.start()
                deadline=time.monotonic()+10
                while not (run/'perf.target_ready').exists():
                    if prof.proc.poll() is not None or time.monotonic()>deadline:raise RuntimeError("perf target readiness timeout")
                    time.sleep(.02)
                prof.enable()
            monitor=Monitor(proc.pid);monitor.start()
            (run/'go').touch(); watch.wait(run/'search_done.json',proc,420)
            monitor.stop()
            dump(run/'host_during_search.json',dict(scope="aggregate host and worker CPU ticks; residual includes profiler and system services; not model features",samples=monitor.points))
            dump(run/'host_after_immediate.json',monitor.points[-1])
            profile=None
            if prof: profile=prof.stop();dump(run/'profiler.json',profile);prof=None
            (run/'finish').touch();proc.wait(timeout=300)
            if proc.returncode:raise RuntimeError("Worker exit "+str(proc.returncode))
        r=read(run/'result.json')
        dump(run/'host_after.json',clean_host())
        bg=background_summary(monitor.points,r);dump(run/'background_summary.json',bg)
        oracle=np.load(run/'batch_oracle_ns.npy',allow_pickle=False)
        pool=int(ready['resident_query_pool_shape'][0])
        if oracle.ndim!=2 or oracle.shape[1]!=4 or int(oracle[:,3].sum())!=n:raise RuntimeError("Oracle count mismatch")
        dump(run/'query_pool_rounds.json',dict(pool_size=pool,N=n,policy="cyclic original ordered query pool",rounds=pool_rounds(oracle,pool,n)))
        complete=r['status']=='natural_completion' and r['queries_completed']==n and r['search_correctness']
        quality=None; raw_ok=True; warnings=[]
        if mode=='perf_imc':
            quality=lib['inspect_perf'](run/'perf.csv',profile['epoch_bounds'],r)
            coverage=conservative_coverage(run/'perf.csv',profile['epoch_bounds'],r)
            for e in IMC:quality.setdefault(e,{})['temporal_coverage']=coverage[e]
            dump(run/'pmu_quality.json',quality)
            raw_ok=profile['exit_code']==0 and all(quality.get(e,{}).get('valid_rows',0)>0 for e in IMC)
            for e in IMC:
                q=quality.get(e,{}); gap=q.get('end_gap',{})
                if (gap.get('p50_ms') or 999)>1.5 or (gap.get('p95_ms') or 999)>2: warnings.append("cadence:"+e)
                if (q.get('min_running_ratio') or 0)<.95: warnings.append("running_ratio:"+e)
                if coverage[e]<.95: warnings.append("coverage:"+e)
        if bg['residual_over_2_cores']:warnings.append('background_residual_over_2_cores')
        files=['background_summary.json','result.json','ready.json','search_done.json','batch_oracle_ns.npy','batch_latency_ms.npy','search_output.npz','host_before.json','host_wait.json','host_during_search.json','host_after_immediate.json','host_after.json','query_pool_rounds.json','memory_before_search.json']
        if mode=='perf_imc':files+=['profiler.json','pmu_quality.json','perf.csv']
        audit=dict(version=VERSION,config=cid,parent=s['parent'],mode=mode,repeat=rep,N=n,target_s=int(s['target_s']),
                   accepted=bool(complete and raw_ok),warnings=warnings,raw_sha256={f:sha(run/f) for f in files},
                   note="Engineering acceptance; cadence, drift and background effects require review; no prediction claim.")
        dump(run/'V4_AUDIT.json',audit)
        print(cid,mode,rep,"runtime",r['search_runtime_s'],"qps",r['qps'],"accepted",audit['accepted'],"warnings",warnings,flush=True)
        if not audit['accepted']:raise RuntimeError("Cell needs review: "+str(run))
    except BaseException as e:
        dump(run/'V4_FAILURE.json',dict(error=str(e),traceback=traceback.format_exc()));raise
    finally:
        if monitor and monitor.thread and monitor.thread.is_alive():monitor.stop()
        if proc and proc.poll() is None:
            proc.terminate()
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
        if prof:
            # Release root perf target even if startup/disable failed.
            try:
                if getattr(prof,'ff',None) is not None:os.write(prof.ff,b'finish\n')
            except OSError:pass
            try:
                if getattr(prof,'proc',None):prof.proc.wait(timeout=15)
            except Exception:pass
            for attr in ('cf','af','ff'):
                try:os.close(getattr(prof,attr))
                except (OSError,AttributeError,TypeError):pass
            try:prof.log.close()
            except (OSError,AttributeError):pass
        if watch:watch.close()

def pilot_rows(schedule):
    return [s for s in schedule if s['parent']=='F30_B0512' and int(s['target_s']) in (30,120) and int(s['repeat'])==1]

def report(w,verify=False):
    schedule=rows(w/'schedule.csv'); records=[]
    for s in schedule:
        base=w/'runs'/s['config']/s['mode']/f"rep_{int(s['repeat']):02d}"
        candidates=[p for p in sorted(base.glob('attempt_*')) if (p/'V4_AUDIT.json').is_file() and read(p/'V4_AUDIT.json').get('accepted')]
        if len(candidates)>1:raise RuntimeError("Duplicate accepted cell: "+str(base))
        if not candidates:continue
        p=candidates[0]
        if verify:valid_attempt(base)
        r=read(p/'result.json'); x=read(p/'V4_AUDIT.json')
        records.append(dict(**s,path=str(p.relative_to(w)),runtime_s=r['search_runtime_s'],qps=r['qps'],warnings=x['warnings'],background=read(p/'background_summary.json')))
    keys={(r['config'],r['mode'],r['repeat']) for r in records}
    pp=pilot_rows(schedule); pilot_complete=all((s['config'],s['mode'],s['repeat']) in keys for s in pp)
    summary=dict(version=VERSION,planned=len(schedule),accepted=len(records),complete=len(records)==len(schedule),
                 pilot_complete=pilot_complete,records=records)
    dump(w/'V4_REPORT.json',summary)
    print("Accepted",len(records),"/",len(schedule),"pilot_complete",pilot_complete)
    return summary

def pilot_review(w):
    import numpy as np
    summary=report(w); result=[]
    if not summary['pilot_complete']:raise RuntimeError("Pilot incomplete")
    for r in summary['records']:
        if r['parent']!='F30_B0512' or int(r['target_s']) not in (30,120) or int(r['repeat'])!=1:continue
        p=w/r['path']; o=np.load(p/'batch_oracle_ns.npy',allow_pickle=False)
        # For fair round rates, use only full batches entirely contained in a full pool round.
        rd=read(p/'query_pool_rounds.json'); end=np.cumsum(o[:,3]); start=end-o[:,3]
        vals=[]
        for ro in rd['rounds']:
            if ro['query_end']-ro['query_start']!=rd['pool_size']:continue
            sel=(start>=ro['query_start'])&(end<=ro['query_end'])
            if sel.sum()<2:continue
            z=o[sel]; duration=(int(z[-1,2])-int(z[0,0]))/1e9
            if duration>0:vals.append(float(z[:,3].sum()/duration))
        drift=None
        if len(vals)>=2:
            k=max(1,len(vals)//4);drift=100*(statistics.median(vals[-k:])/statistics.median(vals[:k])-1)
        result.append(dict(config=r['config'],mode=r['mode'],runtime_s=r['runtime_s'],full_rounds=len(vals),round_qps=vals,
                           late_vs_early_pct=drift,warnings=r['warnings'],background=r['background']))
    dump(w/'PILOT_REVIEW.json',result)
    for x in result:print({k:v for k,v in x.items() if k!='round_qps'})
    print("Review before formal. Drift >5% or PMU warnings merit investigation; not automatic rejection.")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['prepare','pilot','formal','report','review'])
    for name in ['v2','v3','v2-script','v3-script','out']:p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--approve-pilot',action='store_true',help="Confirm human reviewed PILOT_REVIEW.json")
    a=p.parse_args()
    for attr in ['v2','v3','v2_script','v3_script','out']:setattr(a,attr,getattr(a,attr).resolve())
    if os.geteuid()==0:raise RuntimeError("Do not run collector as root")
    # Same lock order as previous V2/V3 workflows, plus V4 lock.
    with ExitStack() as stack:
        for root in [a.v2,a.v3]+([a.out] if a.out.exists() else []):
            f=stack.enter_context((root/'runs/.workflow.lock').open('a'));fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if a.action=='prepare':prepare(a);return
        guard(a)
        if a.action=='report':report(a.out,verify=True);return
        if a.action=='review':pilot_review(a.out);return
        schedule=rows(a.out/'schedule.csv')
        if a.action=='pilot':schedule=pilot_rows(schedule)
        else:
            if not a.approve_pilot or not (a.out/'PILOT_REVIEW.json').exists() or not report(a.out)['pilot_complete']:
                raise RuntimeError("Run pilot and review first; pass --approve-pilot after review")
        lib=runpy.run_path(str(a.v3_script))
        for s in schedule:
            try:collect(a,s,lib)
            finally:report(a.out)
        if a.action=='pilot':pilot_review(a.out)
        else:report(a.out,verify=True)

if __name__=='__main__':main()
