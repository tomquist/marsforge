"""Reproducible, version-locked patch sets. No user-supplied byte offsets."""
from pathlib import Path

from core import bundles
from core.bundles import digest, read_json, save, unique
from patches import apply_edits
from .profile.targets import TARGETS
from . import discovery, features, profile, sensors, reliability, catalog, composition, routing


def checksum(image, app=profile.APP):
    return (~sum(image[app:]) & 0xffffffff).to_bytes(4, 'little')


def apply(image, changes, app=profile.APP):
    output = bytearray(apply_edits(image, changes, app))
    if app:
        output[app-2044:app-2040] = checksum(output, app)
    return bytes(output)


def build(image, options):
    target = TARGETS.get(digest(image))
    entry = catalog.identify(image)
    if not isinstance(options, dict) or not options:
        raise ValueError('provide a nonempty JSON object')
    if target is None:
        changes = list(catalog.portable(image, entry, options))
    else:
        changes = detailed(image, target, options)
    app = entry['app']
    result = apply(image, changes, app)
    if result == image:
        raise ValueError('no changes')
    manifest = dict(profile=target.name if target else entry['name'],
                    stock_sha256=digest(image), sha256=digest(result), options=options,
                    checksum=checksum(result, app)[::-1].hex() if app else None,
                    edits=[dict(offset=hex(p), size=len(o)) for p, o, n in sorted(changes) if o != n])
    return result, manifest


SHARED = routing.KEYS | features.KEYS | {'fix_duplicate_h2', 'mqtt_host', 'mqtt_port', 'http_domain'}
LOCAL_OPTIONS = (composition.KEYS | discovery.KEYS | reliability.KEYS |
                 {'local_json', 'heatsink_adc', 'balance_status'})


def supported_options(entry, target):
    if entry['layout'] == 'migration':
        return frozenset()
    if target is None:
        return catalog.PORTABLE
    if not target.native_mqtt:
        return SHARED
    if target.binding.compact:
        return SHARED | {'local_json', 'heatsink_adc', 'balance_status', 'private_clock',
                         'mqtt_discovery', 'mqtt_publish_interval_s', 'mqtt_controls',
                         'balance_alert_mv', 'grid_import_w', 'grid_deadband_w',
                         'grid_ramp_w', 'reclaim_flash'}
    return SHARED | LOCAL_OPTIONS


def inspect(image):
    entry = catalog.identify(image)
    sha = digest(image)
    target = TARGETS.get(sha)
    recipes = []
    for path in sorted((Path(__file__).parents[2] / 'recipes' / 'b2500').glob('*.json')):
        options = read_json(path)
        if options.keys() <= supported_options(entry, target):
            try:
                build(image, options)
            except ValueError:
                continue  # e.g. an unchanged setting or an incompatible string layout
            recipes.append(path.name)
    return dict(**entry, sha256=sha, detailed=target is not None, recipes=recipes,
                options=sorted(supported_options(entry, target)),
                native_mqtt=bool(target and target.native_mqtt))


def detailed(image, target, options):
    if TARGETS.get(digest(image)) is not target or target is None:
        raise ValueError('firmware mapping does not match stock image')
    unknown = options.keys() - supported_options(catalog.CATALOG[target.sha256], target)
    if unknown:
        raise ValueError(f'unsupported options for {target.name}: {sorted(unknown)}')
    mapping = target.communications
    local = options.get('local_json', False)
    if not local and options.keys() - SHARED and target.binding.compact:
        raise ValueError('this profile requires the complete local telemetry recipe')
    if 'local_json' in options:
        if local is not True or not all(options.get(k) for k in (
                'mqtt_host', 'mqtt_topic_root', 'http_domain', 'private_clock', 'balance_status', 'heatsink_adc')):
            raise ValueError('local_json requires local MQTT, clock, balance and heatsink telemetry')
    changes = list(profile.network(image, options, mapping))
    if routing.KEYS & options.keys():
        changes.extend(routing.edits(image, options, target))
    changes.extend(features.edits({k: options[k] for k in features.KEYS if k in options}, mapping))
    if reliability.KEYS & options.keys():
        changes.extend(reliability.edits(options, target=target))
    if 'fix_duplicate_h2' in options:
        if options['fix_duplicate_h2'] is not True:
            raise ValueError('fix_duplicate_h2 must be true')
        changes.append((mapping.duplicate_field,
                        b'h1=%d,h2=%d,h2=%d', b'h1=%d,h2=%d,h3=%d'))
    if local:
        from .local_json import clock_start
        changes.extend(clock_start(target.binding.telemetry))
    if composition.KEYS & options.keys():
        if target.binding.compact and 'balance_alert_mv' not in options:
            raise ValueError('compact grid settings require the adaptive recipe')
        changes.extend(composition.edits(image, options, target=target))
    if discovery.KEYS & options.keys():
        if any(options.get(k) is not True for k in ('balance_status', 'heatsink_adc')):
            raise ValueError('discovery requires balance and heatsink telemetry')
        changes.extend(discovery.edits(image, options, target=target))
        from . import radio
        changes.extend(radio.edits(image, options, target))
        return changes
    if 'heatsink_adc' in options:
        if options['heatsink_adc'] is not True:
            raise ValueError('heatsink_adc requires true')
        changes.extend(sensors.edits(image, local, layout=target.binding.telemetry))
    if 'balance_status' in options:
        from .balance import edits
        if options['balance_status'] is not True:
            raise ValueError('balance_status requires true')
        changes.extend(edits(image, local, layout=target.binding.telemetry))
    if local:
        from .local_json import edits
        changes.extend(edits(image, target.binding.telemetry))
    return changes


def check(directory):
    return bundles.check(directory, build)


def activate(directory, rollback=False, expected=None):
    return bundles.activate(directory, build, rollback, expected)
