"""Portable perf discovery; generic core aliases, Intel IMC only on Intel hosts.
Run through scripts/check_pmu.sh for workflow locking and terminal sudo auth.
"""
import importlib.metadata
import platform
import subprocess
import sys
from common import *
from pmu import parse_perf


def discover():
    no_root()
    out=ROOT/'logs'/'pmu'/('probe_'+str(time.time_ns())); out.mkdir(parents=True)
    cpu=Path('/proc/cpuinfo').read_text()
    intel=platform.machine().lower() in ('x86_64','amd64') and 'GenuineIntel' in cpu
    caps={'created':stamp(),'machine':platform.machine(),'cpu_vendor_intel':intel,
          'scope':'system-wide core; optional socket-wide Intel IMC','interval_ms':100,
          'core_events':CORE,'extended':{},'definitions':{},'selected_backend':None,
          'warnings':['Generic cache events are architecture-dependent; compare definitions before pooling nodes.'],
          'missing_features':{'memory_stall':True,'backend_bound':True,'l1d_mpki':True,'l2_mpki':True,'l3_mpki':True}}
    for cmd,name in [(['perf','--version'],'perf_version.txt'),(['perf','list','--details'],'perf_list.txt')]:
        p=subprocess.run(cmd,capture_output=True,text=True)
        (out/name).write_text(p.stdout+p.stderr)
        if p.returncode: raise RuntimeError('perf discovery unavailable; report to operator')
    caps['perf_version']=(out/'perf_version.txt').read_text().strip()
    caps['available_sysfs_pmus']=sorted(p.name for p in Path('/sys/bus/event_source/devices').iterdir())
    def probe(events,name):
        dest=out/(name+'.csv')
        cmd=['sudo','-n','perf','stat','-a','-I','100','-x',';','--no-big-num','--no-scale','-o',str(dest),'-e',','.join(events),'--interval-count','12']
        p=subprocess.run(cmd,capture_output=True,text=True)
        (out/(name+'.log')).write_text(p.stdout+p.stderr)
        ss=parse_perf(dest)
        evidence={'command':cmd,'exit_code':p.returncode,'events':{}}
        for ev in events:
            good=[x for x in ss if x['event']==ev and not x['missing']]
            ratios=[x['running_ratio'] for x in good if x['running_ratio'] is not None]
            evidence['events'][ev]={'valid_samples':len(good),'unit':good[0]['unit'] if good else None,
                'min_running_ratio':min(ratios,default=None),'missing':not bool(good)}
        return evidence
    core=probe(CORE,'core'); caps['perf_core_probe']=core
    extras=[]
    for name in ['data_reads','data_writes']:
        ev='uncore_imc/'+name+'/'
        base=Path('/sys/bus/event_source/devices/uncore_imc/events')
        # Never send Intel aliases to ARM or a non-Intel x86 PMU.
        sysfs={s:(base/(name+s)).read_text().strip() if intel and (base/(name+s)).exists() else None for s in ['', '.scale','.unit']}
        info={'definition':sysfs,'scope':'socket-wide, one uncore_imc PMU instance',
              'unit':sysfs['.unit'],'missing':True,'reason':'non-Intel architecture or no matching sysfs event'}
        if intel and all(sysfs.values()):
            evidence=probe([ev],name); info['probe']=evidence
            info['missing']=evidence['exit_code']!=0 or evidence['events'][ev]['missing']
            info['reason']='probe failed' if info['missing'] else None
            if not info['missing']: extras.append(ev)
        caps['extended'][ev]=info
        caps['definitions'][ev]=info
    for ev in CORE:
        caps['definitions'][ev]={'definition':'Linux perf generic hardware alias '+ev,
            'scope':'system-wide, aggregated logical CPUs','unit':'count',**core['events'][ev]}
    events=CORE+extras
    combined=probe(events,'production_set'); caps['production_set_probe']=combined
    caps['selected_events']=events
    # Require observed units and running ratios for the full set, not just perf exit code.
    if combined['exit_code']==0 and all(not v['missing'] and v['min_running_ratio'] is not None and v['min_running_ratio']>0 for v in combined['events'].values()):
        caps['selected_backend']='perf_stat_interval'
    dump(ROOT/'PMU_CAPABILITIES.json',caps)
    from threadpoolctl import threadpool_info
    import faiss,numpy,psutil
    env={'python':sys.version,'executable':sys.executable,'python_binary_sha256':sha(sys.executable),
         'platform':platform.platform(),'machine':platform.machine(),'faiss':faiss.__version__,
         'compile_options':faiss.get_compile_options(),'numpy':numpy.__version__,'psutil':psutil.__version__,
         'installed_versions':{n:importlib.metadata.version(n) for n in ['faiss-cpu','numpy','packaging','psutil','threadpoolctl']},
         'installed_lock_sha256':sha(ROOT/'environment.lock'),'required_thread_environment':THREAD_ENV,
         'threadpools':threadpool_info(),'node_contract':read(ROOT/'node_contract.json')}
    dump(ROOT/'environment_runtime.json',env)
    dump(ROOT/'features/device.json',{'x_device_machine':platform.machine(),
        'x_device_cpu_model':next((line.split(':',1)[1].strip() for line in cpu.splitlines() if line.startswith('model name')),platform.processor()),
        'x_device_physical_cores':psutil.cpu_count(logical=False),'x_device_logical_cpus':psutil.cpu_count(),
        'x_device_ram_bytes':psutil.virtual_memory().total,'x_device_faiss_compile_options':faiss.get_compile_options(),
        'audit_cache_numa_source':'sysfs inventory stored in logs/pmu; not inferred from RTX3090'})
    cache={str(p):p.read_text().strip() for pattern in ['cpu0/cache/index*/size','cpu0/cache/index*/level','cpu0/cache/index*/type'] for p in Path('/sys/devices/system/cpu').glob(pattern)}
    dump(out/'cache_numa.json',{'cache':cache,'numa_nodes':sorted(p.name for p in Path('/sys/devices/system/node').glob('node[0-9]*'))})
    print(json.dumps({'backend':caps['selected_backend'],'machine':caps['machine'],'selected_events':events,'missing_features':caps['missing_features']},indent=2))
    return caps['selected_backend'] is not None

if __name__=='__main__':raise SystemExit(0 if discover() else 2)
