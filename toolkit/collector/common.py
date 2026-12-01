import csv, hashlib, json, os, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
VERSION = 'pre6g-faiss-native-clean-v1'
CORE = ['cycles','instructions','cache-references','cache-misses','branches','branch-misses']
THREAD_ENV = {'OMP_NUM_THREADS':'8','OMP_DYNAMIC':'FALSE','OMP_MAX_ACTIVE_LEVELS':'1','OPENBLAS_NUM_THREADS':'1','MKL_NUM_THREADS':'1','BLIS_NUM_THREADS':'1','NUMEXPR_NUM_THREADS':'1'}

def dump(path, data):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+'.tmp'); tmp.write_text(json.dumps(data,indent=2,allow_nan=False,default=str)+'\n'); tmp.replace(path)
def read(path): return json.loads(Path(path).read_text())
def sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        while b:=f.read(8*1024*1024): h.update(b)
    return h.hexdigest()
def digest(data): return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
def rows(name):
    with (ROOT/'configs'/name).open() as f: return list(csv.DictReader(f))
def asset(aid): return next(x for x in rows('assets.csv') if x['asset_id']==aid)
def config(cid): return next(x for x in rows('search.csv') if x['config_id']==cid)
def group(a): return f"{a['distribution']}_N{a['n']}_d{a['dimension']}"
def stamp(): return {'monotonic_ns':time.monotonic_ns(),'realtime_ns':time.time_ns()}
def identity(c,a): return digest({'protocol':read(ROOT/'PROTOCOL.json'),'configuration':c,'asset':a,'environment':sha(ROOT/'environment.lock'),'node_contract':read(ROOT/'node_contract.json')})
def no_root():
    if os.geteuid()==0: raise RuntimeError('Collector and workload must run as operator, never root')
