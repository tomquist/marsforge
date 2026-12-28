"""Cold-boot every distinct page boundary captured during strict install and restore."""
import argparse
import gc
import json
from pathlib import Path
import sys
from devices.b2500 import build, differential, ota


def exercise(bundle):
    stock, patched = build.check(bundle)
    if build.digest(stock[:ota.HEADER]) not in ota.LOADERS:
        raise ValueError('requires a known BLE loader')
    snapshots, evidence, complete = {}, {}, {}
    total = (len(stock) - ota.APP) // ota.PAGE
    source = stock
    for direction, target in [('install', patched), ('restore', stock)]:
        def checkpoint(page, flash):
            cut = ota.APP + page * ota.PAGE
            if (flash[:ota.APP] != stock[:ota.APP] or flash[ota.APP:cut] != target[ota.APP:cut]
                    or flash[cut:len(target)] != source[cut:len(target)]
                    or int.from_bytes(flash[ota.RECORD+16:ota.RECORD+20], 'little') != 2):
                raise ValueError(f'unexpected flash contents at {direction} page {page}')
            key = build.digest(flash)
            snapshots.setdefault(key, flash)
            row = evidence.setdefault(key, {'install': [], 'restore': []})
            row[direction].append(page)

        source, complete[direction] = ota._simulate(direction, source, target, strict=True,
                                                    checkpoint=checkpoint)
        if sorted(p for row in evidence.values() for p in row[direction]) != list(range(total+1)):
            raise ValueError('missing or duplicate page')
    if source[:len(stock)] != stock:
        raise ValueError('restore mismatch')
    recovery = {}
    for i, (key, flash) in enumerate(snapshots.items(), 1):
        print(f'cold boot {i}/{len(snapshots)}', file=sys.stderr, flush=True)
        # Finish one mixed-image recovery per direction. All other states must
        # accept a new stock transfer without a second pending-record write.
        mixed = flash[ota.APP:len(stock)] not in (stock[ota.APP:], patched[ota.APP:])
        direction = next((d for d in complete if evidence[key][d] and d not in recovery), None)
        full = mixed and direction is not None
        out, result = ota._simulate('recover', flash, stock, strict=True, pending=False, probe=not full)
        if full:
            if out[:len(stock)] != stock:
                raise ValueError('cold recovery mismatch')
            recovery[direction] = key
        elif out[:len(stock)] != flash[:len(stock)] or not result['handshake']:
            raise ValueError('unexpected distribution write or failed handshake')
        evidence[key]['result'] = result
        gc.collect()
    if set(recovery) != set(complete):
        raise ValueError('missing a full mixed-image recovery')
    return dict(revision=differential.revision(), stock=build.digest(stock), candidate=build.digest(patched),
                transfers=complete, boundaries=total+1, full_recoveries=recovery, cold=evidence)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    print(json.dumps(exercise(parser.parse_args().bundle), indent=2))
