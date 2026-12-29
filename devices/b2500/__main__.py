import argparse
import json
from pathlib import Path

from .build import activate, build, check, digest, inspect, read_json, save


def main(argv=None, *, prog=None):
    parser = argparse.ArgumentParser(prog=prog, description='B2500 firmware workshop')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('guide', help='show compatible patches in plain language').add_argument('stock', type=Path)
    power = commands.add_parser('power-command', help='print one complete MQTT power setting without sending it')
    power.add_argument('--passthrough', choices=('auto','off','direct'), default='auto')
    power.add_argument('--pause-charge', action='store_true')
    power.add_argument('--pause-discharge', action='store_true')
    power.add_argument('--reserve', type=int, default=0)
    power.add_argument('--ceiling', type=int, default=100)
    compose = commands.add_parser('compose', help='combine features and show required changes')
    compose.add_argument('stock', type=Path)
    compose.add_argument('features', nargs='+', help='feature names from guide')
    compose.add_argument('--set', action='append', default=[], metavar='NAME=VALUE')
    compose.add_argument('--output', type=Path, help='save a bundle in a new directory after review')
    commands.add_parser('inspect', help='show exact file details and supported options as JSON').add_argument('stock', type=Path)
    commands.add_parser('web-key', help='create a private dashboard token').add_argument('path', type=Path)
    web = commands.add_parser('web', help='build a standalone read-only HTTP dashboard')
    web.add_argument('stock', type=Path)
    web.add_argument('image', type=Path)
    web.add_argument('--key', required=True, type=Path)
    loader = commands.add_parser('loader-check', help='screen BLE version or compare a loader readback')
    loader.add_argument('stock', type=Path, help='stock input for the intended integrated image')
    source = loader.add_mutually_exclusive_group(required=True)
    source.add_argument('--ble', metavar='ADDRESS', help='version only, never verifies loader bytes')
    source.add_argument('--readback', type=Path, help='trusted 28 KiB readback from this device')
    cycle = commands.add_parser('integrated-ota-emu', help='simulate integrated install and clean restore')
    cycle.add_argument('stock', type=Path)
    cycle.add_argument('image', type=Path)
    cycle.add_argument('--resident', type=Path, help='starting stock image to preserve and restore')
    combined = commands.add_parser('integrated-emu', help='stock-size integrated Marsemu image')
    combined.add_argument('stock', type=Path)
    combined.add_argument('recipe', type=Path)
    combined.add_argument('radio_image', type=Path, help='pinned FC41D update target')
    combined.add_argument('image', type=Path)
    combined.add_argument('--starting-radio', required=True)
    combined.add_argument('--activation-file', required=True, type=Path)
    combined.add_argument('--key', required=True, type=Path)
    descriptions = {
        'plan': 'preview changes without writing files',
        'build': 'save the original and modified files in a new directory',
        'trial': 'build, compare in Marsemu and select the modified file locally',
        'check': 'rebuild and verify a saved bundle',
        'install-emu': 'copy the patched image to active.bin locally',
        'rollback-emu': 'restore the original active.bin locally',
    }
    for name in ('plan', 'build', 'trial'):
        cmd = commands.add_parser(name, help=descriptions[name])
        cmd.add_argument('stock', type=Path)
        cmd.add_argument('recipe', type=Path)
        if name != 'plan':
            cmd.add_argument('directory', type=Path)
    for name in ('check', 'install-emu', 'rollback-emu'):
        commands.add_parser(name, help=descriptions[name]).add_argument('directory', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == 'power-command':
            from .routing import command
            print(command(args.passthrough, args.pause_charge, args.pause_discharge, args.reserve, args.ceiling))
            return 0
        if args.command == 'loader-check':
            from .loader_check import check as check_loader
            result = check_loader(args.stock.read_bytes(), address=args.ble,
                                  readback=args.readback.read_bytes() if args.readback else None)
            print(json.dumps(result, indent=2))
            return {'match': 0, 'unverified': 3}.get(result['status'], 1)
        if args.command == 'integrated-ota-emu':
            from .integrated import simulate_ota
            resident = args.resident.read_bytes() if args.resident else None
            report = simulate_ota(args.stock.read_bytes(), args.image.read_bytes(), resident=resident)
            print(json.dumps(report, indent=2))
        elif args.command == 'web-key':
            import os
            import secrets
            with os.fdopen(os.open(args.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w') as f:
                f.write(secrets.token_hex(16) + '\n')
        elif args.command in ('web', 'integrated-emu'):
            import os
            from .web import build as build_web
            token = bytes.fromhex(args.key.read_text().strip())
            if args.command == 'integrated-emu':
                from .integrated import build as build_integrated
                image, manifest = build_integrated(
                    args.stock.read_bytes(), args.radio_image.read_bytes(),
                    radio=args.starting_radio, activation=args.activation_file.read_bytes(),
                    token=token, options=read_json(args.recipe))
            else:
                image, manifest = build_web(args.stock.read_bytes(), token)
            with os.fdopen(os.open(args.image, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as f:
                f.write(image)
            print(json.dumps(manifest, indent=2))
        elif args.command == 'compose':
            from .guide import catalogue, resolve, FIELDS
            from .build import unique
            stock = args.stock.read_bytes()
            name, groups = catalogue(stock)
            if any('=' not in item for item in args.set):
                raise ValueError('Use --set NAME=VALUE. Run guide to see the available settings.')
            values = unique(item.split('=', 1) for item in args.set)
            resolved, options = resolve(groups, args.features, values)
            patched, manifest = build(stock, options)
            print(name, '· Simulation only')
            for key, feature in resolved.items():
                parents = [f.title for f in resolved.values() if key in f.needs]
                label = 'Selected' if key in args.features else 'Required by ' + ', '.join(parents)
                print(f'{feature.title} ({label})\n  {feature.effect}')
            for field, value in options.items():
                if field in FIELDS:
                    print(f'{FIELDS[field]}  {value}')
            if args.output:
                save(args.output, stock, patched, manifest)
                (args.output / 'recipe.json').write_text(json.dumps(options, sort_keys=True, indent=2) + '\n')
                print('Saved a private bundle in', args.output)
            else:
                print('Preview only. Add --output FOLDER to save a private bundle.')
        elif args.command == 'guide':
            from .guide import guide
            print(guide(args.stock))
        elif args.command == 'inspect':
            print(json.dumps(inspect(args.stock.read_bytes()), indent=2))
        elif args.command in ('plan', 'build', 'trial'):
            stock = args.stock.read_bytes()
            patched, manifest = build(stock, read_json(args.recipe))
            if args.command != 'plan':
                save(args.directory, stock, patched, manifest)
            if args.command == 'trial':
                from .verify import compare
                report, replies = compare(stock, patched, manifest['options'])
                with (args.directory / 'results.json').open('x') as out:
                    json.dump(report, out, indent=2)
                if replies:
                    with (args.directory / 'capture.txt').open('x') as out:
                        out.write('\n'.join(replies) + '\n')
                activate(args.directory, expected=manifest['sha256'])
            print(json.dumps(manifest, indent=2, sort_keys=True))
        elif args.command == 'check':
            print(digest(check(args.directory)[1]))
        else:
            print(activate(args.directory, args.command == 'rollback-emu'))
    except (ValueError, OSError, ImportError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
