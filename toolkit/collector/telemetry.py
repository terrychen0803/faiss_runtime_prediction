import glob, os, time
import psutil
from common import *

def textfile(path):
    try: return Path(path).read_text().strip()
    except (OSError,PermissionError): return None

def pressure(path):
    s=textfile(path)
    if s is None: return None
    return {parts[0]:{k:float(v) for k,v in (x.split('=') for x in parts[1:])} for parts in [line.split() for line in s.splitlines()]}

def cgroup(pid):
    s=textfile(f'/proc/{pid}/cgroup')
    if not s: return None
    entry=next((x[3:] for x in s.splitlines() if x.startswith('0::')),None)
    if entry is None:return None
    base=Path('/sys/fs/cgroup')/entry.lstrip('/')
    return {'path':str(base),'scope':'shared_cgroup_audit_only','current':textfile(base/'memory.current'),'peak':textfile(base/'memory.peak'),'events':textfile(base/'memory.events'),'max':textfile(base/'memory.max'),'swap_current':textfile(base/'memory.swap.current')}

class Telemetry:
    def __init__(self,pid): self.p=psutil.Process(pid); self.records=[]; self.p.cpu_percent(); psutil.cpu_percent(); self.last={}; self.t=time.monotonic()
    def sample(self):
        now=stamp(); v=psutil.virtual_memory(); rec={'timestamp':now,'process':None,'host':{},'missing':{}}
        try:
            p=self.p
            with p.oneshot():
                times=p.cpu_times(); mem=p.memory_info(); cs=p.num_ctx_switches()
                procstat=Path(f'/proc/{p.pid}/stat').read_text().rsplit(')',1)[1].split()
                rec['process']={'cpu_time_user_s':times.user,'cpu_time_system_s':times.system,'cpu_percent':p.cpu_percent(),'rss_bytes':mem.rss,'threads':p.num_threads(),'context_switches':cs._asdict(),'minor_faults':int(procstat[7]),'major_faults':int(procstat[9])}
        except (psutil.Error,OSError): rec['missing']['process']=True
        freq=psutil.cpu_freq(percpu=True)
        try: temps={key:[{'label':t.label,'current':t.current} for t in val] for key,val in psutil.sensors_temperatures().items()}
        except (OSError,AttributeError): temps=None
        io=psutil.disk_io_counters(); swap=psutil.swap_memory()
        rec['host']={'cpu_percent':psutil.cpu_percent(),'mem_available_bytes':v.available,'cpu_frequency_mhz':[x.current for x in freq] if freq else None,'temperature_c':temps or None,'memory_psi':pressure('/proc/pressure/memory'),'cpu_psi':pressure('/proc/pressure/cpu'),'disk_io':io._asdict() if io else None,'swap':swap._asdict(),'cgroup':cgroup(self.p.pid)}
        # Audit non-target CPU activity. Ordinary host services remain running.
        curr={}; external=[]; tick=time.monotonic(); dt=tick-self.t
        for p in (psutil.process_iter(['pid','name','cpu_times']) if dt>=.9 or not self.last else []):
            try:
                ts=p.info['cpu_times']; val=ts.user+ts.system; curr[p.pid]=val
                if p.pid not in (self.p.pid,os.getpid()) and p.pid in self.last and dt>0:
                    pct=(val-self.last[p.pid])*100/dt
                    if pct>35:external.append({'pid':p.pid,'name':p.info['name'],'cpu_percent':pct})
            except (psutil.Error,TypeError):pass
        if curr: self.last=curr; self.t=tick
        rec['audit_external_busy_processes']=external; rec['audit_external_sampled']=bool(curr)
        for key,value in rec['host'].items(): rec['missing'][key]=value is None
        self.records.append(rec); return v.available
    def save(self,path):
        with Path(path).open('w') as f:
            for r in self.records: f.write(json.dumps(r,allow_nan=False)+'\n')

def clean_host():
    procs={}
    for p in psutil.process_iter(['pid','cpu_times','name']):
        try:procs[p.pid]=(p.info['cpu_times'].user+p.info['cpu_times'].system,p.info['name'])
        except (psutil.Error,TypeError):pass
    host=psutil.cpu_percent(interval=1); busy=[]
    for p in psutil.process_iter(['pid','cpu_times','name']):
        try:
            if p.pid in procs and p.pid!=os.getpid():
                delta=(p.info['cpu_times'].user+p.info['cpu_times'].system-procs[p.pid][0])*100
                if delta>35:busy.append({'pid':p.pid,'name':p.info['name'],'cpu_percent':delta})
        except (psutil.Error,TypeError):pass
    v=psutil.virtual_memory(); reserve=max(12*1024**3,int(.2*v.total))
    return {'timestamp':stamp(),'host_cpu_percent':host,'busy_external_processes':busy,'mem_available_bytes':v.available,'reserve_bytes':reserve,'clean':host<15 and not busy and v.available>reserve}
