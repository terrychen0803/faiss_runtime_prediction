"""Lightweight transport/isolation checks. No FAISS, PMU, index or workload execution."""
import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('node',Path(__file__).resolve().parents[1]/'tools/node.py')
node=importlib.util.module_from_spec(spec);spec.loader.exec_module(node)


class Safety(unittest.TestCase):
    def fixture(self,root):
        w=root/'work';w.mkdir();node.dump(w/'node_contract.json',{})
        data=b'exact existing serialized bytes'
        node.dump(w/'offline_assets.json',{'files':{'assets/A01/index.faiss':{'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}}})
        return w,data

    def bundle(self,root,data,name='assets/A01/index.faiss'):
        p=root/'bundle.tar'
        with tarfile.open(p,'w') as t:
            m=tarfile.TarInfo(name);m.size=len(data);t.addfile(m,io.BytesIO(data))
        return p

    def test_exact_import_then_refuse_merge(self):
        with tempfile.TemporaryDirectory() as td,contextlib.redirect_stdout(io.StringIO()):
            root=Path(td);w,data=self.fixture(root);p=self.bundle(root,data)
            a=argparse.Namespace(workspace=w,archive=p,sha256=node.sha(p))
            node.import_assets(a)
            self.assertEqual(node.verify_assets(w),1)
            self.assertEqual((w/'assets/A01/index.faiss').read_bytes(),data)
            with self.assertRaisesRegex(RuntimeError,'already present'):node.import_assets(a)

    def test_tamper_and_traversal_leave_no_assets(self):
        for mode in ['tamper','traversal','hash']:
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as td:
                root=Path(td);w,data=self.fixture(root)
                p=self.bundle(root,data if mode!='tamper' else b'x'*len(data),'../../outside' if mode=='traversal' else 'assets/A01/index.faiss')
                a=argparse.Namespace(workspace=w,archive=p,sha256='0'*64 if mode=='hash' else node.sha(p))
                with self.assertRaises(RuntimeError):node.import_assets(a)
                self.assertFalse((w/'assets').exists())
                self.assertFalse((root/'outside').exists())

    def test_workspace_refuses_reuse_and_binds_host(self):
        with tempfile.TemporaryDirectory() as td,contextlib.redirect_stdout(io.StringIO()):
            w=Path(td)/'new';a=argparse.Namespace(workspace=w,node='gb10')
            node.init(a)
            self.assertFalse(any((w/'runs').iterdir()))
            self.assertFalse((w/'assets').exists())
            self.assertFalse((w/'PMU_CAPABILITIES.json').exists())
            with self.assertRaisesRegex(RuntimeError,'must not exist'):node.init(a)
            with patch.object(node,'fingerprint',return_value='different-host'):
                with self.assertRaisesRegex(RuntimeError,'different host'):
                    node.guard(argparse.Namespace(workspace=w,without_capabilities=True))

    def test_missing_asset_never_builds(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);w,data=self.fixture(root)
            with self.assertRaisesRegex(RuntimeError,'never rebuild'):node.verify_assets(w)
            self.assertFalse((w/'assets').exists())

if __name__=='__main__':unittest.main()
