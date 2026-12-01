"""Only sudo profiler binaries. No root Python, root target, or global changes."""
import argparse, re, sqlite3, subprocess, time
from common import *

def command(cmd,path):
    p=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    Path(path).write_text(p.stdout); return p.returncode,p.stdout

def discover():
    no_root(); out=ROOT/'logs'/'pmu'/('probe_'+str(time.time_ns())); out.mkdir(parents=True,exist_ok=True)
    caps={'created':stamp(),'scope':'system-wide CPU; socket-wide uncore','interval_ms':100,'core_events':CORE,'extended':{},'selected_backend':None,'warnings':[]}
    command(['perf','list','--details'],out/'perf_list.txt')
    for name in ['data_reads','data_writes']:
        base=Path('/sys/bus/event_source/devices/uncore_imc/events')
        caps['extended']['uncore_imc/'+name+'/']={s:(base/(name+s)).read_text().strip() if (base/(name+s)).exists() else None for s in ['', '.scale','.unit']}
    caps['extended']['imc_scope']='socket-wide, one PMU instance; perf applies sysfs scale already; MiB values must NOT be multiplied by 64'
    if subprocess.run(['sudo','-n','true'],capture_output=True).returncode:
        caps['warnings'].append('sudo authentication required in operator terminal; PMU not validated')
        dump(ROOT/'PMU_CAPABILITIES.json',caps); return False
    # Discover exact machine-specific IDs. Nsight owns PMU alone during this probe.
    rc,helptext=command(['sudo','-n','nsys','profile','--cpu-metrics=help'],out/'nsys_metrics.txt')
    rc,coretext=command(['sudo','-n','nsys','profile','--cpu-core-events=help'],out/'nsys_core_events.txt')
    ids={}
    for line in coretext.splitlines():
        m=re.search(r'^\s*(\d+)\s*[:.\-]?\s+(.+)',line)
        if m:
            desc=m[2].lower()
            for key,pattern in [('cycles',r'cpu cycles|unhalted.*cycles'),('instructions',r'instructions retired'),('cache-misses',r'cache misses'),('cache-references',r'cache references'),('branches',r'branch instructions|branches retired'),('branch-misses',r'branch.*miss')]:
                if re.search(pattern,desc): ids.setdefault(key,m[1])
    caps['nsys_discovered_ids']=ids
    # Named alias is documented in this installed CLI's help. Never hard-code raw IDs.
    metric_args=['--cpu-core-events='+','.join(dict.fromkeys(ids.values()))] if {'cycles','instructions'}<=ids.keys() else ['--cpu-metrics=cpu-cycles']
    report=out/('nsys_probe_'+str(time.time_ns())); report.mkdir()
    from nsys_backend import Nsys, extract_sqlite
    probe=Nsys(report); samples=[]
    try:
        probe.start(); time.sleep(1); profile=probe.stop()
        dump(report/'profiler.json',profile)
        samples=extract_sqlite(report/'nsys.sqlite',profile['clock_anchor'])
        dump(report/'samples.json',samples)
        coverage={e:sum(x['event']==e and not x['missing'] for x in samples) for e in CORE}
        caps['nsys_probe']={'profile':profile,'coverage':coverage}
        caps['nsys_usable']=all(coverage.values()) and profile['clock_offset_drift_ns']<2000000
    except Exception as exc:
        caps['nsys_probe']={'error':str(exc),'report_directory':str(report.relative_to(ROOT))};caps['nsys_usable']=False
        # Ensure a partially started Nsight session never overlaps the perf probe.
        subprocess.run(['sudo','-n','nsys','stop','--session='+probe.session],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=120)
    if caps['nsys_usable']:
        caps['selected_backend']='nsys';caps['selected_metrics']=probe.metrics
        caps['warnings'].append('Nsight does not export running_ratio in the documented raw-event table; stored as null with mask')
        dump(ROOT/'PMU_CAPABILITIES.json',caps);print(json.dumps({'backend':'nsys','coverage':coverage},indent=2));return True
    # perf fallback: six core counters, fixed + programmable counters, no competing Nsight.
    corecsv=out/'perf_core.csv'
    pcmd=['sudo','-n','perf','stat','-a','-I','100','-x',';','--no-big-num','--no-scale','-o',str(corecsv),'-e',','.join(CORE),'--interval-count','12']
    rc,txt=command(pcmd,out/'perf_core.log'); caps['perf_core_probe']={'command':pcmd,'exit_code':rc}
    from pmu import parse_perf
    samples=parse_perf(corecsv)
    by={e:[x for x in samples if x['event']==e and x['value'] is not None] for e in CORE}
    caps['perf_core_coverage']={e:{'valid_samples':len(s),'min_running_ratio':min((x['running_ratio'] for x in s if x['running_ratio'] is not None),default=None)} for e,s in by.items()}
    ext=[]
    for name in ['mem_load_retired.l1_miss','mem_load_retired.l2_miss','mem_load_retired.l3_miss','mem_inst_retired.all_loads','offcore_requests_outstanding.cycles_with_data_rd','cycle_activity.stalls_mem_any','uncore_imc/data_reads/','uncore_imc/data_writes/']:
        dest=out/(name.replace('/','_')+'.csv')
        rc,txt=command(['sudo','-n','perf','stat','-a','-I','100','-x',';','--no-big-num','--no-scale','-o',str(dest),'-e',name,'--interval-count','3'],dest.with_suffix('.log'))
        valid=[x for x in parse_perf(dest) if x['value'] is not None]
        caps['extended'][name]={'supported':bool(valid),'scope':'socket-wide' if name.startswith('uncore') else 'system-wide','unit':valid[0]['unit'] if valid else None,'missing':not bool(valid),'sysfs':caps['extended'].get(name)}
        # IMC is independent of core programmable registers. Do not multiplex extra core events.
        if valid and name.startswith('uncore'): ext.append(name)
    caps['selected_events']=CORE+ext
    if all(by.values()) and rc is not None: caps['selected_backend']='perf_stat_interval'
    caps['fallback_reason']='Nsight start/stop probe did not produce a valid six-core-counter time series with a verified capture clock; see retained raw report and profiler.log'
    dump(ROOT/'PMU_CAPABILITIES.json',caps)
    print(json.dumps({'backend':caps['selected_backend'],'coverage':caps['perf_core_coverage'],'nsys_log':str(out/'nsys_probe.log')},indent=2))
    return caps['selected_backend'] is not None
if __name__=='__main__': raise SystemExit(0 if discover() else 2)
