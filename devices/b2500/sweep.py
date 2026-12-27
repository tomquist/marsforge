"""Reproduce the portable recipe qualification on all known B2500 applications."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from .catalog import CATALOG
from .build import digest
from .differential import revision
from .qualification import audit, REVISION


def write_report(folder,name,command,resume):
    dest=folder/name
    if resume and dest.exists():
        return
    temp=dest.with_suffix(dest.suffix+'.tmp')
    with temp.open('w') as stream:
        subprocess.run(command,stdout=stream,check=True)
    temp.replace(dest)


def collect(directory, target):
    rows=[json.loads(path.read_text()) for path in sorted(directory.glob('*.json'))]
    temp=target.with_suffix('.tmp')
    temp.write_text(''.join(json.dumps(row)+'\n' for row in rows))
    temp.replace(target)


def run(archive,out,jobs,resume):
    if jobs<1:
        raise ValueError('jobs must be positive')
    if revision()!=REVISION:
        raise ValueError('use the pinned Marsemu checkout to reproduce these results')
    for key,entry in CATALOG.items():
        for filename in entry['files']:
            if digest((archive/filename).read_bytes())!=key:
                raise ValueError('inconsistent archive '+filename)
    out.mkdir(mode=0o700,parents=True,exist_ok=resume)
    marker=out/'marsemu.txt'
    if marker.exists():
        if marker.read_text().strip()!=REVISION:
            raise ValueError('different revision in output directory')
    elif any(out.iterdir()):
        raise ValueError('unknown output directory')
    else:
        marker.write_text(REVISION+'\n')
    def module(name,*args):
        return [sys.executable,'-m',__package__+'.'+name,*map(str,args)]
    write_report(out,'preflight-catalog.json',module('preflight','--archive',archive),resume)
    write_report(out,'negative.json',module('negative',archive),resume)
    write_report(out,'space.json',module('space','--archive',archive),resume)
    write_report(out,'paired.jsonl',module('resetcheck',archive,'--jobs',jobs),resume)
    write_report(out,'single.jsonl',module('single',archive),resume)
    for name in ('ble','staged','cold'):
        parts=out/('parts-'+name)
        opts=[] if name=='ble' else ['--'+name]
        if resume:
            opts.append('--resume')
        subprocess.run(module('campaign',archive,parts,'--jobs',jobs,*opts),check=True)
        collect(parts,out/(name+'.jsonl'))
    results=audit(out,archive)
    subprocess.run(module('qualification','--root',out,'--html',out/'index.html'),check=True)
    return any(row['reset']=='review' for row in results['rows'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('out',type=Path)
    parser.add_argument('--jobs',type=int,default=2)
    parser.add_argument('--resume',action='store_true')
    args=parser.parse_args()
    try:
        sys.exit(int(run(args.archive,args.out,args.jobs,args.resume)))
    except (OSError,ValueError,subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
