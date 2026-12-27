import argparse
import json
from pathlib import Path

from .build import activate, build, check, digest, read_json, save


def main(argv=None, *, prog=None):
    parser = argparse.ArgumentParser(prog=prog, description='B2500 firmware workshop')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('inspect').add_argument('stock', type=Path)
    for name in ('plan', 'build', 'trial'):
        cmd = commands.add_parser(name)
        cmd.add_argument('stock', type=Path)
        cmd.add_argument('recipe', type=Path)
        if name != 'plan':
            cmd.add_argument('directory', type=Path)
    for name in ('check', 'install-emu', 'rollback-emu'):
        commands.add_parser(name).add_argument('directory', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == 'inspect':
            from .catalog import identify
            from .profile import VERSIONS
            image = args.stock.read_bytes()
            info = identify(image)
            print(json.dumps(dict(**info, sha256=digest(image), detailed=digest(image) in VERSIONS), indent=2))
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
