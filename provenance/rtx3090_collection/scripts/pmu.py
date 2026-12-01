import csv, os, select, subprocess, time
from common import *

def parse_perf(path):
    if not Path(path).exists(): return []
    out=[]
    for row in csv.reader(Path(path).read_text().splitlines(),delimiter=';'):
        if not row or row[0].lstrip().startswith('#') or len(row)<4: continue
        try: sec=float(row[0])
        except ValueError: continue
        def num(v):
            try: return float(v.strip())
            except (ValueError,TypeError): return None
        value=num(row[1]); unit=row[2].strip() or 'count'; event=row[3].strip()
        pct=num(row[5]) if len(row)>5 else None
        out.append({'elapsed_from_perf_start_s':sec,'value':value,'unit':unit,'event':event,
                    'scope':'socket-wide' if event.startswith('uncore') else 'system-wide',
                    'event_runtime_ns':num(row[4]) if len(row)>4 else None,
                    'running_ratio':pct/100 if pct is not None else None,'missing':value is None,
                    'scaled_by_running_ratio':False,'unit_scaled_by_perf':True,'raw_count':value if unit=='count' else None,'mask_raw_count':unit!='count','raw_csv_fields':row})
    return out

class Perf:
    def __init__(self,dest,events): self.dest=Path(dest); self.events=events
    def start(self):
        self.ctl=self.dest/'perf.control'; self.ack=self.dest/'perf.ack'
        for p in [self.ctl,self.ack]: os.mkfifo(p,0o600)
        self.cf=os.open(self.ctl,os.O_RDWR|os.O_NONBLOCK); self.af=os.open(self.ack,os.O_RDWR|os.O_NONBLOCK)
        self.log=(self.dest/'profiler.log').open('w')
        self.cmd=['sudo','-n','perf','stat','-a','--delay=-1','--control=fifo:'+str(self.ctl)+','+str(self.ack),'-I','100','-x',';','--no-big-num','--no-scale','-o',str(self.dest/'perf.csv'),'-e',','.join(self.events),'--interval-count','230']
        self.launched=stamp(); self.proc=subprocess.Popen(self.cmd,stdout=self.log,stderr=self.log)
        self.control('disable')  # ack proves perf opened events and is ready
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
        self.epoch={'lower_ns':anchor['sent']['monotonic_ns']-elapsed,'upper_ns':received-elapsed,'source':'second disable control command and its immediate CSV interval; CLOCK_MONOTONIC verified against perf source'}
    def control(self,text):
        self.last_command=stamp(); os.write(self.cf,(text+'\n').encode()); end=time.monotonic()+10
        while time.monotonic()<end:
            if self.proc.poll() is not None: raise RuntimeError('perf exited before control ack; see profiler.log')
            if select.select([self.af],[],[],.05)[0]:
                data=os.read(self.af,4096)
                if b'ack' in data: return {'command':text,'sent':self.last_command,'ack':stamp()}
        raise TimeoutError('perf control ACK timeout')
    def enable(self): self.enabled=self.control('enable'); return self.enabled
    def stop(self):
        self.disabled=self.control('disable')
        self.stopped={'method':'interval-count termination after disable; shutdown excluded from search'}
        self.proc.wait(timeout=30); self.log.close(); os.close(self.cf); os.close(self.af)
        return {'command':self.cmd,'launch':self.launched,'enable':self.enabled,'disable':self.disabled,'stop':self.stopped,'exit_code':self.proc.returncode,'scope':'system-wide','epoch_bounds':self.epoch,'boundary_source':'cooperative_boundary + perf control FIFO ack'}
