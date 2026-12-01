"""Unprivileged worker. Parent gates profiler before the one search pass."""
import argparse, math, os, resource, time, traceback
from common import *
os.environ.update(THREAD_ENV)
import faiss, numpy as np, psutil
from threadpoolctl import threadpool_info, threadpool_limits

def gate(path,timeout=120):
    end=time.monotonic()+timeout
    while not path.exists():
        if time.monotonic()>end: raise TimeoutError('Parent boundary gate timed out')
        time.sleep(.01)

def run(cid,mode,out):
    no_root(); c=config(cid); a=read(ROOT/'assets'/c['asset_id']/'asset.json'); out=Path(out)
    faiss.omp_set_num_threads(int(c['search_threads']))
    phases={}; t=time.monotonic(); idx=faiss.read_index(str(ROOT/a['index']['path'])); phases['index_loading_s']=time.monotonic()-t
    if c['ef_search']!='NA': idx.hnsw.efSearch=int(c['ef_search'])
    if c['nprobe']!='NA': idx.nprobe=int(c['nprobe'])
    files=a['dataset']['files']; q=np.load(ROOT/files['queries.npy']['path'],mmap_mode='r'); warm=np.load(ROOT/files['warmup.npy']['path'],mmap_mode='r')
    nq,k,batch=int(c['total_queries']),int(c['top_k']),int(c['batch_size'])
    if len(q)<nq or idx.ntotal!=int(asset(c['asset_id'])['n']): raise RuntimeError('Asset/configuration mismatch')
    # Constant resident pool for every configuration on this DB; no size-dependent query buffer.
    q=np.array(q,copy=True,order='C')
    t=time.monotonic(); idx.search(warm,k); phases['warmup_s']=time.monotonic()-t
    distances=np.empty((nq,k),dtype='float32'); ids=np.empty((nq,k),dtype='int64'); lat=np.empty(math.ceil(nq/batch),dtype='float64')
    proc=psutil.Process(); initial_pss=proc.memory_full_info().pss
    ready={'stamp':stamp(),'pid':os.getpid(),'uid':os.getuid(),'configuration':c,'identity':identity(c,a),'phases':phases,
           'thread_environment':{key:os.environ.get(key) for key in THREAD_ENV},'threadpools':threadpool_info(),
           'faiss_threads':faiss.omp_get_max_threads(),'faiss_version':faiss.__version__,'compile_options':faiss.get_compile_options(),
           'resident_query_pool_shape':q.shape,'initial_pss_bytes':initial_pss}
    dump(out/'ready.json',ready); gate(out/'go')
    before=resource.getrusage(resource.RUSAGE_SELF); start=stamp(); t0=time.perf_counter(); done=0; batches=0
    deadline=t0+20 if mode=='dry' else float('inf')
    for off in range(0,nq,batch):
        if time.perf_counter()>=deadline: break
        end=min(nq,off+batch); tick=time.perf_counter()
        D,I=idx.search(q[off:end],k)
        lat[batches]=(time.perf_counter()-tick)*1000
        distances[off:end]=D; ids[off:end]=I; done=end; batches+=1
    runtime=time.perf_counter()-t0; endstamp=stamp(); after=resource.getrusage(resource.RUSAGE_SELF)
    boundary={'source':'cooperative_boundary','search_start':start,'search_end':endstamp,'search_runtime_s':runtime,
              'total_queries':nq,'queries_completed':done,'batches_completed':batches,
              'status':'natural_completion' if done==nq else 'observation_limit',
              'minor_page_faults':after.ru_minflt-before.ru_minflt,'major_page_faults':after.ru_majflt-before.ru_majflt}
    dump(out/'search_done.json',boundary); gate(out/'finish')
    final_pss=proc.memory_full_info().pss
    t=time.monotonic(); np.savez(out/'search_output.npz',distances=distances[:done],ids=ids[:done]); np.save(out/'batch_latency_ms.npy',lat[:batches]); phases['output_serialization_s']=time.monotonic()-t
    t=time.monotonic(); ref=np.load(ROOT/files['reference.npz']['path']); RD,RI=idx.search(q[:256],k)
    recall=float(np.mean([len(set(x)&set(y[:k]))/k for x,y in zip(RI,ref['ids'])])); phases['recall_validation_s']=time.monotonic()-t
    def valid(D,I):
        return bool(np.isfinite(D).all() and (I>=0).all() and (I<idx.ntotal).all() and (np.diff(D,axis=1)>=-1e-4).all() and (np.diff(np.sort(I,axis=1),axis=1)!=0).all())
    correctness=valid(distances[:done],ids[:done]) and valid(RD,RI)
    result={**boundary,'configuration':c,'identity':ready['identity'],'protocol_version':VERSION,'mode':mode,
            'phases':phases,'qps':done/runtime if runtime>0 else None,'amortized_query_time_ms':runtime*1000/done if done else None,
            'batch_latency_ms':{name:float(value) for name,value in zip(['mean','p50','p95','p99'],[lat[:batches].mean(),*np.percentile(lat[:batches],[50,95,99])])},
            'latency_semantics':'single query API latency' if batch==1 else 'batch API latency; amortized query time is not response latency',
            'peak_rss_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024,
            'peak_pss_bytes':max(initial_pss,final_pss),'pss_sampling':'before and after search; lower bound on peak',
            'cgroup_memory_peak_bytes':None,'mask_cgroup_memory_peak':True,'cgroup_note':'no exclusive delegated cgroup available; shared cgroup telemetry is audit only',
            'index_size_bytes':a['index']['bytes'],'load_runtime_s':phases['index_loading_s'],'recall_at_k':recall,
            'search_correctness':correctness,'faiss_native_threads_in_scope':True,'exit_code':0}
    if not correctness: result['status']='correctness_failure'
    dump(out/'result.json',result)
if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('config');p.add_argument('mode',choices=['gt','dry']);p.add_argument('output'); args=p.parse_args()
    try:
        with threadpool_limits(limits=1,user_api='blas'): run(args.config,args.mode,args.output)
    except BaseException:
        Path(args.output,'worker_failure.txt').write_text(traceback.format_exc()); raise
