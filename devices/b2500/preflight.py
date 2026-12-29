"""Read-only bundle, backup and recovery artifact audit. Never authorizes a hardware write."""
import argparse
import json
from pathlib import Path
import stat
import tempfile
import struct
import sys

from .profile.targets import PAGE_EXPORT
from . import build, catalog, ota, profile, programmer, staged, composition

PAGE = programmer.PAGE
# Order is increasing review scope. These are engineering categories, not probabilities.
RISK = {
    'literal': {'fix_duplicate_h2', 'mqtt_keepalive_s', 'ble_advertising_units'},
    'communications': {'http_domain', 'http_timeout_s', 'private_clock', 'mqtt_topic_root'},
    'native_code': {'heatsink_adc', 'mqtt_host', 'mqtt_port'},
    'emulator_only': build.routing.KEYS | composition.KEYS | {'balance_status', 'local_json', 'mqtt_controls', 'mqtt_discovery', 'mqtt_publish_interval_s'},
}


def classify(options):
    groups = {level: sorted(keys.intersection(options)) for level, keys in RISK.items()}
    if not options or set(options).difference(*RISK.values()):
        raise ValueError('unclassified recipe')
    return next(level for level in reversed(groups) if groups[level])


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _read(path, limit):
    path = Path(path)
    _require(stat.S_ISREG(path.lstat().st_mode), 'input must be a regular file, not a symlink')
    with path.open('rb') as f:
        data = f.read(limit + 1)
    _require(len(data) <= limit, 'input exceeds size limit')
    return data


def _load(directory):
    stock = _read(directory / 'stock.bin', profile.SIZE)
    image = _read(directory / 'patched.bin', profile.SIZE)
    try:
        manifest = json.loads(_read(directory / 'manifest.json', 65536).decode('utf-8'),
                              object_pairs_hook=build.unique)
        _require(isinstance(manifest, dict), 'invalid manifest')
        rebuilt, expected = build.build(stock, manifest.get('options'))
    except (ValueError, RecursionError, TypeError) as exc:
        # Keep user-supplied values, hostnames and filenames out of shareable reports.
        raise ValueError('invalid stock, manifest or recipe') from exc
    _require(rebuilt == image and json.dumps(manifest, sort_keys=True) == json.dumps(expected, sort_keys=True),
             'bundle differs from reproducible build')
    active = directory / 'active.bin'
    if active.is_symlink() or active.exists():
        _require(_read(active, profile.SIZE) in (stock, image), 'unrecognized active image')
    return stock, image, expected


def _inspect(stock, image, manifest):
    entry = catalog.identify(stock)
    app = entry['app']
    _require(len(stock) == len(image) == entry['size'] and len(stock) % PAGE == 0,
             'distribution geometry mismatch')
    sp, pc = struct.unpack_from('<II', image, app)
    _require(0x20000000 < sp <= 0x20020000 and sp % 8 == 0 and pc & 1 and
             programmer.BASE + app < pc < programmer.BASE + len(image) and
             image[app:app+256] == stock[app:app+256], 'application vector mismatch')
    paths = {ota.APP: 'ble_recovery', staged.APP: 'staged_copy', 0: 'file_only'}
    _require(app in paths and entry['layout'] != 'migration', 'unsupported application layout')
    permitted = bytearray(len(image))
    if app:
        h = app - PAGE
        length, checksum = struct.unpack_from('<II', image, h)
        _require(length == len(image) - app and (sum(image[app:]) + checksum) % (1 << 32) == 0xffffffff,
                 'application header mismatch')
        _require(image[:h] == stock[:h] and image[h:h+4] == stock[h:h+4] and
                 image[h+8:app] == stock[h+8:app], 'loader or metadata changed')
        fingerprint = build.digest(image[:h])
        if app == staged.APP:
            _require(fingerprint == staged.LOADER and len(image) <= staged.STAGING,
                     'unsupported staged loader or size')
        else:
            _require(fingerprint in ota.LOADERS, 'unsupported BLE loader')
        permitted[h+4:h+8] = bytes([1])*4
    for edit in manifest['edits']:
        start = int(edit['offset'], 16)
        stop = start + edit['size']
        _require(app <= start < stop <= len(image) and not any(permitted[start:stop]),
                 'invalid edit extent')
        permitted[start:stop] = bytes([1])*(stop-start)
    diff = [i for i, (a, b) in enumerate(zip(stock, image)) if a != b]
    _require(diff and all(permitted[i] for i in diff), 'undeclared or missing changes')
    pages = sorted({i // PAGE * PAGE for i in diff})
    return dict(layout=paths[app], app_offset=hex(app), vector_check=True,
                loader_sha256=build.digest(image[:app-PAGE]) if app else None,
                checksum_check=True if app else None, changed_bytes=len(diff),
                changed_page_offsets=[hex(p) for p in pages]), pages


def _decode_hex(data, expected, pages):
    """Independently decode the workshop's strict sparse Intel HEX subset."""
    address = None
    chunks = {}
    needed = {page + i for page in pages for i in range(0, PAGE, 16)}
    lines = data.decode('ascii').splitlines()
    _require(lines and lines[-1] == ':00000001FF', 'missing HEX end marker')
    for line in lines[:-1]:
        _require(line.startswith(':') and len(line) in (15, 43), 'invalid HEX record')
        try:
            raw = bytes.fromhex(line[1:])
        except ValueError as exc:
            raise ValueError('invalid HEX encoding') from exc
        _require(len(raw) >= 5 and raw[0] == len(raw)-5 and sum(raw) % 256 == 0,
                 'invalid HEX length or checksum')
        low, kind, body = int.from_bytes(raw[1:3], 'big'), raw[3], raw[4:-1]
        if kind == 4:
            _require(low == 0 and len(body) == 2, 'invalid address extension')
            address = int.from_bytes(body, 'big') << 16
            continue
        _require(kind == 0 and address is not None and len(body) == 16, 'unexpected HEX record')
        pos = address + low - programmer.BASE
        _require(pos in needed and pos not in chunks, 'HEX record outside plan or duplicated')
        _require(body == expected[pos:pos+16], 'HEX data mismatch')
        chunks[pos] = body
    _require(chunks.keys() == needed, 'incomplete HEX pages')
    # Require the canonical page order and bank changes used by the rehearsal.
    _require(data.decode('ascii').replace('\r\n', '\n') == programmer.hex_image(expected, pages),
             'HEX order or address extensions differ from expected export')
    return {p: b''.join(chunks[i] for i in range(p, p+PAGE, 16)) for p in pages}


def _rehearse(backup, candidate, pages, install, restore):
    """Prove sparse-file coverage at erase and record boundaries, entirely in RAM."""
    def restored(state):
        copy = bytearray(state)
        for p in pages:
            copy[p:p+PAGE] = restore[p]
        _require(copy == backup, 'sparse restore leaves changes outside backup')

    state = bytearray(backup)
    count = 0
    for target, patch in ((candidate, install), (backup, restore)):
        for p in pages:
            state[p:p+PAGE] = b'\xff'*PAGE
            restored(state)
            count += 1
            for i in range(0, PAGE, 16):
                state[p+i:p+i+16] = patch[p][i:i+16]
                restored(state)
                count += 1
        _require(state == target, 'unexpected full flash contents in file rehearsal')
    return count


def _recovery_files(stock, image, changed, backups, pages, installed, restored):
    _require(len(backups) == 2, 'supply two complete backup files')
    files = [Path(p) for p in (*backups, installed, restored) if p is not None]
    _require(len({(p.stat().st_dev, p.stat().st_ino) for p in files}) == len(files),
             'readback files must be distinct')
    backup, second = (_read(p, programmer.FLASH) for p in backups)
    _require(len(backup) == programmer.FLASH and backup == second, 'full backup mismatch')
    _require(backup[:profile.SIZE] == stock, 'stock does not match backup')
    state = int.from_bytes(backup[ota.RECORD+16:ota.RECORD+20], 'little')
    _require(state in (0, 0xffffffff), 'pending or unrecognized update record')
    candidate = image + backup[profile.SIZE:]
    _require(all(ota.HEADER <= p < profile.SIZE for p in changed), 'protected page in plan')
    decoded = []
    for name, target in [('install', candidate), ('restore', backup)]:
        data = (programmer.hex_image(target, changed).encode('ascii') if pages is None else
                _read(Path(pages) / (name+'.hex'), 1024*1024))
        decoded.append(_decode_hex(data, target, changed))
    points = _rehearse(backup, candidate, changed, *decoded)
    if installed is not None:
        _require(_read(installed, programmer.FLASH) == candidate, 'install readback mismatch')
    if restored is not None:
        _require(_read(restored, programmer.FLASH) == backup, 'restore readback mismatch')
    source = 'generated_in_memory' if pages is None else 'provided'
    return dict(backups_match=True, backup_sha256=build.digest(backup),
                expected_install_sha256=build.digest(candidate), sparse_files=source,
                covered_file_boundaries=points,
                install_readback=True if installed is not None else None,
                restore_readback=True if restored is not None else None)


def audit(directory, *, backups=(), pages=None, installed=None, restored=None):
    stock, image, manifest = _load(Path(directory))
    checks, changed = _inspect(stock, image, manifest)
    options = manifest['options']
    risk = classify(options)
    eligible = manifest['stock_sha256'] in PAGE_EXPORT and risk != 'emulator_only'
    files = None
    if backups or any(x is not None for x in (pages, installed, restored)):
        _require(eligible, 'no programmer file review for this image or recipe')
        files = _recovery_files(stock, image, changed, backups, pages, installed, restored)
    from .space import measure
    return dict(space=measure(stock,image,manifest),stock_sha256=manifest['stock_sha256'], sha256=manifest['sha256'],
                profile=manifest['profile'], risk=risk,
                option_groups={k: sorted(v.intersection(options)) for k, v in RISK.items() if v.intersection(options)},
                image_checks=checks, programmer_file_review_supported=eligible,
                file_rehearsal=files, physical_install='blocked',
                unverified=['hardware_identity_and_geometry', 'backup_provenance', 'external_configuration',
                            'independent_physical_recovery', 'electrical_and_thermal_safety'])


def catalog_audit(root):
    """Use a temporary private directory to preflight each distinct portable build."""
    from .matrix import RECIPE
    reports = []
    for sha, entry in catalog.CATALOG.items():
        stock = _read(Path(root) / entry['files'][0], profile.SIZE)
        _require(build.digest(stock) == sha, 'archive fingerprint mismatch')
        if entry['layout'] == 'migration':
            reports.append(dict(stock_sha256=sha, profile=entry['name'], status='migration_excluded'))
            continue
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / 'bundle'
            build.save(directory, stock, *build.build(stock, RECIPE))
            result = audit(directory)
            reports.append(dict(stock_sha256=sha, sha256=result['sha256'], profile=result['profile'],
                                risk=result['risk'], checks=result['image_checks'], status='bundle_checked'))
    return dict(physical_install='blocked', recipe=RECIPE, reports=reports)


def marsemu_rehearsal(directory):
    """Use two fresh emulators to exercise the review path including exported files."""
    from marsemu import Emulator
    from marsemu.fc41d.net import Network
    first = audit(directory)
    _require(first['programmer_file_review_supported'], 'no programmer file review for this image or recipe')
    directory = Path(directory)
    stock = _read(directory / 'stock.bin', profile.SIZE)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        files = [root/'a', root/'b']
        for path in files:
            device = Emulator(stock, uid=bytes(range(12)), idle_skip=False,
                              network=Network(http='offline', mqtt='offline', sockets='offline'))
            device.run(0.005)
            path.write_bytes(device.machine.flash_bytes())
        backup = files[0].read_bytes()
        candidate, pages = programmer.prepare(directory, backup)
        for purpose, target in [('install', candidate), ('restore', backup)]:
            (root/(purpose+'.hex')).write_text(programmer.hex_image(target, pages), encoding='ascii')
        report = audit(directory, backups=files, pages=root)
        _require(first['sha256'] == report['sha256'], 'bundle changed during review')
    report['fixture'] = ('Two independent Marsemu power-on snapshots after 5 ms, synthetic UID 00 through 0b. '
                         'Offline sparse HEX file rehearsal only.')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', nargs='?', type=Path)
    parser.add_argument('--archive', type=Path, help='audit portable builds across an entire stock archive')
    parser.add_argument('--marsemu', action='store_true', help='rehearse with synthetic Marsemu snapshots')
    parser.add_argument('--backups', type=Path, nargs=2, metavar=('A', 'B'))
    parser.add_argument('--pages', type=Path, help='directory containing install.hex and restore.hex')
    parser.add_argument('--installed', type=Path, help='optional halted post-install full readback')
    parser.add_argument('--restored', type=Path, help='optional halted post-restore full readback')
    parser.add_argument('--require-rehearsal', action='store_true',
                        help='fail unless both backup files and both exported HEX files were checked')
    args = parser.parse_args()
    try:
        if args.archive is not None:
            if args.bundle or args.marsemu or args.backups or args.pages or args.installed or args.restored or args.require_rehearsal:
                parser.error('--archive must be used alone')
            print(json.dumps(catalog_audit(args.archive), indent=2))
            return 0
        if not args.bundle:
            parser.error('provide a bundle directory or --archive')
        if args.marsemu:
            if args.backups or args.pages or args.installed or args.restored or args.require_rehearsal:
                parser.error('--marsemu cannot be combined with device file checks')
            report = marsemu_rehearsal(args.bundle)
        else:
            report = audit(args.bundle, backups=args.backups or (), pages=args.pages,
                           installed=args.installed, restored=args.restored)
            if args.require_rehearsal and args.pages is None:
                raise ValueError('file rehearsal requires two backups and an exported page directory')
    except (OSError, ValueError, ImportError) as exc:
        reason = 'unreadable input' if isinstance(exc, OSError) else str(exc)
        print(json.dumps(dict(error=reason, physical_install='blocked')), file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
