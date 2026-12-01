"""Installed Nsight 2026.5 schema, standalone system-wide profiler, no root target."""
import sqlite3, subprocess, time
from common import *
NAMES={'cpu-cycles':'cycles','cycles':'cycles','instructions':'instructions','cache-references':'cache-references','cache-misses':'cache-misses','branch-instructions':'branches','branches':'branches','branch-misses':'branch-misses'}

# Legacy exports use display names; newer exports can use CLI metric aliases.
NAMES.update({'cpu cycles':'cycles','instructions retired':'instructions','cache references':'cache-references','cache misses':'cache-misses','branch instructions':'branches','branch misses':'branch-misses'})

def extract_sqlite(path,clock):
    db=sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
    tables={x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    needed={'PERF_EVENT_SOC_OR_CPU_RAW_EVENT','TARGET_INFO_PERF_METRIC','TARGET_INFO_SESSION_START_TIME'}
    if not needed<=tables: raise RuntimeError('Nsight export lacks documented raw PMU tables: '+str(needed-tables))
    origin=db.execute('SELECT utcEpochNs FROM TARGET_INFO_SESSION_START_TIME').fetchone()[0]
    if origin is None:raise RuntimeError('Nsight capture clock mapping missing')
    offset=clock['monotonic_ns']-clock['realtime_ns']
    metrics={r['id']:dict(r) for r in db.execute('SELECT * FROM TARGET_INFO_PERF_METRIC')}
    components={r['componentId']:dict(r) for r in db.execute('SELECT * FROM TARGET_INFO_COMPONENT')} if 'TARGET_INFO_COMPONENT' in tables else {}
    out=[]
    for r in db.execute('SELECT * FROM PERF_EVENT_SOC_OR_CPU_RAW_EVENT ORDER BY start,end,componentId,eventId'):
        m=metrics.get(r['eventId'],{}); name=m.get('name'); event=NAMES.get(name.strip().lower(),name) if name else None; count=r['count']
        out.append({'event':event,'event_name_native':name,'value':count,'unit':m.get('unit'),
                    'scope':'system-wide','component':components.get(r['componentId']),'component_id':r['componentId'],
                    'interval_start_monotonic_lower_ns':origin+offset+r['start']-2000000,
                    'interval_end_monotonic_upper_ns':origin+offset+r['end']+2000000,
                    'native_start_ns':r['start'],'native_end_ns':r['end'],'running_ratio':None,
                    'missing':count is None,'mask_running_ratio':True,'raw_count':count,'multiplex_requested':False})
    db.close();return out

class Nsys:
    def __init__(self,dest,metrics=None):
        self.dest=Path(dest);self.metrics=metrics or ['cpu-cycles','instructions','cache-references','cache-misses','branch-instructions','branch-misses'];self.session='faiss_'+str(time.time_ns())
    def call(self,cmd):
        with (self.dest/'profiler.log').open('a') as f:
            p=subprocess.run(cmd,stdout=f,stderr=f,timeout=120)
        if p.returncode:raise RuntimeError('Nsight command failed; see profiler.log')
        return p.returncode
    def start(self):
        self.launch=stamp()
        self.cmd=['sudo','-n','nsys','start','--session-new='+self.session,'--trace=none','--sample=none','--cpuctxsw=none','--event-sample=system-wide','--event-sampling-interval=100','--cpu-metrics='+','.join(self.metrics),'--output='+str(self.dest/'nsys'),'--export=sqlite']
        self.call(self.cmd);self.ready=stamp()
    def enable(self):return {'command':'nsys start completed','sent':self.launch,'ack':self.ready,'boundary_source':'cooperative_boundary; no target application launched by profiler'}
    def stop(self):
        requested=stamp(); cmd=['sudo','-n','nsys','stop','--session='+self.session];rc=self.call(cmd);end=stamp()
        if not (self.dest/'nsys.sqlite').exists():
            self.call(['sudo','-n','nsys','export','--type=sqlite','--output='+str(self.dest/'nsys.sqlite'),str(self.dest/'nsys.nsys-rep')])
        return {'backend':'nsys','command':self.cmd,'stop_command':cmd,'launch':self.launch,'ready':self.ready,'stop_requested':requested,'stop_complete':end,'clock_anchor':self.ready,'clock_offset_drift_ns':abs((end['monotonic_ns']-end['realtime_ns'])-(self.ready['monotonic_ns']-self.ready['realtime_ns'])),'scope':'system-wide','exit_code':rc,'boundary_source':'cooperative_boundary + completed standalone nsys start'}
