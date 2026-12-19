#!/usr/bin/env python3
"""FAISS V4 fixed-N collection on a new native CPU host (not GPU FAISS).

The reference V4 engine is retained unchanged. This entry point replaces the
RTX3090-only preparation/identity logic with a fresh, host-bound workspace.
No local V2/V3 measurements are needed. Intel IMC is opt-in via a validated
capability probe; other hosts may collect explicitly labelled GT-only data.
"""
import argparse, ctypes, fcntl, hashlib, importlib.metadata, json, os
import platform, random, runpy, select, shutil, statistics, subprocess, sys, time
from contextlib import ExitStack
from pathlib import Path
import faiss_v4_nscaling as engine

HERE=Path(__file__).resolve().parent
REPO=HERE.parent
PORT_VERSION="pre6g-faiss-v4-fixed-n-cross-node-r1"
BASE="4149749c89aef6370e78515fb04a735c778f19e1"
FIXED=HERE/'configs/search.csv'
IMC=engine.IMC

def sources():
    return [HERE/'collect_cross_node.py',HERE/'faiss_v4_nscaling.py',FIXED,
            REPO/'v2/faiss_v2_pilot.py',REPO/'environment.lock',
            REPO/'PROTOCOL.json',REPO/'configs/assets.csv',
            REPO/'manifests/offline_assets.json',
            *sorted((REPO/'toolkit/collector').glob('*.py'))]

def env_versions():
    result={}
    for line in (REPO/'environment.lock').read_text().splitlines():
        if not line: continue
        name,version=line.split('==')
        got=importlib.metadata.version(name)
        if got!=version: raise RuntimeError(f"Dependency mismatch: {name}={got}, expected {version}")
        result[name]=got
    return result

def intel_host():
    return platform.machine() in ('x86_64','amd64') and 'GenuineIntel' in Path('/proc/cpuinfo').read_text()

def make_schedule(mode_choices):
    cs=engine.rows(FIXED);schedule=[]
    if len(cs)!=16 or len({c['config_id'] for c in cs})!=16: raise RuntimeError("Frozen matrix must have 16 configurations")
    for c in cs:
        parent,level=c['config_id'].rsplit('_T',1)
        n,b=int(c['total_queries']),int(c['batch_size'])
        if parent not in engine.PARENTS or int(level) not in engine.LEVELS or n%b:raise RuntimeError("Invalid fixed matrix")
        for mode in mode_choices:
            for rep in (1,2,3):
                schedule.append(dict(config=c['config_id'],parent=parent,target_s=int(level),N=n,batch=b,mode=mode,repeat=rep))
    if len(schedule)!=16*len(mode_choices)*3:raise RuntimeError("Schedule mismatch")
    random.Random(engine.SEED).shuffle(schedule)
    return schedule

def verify_selected_assets(asset_root):
    manifest=engine.read(REPO/'manifests/offline_assets.json')['files']
    rels=set()
    for aid in sorted({c['asset_id'] for c in engine.rows(FIXED)}):
        rel=f'assets/{aid}/asset.json';rels.add(rel)
        meta=asset_root/rel;expected=manifest[rel]
        if not meta.is_file() or engine.sha(meta)!=expected['sha256']:raise RuntimeError(f"Asset metadata mismatch: {meta}")
        a=engine.read(meta)
        rels.update(x['path'] for x in [a['index'],*a['dataset']['files'].values()])
    checked={}
    for rel in sorted(rels):
        p=asset_root/rel;expected=manifest[rel]
        if not p.is_file() or p.stat().st_size!=expected['bytes'] or engine.sha(p)!=expected['sha256']:
            raise RuntimeError(f"Missing or nonidentical frozen asset: {p}")
        checked[rel]=dict(sha256=expected['sha256'],bytes=expected['bytes'],mtime_ns=p.stat().st_mtime_ns)
    return checked

def prepare(a):
    w=a.out; root=a.asset_root
    if w.exists(): raise RuntimeError("Choose a new output workspace")
    if root is None or not (root/'assets').is_dir():raise RuntimeError("--asset-root must contain the original assets/ directory")
    if w.is_relative_to(REPO) or w.is_relative_to(root/'assets'):raise RuntimeError("Workspace must be separate from repository and assets")
    versions=env_versions()
    if not a.gt_only and not intel_host():raise RuntimeError("Intel IMC aliases are not issued on non-Intel hosts. Prepare --gt-only or obtain a separately reviewed PMU mapping.")
    if subprocess.check_output(['git','-C',str(REPO),'diff',BASE,'--','toolkit/collector','v2/faiss_v2_pilot.py','environment.lock','PROTOCOL.json','configs/assets.csv','manifests/offline_assets.json'],text=True).strip():
        raise RuntimeError("Pinned base source changed")
    # Reject modifications to the newly published fixed matrix and portable code.
    if subprocess.check_output(['git','-C',str(REPO),'status','--porcelain','--untracked-files=no','--','v4'],text=True).strip():
        raise RuntimeError("Tracked V4 files modified")
    checked=verify_selected_assets(root)
    modes=['gt'] if a.gt_only else ['gt','perf_imc']
    schedule=make_schedule(modes)
    w.mkdir(parents=True)
    for name in ['runs','configs','capability']: (w/name).mkdir()
    shutil.copytree(REPO/'toolkit/collector',w/'scripts',ignore=shutil.ignore_patterns('__pycache__'))
    for name in ['environment.lock','configs/assets.csv']:
        shutil.copy2(REPO/name,w/name)
    shutil.copy2(REPO/'manifests/offline_assets.json',w/'offline_assets.json')
    shutil.copy2(FIXED,w/'configs/search.csv')
    (w/'assets').symlink_to((root/'assets').resolve(),target_is_directory=True)
    engine.write_csv(w/'schedule.csv',schedule)
    # Apply the same V2 and V4 worker/PMU patches as the RTX3090 experiment.
    runpy.run_path(str(REPO/'v2/faiss_v2_pilot.py'))['patch'](w)
    engine.patch(w)
    p=engine.read(REPO/'PROTOCOL.json')
    p.update(protocol_version=engine.VERSION,configuration_manifest_sha256=engine.sha(w/'configs/search.csv'),
             planned_configurations=16,ground_truth_repeats=3,dry_run_repeats=0 if a.gt_only else 3,
             maximum_observation_s=None,pmu_interval_ms=1,base_commit="9d036f67d9158d3256a399b68c4aca81cd8b86ab",
             oracle_columns=["batch_start_monotonic_ns","api_end_monotonic_ns","accumulation_end_monotonic_ns","query_count"],
             clock_policy="conservative perf launch/observed elapsed bracket; validate actual interval; no sub-ms alignment claim",
             query_pool="cyclic frozen V2 pool; batch size preserved across wrap; natural completion",
             runtime_label="formal search loop incl. in-memory output accumulation and cyclic query selection; excludes loading, warmup, serialization and profiler setup",
             telemetry_policy="1Hz /proc/stat + worker CPU ticks, in memory during search; audit only")
    engine.dump(w/'PROTOCOL.json',p)
    for f in (w/'scripts').glob('*.py'):compile(f.read_text(),str(f),'exec')
    tracked=[*sorted((w/'scripts').glob('*.py')),w/'PROTOCOL.json',w/'configs/search.csv',w/'configs/assets.csv',w/'schedule.csv',w/'environment.lock',w/'offline_assets.json']
    contract=dict(version=PORT_VERSION,worker_protocol=engine.VERSION,node_label=a.node,
                  machine=platform.machine(),machine_id_sha256=engine.sha('/etc/machine-id'),
                  asset_root=str(root),selected_asset_files=checked,dependencies=versions,
                  repository_commit=subprocess.check_output(['git','-C',str(REPO),'rev-parse','HEAD'],text=True).strip(),
                  source_sha256={str(f.relative_to(w)):engine.sha(f) for f in tracked},
                  repository_sha256={str(f.relative_to(REPO)):engine.sha(f) for f in sources()},
                  configuration_sha256=engine.sha(FIXED),mode_choices=modes,planned_runs=len(schedule),
                  seed=engine.SEED,reference_levels_s=engine.LEVELS,
                  note="Target-s names refer to RTX3090 reference lengths, not local deadlines. PMU scope and architecture require review.")
    engine.dump(w/'node_contract.json',contract)
    for name,cmd in [('lscpu',['lscpu']),('uname',['uname','-a']),('perf_version',['perf','--version']),('perf_list',['perf','list','--details'])]:
        try:
            with (w/'capability'/f'{name}.txt').open('w') as f:subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT,timeout=60)
        except (OSError,subprocess.TimeoutExpired) as e:(w/'capability'/f'{name}.txt').write_text(str(e)+'\n')
    print(f"Prepared {w}: {len(schedule)} planned cells, {len(checked)} frozen asset files verified")
    print("Configuration SHA256:",contract['configuration_sha256'])
    print("Estimated raw result arrays GB:",round(sum(int(s['N'])*120 for s in schedule)/1e9,2))

def guard(w):
    c=engine.read(w/'node_contract.json')
    if c['version']!=PORT_VERSION or c['machine_id_sha256']!=engine.sha('/etc/machine-id') or c['machine']!=platform.machine():
        raise RuntimeError("Wrong host or portable identity")
    if env_versions()!=c['dependencies']:raise RuntimeError("Environment changed")
    if engine.sha(FIXED)!=c['configuration_sha256']:raise RuntimeError("Matrix changed")
    for rel,h in c['repository_sha256'].items():
        if engine.sha(REPO/rel)!=h:raise RuntimeError("Repository source drift: "+rel)
    for rel,h in c['source_sha256'].items():
        if engine.sha(w/rel)!=h:raise RuntimeError("Workspace source drift: "+rel)
    root=Path(c['asset_root'])
    if (w/'assets').resolve()!=(root/'assets').resolve():raise RuntimeError("Asset root changed")
    for rel,meta in c['selected_asset_files'].items():
        s=(root/rel).stat()
        if s.st_size!=meta['bytes'] or s.st_mtime_ns!=meta['mtime_ns']:raise RuntimeError("Asset changed since SHA verification: "+rel)
    if 'perf_imc' in c['mode_choices'] and not intel_host():raise RuntimeError("IMC host capability changed")
    sys.path.insert(0,str(w/'scripts'))
    return c

class FileWatch:
    """Reference V3 inotify/pidfd boundary wait; no high-frequency polling."""
    def __init__(self,folder):
        self.lib=ctypes.CDLL(None,use_errno=True)
        self.fd=self.lib.inotify_init1(os.O_CLOEXEC|os.O_NONBLOCK)
        if self.fd<0:raise OSError(ctypes.get_errno(),'inotify_init1')
        if self.lib.inotify_add_watch(self.fd,os.fsencode(folder),0x8|0x80|0x100)<0:
            os.close(self.fd);raise OSError(ctypes.get_errno(),'inotify_add_watch')
    def wait(self,path,proc,timeout):
        end=time.monotonic()+timeout
        pidfd=os.pidfd_open(proc.pid) if hasattr(os,'pidfd_open') else None
        try:
            while not path.exists():
                if proc.poll() is not None:raise RuntimeError(f'Worker exited {proc.returncode} before {path.name}')
                rem=end-time.monotonic()
                if rem<=0:raise TimeoutError(str(path))
                rr,_,_=select.select([self.fd]+([pidfd] if pidfd is not None else []),[],[],rem)
                if self.fd in rr:
                    try:os.read(self.fd,65536)
                    except BlockingIOError:pass
                if pidfd in rr and not path.exists():raise RuntimeError(f'Worker exited before {path.name}')
        finally:
            if pidfd is not None:os.close(pidfd)
    def close(self):os.close(self.fd)

def quant(xs,p):
    if not xs:return None
    s=sorted(xs);i=(len(s)-1)*p;j=int(i);return s[j]+(s[min(j+1,len(s)-1)]-s[j])*(i-j)

def inspect_perf(path,epoch=None,boundary=None):
    """Reference V3 conservative interval-selection semantics."""
    from pmu import parse_perf
    rr=parse_perf(path);groups={}
    for r in rr:groups.setdefault(r['event'],[]).append(r)
    ts=sorted({r['elapsed_from_perf_start_s'] for r in rr});prev={t:ts[i-1] if i else 0 for i,t in enumerate(ts)}
    output={}
    for event,rs in groups.items():
        good=[r for r in rs if not r['missing'] and r['running_ratio'] is not None and r['running_ratio']>0]
        if epoch and boundary:
            good=[r for r in good if epoch['lower_ns']+int(prev[r['elapsed_from_perf_start_s']]*1e9)-2_000_000>=boundary['search_start']['monotonic_ns'] and epoch['upper_ns']+int(r['elapsed_from_perf_start_s']*1e9)+2_000_000<=boundary['search_end']['monotonic_ns']]
        t=sorted({r['elapsed_from_perf_start_s'] for r in good});d=[(b-a)*1000 for a,b in zip(t,t[1:])]
        output[event]={'valid_rows':len(good),'unit':good[0]['unit'] if good else None,
                        'end_gap':dict(n=len(d),p50_ms=quant(d,.5),p95_ms=quant(d,.95),p99_ms=quant(d,.99)),
                        'min_running_ratio':min((r['running_ratio'] for r in good),default=None),
                        'window':'conservative_search' if epoch and boundary else 'whole_capture'}
    return output

def capability_probe(w,c):
    if 'perf_imc' not in c['mode_choices']:
        print("GT-only: IMC uncollected, not substituted");return
    if not intel_host():raise RuntimeError("Intel-only IMC probe refused")
    from pmu import Perf
    p=w/'capability'/f"imc_probe_{time.time_ns()}";p.mkdir()
    # Exercise the exact production FIFO startup/clock/stop path.
    subprocess.run(['sudo','-n','-v'],check=True)
    prof=Perf(p,IMC)
    try:
        prof.start();deadline=time.monotonic()+10
        while not (p/'perf.target_ready').exists():
            if prof.proc.poll() is not None or time.monotonic()>deadline:raise RuntimeError("Perf target readiness timeout")
            time.sleep(.02)
        prof.enable();time.sleep(2);meta=prof.stop()
        q=inspect_perf(p/'perf.csv');engine.dump(p/'profiler.json',meta);engine.dump(p/'pmu_quality.json',q)
        if meta['exit_code']!=0 or any(q.get(e,{}).get('valid_rows',0)<10 for e in IMC):
            raise RuntimeError("IMC events not validated; do not substitute PMUs or continue")
        # Capture actual sysfs descriptions where present (PMU instance names may differ).
        defs={}
        for dev in Path('/sys/bus/event_source/devices').glob('uncore_imc*'):
            d={}
            for name in ('type','cpumask','events/data_reads','events/data_writes','events/data_reads.unit','events/data_writes.unit','events/data_reads.scale','events/data_writes.scale'):
                try:d[name]=(dev/name).read_text().strip()
                except OSError:pass
            defs[dev.name]=d
        engine.dump(w/'capability/IMC_PROBE.json',dict(status='raw_events_present',events=IMC,scope='socket-wide/system-wide',pmu_quality=q,sysfs=defs,probe=str(p.relative_to(w)),note='Presence is not cross-node semantic equivalence; review actual units and counter definitions.'))
        print("IMC production path probe passed")
    finally:
        try:
            if getattr(prof,'ff',None) is not None:os.write(prof.ff,b'finish\n')
        except OSError:pass
        try:
            if getattr(prof,'proc',None) and prof.proc.poll() is None:prof.proc.wait(timeout=15)
        except Exception:pass
        for attr in ('cf','af','ff'):
            try:os.close(getattr(prof,attr))
            except (OSError,AttributeError,TypeError):pass
        try:prof.log.close()
        except (OSError,AttributeError):pass

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['prepare','preflight','pilot','formal','report','review'])
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--node',choices=['rtx3090','rtx4090','rtx5090','gb10'])
    p.add_argument('--asset-root',type=Path)
    p.add_argument('--gt-only',action='store_true')
    p.add_argument('--approve-pilot',action='store_true')
    a=p.parse_args();a.out=a.out.resolve()
    if os.geteuid()==0:raise RuntimeError("Run unprivileged; only perf uses sudo")
    if a.action=='prepare':
        if not a.node or a.asset_root is None:p.error("prepare requires --node and --asset-root")
        a.asset_root=a.asset_root.resolve();prepare(a);return
    if a.gt_only or a.asset_root is not None or a.node is not None:p.error("prepare-only options cannot change a frozen workspace")
    with ExitStack() as stack:
        lock=stack.enter_context((a.out/'runs/.workflow.lock').open('a'));fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        c=guard(a.out)
        if a.action=='report':engine.report(a.out,verify=True);return
        if a.action=='review':engine.pilot_review(a.out);return
        if a.action=='preflight':capability_probe(a.out,c);return
        if 'perf_imc' in c['mode_choices'] and not (a.out/'capability/IMC_PROBE.json').is_file():
            raise RuntimeError("Run preflight first")
        schedule=engine.rows(a.out/'schedule.csv')
        if a.action=='pilot':schedule=engine.pilot_rows(schedule)
        elif not a.approve_pilot or not (a.out/'PILOT_REVIEW.json').is_file() or not engine.report(a.out)['pilot_complete']:
            raise RuntimeError("Review pilot and pass --approve-pilot")
        lib={'FileWatch':FileWatch,'inspect_perf':inspect_perf}
        for s in schedule:
            try:engine.collect(a,s,lib)
            finally:engine.report(a.out)
        if a.action=='pilot':engine.pilot_review(a.out)
        else:engine.report(a.out,verify=True)

if __name__=='__main__':main()
