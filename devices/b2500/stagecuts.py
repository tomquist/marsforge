"""Reboot the stock staged loader from every distinct page boundary image."""
from . import staged
from .build import digest, build
from .matrix import RECIPE
from .catalog import CATALOG


def leg(source, target):
    snapshots = {}
    groups = {}
    order = list(range(staged.APP, staged.STAGING, 2048)) + [staged.HEADER]
    addresses = []
    def observe(address, size, flash):
        if size != 2048 or address != order[len(addresses)]:
            raise ValueError(f'unexpected erase at {address:#x}, size {size}')
        n = len(addresses)
        addresses.append(address)
        cut = staged.APP + n*2048
        expected = target[staged.APP:].ljust(staged.STAGING-staged.APP,b'\xff')
        if (flash[staged.APP:cut] != expected[:cut-staged.APP] or
            flash[:staged.HEADER] != target[:staged.HEADER] or
            flash[staged.HEADER+16:staged.HEADER+20] != bytes([2,0,0,0])):
            raise ValueError('bad copy or metadata')
        key = digest(flash)
        snapshots.setdefault(key, flash)
        groups.setdefault(key, []).append(n)
    out, result = staged.simulate(source,target,checkpoint=observe)
    if addresses != order:
        raise ValueError('incomplete erase sequence')
    # First state was exercised by the uninterrupted run itself. Boot
    # every other distinct flash image without rewriting any metadata.
    for key in list(groups)[1:]:
        recovered, _ = staged.simulate(snapshots[key],target,resume=True)
        if recovered != out:
            raise ValueError(f'cold restart changed final flash at {groups[key]}')
    result.update(cut_states=groups, cold_restarts=len(groups)-1)
    return out, result


def exercise(item):
    sha,path=item
    stock=path.read_bytes()
    if digest(stock) != sha:
        raise ValueError('stock mismatch')
    candidate,_=build(stock, RECIPE)
    installed, first=leg(stock,candidate)
    _, last=leg(installed,stock)
    return dict(stock=sha,patched=digest(candidate),name=CATALOG[sha]['name'],install=first,restore=last)
