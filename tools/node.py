#!/usr/bin/env python3
"""Offline assets and independent node workspaces. No implicit index construction.
Only `run` executes searches; discovery must be explicitly requested separately.
"""
import argparse
import csv
import hashlib
import functools
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile

REPO=Path(__file__).resolve().parents[1]


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        while b:=f.read(8*1024*1024):h.update(b)
    return h.hexdigest()


def read(path):return json.loads(Path(path).read_text())


def dump(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,indent=2,allow_nan=False)+'\n')


def fingerprint():
    # Preserve machine binding without saving a hostname, username or machine ID.
    p=Path('/etc/machine-id')
    return hashlib.sha256((platform.node()+'\0'+(p.read_text().strip() if p.exists() else '')).encode()).hexdigest()


def safe(root,rel):
    p=Path(rel)
    if p.is_absolute() or '..' in p.parts:raise RuntimeError('Unsafe manifest path')
    dest=(root/p).resolve()
    if not dest.is_relative_to(root.resolve()):raise RuntimeError('Path escapes workspace')
    return dest


def manifest(root):
    m=read(root/'offline_assets.json' if (root/'node_contract.json').exists() else root/'manifests/offline_assets.json')['files']
    if not m or any(not p.startswith('assets/') for p in m):raise RuntimeError('Invalid asset manifest')
    for p in m:safe(root,p)
    return m


def verify_assets(root):
    files=manifest(root)
    for rel,info in files.items():
        p=safe(root,rel)
        if not p.is_file() or p.stat().st_size!=info['bytes'] or sha(p)!=info['sha256']:
            raise RuntimeError('Missing/changed original asset; STOP, never rebuild: '+rel)
    return len(files)


def init(args):
    w=args.workspace.resolve()
    if not re.fullmatch(r'[A-Za-z0-9_-]+',args.node):raise RuntimeError('Use a public node label, not an address')
    # Never initialize into an existing dataset, repository, or another node workspace.
    if w.exists():raise RuntimeError('Workspace must not exist; choose a separate directory per node')
    w.mkdir(parents=True)
    source=REPO/'toolkit/collector'
    shutil.copytree(source,w/'scripts',ignore=shutil.ignore_patterns('__pycache__'))
    for rel in ['PROTOCOL.json','environment.lock','configs/assets.csv','configs/search.csv','features/schema.json']:
        p=w/rel;p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(REPO/rel,p)
    shutil.copyfile(REPO/'manifests/offline_assets.json',w/'offline_assets.json')
    shutil.copyfile(Path(__file__),w/'node.py')
    shutil.copyfile(REPO/'README.md',w/'README.md')
    for name in ['runs','logs','exports','analysis','features']:(w/name).mkdir(exist_ok=True)
    # Include executable source and fixed manifests in identity to prevent silent reuse.
    files={str(p.relative_to(w)):sha(p) for p in sorted(w.rglob('*')) if p.is_file()}
    dump(w/'node_contract.json',{'version':'portable-v1','node_label':args.node,
        'machine_fingerprint_sha256':fingerprint(),'machine':platform.machine(),'source_sha256':files})
    print(w)


def guard(args):
    w=args.workspace.resolve();c=read(w/'node_contract.json')
    if c['machine_fingerprint_sha256']!=fingerprint() or c['machine']!=platform.machine():
        raise RuntimeError('Workspace belongs to a different host; initialize a fresh workspace ON the destination')
    for rel,digest in c['source_sha256'].items():
        if sha(safe(w,rel))!=digest:raise RuntimeError('Workspace source/contract drift: '+rel)
    for line in (w/'environment.lock').read_text().splitlines():
        if not line.strip():continue
        name,version=line.split('==')
        if importlib.metadata.version(name)!=version:raise RuntimeError('Environment version mismatch: '+name)
    p=read(w/'PROTOCOL.json')
    for name,key in [('assets.csv','asset_manifest_sha256'),('search.csv','configuration_manifest_sha256')]:
        if sha(w/'configs'/name)!=p[key]:raise RuntimeError('Protocol/manifest hash drift')
    if not args.without_capabilities:
        caps=read(w/'PMU_CAPABILITIES.json')
        if caps.get('selected_backend')!='perf_stat_interval' or caps.get('machine')!=platform.machine():
            raise RuntimeError('Run this node capability discovery first')
    print('PASS node binding, source hashes, pinned dependencies and protocol')


def export_assets(args):
    root=args.source.resolve();out=args.output.resolve()
    if out.exists():raise RuntimeError('Refusing to overwrite an existing bundle')
    out.parent.mkdir(parents=True,exist_ok=True)
    files=manifest(REPO)
    with tempfile.NamedTemporaryFile(dir=out.parent,prefix='.assets-',delete=False) as tmp:partial=Path(tmp.name)
    try:
        with tarfile.open(partial,'w') as tar:
            for rel,info in files.items():
                p=safe(root,rel)
                if not p.is_file() or p.stat().st_size!=info['bytes'] or sha(p)!=info['sha256']:
                    raise RuntimeError('Source does not match RTX3090 asset hash: '+rel)
                tar.add(p,arcname=rel,recursive=False)
        partial.replace(out)
    finally:partial.unlink(missing_ok=True)
    digest=sha(out);Path(str(out)+'.sha256').write_text(digest+'  '+out.name+'\n')
    print(json.dumps({'path':str(out),'sha256':digest,'files':len(files)}))


def import_assets(args):
    w=args.workspace.resolve();files=manifest(w);archive=args.archive.resolve()
    if sha(archive)!=args.sha256:raise RuntimeError('Offline bundle SHA256 mismatch')
    if (w/'assets').exists():raise RuntimeError('Assets already present; use verify-assets; never merge unknown payloads')
    with tempfile.TemporaryDirectory(dir=w,prefix='.asset-import-') as td:
        stage=Path(td);seen=set()
        with tarfile.open(archive,'r:') as tar:
            for m in tar:
                if not m.isfile() or m.name not in files or m.name in seen:raise RuntimeError('Unexpected/duplicate/nonregular archive member')
                info=files[m.name]
                if m.size!=info['bytes']:raise RuntimeError('Asset size mismatch: '+m.name)
                p=safe(stage,m.name);p.parent.mkdir(parents=True,exist_ok=True)
                src=tar.extractfile(m)
                with p.open('xb') as dest:shutil.copyfileobj(src,dest,8*1024*1024)
                if sha(p)!=info['sha256']:raise RuntimeError('Asset SHA256 mismatch: '+m.name)
                seen.add(m.name)
        if seen!=set(files):raise RuntimeError('Incomplete asset bundle')
        (stage/'assets').rename(w/'assets')
    print('PASS imported',len(files),'original files; no build performed')


def run(args):
    w=args.workspace.resolve()
    # Shell performs sudo auth and guard in the node venv; asset verification is read-only.
    verify_assets(w)
    cmd=['bash',str(w/'scripts/run_collection.sh')]
    if args.only:cmd+=['--only',args.only]
    subprocess.run(cmd,check=True)


def accept(args):
    """Engineering gate only: original full research review remains RTX3090-specific."""
    w=args.workspace.resolve()
    guard(argparse.Namespace(workspace=w,without_capabilities=False))
    count=verify_assets(w)
    sys.path.insert(0,str(w/'scripts'))
    from collector import existing,identity,read as cr,rows
    cids=[c['config_id'] for c in rows('search.csv')]
    expected={(cid,mode,rep) for cid in cids for mode,reps in [('gt',[1,2,3]),('dry',[1])] for rep in reps}
    found=set();errors=[];warnings=[];coverage=[]
    for c in rows('search.csv'):
        a=cr(w/'assets'/c['asset_id']/'asset.json');key=identity(c,a);runtimes=[]
        for mode,reps in [('gt',[1,2,3]),('dry',[1])]:
            for rep in reps:
                p=existing(c['config_id'],mode,rep,key)
                if p is None:errors.append('Missing/invalid '+str((c['config_id'],mode,rep)));continue
                r=cr(p/'result.json');audit=cr(p/'audit.json')
                if not r['search_correctness'] or r['configuration']!=c or audit['asset_index_sha256']!=a['index']['sha256']:
                    errors.append('Correctness/asset/config mismatch '+str(p))
                start=r['search_start']['monotonic_ns'];end=r['search_end']['monotonic_ns']
                if not 0<end-start:errors.append('Invalid search boundary '+str(p))
                if mode=='gt':
                    runtimes.append(r['search_runtime_s'])
                    if audit['hardware_profiling_enabled']:errors.append('Profiled GT '+str(p))
                else:
                    if not all(v>0 for v in r['pmu_coverage'].values()):errors.append('Missing mandatory core PMU '+str(p))
                    for prefix in cr(p/'prefixes.json'):
                        cutoff=min(end,start+int(prefix['prefix_s']*1e9))
                        for sample in prefix['x_hw_pmu_samples']:
                            if not start<=sample['interval_start_monotonic_lower_ns']<=sample['interval_end_monotonic_upper_ns']<=cutoff:
                                errors.append('Future/outside-prefix interval '+str(p))
                        valid={}
                        for event in cr(w/'PMU_CAPABILITIES.json')['core_events']:
                            ss=[s for s in prefix['x_hw_pmu_samples'] if s['event']==event and not s['missing']]
                            duration=sum((s['elapsed_from_perf_start_s']-previous_elapsed(p,s))*(s['running_ratio'] or 0) for s in ss)
                            actual=prefix['audit_available_prefix_s']
                            valid[event]=duration/actual if actual>0 else None
                        coverage.append({'config_id':c['config_id'],'window_s':prefix['prefix_s'],'actual_s':prefix['audit_available_prefix_s'],
                            'complete':prefix['audit_prefix_complete'],'effective_core_coverage':min((v for v in valid.values() if v is not None),default=0)})
                found.add((c['config_id'],mode,rep))
        if len(runtimes)==3:
            cv=statistics.stdev(runtimes)/statistics.mean(runtimes)
            if cv>.1:warnings.append({'config_id':c['config_id'],'gt_cv':cv,'status':'warning_accepted'})
    attempts=list((w/'runs').glob('F*/*/attempt_*'))
    failed=[str(p.relative_to(w)) for p in attempts if (p/'failure.json').exists() or ((p/'audit.json').exists() and not cr(p/'audit.json')['accepted'])]
    if failed: warnings.append({'historical_failed_attempts':failed})
    if found!=expected:errors.append('Expected 128 unique accepted cells')
    report={'engineering_status':'FAIL' if errors else 'PASS','research_status':'REVIEW_REQUIRED',
        'note':'New-node engineering gate. Review counter definitions, scope, unit, missingness and coverage before cross-node research use; not the historical RTX3090 final acceptance.',
        'node_contract_sha256':sha(w/'node_contract.json'),'asset_files_verified':count,'accepted_cells':len(found),
        'attempts':len(attempts),'failed_attempts':failed,'warnings':warnings,'errors':errors,'coverage':coverage,
        'counter_definitions':cr(w/'PMU_CAPABILITIES.json')['definitions']}
    dump(w/'analysis/NODE_ACCEPTANCE.json',report)
    print(json.dumps({k:report[k] for k in ['engineering_status','research_status','accepted_cells','errors','warnings']},indent=2))
    if errors:raise RuntimeError('Engineering acceptance failed')


@functools.lru_cache(maxsize=64)
def elapsed_map(path):
    from pmu import parse_perf
    ts=sorted({s['elapsed_from_perf_start_s'] for s in parse_perf(path/'perf.csv')})
    return {t:ts[i-1] if i else 0 for i,t in enumerate(ts)}


def previous_elapsed(path,sample):
    # Nominal CSV interval, not uncertainty-expanded bounds.
    return elapsed_map(path)[sample['elapsed_from_perf_start_s']]


def package(args):
    w=args.workspace.resolve()
    accept(args)  # Refresh the read-only gate before archiving; do not trust a stale PASS.
    subprocess.run([str(w/'.venv/collector/bin/python'),str(w/'scripts/package.py')],check=True)


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
    for name in ['init','guard','verify-assets','import-assets','run','accept','package']:
        sp=sub.add_parser(name);sp.add_argument('--workspace',required=True,type=Path)
        if name=='init':sp.add_argument('--node',required=True)
        if name=='guard':sp.add_argument('--without-capabilities',action='store_true')
        if name=='import-assets':
            sp.add_argument('--archive',required=True,type=Path);sp.add_argument('--sha256',required=True)
        if name=='run':sp.add_argument('--only',choices=['F01'])
    sp=sub.add_parser('export-assets');sp.add_argument('--source',required=True,type=Path);sp.add_argument('--output',required=True,type=Path)
    a=p.parse_args()
    actions={'init':init,'guard':guard,'verify-assets':lambda a:print('PASS verified',verify_assets(a.workspace.resolve()),'asset files'),
        'import-assets':import_assets,'export-assets':export_assets,'run':run,'accept':accept,'package':package}
    actions[a.command](a)

if __name__=='__main__':main()
