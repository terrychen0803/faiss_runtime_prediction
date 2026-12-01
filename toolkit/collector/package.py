import datetime,fcntl,tarfile
from common import *
no_root()
lock=(ROOT/'runs/.collector.lock').open('a'); fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
from summarize import summarize
summarize()
name='faiss_native_clean_'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.tar'
output=ROOT/'exports'/name; partial=output.with_suffix('.partial')
with tarfile.open(partial,'w') as archive:
    for name in ['node.py','node_contract.json','offline_assets.json','configs','scripts','assets','runs','features','analysis','logs','README.md','environment.lock','environment_runtime.json','PROTOCOL.json','ASSETS.json','PMU_CAPABILITIES.json','COLLECTION_SUMMARY.json']:
        path=ROOT/name
        if path.exists():
            archive.add(path,arcname='faiss_runtime_prediction/'+name,filter=lambda info: None if info.isfifo() or '__pycache__' in info.name or Path(info.name).name in ('.collector.lock','.workflow.lock') else info)
with tarfile.open(partial,'r') as check:
    names=set(check.getnames())
    for required in ['COLLECTION_SUMMARY.json','ASSETS.json','PMU_CAPABILITIES.json','environment.lock','PROTOCOL.json','README.md']:
        if 'faiss_runtime_prediction/'+required not in names:raise RuntimeError('Required archive member missing: '+required)
partial.replace(output);checksum=sha(output);Path(str(output)+'.sha256').write_text(checksum+'  '+output.name+'\n')
dump(ROOT/'exports'/'LATEST_ARCHIVE.json',{'path':str(output),'bytes':output.stat().st_size,'sha256':checksum,'collection_status':read(ROOT/'COLLECTION_SUMMARY.json')['status']})
print(output)
