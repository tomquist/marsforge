"""Audit the archived v4 campaign and render a self-contained offline dashboard."""
import argparse
from collections import Counter
import json
from pathlib import Path
from verification.records import require, index, page_count
from . import cold, ota, staged, space as capacity_report
from .build import build, digest
from .catalog import CATALOG
from .matrix import RECIPE

ROOT=Path(__file__).resolve().parents[2]
REVISION='c6917e9c7df6e7b0d642bda9de7eaca9751c7291'


def validate(record, entry, cold_record=None, stock=None):
    sha=record['stock']
    patched=record['patched']
    a,b=record['install'],record['restore']
    app=entry['app']
    targets=None
    if stock is not None:
        require(digest(stock)==sha,'archive differs from catalog')
        image,_=build(stock, RECIPE)
        require(digest(image)==patched,'different recipe or archive')
        targets=[image,stock]
    if not app:
        require(record['method']=='file only' and a['readback']==patched and b['readback']==sha,'file readback')
        return dict(route='File only',pages=0,boundaries=0,restarts=0)
    size=entry['size']-app
    count=0
    if app==ota.APP:
        require(a['input_sha256']==sha and a['flash_sha256']==b['input_sha256'],'BLE source chain')
        require(a['target_file']==patched and b['target_file']==sha,'BLE target')
        cold.crosscheck(cold_record,record)
        n=size//ota.PAGE
        for direction,leg in [('install',a),('restore',b)]:
            require(leg['direction']==direction and leg['bytes']==size and leg['reset']
                    and leg['bootloader_and_header_preserved'] and leg['pending_cleared']
                    and leg['final_ack']==ota._ack(0x52,b'\1').hex()
                    and leg['blocks_acknowledged']*ota.BLOCK==size and leg['pages_read_back']==n,
                    'BLE transfer checks')
            count+=page_count(leg,n)
        boots=len(cold_record['cold'])
        route='BLE'
        field='installed_app'
    else:
        require(a['source']==sha and a['flash']==b['source'],'staged source chain')
        n=(staged.STAGING-staged.APP)//ota.PAGE
        boots=0
        for leg in (a,b):
            require(leg['reset'] and leg['bytes']==size and leg['cold_restarts']==len(leg['cut_states'])-1,
                    'staged boot checks')
            count+=page_count(leg,n)
            boots+=leg['cold_restarts']
        route='Staged'
        field='application'
    if targets:
        for target,leg in zip(targets,(a,b)):
            require(digest(target[app:])==leg[field],'wrong transferred application')
    return dict(route=route,pages=2*n,boundaries=count,restarts=boots)


def read(path):
    return json.loads(path.read_text())


def audit(root,archive=None):
    def records(name, expected):
        return index((json.loads(l) for l in (root/(name+'.jsonl')).read_text().splitlines()),expected)
    known={k:v for k,v in CATALOG.items() if v['layout']!='migration'}
    portable=read(root/'preflight-catalog.json')
    require(portable['recipe']==RECIPE and portable['physical_install']=='blocked','wrong preflight scope')
    checks=index(portable['reports'],CATALOG,'stock_sha256')
    pairs=records('paired',known)
    space=index(read(root/'space.json')['reports'],known)
    sets={name:[k for k,e in known.items() if e['app']==app] for name,app in
          [('ble',ota.APP),('staged',staged.APP),('single',0)]}
    loaders={k:r for name,ids in sets.items() for k,r in records(name,ids).items()}
    boots=records('cold',sets['ble'])
    rows=[]
    for sha,entry in CATALOG.items():
        check=checks[sha]
        row=dict(name=entry['name'],files=entry['files'],stock=sha,size=entry['size'])
        rows.append(row)
        if sha not in known:
            require(check['status']=='migration_excluded','migration guard')
            row.update(route='Excluded',reset='Excluded',pages=0,boundaries=0,restarts=0)
            continue
        tr=loaders[sha]
        capacity=space[sha]
        require(capacity['growth']==0 and capacity['patched']==tr['patched']
                and capacity['file_bytes']==entry['size'],'capacity mismatch')
        row['padding']=capacity['largest_gap']
        require(check['status']=='bundle_checked' and check['checks']['vector_check']
                and tr['patched']==pairs[sha]['patched']==check['sha256'],'patch identity')
        data=None if archive is None else (archive/entry['files'][0]).read_bytes()
        row.update(validate(tr,entry,boots.get(sha),data))
        if data is not None:
            require(capacity_report.measure(data,*build(data,RECIPE))==capacity,'wrong portable padding')
        diff=pairs[sha]
        require(diff['status']==('review' if diff['differences'] else 'pass')
                and len(diff['baseline']['samples'])==5,'reset record inconsistent')
        row.update(patched=tr['patched'],reset=diff['status'],issues=diff['differences'],
                   edits=check['checks']['changed_bytes'],model=diff['baseline']['model'])
    totals=Counter(r['route'] for r in rows)
    for field in ('pages','boundaries','restarts'):
        totals[field]=sum(row[field] for row in rows)
    totals['reset_pass']=sum(r['reset']=='pass' for r in rows)
    reports={}
    for path in sorted(root.glob('*.json')):
        if path.name.startswith(('differential','faultfarm','trace.','soak','negative.')):
            obj=read(path)
            if path.name.startswith('differential'):
                require(obj['marsemu']==REVISION,'wrong emulator for '+path.name)
            if 'status' in obj:
                reports[path.stem]={k:obj[k] for k in ('status','issues','cases','days','compared','seconds','scope') if k in obj}
    sizes=[]
    for label,check_label,recipe in [('observatory','observatory','observatory'),
                                    ('workshop','v232','extended'),('v230','v230','lab')]:
        f=root/f'space-{label}.json'
        if not f.exists():
            continue
        size,=read(f)['reports']
        pre=read(root/f'preflight-{check_label}.json')
        require(pre['physical_install']=='blocked' and pre['space']==size
                and pre['sha256']==size['patched'] and pre['stock_sha256']==size['stock'],
                'inconsistent preflight '+label)
        if archive is not None:
            stock=(archive/known[size['stock']]['files'][0]).read_bytes()
            options=read(ROOT/'recipes'/'b2500'/(recipe+'.json'))
            require(capacity_report.measure(stock,*build(stock,options))==size,'wrong size '+label)
        sizes.append(dict(size,recipe=recipe))
    metadata=root/'write-legacy.json'
    if metadata.exists():
        interrupted=read(metadata)
        checks=[c for leg in interrupted.values() for name,c in leg['cases'].items()
                if name.startswith('0x2000-')]
        require(len(checks)==4,'legacy metadata case count')
        incomplete=sum(not (x['entered'] and x['metadata_match'] and x['app_match']) for x in checks)
        seconds=max(c.get('seconds',3) for c in checks)
        reports['metadata']=dict(cases=4,status='review' if incomplete else 'pass',
                issues=([f'{incomplete} V119 metadata cuts lacked verified entry and metadata recovery within {seconds:g} simulated seconds.']
                        if incomplete else []))
    return dict(marsemu=REVISION,hardware='unverified',sizes=sizes,totals=totals,tests=reports,
                rows=sorted(rows,key=lambda r:r['name']))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=ROOT/'verification/b2500/v4')
    parser.add_argument('--archive',type=Path)
    parser.add_argument('--html',type=Path)
    args=parser.parse_args()
    try:
        data=audit(args.root,args.archive)
        if args.html:
            template=Path(__file__).with_name('dashboard.html').read_text()
            args.html.write_text(template.replace('/*DATA*/',json.dumps(data,allow_nan=False).replace('<','\\u003c')))
        print(json.dumps({k:v for k,v in data.items() if k!='rows'},indent=2))
    except (ValueError,TypeError,OSError,KeyError) as exc:
        parser.error(str(exc))

if __name__=='__main__':
    main()
