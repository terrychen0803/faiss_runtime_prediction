"""Chunked generation, one serialized index per asset, shared exact references."""
import argparse, os, resource, subprocess, tarfile, time, urllib.request
from common import *
os.environ.update(THREAD_ENV)
import faiss, numpy as np, psutil
from threadpoolctl import threadpool_info, threadpool_limits
faiss.omp_set_num_threads(8)

def safe_memory(estimate):
    v=psutil.virtual_memory(); reserve=max(12*1024**3,int(v.total*.2))
    if v.available-estimate < reserve: raise RuntimeError(f'Memory guard: need {estimate} plus reserve {reserve}, available {v.available}')
def inventory(paths): return {p.name:{'path':str(p.relative_to(ROOT)),'bytes':p.stat().st_size,'sha256':sha(p)} for p in paths}
def dataset(a):
    dest=ROOT/'assets'/'datasets'/group(a); dest.mkdir(parents=True,exist_ok=True)
    manifest=dest/'dataset.json'
    if manifest.exists():
        meta=read(manifest)
        for v in meta['files'].values():
            if sha(ROOT/v['path'])!=v['sha256']: raise RuntimeError('Dataset checksum mismatch')
        return dest,meta
    n,d=int(a['n']),int(a['dimension']); safe_memory(n*d*4+2*1024**3)
    t=time.monotonic(); rng=np.random.default_rng(20261130)
    if a['distribution']=='S':
        source=ROOT/'assets'/'source'; source.mkdir(exist_ok=True)
        archive=source/'sift.tar.gz'
        if not archive.exists():
            partial=archive.with_suffix('.partial')
            urllib.request.urlretrieve('ftp://ftp.irisa.fr/local/texmex/corpus/sift.tar.gz',partial); partial.replace(archive)
        with tarfile.open(archive) as tar:
            for member in tar.getmembers():
                if Path(member.name).name in ('sift_base.fvecs','sift_query.fvecs','sift_learn.fvecs'):
                    name=Path(member.name).name; target=source/name
                    if not target.exists():
                        import shutil
                        with tar.extractfile(member) as src,target.open('wb') as out: shutil.copyfileobj(src,out)
        def convert(name,out,count):
            raw=np.memmap(source/name,dtype='<i4',mode='r').reshape(-1,129)
            if not np.all(raw[:count,0]==128): raise RuntimeError('Invalid SIFT dimensions')
            arr=np.lib.format.open_memmap(dest/out,mode='w+',dtype='float32',shape=(count,128))
            for off in range(0,count,8192): arr[off:off+8192]=raw[off:min(count,off+8192),1:].view('<f4')
            arr.flush()
        convert('sift_base.fvecs','database.npy',1000000)
        convert('sift_query.fvecs','queries.npy',10000)
        convert('sift_learn.fvecs','warmup.npy',256)
    else:
        centers=rng.standard_normal((256,d),dtype=np.float32) if a['distribution']=='C' else None
        def generate(path,count,generator):
            arr=np.lib.format.open_memmap(path,mode='w+',dtype='float32',shape=(count,d))
            for off in range(0,count,8192):
                stop=min(count,off+8192); block=generator.standard_normal((stop-off,d),dtype=np.float32)
                if centers is not None:
                    block*=np.float32(.5); block+=centers[generator.integers(0,256,size=stop-off)]
                arr[off:stop]=block
            arr.flush()
        generate(dest/'database.npy',n,rng)
        generate(dest/'queries.npy',100000,np.random.default_rng(20261201))
        generate(dest/'warmup.npy',256,np.random.default_rng(20261202))
    # Exact top-50 once per database; includes all 256 fixed validation queries.
    db=np.load(dest/'database.npy',mmap_mode='r'); q=np.load(dest/'queries.npy',mmap_mode='r')
    ref_t=time.monotonic(); exact=faiss.IndexFlatL2(d)
    for off in range(0,n,65536): exact.add(db[off:off+65536])
    with threadpool_limits(limits=1,user_api='blas'): D,I=exact.search(q[:256],50)
    del exact
    np.savez(dest/'reference.npz',distances=D,ids=I)
    meta={'protocol_version':VERSION,'group':group(a),'distribution':a['distribution'],'n':n,'d':d,
          'database_seed':20261130,'query_seed':20261201,'warmup_seed':20261202,
          'reference_runtime_s':time.monotonic()-ref_t,'preparation_runtime_s':time.monotonic()-t,
          'files':inventory([dest/x for x in ['database.npy','queries.npy','warmup.npy','reference.npz']]),
          'query_pool_size':len(q),'reference_top_k':50,'recall_queries':256,
          'sift_source':'ftp://ftp.irisa.fr/local/texmex/corpus/sift.tar.gz' if a['distribution']=='S' else None}
    if a['distribution']=='S': meta['source_archive']=inventory([ROOT/'assets/source/sift.tar.gz'])['sift.tar.gz']
    dump(manifest,meta); return dest,meta

def prepare(aid):
    no_root(); a=asset(aid); out=ROOT/'assets'/aid; out.mkdir(exist_ok=True); path=out/'asset.json'
    if path.exists():
        meta=read(path)
        if meta['asset_configuration']!=a or meta['protocol_version']!=VERSION: raise RuntimeError('Existing asset protocol differs')
        for f in [meta['index'],*meta['dataset']['files'].values()]:
            if sha(ROOT/f['path'])!=f['sha256']: raise RuntimeError('Asset checksum mismatch')
        print(f'{aid} verified; reusing',flush=True); return
    data,meta=dataset(a); n,d=int(a['n']),int(a['dimension']); db=np.load(data/'database.npy',mmap_mode='r')
    safe_memory(n*d*4+int(n*int(a['m'] if a['m']!='NA' else 32)*12)+2*1024**3)
    t=time.monotonic()
    if a['index_type']=='HNSWFlat':
        idx=faiss.IndexHNSWFlat(d,int(a['m']),faiss.METRIC_L2); idx.hnsw.efConstruction=int(a['ef_construction'])
    elif a['index_type']=='FlatL2': idx=faiss.IndexFlatL2(d)
    elif a['index_type']=='IVFFlat': idx=faiss.IndexIVFFlat(faiss.IndexFlatL2(d),d,1024,faiss.METRIC_L2)
    else: idx=faiss.IndexIVFPQ(faiss.IndexFlatL2(d),d,1024,48,8,faiss.METRIC_L2)
    training=None
    if not idx.is_trained:
        ids=np.random.default_rng(20261130).choice(n,size=100000,replace=False)
        training=db[ids]; idx.train(training); del training
    for off in range(0,n,65536):
        idx.add(db[off:off+65536]); print(f'{aid} built {min(n,off+65536)}/{n}',flush=True)
    build_s=time.monotonic()-t; write_t=time.monotonic(); temp=out/'index.faiss.partial'; faiss.write_index(idx,str(temp)); temp.replace(out/'index.faiss')
    rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024
    result={'protocol_version':VERSION,'asset_configuration':a,'dataset':meta,'build_threads':8,'build_runtime_s':build_s,
            'output_serialization_s':time.monotonic()-write_t,'peak_rss_bytes':rss,'peak_memory_scope':'asset_preparation_process_including_dataset_and_reference',
            'faiss_version':faiss.__version__,'faiss_compile_options':faiss.get_compile_options(),'thread_environment':THREAD_ENV,
            'threadpools':threadpool_info(),'index':inventory([out/'index.faiss'])['index.faiss'],'ntotal':idx.ntotal,
            'training_subset':100000 if a['index_type'].startswith('IVF') else None,'nlist':1024 if a['index_type'].startswith('IVF') else None}
    dump(path,result); print(f'{aid} READY build_s={build_s:.3f} bytes={temp.with_name("index.faiss").stat().st_size}',flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('asset_id'); prepare(p.parse_args().asset_id)
