"""Reproducible, version-locked patch sets. No user-supplied byte offsets."""
from core import bundles
from core.bundles import digest, read_json, save, unique
from patches import apply_edits
from . import discovery, features, profile, sensors, reliability, catalog, composition


def checksum(image, app=profile.APP):
    return (~sum(image[app:]) & 0xffffffff).to_bytes(4, 'little')


def apply(image, changes, app=profile.APP):
    output = bytearray(apply_edits(image, changes, app))
    if app:
        output[app-2044:app-2040] = checksum(output, app)
    return bytes(output)


def build(image, options):
    version = profile.VERSIONS.get(digest(image))
    entry = catalog.identify(image)
    if not isinstance(options, dict) or not options:
        raise ValueError('provide a nonempty JSON object')
    if version is None:
        changes = list(catalog.portable(image, entry, options))
    else:
        changes = detailed(image, version, options)
    app = entry['app']
    result = apply(image, changes, app)
    if result == image:
        raise ValueError('no changes')
    manifest = dict(profile=f'HMA-1 V{version}' if version else entry['name'],
                    stock_sha256=digest(image), sha256=digest(result), options=options,
                    checksum=checksum(result, app)[::-1].hex() if app else None,
                    edits=[dict(offset=hex(p), size=len(o)) for p, o, n in sorted(changes) if o != n])
    return result, manifest


def detailed(image, version, options):
    local = options.get('local_json', False)
    if 'local_json' in options:
        if version != 232 or local is not True or not all(options.get(k) for k in (
                'mqtt_host', 'mqtt_topic_root', 'http_domain', 'private_clock', 'balance_status', 'heatsink_adc')):
            raise ValueError('local_json requires the V232 local MQTT, clock, balance and heatsink recipe')
    unknown = options.keys() - composition.KEYS - discovery.KEYS - {'local_json'} - features.KEYS - reliability.KEYS - {'balance_status', 'fix_duplicate_h2', 'mqtt_host', 'mqtt_port', 'http_domain', 'heatsink_adc'}
    if unknown:
        raise ValueError(f'unknown options: {sorted(unknown)}')
    changes = list(profile.network(image, options, version))
    changes.extend(features.edits({k: options[k] for k in features.KEYS if k in options}, version))
    if reliability.KEYS & options.keys():
        if version != 232:
            raise ValueError('clock privacy and HTTP timeouts require V232')
        changes.extend(reliability.edits(options))
    if 'fix_duplicate_h2' in options:
        if options['fix_duplicate_h2'] is not True:
            raise ValueError('fix_duplicate_h2 must be true')
        changes.append((0x2F16E if version == 232 else 0x2EEC2,
                        b'h1=%d,h2=%d,h2=%d', b'h1=%d,h2=%d,h3=%d'))
    if local:
        from .local_json import clock_start
        changes.extend(clock_start())
    if composition.KEYS & options.keys():
        changes.extend(composition.edits(image, options))
    if discovery.KEYS & options.keys():
        if version != 232 or any(options.get(k) is not True for k in ('balance_status', 'heatsink_adc')):
            raise ValueError('discovery requires V232 with balance and heatsink telemetry')
        changes.extend(discovery.edits(image, options))
        return changes
    if 'heatsink_adc' in options:
        if version != 232 or options['heatsink_adc'] is not True:
            raise ValueError('heatsink_adc requires true and V232')
        changes.extend(sensors.edits(image, local))
    if 'balance_status' in options:
        from .balance import edits
        if version != 232 or options['balance_status'] is not True:
            raise ValueError('balance_status requires true and V232')
        changes.extend(edits(image, local))
    if local:
        from .local_json import edits
        changes.extend(edits(image))
    return changes


def check(directory):
    return bundles.check(directory, build)


def activate(directory, rollback=False, expected=None):
    return bundles.activate(directory, build, rollback, expected)
