"""Offline corruption and interrupted-file checks on disposable copies."""
import argparse
from collections import Counter
import json
from pathlib import Path
import tempfile
from .build import activate, build, digest, save
from .catalog import CATALOG
from .matrix import RECIPE


def run(root):
    counts=Counter()
    for sha,entry in CATALOG.items():
        stock=(root/entry['files'][0]).read_bytes()
        if digest(stock)!=sha:
            raise ValueError('wrong stock source')
        if entry['layout']=='migration':
            continue
        target,m=build(stock, RECIPE)
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/'bundle'
            save(directory,stock,target,m)
            activate(directory,rollback=True)
            active=directory/'active.bin'
            scenarios=[
                ('truncated application','patched.bin',target[:-1]),
                ('appended bytes','patched.bin',target+b'\xff'),
                ('wrong original','stock.bin',target),
                ('incomplete manifest','manifest.json',b'{'),
                ('foreign active file','active.bin',b'not managed by workshop')
            ]
            for name,offset in [('vector',entry['app']),('payload',len(target)-1),
                                ('edited field',int(m['edits'][0]['offset'],16))]:
                bad=bytearray(target)
                bad[offset]^=1
                scenarios.append((name,'patched.bin',bad))
            if entry['app']:
                for name,offset in [('loader',0),('size',entry['app']-2048),('checksum',entry['app']-2044)]:
                    bad=bytearray(target)
                    bad[offset]^=1
                    scenarios.append((name,'patched.bin',bad))
            for name,filename,data in scenarios:
                path=directory/filename
                old=path.read_bytes()
                path.write_bytes(data)
                before=active.read_bytes()
                try:
                    activate(directory)
                except ValueError:
                    if active.read_bytes()!=before:
                        raise ValueError('active image changed after rejection')
                    counts[name]+=1
                else:
                    raise ValueError(f'accepted {name} on {sha}')
                finally:
                    path.write_bytes(old)
            if activate(directory)!=digest(target) or activate(directory,rollback=True)!=sha:
                raise ValueError('post-test activation failed')
    return dict(status='pass',scope='File integrity and activation guard only',cases=sum(counts.values()),categories=counts)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    print(json.dumps(run(parser.parse_args().archive),indent=2))
