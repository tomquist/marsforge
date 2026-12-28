"""Measure occupancy within stock distribution files. Never infer extra capacity."""
import argparse
import json
from pathlib import Path
from .build import build, check, digest, read_json
from .catalog import CATALOG, identify
from .matrix import RECIPE


def gaps(size, start, edits):
    result=[]
    cursor=start
    for lo,hi in sorted(edits):
        if not 0<=lo<hi<=size:
            raise ValueError('edit outside file')
        if hi<=start:
            continue
        lo=max(start,lo)
        if lo<cursor:
            raise ValueError('overlapping tail allocations')
        if lo>cursor:
            result.append((cursor,lo))
        cursor=hi
    if cursor<size:
        result.append((cursor,size))
    return result


def measure(stock,image,manifest):
    entry=identify(stock)
    if len(image)!=len(stock) or digest(image)!=manifest['sha256'] or digest(stock)!=manifest['stock_sha256']:
        raise ValueError('size or fingerprint mismatch')
    start=len(stock.rstrip(b'\xff'))
    spans=[(int(e['offset'],16),int(e['offset'],16)+e['size']) for e in manifest['edits']]
    free=gaps(len(stock),start,spans)
    if any(image[a:b]!=stock[a:b] for a,b in free):
        raise ValueError('undeclared change to padding')
    lengths=[b-a for a,b in free]
    extra = {}
    if manifest.get('options', {}).get('reclaim_flash'):
        from . import reclaim, composition
        options = manifest['options']
        from .profile.targets import TARGETS
        layout, _, _ = composition.layout(options, TARGETS[manifest['stock_sha256']])
        capacity = reclaim.CAPACITY + (reclaim.CLOUD_CAPACITY if options.get('mqtt_discovery') else 0)
        if options.get('live_grid'):
            capacity += sum(end - start for start, end in reclaim.POST.values())
        allocated = sum(size for _, size in layout.values())
        extra['reclaimed'] = dict(capacity=capacity, allocated=allocated, free=capacity-allocated,
                                  objects={name: dict(offset=at, size=size)
                                           for name, (at, size) in layout.items()})
    return dict(**extra, stock=manifest['stock_sha256'],patched=manifest['sha256'],name=entry['name'],
                file_bytes=len(image),application_bytes=len(image)-entry['app'],growth=0,
                original_ff_tail=len(stock)-start,allocated_in_tail=len(stock)-start-sum(lengths),
                gaps=[dict(offset=hex(a),size=b-a) for a,b in free],
                unallocated_tail=sum(lengths),largest_gap=max(lengths,default=0),
                at_end=lengths[-1] if free and free[-1][1]==len(stock) else 0)


def survey(archive):
    for sha,entry in CATALOG.items():
        if entry['layout']=='migration':
            continue
        stock=(archive/entry['files'][0]).read_bytes()
        if digest(stock)!=sha:
            raise ValueError('archive mismatch')
        yield measure(stock,*build(stock,RECIPE))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--bundle',type=Path)
    source.add_argument('--archive',type=Path)
    source.add_argument('--stock',type=Path)
    parser.add_argument('--recipe',type=Path)
    args=parser.parse_args()
    if bool(args.recipe)!=bool(args.stock):
        parser.error('use --recipe with --stock')
    if args.archive:
        reports=list(survey(args.archive))
    elif args.bundle:
        original,candidate=check(args.bundle)
        reports=[measure(original,candidate,read_json(args.bundle/'manifest.json'))]
    else:
        original=args.stock.read_bytes()
        reports=[measure(original,*build(original,read_json(args.recipe)))]
    print(json.dumps(dict(scope='Unallocated 0xff padding inside the exact stock file. No hardware allocation inferred.',
                          reports=reports),indent=2))

if __name__=='__main__':
    main()
