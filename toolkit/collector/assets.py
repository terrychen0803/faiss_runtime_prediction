"""Portable version: reuse verified RTX3090 serialized assets; never construct."""
import argparse
from common import *

def prepare(aid):
    no_root()
    expected=read(ROOT/'offline_assets.json')['files']
    # Verify exact original metadata as well as payloads. No metadata rewriting.
    path=ROOT/'assets'/aid/'asset.json'
    rel=str(path.relative_to(ROOT))
    if rel not in expected or not path.is_file() or sha(path)!=expected[rel]['sha256']:
        raise RuntimeError('Missing or altered imported asset metadata; STOP, never rebuild')
    a=read(path)
    if a['asset_configuration']!=asset(aid): raise RuntimeError('Asset configuration drift')
    for info in [a['index'], *a['dataset']['files'].values()]:
        p=ROOT/info['path']
        e=expected.get(info['path'])
        if not e or not p.is_file() or p.stat().st_size!=e['bytes'] or sha(p)!=e['sha256']:
            raise RuntimeError('Missing or altered imported payload; STOP, never rebuild: '+info['path'])
    return a
if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('asset_id'); prepare(p.parse_args().asset_id)
