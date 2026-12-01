#!/usr/bin/env python3
"""Inspect staged blobs, not working-tree approximations. Never print matched secrets."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


def git(*args):return subprocess.check_output(['git',*args])


def main():
    p=argparse.ArgumentParser();p.add_argument('--private-term',action='append',default=[]);a=p.parse_args()
    files=git('diff','--cached','--name-only','--diff-filter=ACMR','-z').decode().split('\0')
    files=[f for f in files if f];issues=[];total=0;largest=0;python=0;shell=0
    patterns=[('user directory',r'/(?:home|Users)/[^/\s]+'),
      ('private IPv4',r'(?<![\d.])(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})(?![\d.])'),
      ('credential',r'(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN (?:OPENSSH |RSA |EC |DSA )?PRIVATE KEY-----)'),
      ('secret assignment',r'''(?i:password|api_key|access_token)\s*[=:]\s*["'][^"'\n]{8,}["']''')]
    patterns += [('private term',re.escape(t)) for t in a.private_term]
    blocked={'.tar','.gz','.tgz','.zip','.npy','.npz','.faiss','.index','.sqlite','.sqlite3','.nsys-rep','.ncu-rep','.pem','.key','.pyc'}
    for name in files:
        b=git('show',':'+name);total+=len(b);largest=max(largest,len(b))
        if len(b)>1024*1024:issues.append((name,'blob exceeds 1 MiB publication limit'))
        if Path(name).suffix in blocked or any(s in Path(name).parts for s in ['assets','runs','exports','logs','.venv','.ssh','.aws']):
            issues.append((name,'forbidden raw/private artifact'))
        try:s=b.decode('utf-8')
        except UnicodeError:issues.append((name,'non-UTF8 blob'));continue
        for label,pattern in patterns:
            if re.search(pattern,s):issues.append((name,label))
        try:
            if name.endswith('.py'):ast.parse(s,filename=name);python+=1
            if name.endswith('.sh'):
                subprocess.run(['bash','-n'],input=b,check=True,capture_output=True);shell+=1
        except (SyntaxError,subprocess.CalledProcessError):issues.append((name,'syntax check failed'))
    mapping=json.loads(git('show',':provenance/PUBLICATION_MAP.json'))
    for e in mapping['files']:
        if hashlib.sha256(git('show',':'+e['public_path'])).hexdigest()!=e['public_sha256']:
            issues.append((e['public_path'],'public provenance hash mismatch'))
    subprocess.run(['git','diff','--cached','--check'],check=True)
    print(json.dumps({'status':'FAIL' if issues else 'PASS','staged_files':len(files),'total_blob_bytes':total,
        'largest_blob_bytes':largest,'python_syntax_files':python,'shell_syntax_files':shell,
        'provenance_mappings_verified':len(mapping['files']),'issues':issues},indent=2))
    if issues:sys.exit(1)

if __name__=='__main__':main()
