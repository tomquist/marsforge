"""Compose reviewed native objects and relocate the MQTT timing guard."""
from struct import pack
from .profile.targets import LOCAL
from . import balance, discovery, reclaim, regulation, balance_forecast

STARTUP = {'live_grid', 'quiet_discovery', 'default_schedule_w', 'balance_detail', 'accounting_retry'}
KEYS = reclaim.KEYS | regulation.KEYS | {'balance_alert_mv'} | STARTUP
# Assembled from native/quiet.s.
QUIET = bytes.fromhex('''
0d480178042915d0817a032912d00b4a128840f25233d21a418819b1511a89b2
c82907d3418a19b1511a89b2c82901d3034b1847034b1847ce7b002072780020
41f90208a5ac0108
''')


def quiet_dispatch(layout):
    """Relocate the four literal words of native/quiet.s for this controller."""
    return QUIET[:-16] + pack('<4I', layout.accounting, 0x20007872,
                             0x08000009 + layout.upload_format, 0x08000001 + layout.mqtt_task)


# Optional response guard at the two energy-counter save sites only.
# Assembled from native/accounting.s.
RETRY_BASE = 0x14810
RETRY = bytes.fromhex('''
0a490a78012a0bd1498849b1084a1288521a92b240f28f13d21a652a00d87047
10b5044b9847002010bd00009c7c002072780020a95e0208
''')


def layout(options, target=LOCAL):
    slots = reclaim.layout(target)
    parts, fixed = {}, {}
    if 'live_grid' in options and (options['live_grid'] is not True or
                                   options.get('balance_detail') is not True):
        raise ValueError('live_grid requires true and full cell diagnostics')
    if 'balance_detail' in options and options['balance_detail'] is not True:
        raise ValueError('balance_detail requires true')
    if 'balance_alert_mv' in options:
        if options.get('mqtt_controls') is not True:
            raise ValueError('balance telemetry requires native controls discovery')
        code = discovery.sections(True, True, options.get('balance_detail'), options.get('live_grid'), target=target)
        parts.update(balance=balance_forecast.configure(code['balance_forecast'], options),
                     extension=code['extension'], telemetry=code['telemetry'],
                     settings=pack('<HHH', *regulation.parameters(options)))
        fixed.update(balance=slots.base, extension=slots.base + 0x200, telemetry=slots.cloud_base,
                     settings=slots.base + 0x420)
    if (STARTUP - {'default_schedule_w'}) & options.keys():
        if 'balance_alert_mv' not in options:
            raise ValueError('startup options require adaptive discovery')
        if 'quiet_discovery' in options:
            if options['quiet_discovery'] is not True:
                raise ValueError('quiet_discovery requires true')
            parts['quiet'] = quiet_dispatch(LOCAL.binding.telemetry)
            fixed['quiet'] = discovery.entry(options)
        if 'accounting_retry' in options:
            if options['accounting_retry'] is not True or not options.get('quiet_discovery'):
                raise ValueError('accounting_retry requires true and quiet_discovery')
            parts['retry'] = RETRY
            fixed['retry'] = RETRY_BASE
    if 'default_schedule_w' in options:
        schedule(options['default_schedule_w'], target)
    policy = regulation.payload(options, target)
    if policy:
        parts['regulation'] = policy
        fixed['regulation'] = slots.base + 0x430
    locations, payload, cloud = reclaim.allocate(parts, fixed, target=target)
    layout = {name: (hex(addr), len(parts[name])) for name, addr in locations.items()}
    if options.get('live_grid'):
        for name, (start, end) in reclaim.POST.items():
            if len(code[name]) > end - start:
                raise ValueError('policy exceeds retired POST code')
            layout[name] = (hex(start), len(code[name]))
    return layout, payload, cloud


def schedule(watts, target):
    # MOV.W r1, #800 in the first factory schedule initializer.
    if target is not LOCAL or type(watts) is not int or not 50 <= watts <= 255:
        raise ValueError('default_schedule_w requires V232.2 and an integer in 50..255')
    return 0x1645E, bytes.fromhex('4ff44871'), bytes((0x4F, 0xF0, watts, 1))


def edits(image, options, target=LOCAL):
    if 'default_schedule_w' in options:
        yield schedule(options['default_schedule_w'], target)
        if not (KEYS - {'default_schedule_w'}) & options.keys():
            return
    if options.get('reclaim_flash') is not True:
        raise ValueError('native settings require reclaim_flash')
    _, payload, cloud = layout(options, target)
    if options.get('accounting_retry'):
        for site in (0x1DE96, 0x1E02E):
            yield site, balance._call(site, 0x25EA8) + b'\0\x20', balance._call(site, RETRY_BASE) + b'\0\xbf'
    if options.get('live_grid'):
        yield from reclaim.retire_post(image, discovery.sections(live=True), chain=options.get('power_controls'))
    yield from regulation.edits(image, options)
    yield from reclaim.edits(image, options, payload, cloud)
