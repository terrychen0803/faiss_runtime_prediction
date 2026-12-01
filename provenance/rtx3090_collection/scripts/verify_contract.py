"""Focused parsing/boundary regression checks; no extra FAISS smoke searches."""
import tempfile,sqlite3
from common import *
from collector import existing, prefixes
from pmu import parse_perf
from nsys_backend import extract_sqlite

def verify():
    assert len(rows('assets.csv'))==11 and len(rows('search.csv'))==32
    c=config('F01');a=read(ROOT/'assets/A03/asset.json');key=identity(c,a)
    for rep in [1,2,3]: assert existing('F01','gt',rep,key)
    changed=dict(c,total_queries='49999'); assert identity(changed,a)!=key
    with tempfile.TemporaryDirectory(prefix='faiss_contract_') as td:
        out=Path(td)
        lines=[]
        for t in [.9,1,1.1,1.2,1.4,1.6,1.9,2.1]:
            for event in CORE:lines.append(f'{t};100;;{event};100000000;100.00;;')
        lines.append('2.2;<not supported>;;unsupported;0;0.00;;')
        (out/'perf.csv').write_text('\n'.join(lines))
        (out/'telemetry.jsonl').write_text('')
        parsed=parse_perf(out/'perf.csv'); assert parsed[-1]['value'] is None and parsed[-1]['missing']
        assert parsed[0]['raw_count']==100 and parsed[0]['scope']=='system-wide'
        b={'search_start':{'monotonic_ns':1000000000},'search_end':{'monotonic_ns':2000000000}}
        prefixes(out,b,{'epoch_bounds':{'lower_ns':0,'upper_ns':0}})
        ps=read(out/'prefixes.json');assert len(ps)==6
        assert ps[0]['audit_core_valid_samples']['cycles']==2
        assert not ps[-1]['audit_prefix_complete']
        for p in ps:
            cutoff=min(2000000000,1000000000+int(p['prefix_s']*1e9))
            assert all(s['interval_end_monotonic_upper_ns']<=cutoff and s['interval_start_monotonic_lower_ns']>=1000000000 for s in p['x_hw_pmu_samples'])
        db=sqlite3.connect(out/'nsys.sqlite');db.executescript('CREATE TABLE TARGET_INFO_SESSION_START_TIME(utcEpochNs INTEGER); INSERT INTO TARGET_INFO_SESSION_START_TIME VALUES(10000000000); CREATE TABLE TARGET_INFO_PERF_METRIC(id INTEGER,name TEXT,unit TEXT); INSERT INTO TARGET_INFO_PERF_METRIC VALUES(1,"CPU Cycles","cycle"); CREATE TABLE PERF_EVENT_SOC_OR_CPU_RAW_EVENT(start INTEGER,end INTEGER,componentId INTEGER,eventId INTEGER,count INTEGER); INSERT INTO PERF_EVENT_SOC_OR_CPU_RAW_EVENT VALUES(0,100000000,0,1,12345);');db.commit();db.close()
        ns=extract_sqlite(out/'nsys.sqlite',{'monotonic_ns':5000000000,'realtime_ns':10000000000})
        assert ns[0]['raw_count']==12345 and ns[0]['event']=='cycles' and ns[0]['running_ratio'] is None
        assert ns[0]['interval_start_monotonic_lower_ns']==4998000000
    print('PASS: immutable manifest counts, F01 GT integrity/resume, config identity, missing counters, no future-prefix intervals, short-task masking, Nsight raw count/clock mapping')
if __name__=='__main__':verify()
