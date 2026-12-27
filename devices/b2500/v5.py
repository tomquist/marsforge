"""Compose only reviewed native objects within the exact V232 local profile."""
from struct import pack
from . import discovery, reclaim, regulation, v5balance

KEYS = reclaim.KEYS | regulation.KEYS | {'balance_alert_mv'}


def layout(options):
    parts, fixed = {}, {}
    if 'balance_alert_mv' in options:
        if options.get('mqtt_controls') is not True:
            raise ValueError('balance telemetry requires native controls discovery')
        code = discovery.sections(True, True)
        parts.update(balance=v5balance.configure(code['v5balance'], options),
                     extension=code['extension'], telemetry=code['telemetry'],
                     settings=pack('<HHH', *regulation.parameters(options)))
        fixed.update(balance=reclaim.BASE, extension=0x2EE00, telemetry=reclaim.CLOUD_BASE,
                     settings=0x2F020)
    policy = regulation.payload(options)
    if policy:
        parts['regulation'] = policy
        fixed['regulation'] = regulation.BASE
    locations, payload, cloud = reclaim.allocate(parts, fixed)
    return {name: (hex(addr), len(parts[name])) for name, addr in locations.items()}, payload, cloud


def edits(image, options):
    if options.get('reclaim_flash') is not True:
        raise ValueError('v5 settings require reclaim_flash')
    _, payload, cloud = layout(options)
    yield from regulation.edits(image, options)
    yield from reclaim.edits(image, options, payload, cloud)
