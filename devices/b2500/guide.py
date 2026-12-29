"""One catalogue for file-specific feature selection, review and compilation."""
from dataclasses import dataclass
from pathlib import Path
import shlex

from . import build, catalog, discovery
from .profile.targets import BASIC, LOCAL, TARGETS


@dataclass(frozen=True)
class Feature:
    title: str
    effect: str
    options: dict
    needs: tuple = ()


# A numeric or string default is an editable field. True denotes a fixed edit.
FIELDS = {
    'soc_min': 'Stop battery output at or below (%)',
    'soc_max': 'Stop solar charging at or above (%)',
    'passthrough': 'Solar routing (auto, off or direct)',
    'mqtt_host': 'MQTT server address',
    'mqtt_port': 'Server port (1–65535)',
    'mqtt_topic_root': 'Message prefix (up to 11 characters)',
    'http_domain': 'Domain without region (up to 12 characters)',
    'mqtt_keepalive_s': 'Seconds (10–99)',
    'ble_advertising_units': 'Radio interval (100–999 units)',
    'mqtt_publish_interval_s': 'Seconds between reports (10–30)',
    'balance_alert_mv': 'Voltage difference for a warning (1–500 mV)',
    'grid_import_w': 'Power to draw from the grid (0–100 W)',
    'grid_deadband_w': 'Ignore extra imports up to this amount (0–15 W)',
    'grid_ramp_w': 'Limit each upward correction request (50–800 W, 0 for no limit)',
    'default_schedule_w': 'Factory output setting (50–255 W)',
    'http_timeout_s': 'Seconds to wait (10–59)',
}


def catalogue(stock):
    entry = catalog.identify(stock)
    if entry['layout'] == 'migration':
        raise ValueError('This is a migration tool. Choose an original battery firmware file.')
    target = TARGETS.get(build.digest(stock))
    name = 'HMA-1 ' + target.binding.telemetry.firmware if target else entry['name']
    groups = {}
    if target:
        groups['Home Assistant'] = {
            'discovery': Feature('Show battery readings',
                'Send charge level, solar power, individual cell voltages and temperatures automatically. Adds no switches.',
                dict(mqtt_discovery=True, mqtt_publish_interval_s=10), ('local',)),
            'controls': Feature('Change battery settings',
                'Adds five controls together. Choose how to route power at full charge, allow surplus export, prioritize charging, follow a meter or change discharge depth. Power can still flow to the grid.',
                dict(mqtt_controls=True), ('discovery',)),
        }
        groups['Battery cells'] = cells = {}
        if target is LOCAL:
            cells['balance'] = Feature('Read balancing requests',
                'Show which cells the controller asks to discharge. This cannot tell whether current actually flows.',
                dict(balance_status=True))
            cells['heatsink'] = Feature('Read both heatsink sensors',
                'Add both raw readings to the electrical report. They need calibration to show degrees.',
                dict(heatsink_adc=True))
        cells['forecast'] = Feature('Estimate cell balancing',
            'Predict which cells may discharge and warn when voltages differ. This firmware includes the writable controls with these estimates. The warning never triggers balancing.',
            dict(reclaim_flash=True, balance_alert_mv=50), ('controls',))
        if target is LOCAL:
            cells['details'] = Feature('Show more cell readings',
                'Report the highest and lowest cell voltages, temperature warnings and how many cells may be balancing.',
                dict(balance_detail=True), ('forecast',))
        groups['Power output'] = power = {
            'passthrough': Feature('Control direct solar passthrough',
                'Choose direct to send solar power straight to the inverter before the battery fills. Requires surplus feed-in and can export power. Choose off to block this path or auto for normal routing.',
                dict(passthrough='off')),
            'pause-charge': Feature('Pause solar charging',
                'Turn off both solar converters. Battery output and direct solar passthrough remain available.',
                dict(inhibit_charge=True)),
            'pause-discharge': Feature('Pause battery output',
                'Turn off both battery outputs. Solar charging and direct passthrough remain available. Standby still uses power.',
                dict(inhibit_discharge=True)),
            'reserve': Feature('Keep a battery reserve',
                'Stop battery output at the selected charge level. Resume two percentage points above it.',
                dict(soc_min=20)),
            'ceiling': Feature('Limit solar charging',
                'Stop both solar converters at the selected charge level. Resume two percentage points below it.',
                dict(soc_max=80)),
            'power-controls': Feature('Change power settings over MQTT',
                'Set routing, pauses and charge limits together until restart. Anyone allowed to publish commands can change them. This can export power.',
                dict(power_controls=True), ('broker',)),
            'grid': Feature('Leave some household demand to the grid',
                'With a meter and adaptive mode on, a 30 W target means aiming for 420 W of output when the house uses 450 W. This cannot prevent export.',
                dict(reclaim_flash=True, grid_import_w=30, grid_deadband_w=0, grid_ramp_w=0),
                ('forecast',) if target is BASIC else ('local',)),
        }
        if target is LOCAL:
            power['live'] = Feature('Adjust the grid target in Home Assistant',
                'Change the target and tolerance until restart. This replaces periodic uploads to the manufacturer.',
                dict(live_grid=True), ('grid', 'details'))
            power['schedule'] = Feature('Lower the factory output setting',
                'Replace the initial 800 W timed schedule. Saved schedules and meter control stay unchanged.',
                dict(default_schedule_w=100))
        groups['Local data'] = network = {}
        if target is LOCAL:
            network['privacy'] = Feature('Omit identifying details from time requests',
                'Remove the device ID and versions when asking for the time. Other requests can still identify the battery.',
                dict(private_clock=True))
        network['local'] = Feature('Send readings to a local MQTT server',
            'Answer requests for battery, cell and electrical data. Requires a private message server and a local time service. The vendor app may stop working.' +
            (' Includes balancing requests, raw heatsink readings and shorter time requests.' if target is BASIC else ''),
            dict(local_json=True, **(dict(heatsink_adc=True, balance_status=True, private_clock=True)
                                     if target is BASIC else {})),
            ('broker','topics','http') + (() if target is BASIC else ('privacy','balance','heatsink')))
        network['broker'] = Feature('Change the MQTT server',
            'Redirect the connection. Credentials and encryption settings stay unchanged.',
            dict(mqtt_host='mqtt.home.arpa', mqtt_port=8883))
        network['topics'] = Feature('Rename MQTT topics',
            'Change the prefix used for commands and replies. Other apps must use the same prefix.',
            dict(mqtt_topic_root='marsforge'))
    groups['Connections'] = connections = {
        'bluetooth': Feature('Change how often Bluetooth announces the battery',
            'Larger numbers can make the battery take longer to appear nearby.', dict(ble_advertising_units=200)),
        'keepalive': Feature('Change how often MQTT checks an idle connection',
            'Shorter intervals can reveal a lost connection sooner but send more messages.', dict(mqtt_keepalive_s=45)),
        'http': Feature('Redirect web requests',
            'Change the destination for time requests and reporting. Requests remain unencrypted.' +
            ('' if target else ' This file requires exactly 12 characters.'),
            dict(http_domain='home.arpa' if target else 'battery.test')),
    }
    if target:
        connections['report'] = Feature('Fix a duplicate field name',
            'Rename the second h2 to h3 in a diagnostic report so software can read both values.',
            dict(fix_duplicate_h2=True))
    if target is LOCAL:
        connections['timeout'] = Feature('Shorten the wait for the time server',
            'A slow server may no longer reply in time.', dict(http_timeout_s=15))
        connections['quiet'] = Feature('Pause extra reports during energy saves',
            'Reduce competition for the radio. Home Assistant updates may arrive later.',
            dict(quiet_discovery=True), ('forecast',))
        connections['retry'] = Feature('Retry energy saves when the radio is busy',
            'Experimental. A power cut during a delay could lose recent totals.',
            dict(accounting_retry=True), ('quiet',))
    return name, groups


def resolve(groups, selected, values):
    features = {key: f for group in groups.values() for key, f in group.items()}
    chosen = set(selected)
    if not chosen:
        raise ValueError('Select at least one change.')
    resolved = {}

    def add(key):
        if key not in features:
            raise ValueError(f'Feature unavailable for this file: {key}')
        if key not in resolved:
            resolved[key] = features[key]
            for dep in features[key].needs:
                add(dep)

    for key in sorted(chosen):
        add(key)
    options = {k: v for feature in resolved.values() for k, v in feature.options.items()}
    defaults = {k: v for feature in features.values() for k, v in feature.options.items()}
    for key, value in values.items():
        if key not in FIELDS or key not in defaults:
            raise ValueError(f'Unknown setting: {key}')
        if isinstance(defaults[key], int):
            try:
                value = int(value)
            except ValueError:
                raise ValueError(f'Enter a whole number for {FIELDS[key]}.') from None
        if key not in options:
            if value != defaults[key]:
                owner = next(f.title for f in features.values() if key in f.options)
                raise ValueError(f'Select “{owner}” to change this value.')
            continue
        options[key] = value
    if 'discovery' in resolved and (options['http_domain'] != 'home.arpa' or options['mqtt_topic_root'] != 'marsforge'):
        raise ValueError('Home Assistant requires the domain home.arpa and the message prefix marsforge.')
    if 'local' in resolved and not discovery.local_broker(options['mqtt_host']):
        raise ValueError('Use a private IPv4 address or a server name ending in .home.arpa or .test.')
    if 'grid' in resolved and 'live' not in resolved and not any(options[k] for k in ('grid_import_w','grid_deadband_w','grid_ramp_w')):
        raise ValueError('All three values are zero. Clear the grid option to keep the original meter response.')
    return resolved, options


def guide(path):
    name, groups = catalogue(Path(path).read_bytes())
    lines = [name, 'Choose any combination. Required features are added automatically. Simulation only.']
    for title, group in groups.items():
        lines += ['', title]
        for key, feature in group.items():
            deps = ' (requires ' + ', '.join(feature.needs) + ')' if feature.needs else ''
            lines += [f'  {key} — {feature.title}{deps}', '    ' + feature.effect]
            for field, value in feature.options.items():
                if field in FIELDS:
                    lines.append(f'    --set {field}={value}   {FIELDS[field]}')
    source = shlex.quote(str(path))
    lines += ['', 'Open the local builder', f'  python -m b2500.workshop {source}',
              'Preview a combination', f'  python -m marsforge b2500 compose {source} bluetooth keepalive']
    return '\n'.join(lines)
