import csv, statistics
from common import *

def summarize():
    assets={p.parent.name:read(p) for p in sorted((ROOT/'assets').glob('A*/asset.json'))}; dump(ROOT/'ASSETS.json',{'planned':11,'ready':len(assets),'assets':assets})
    results=[]; failed=[]
    for path in sorted((ROOT/'runs').glob('F*/*/attempt_*')):
        if (path/'audit.json').exists():
            audit=read(path/'audit.json'); r=read(path/'result.json')
            row={'path':str(path.relative_to(ROOT)),**r,'audit_accepted':audit['accepted']}
            (results if audit['accepted'] else failed).append(row)
        elif (path/'failure.json').exists(): failed.append({'path':str(path.relative_to(ROOT)),**read(path/'failure.json')})
    # One valid record per full identity/repetition; retain all attempt metadata on disk.
    unique={}
    for r in results:unique[(r['identity'],r['mode'],r['path'].split('/')[2])]=r
    results=list(unique.values()); warnings=[]; configurations={}; labels=[]
    for c in rows('search.csv'):
        cid=c['config_id']; runs=[r for r in results if r['configuration']['config_id']==cid]
        gt=[r for r in runs if r['mode']=='gt']; dry=[r for r in runs if r['mode']=='dry']; runtimes=[r['search_runtime_s'] for r in gt]
        cv=statistics.stdev(runtimes)/statistics.mean(runtimes) if len(runtimes)>1 else None
        warning=bool(cv is not None and cv>.1)
        if warning:warnings.append(f'{cid}: GT runtime coefficient of variation {cv:.3f}; warning_accepted; no automatic recollection')
        configurations[cid]={'ground_truth_complete':len(gt),'dry_run_complete':len(dry),'complete':len(gt)==3 and len(dry)==1,'gt_runtime_s':runtimes,'gt_qps':[r['qps'] for r in gt],'gt_cv':cv,'quality_status':'warning_accepted' if warning else 'accepted' if len(gt)==3 and dry else 'incomplete','dry_pmu_coverage':dry[0]['pmu_coverage'] if dry else None,'paths':[r['path'] for r in runs]}
        for r in gt:labels.append({'audit_config_id':cid,'audit_run_path':r['path'],'m_work_total_queries':r['total_queries'],'m_internal_parameters':r['configuration'],'y_search_runtime_s':r['search_runtime_s'],'y_qps':r['qps'],'y_peak_rss_bytes':r['peak_rss_bytes'],'y_peak_pss_bytes':r['peak_pss_bytes'],'audit_recall_at_k':r['recall_at_k']})
    caps=read(ROOT/'PMU_CAPABILITIES.json') if (ROOT/'PMU_CAPABILITIES.json').exists() else None
    if not caps or not caps.get('selected_backend'):warnings.append('Core PMU validation pending: sudo -n perf and sudo -n nsys require an operator password; configurations after F01 must not run')
    else:warnings+=caps.get('warnings',[])
    warnings+=['cooperative_boundary; marker-free deployment not implemented','System-wide PMU includes ordinary host services; socket-wide IMC is not target-process traffic','PSS sampled only before/after search; peak is a lower bound','Exclusive cgroup memory peak unavailable; shared cgroup data retained as audit','Parallel HNSW build may be nondeterministic despite fixed input seeds; serialized index SHA256 fixes actual asset','Extended core events are capability-tested but excluded from production to limit multiplexing','No model training, loaded environment or Kubernetes changes performed']
    storage=sum(p.stat().st_size for folder in ['assets','runs','logs','features','analysis'] for p in (ROOT/folder).rglob('*') if p.is_file())
    summary={'protocol_version':VERSION,'timestamp':stamp(),'status':'complete' if len(results)==128 and len(assets)==11 else 'partial',
             'planned':{'configurations':32,'ground_truth':96,'dry_run':32,'total_cells':128,'index_assets':11},
             'completed':{'configurations':sum(x['complete'] for x in configurations.values()),'ground_truth':sum(r['mode']=='gt' for r in results),'dry_run':sum(r['mode']=='dry' for r in results),'total_cells':len(results),'index_assets':len(assets)},
             'completed_configurations':[k for k,v in configurations.items() if v['complete']],
             'incomplete_configurations':[k for k,v in configurations.items() if not v['complete']],
             'failed_configurations':sorted(set(r.get('configuration',{}).get('config_id',r['path'].split('/')[1]) for r in failed)),
             'failed_attempts':failed,'configurations':configurations,'F01_asset':assets.get('A03'),'raw_data_storage_bytes':storage,
             'warnings':warnings,'pmu_backend':caps.get('selected_backend') if caps else None,
             'resume_command':'cd <PROJECT_ROOT> && bash scripts/run_collection.sh',
             'packaging_command':'.venv/pre6g-faiss-3090/bin/python scripts/package.py',
             'scp_command':'scp exports/faiss_native_clean_*.tar exports/faiss_native_clean_*.tar.sha256 USER@DESTINATION:/DESTINATION/'}
    dump(ROOT/'COLLECTION_SUMMARY.json',summary);dump(ROOT/'analysis'/'labels.json',labels)
    dump(ROOT/'features'/'schema.json',{
        'x_hw_':'only raw observed process/host telemetry and PMU samples within prefix; counter scopes required',
        'x_device_':'static CPU/cache/RAM/NUMA/SIMD descriptors',
        'x_resource_':'externally assigned resources; separate resource-aware analysis only',
        'm_work_':'user supplied total query count; separate workload-aware analysis only',
        'm_internal_':'N, d, M, efSearch, nprobe, batch size, index ID; never hardware-only',
        'oracle_':'query progress, search phase truth and application signals; audit/oracle analysis only',
        'y_':'ground truth labels from complete unprofiled searches',
        'audit_':'identity, boundaries, provenance, correctness, recall and coverage',
        'mask_':'true means missing; unsupported values remain null',
        'hardware_only_allowlist':['x_hw_','x_device_'],'no_future_trace':True,
        'prefix_policy':'full intervals only, conservatively bounded by monotonic epoch calibration; unavailable prefixes retain their actual short duration without padding'})
    print(json.dumps({'status':summary['status'],'completed':summary['completed'],'failed_attempts':len(failed),'storage_bytes':storage},indent=2))
if __name__=='__main__':summarize()
