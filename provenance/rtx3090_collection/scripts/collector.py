"""Resumable pilot orchestration. A failed F01 gate halts all later configurations."""
import argparse, fcntl, os, signal, subprocess, sys, time, traceback
from common import *
from pmu import Perf, parse_perf
from nsys_backend import Nsys, extract_sqlite
from telemetry import Telemetry, clean_host
import psutil
PYTHON=ROOT/'.venv/pre6g-faiss-3090/bin/python'

def clean_wait(out):
    for attempt in range(60):
        check=clean_host(); dump(out/'host_before.json',check)
        if check['clean']: return
        print('Waiting for clean host:',check,flush=True); time.sleep(5)
    raise RuntimeError('Host not clean; existing services were left running')

def valid_run(path,key,mode):
    try:
        meta=read(path/'result.json'); audit=read(path/'audit.json')
        if meta['identity']!=key or not audit['accepted'] or meta['exit_code']!=0: return False
        if mode=='gt' and (meta['status']!='natural_completion' or meta['queries_completed']!=int(meta['configuration']['total_queries'])): return False
        return all((path/name).is_file() and sha(path/name)==v for name,v in audit['raw_sha256'].items())
    except (OSError,KeyError,ValueError): return False

def existing(cid,mode,rep,key):
    base=ROOT/'runs'/cid/f'{mode}_{rep:02d}'
    return next((p for p in sorted(base.glob('attempt_*')) if valid_run(p,key,mode)),None)

def prefixes(out,boundary,profile):
    raw=parse_perf(out/'perf.csv') if profile.get('backend')!='nsys' else []; epoch=profile.get('epoch_bounds',{}); prev=0; samples=extract_sqlite(out/'nsys.sqlite',profile['clock_anchor']) if profile.get('backend')=='nsys' else []
    times=sorted(set(x['elapsed_from_perf_start_s'] for x in raw)); previous={t:(times[i-1] if i else 0) for i,t in enumerate(times)}
    # Counter read scan is sequential across CPUs. Exclude 2 ms at phase/prefix edges.
    for s in raw:
        t=s['elapsed_from_perf_start_s']; start=previous[t]
        s.update({'interval_start_monotonic_lower_ns':epoch['lower_ns']+int(start*1e9)-2000000,
                  'interval_end_monotonic_upper_ns':epoch['upper_ns']+int(t*1e9)+2000000})
        if s['event'].startswith('uncore_imc') and s['value'] is not None:
            native=s['event'].split('/')[1]; base=Path('/sys/bus/event_source/devices/uncore_imc/events')
            if (base/(native+'.scale')).exists() and (base/(native+'.unit')).read_text().strip()==s['unit']:
                factor=float((base/(native+'.scale')).read_text())
                s['raw_count']=s['value']/factor;s['mask_raw_count']=False;s['raw_count_note']='reconstructed from unit-scaled printed perf value; rounding applies';s['sysfs_scale']=factor
        samples.append(s)
    dump(out/'pmu_samples.json',samples)
    telemetry=[json.loads(line) for line in (out/'telemetry.jsonl').read_text().splitlines()]
    begin=boundary['search_start']['monotonic_ns']; end=boundary['search_end']['monotonic_ns']; output=[]
    for sec in [.5,1,2,5,10,20]:
        cutoff=min(end,begin+int(sec*1e9)); selected=[s for s in samples if s['interval_start_monotonic_lower_ns']>=begin and s['interval_end_monotonic_upper_ns']<=cutoff]
        coverage={e:len([s for s in selected if s['event']==e and not s['missing']]) for e in CORE}
        os_samples=[]
        for previous,current in zip(telemetry,telemetry[1:]):
            left=previous['timestamp']['monotonic_ns'];right=current['timestamp']['monotonic_ns']
            if left<begin or right>cutoff or not previous['process'] or not current['process']:continue
            values={k:current['process'][k] for k in ['rss_bytes','threads','cpu_percent']}
            for k in ['cpu_time_user_s','cpu_time_system_s','minor_faults','major_faults']:
                values[k+'_delta']=current['process'][k]-previous['process'][k]
            values['context_switches_delta']={k:current['process']['context_switches'][k]-previous['process']['context_switches'][k] for k in current['process']['context_switches']}
            host={k:v for k,v in current['host'].items() if k not in ['cgroup','disk_io','swap']}
            for kind in ['disk_io','swap']:
                old=previous['host'][kind];new=current['host'][kind]
                host[kind+'_delta']={k:new[k]-old[k] for k in new if isinstance(new[k],(float,int))} if old is not None and new is not None else None
            os_samples.append({'interval_start_monotonic_ns':left,'interval_end_monotonic_ns':right,'process':values,'host':host,'mask':current['missing']})
        output.append({'prefix_s':sec,'audit_observed_search_s':(end-begin)/1e9,'audit_available_prefix_s':(cutoff-begin)/1e9,
                       'audit_prefix_complete':end>=begin+int(sec*1e9),'audit_source':'same raw dry run; conservative full intervals only',
                       'audit_core_valid_samples':coverage,'mask_pmu':{e:coverage[e]==0 for e in CORE},
                       'x_hw_pmu_samples':selected,'x_hw_os_samples':os_samples,'mask_os':not bool(os_samples)})
    dump(out/'prefixes.json',output)
    return {e:sum(s['event']==e and not s['missing'] and s['interval_start_monotonic_lower_ns']>=begin and s['interval_end_monotonic_upper_ns']<=end for s in samples) for e in CORE}

def run_cell(c,mode,rep):
    a=read(ROOT/'assets'/c['asset_id']/'asset.json'); key=identity(c,a); cid=c['config_id']
    old=existing(cid,mode,rep,key)
    if old: print('REUSE',old.relative_to(ROOT),flush=True); return old
    base=ROOT/'runs'/cid/f'{mode}_{rep:02d}'; base.mkdir(parents=True,exist_ok=True)
    out=base/f'attempt_{time.time_ns()}'; out.mkdir()
    clean_wait(out); env={**os.environ,**THREAD_ENV}; log=(out/'worker.log').open('w')
    worker=subprocess.Popen([str(PYTHON),str(ROOT/'scripts/worker.py'),cid,mode,str(out)],env=env,stdout=log,stderr=log)
    telemetry=Telemetry(worker.pid); profiler=None; phase='loading_warmup'; interval=1 if mode=='gt' else .1; next_sample=0; start=time.monotonic(); guard=False
    dump(out/'launch.json',{'timestamp':stamp(),'pid':worker.pid,'uid':os.getuid(),'mode':mode,'repeat':rep,'identity':key})
    try:
        while worker.poll() is None:
            now=time.monotonic()
            if now>=next_sample:
                available=telemetry.sample(); next_sample=now+interval
                if available<max(12*1024**3,int(psutil.virtual_memory().total*.2)):
                    guard=True; worker.terminate(); raise RuntimeError('Memory safety reserve breached; worker terminated before host OOM')
            if phase=='loading_warmup' and (out/'ready.json').exists():
                if mode=='dry':
                    caps=read(ROOT/'PMU_CAPABILITIES.json')
                    if caps.get('selected_backend') not in ('perf_stat_interval','nsys'): raise RuntimeError('Validated PMU backend required')
                    profiler=Nsys(out,caps['selected_metrics']) if caps['selected_backend']=='nsys' else Perf(out,caps['selected_events']); profiler.start(); enabled=profiler.enable(); dump(out/'profiler_enable.json',enabled)
                (out/'go').touch(); phase='search'
            if phase=='search' and (out/'search_done.json').exists():
                boundary=read(out/'search_done.json')
                if profiler:
                    profile=profiler.stop(); dump(out/'profiler.json',profile); profiler=None
                (out/'finish').touch(); phase='output_recall'
            if time.monotonic()-start>7200: raise TimeoutError('Worker watchdog exceeded 2 hours')
            time.sleep(.02)
        worker.wait(); log.close(); telemetry.save(out/'telemetry.jsonl')
        if worker.returncode!=0 or not (out/'result.json').exists(): raise RuntimeError(f'Worker exit {worker.returncode}; no valid result')
        result=read(out/'result.json'); result['exit_code']=worker.returncode
        for name in ['mean','p50','p95','p99']: result[f'{name}_batch_latency_ms']=result['batch_latency_ms'][name]
        result['search_observation_overrun_s']=max(0,result['search_runtime_s']-20) if mode=='dry' else None
        accepted=result['search_correctness'] and result['queries_completed']>0
        if mode=='gt': accepted=accepted and result['queries_completed']==int(c['total_queries']) and result['status']=='natural_completion'
        coverage=None
        if mode=='dry':
            profile=read(out/'profiler.json'); coverage=prefixes(out,result,profile)
            accepted=accepted and profile['exit_code']==0 and all(v>0 for v in coverage.values()) and profile.get('clock_offset_drift_ns',0)<2000000
            if not all(v>0 for v in coverage.values()): result['status']='counter_failure'
        # Two consecutive >=1 second audits of the same busy external process signal contamination.
        previous=set(); contaminated=[]
        for r in telemetry.records:
            if not r.get('audit_external_sampled'): continue
            busy={p['pid'] for p in r.get('audit_external_busy_processes',[])}
            if previous&busy: contaminated.append(sorted(previous&busy))
            previous=busy
        if contaminated: result['status']='background_contamination'; accepted=False
        result['pmu_backend']=profile.get('backend','perf_stat_interval') if mode=='dry' else None
        result['pmu_coverage']=coverage; dump(out/'result.json',result)
        files=['result.json','search_output.npz','batch_latency_ms.npy','telemetry.jsonl','ready.json','search_done.json','host_before.json']
        if mode=='dry':
            files+=['profiler.json','pmu_samples.json','prefixes.json','profiler_enable.json']
            files+=['nsys.sqlite','nsys.nsys-rep'] if profile.get('backend')=='nsys' else ['perf.csv']
        audit={'accepted':bool(accepted),'identity':key,'configuration':c,'asset_index_sha256':a['index']['sha256'],
               'raw_sha256':{name:sha(out/name) for name in files},'background_contamination':contaminated,'pmu_coverage':coverage,
               'boundary_source':'cooperative_boundary','worker_uid':read(out/'ready.json')['uid'],'hardware_profiling_enabled':mode=='dry','collector_source_sha256':{p.name:sha(p) for p in (ROOT/'scripts').glob('*.py')}}
        dump(out/'audit.json',audit)
        print(cid,mode,rep,result['status'],'runtime_s',result['search_runtime_s'],'qps',result['qps'],'accepted',accepted,flush=True)
        if not accepted: raise RuntimeError(f'{cid} {mode} failed mandatory audit; see {out}')
        return out
    except BaseException as exc:
        if worker.poll() is None:
            worker.terminate()
            try: worker.wait(timeout=5)
            except subprocess.TimeoutExpired: worker.kill(); worker.wait()
        if profiler:
            try: profiler.stop()
            except Exception: pass
        if not log.closed: log.close()
        telemetry.save(out/'telemetry.jsonl')
        if not (out/'audit.json').exists():
            dump(out/'failure.json',{'status':'memory_guard' if guard else 'failure','exit_code':worker.returncode,'runtime_s':None,
                 'oom_confirmed':False,'note':'SIGKILL alone is not evidence of OOM; shared cgroup events are audit only','reason':str(exc),'traceback':traceback.format_exc()})
        raise

def prepare(aid):
    with (ROOT/'logs'/f'build_{aid}.log').open('a') as log:
        proc=subprocess.Popen([str(PYTHON),str(ROOT/'scripts/assets.py'),aid],env={**os.environ,**THREAD_ENV},stdout=log,stderr=log)
        while proc.poll() is None:
            v=psutil.virtual_memory()
            if v.available<max(12*1024**3,int(.2*v.total)):
                proc.terminate(); proc.wait(); raise RuntimeError('Asset preparation memory guard')
            time.sleep(1)
        if proc.returncode: raise RuntimeError(f'Asset preparation failed: {aid}; see build log')

def collect(args):
    no_root()
    protocol=read(ROOT/'PROTOCOL.json')
    if protocol['asset_manifest_sha256']!=sha(ROOT/'configs/assets.csv') or protocol['configuration_manifest_sha256']!=sha(ROOT/'configs/search.csv'): raise RuntimeError('Manifest changed; refusing protocol drift')
    lock=(ROOT/'runs'/'.collector.lock').open('w')
    try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError: raise RuntimeError('Another collector is active')
    if args.gt_only and args.only!='F01': raise RuntimeError('GT-only staging is restricted to F01; later configurations require the complete PMU gate')
    cs=rows('search.csv'); selected=cs if not args.only else [config(x) for x in args.only.split(',')]
    # Complete and audit F01 before any remaining asset/configuration.
    ordered=[config('F01')]+[c for aid in ['A03','A07','A01','A02','A09','A10','A11','A04','A05','A06','A08'] for c in selected if c['asset_id']==aid and c['config_id']!='F01']
    if args.only and 'F01' not in args.only.split(','):
        a=read(ROOT/'assets/A03/asset.json'); key=identity(config('F01'),a)
        if not all(existing('F01','gt',r,key) for r in [1,2,3]) or not existing('F01','dry',1,key): raise RuntimeError('F01 full gate must pass before other configurations')
        ordered=ordered[1:]
    for c in ordered:
        prepare(c['asset_id'])
        for r in [1,2,3]:run_cell(c,'gt',r)
        if not args.gt_only:
            caps=read(ROOT/'PMU_CAPABILITIES.json') if (ROOT/'PMU_CAPABILITIES.json').exists() else {}
            if not caps.get('selected_backend'): raise RuntimeError('PMU capability gate blocked; authenticate via scripts/run_collection.sh')
            subprocess.run(['sudo','-n','-v'],check=True)
            run_cell(c,'dry',1)
        subprocess.run([str(PYTHON),str(ROOT/'scripts/summarize.py')],check=True)
    return 0
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--only');p.add_argument('--gt-only',action='store_true');args=p.parse_args()
    try: raise SystemExit(collect(args))
    except Exception as exc:
        dump(ROOT/'logs'/'LAST_COLLECTION_FAILURE.json',{'timestamp':stamp(),'error':str(exc),'traceback':traceback.format_exc()})
        print(str(exc),file=sys.stderr); raise SystemExit(2)
