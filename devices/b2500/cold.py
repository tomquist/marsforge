"""Reboot distinct BLE page-boundary flash states and check the recovery handshake."""
from . import ota
from .catalog import CATALOG
from .build import build, digest
from .matrix import RECIPE
from .ota import APP, PAGE, RECORD


def states(stock, candidate, pending):
    if (pending[:len(stock)] != stock or len(pending) != 262144 or
            pending[RECORD+16:RECORD+20] != (2).to_bytes(4, 'little')):
        raise ValueError("unexpected pre-transfer flash")
    cases = {}
    for direction,source,target in [('install', stock, candidate),('restore',candidate,stock)]:
        for i in range((len(target)-APP)//PAGE+1):
            cut = APP + i*PAGE
            image = stock[:APP]+target[APP:cut]+source[cut:]+pending[len(stock):]
            key = digest(image)
            cases.setdefault(key, (image,{}))[1].setdefault(direction, []).append(i)
    return cases


def exercise(item):
    sha,path=item
    stock=path.read_bytes()
    if digest(stock) != sha:
        raise ValueError("wrong source fingerprint")
    candidate,_=build(stock, RECIPE)
    first, _ = ota._simulate('start',stock,candidate,probe=True)
    tested = {}
    for key,(flash,boundaries) in states(stock,candidate,first).items():
        # Cold boot from exact flash without setting the pending record again.
        out, result = ota._simulate('cold',flash,stock,probe=True,pending=False)
        if out[:len(stock)] != flash[:len(stock)]:
            raise ValueError('unexpected distribution write before transfer')
        tested[key] = dict(boundaries=boundaries, **result)
    return dict(stock=sha,patched=digest(candidate),name=CATALOG[sha]['name'],cold=tested)


def crosscheck(report, transfers):
    if report['stock']!=transfers['stock'] or report['patched']!=transfers['patched']:
        raise ValueError("different builds")
    for direction in ('install','restore'):
        observed = transfers[direction]['cut_states']
        tested = {key:case['boundaries'][direction] for key,case in report['cold'].items()
                  if direction in case['boundaries'] and case['handshake']}
        if observed != tested:
            raise ValueError(f"{direction} interrupted state not verified by flash hash")
