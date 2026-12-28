"""Stream a local radio OTA image over Bluetooth with a dedicated UART relay."""
import argparse
import asyncio
from dataclasses import asdict
from hashlib import sha256
import json
import os
import secrets
from pathlib import Path
import re
import sys
from subprocess import CalledProcessError

from .stream import BLOCK, LIMIT, Plan
from .transport import Bench, transfer


def read_plan(raw, approved):
    if sha256(raw).hexdigest() != approved:
        raise ValueError('plan hash does not match local approval')
    value = json.loads(raw)
    if not isinstance(value, dict) or set(value) != {'digest', 'size', 'blocks'}:
        raise ValueError('invalid relay plan')
    size, blocks = value['size'], value['blocks']
    if (type(size) is not int or not 96 < size <= LIMIT or not isinstance(blocks, list)
            or len(blocks) != (size + BLOCK - 1) // BLOCK
            or not all(isinstance(s, str) and re.fullmatch('[0-9a-f]{64}', s)
                       for s in [value['digest'], *blocks])):
        raise ValueError('invalid relay plan')
    return Plan(size, value['digest'], tuple(blocks))


def progress(n, total):
    print(f'\r{n:,} / {total:,} bytes staged', file=sys.stderr, end='\n' if n == total else '', flush=True)


def main(argv=None, prog='marsforge fc41d'):
    parser = argparse.ArgumentParser(prog=prog, description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    prepare = commands.add_parser('prepare', help='check an OTA RBL and write a hash-only relay plan')
    prepare.add_argument('image', type=Path)
    prepare.add_argument('plan', type=Path)
    sim = commands.add_parser('simulate', help='stream through the actual radio firmware in Marsemu')
    sim.add_argument('stock', type=Path)
    sim.add_argument('image', type=Path)
    sim.add_argument('--chunk', type=int, default=384)
    relay = commands.add_parser('relay', help='arm one update on an isolated stock 202409 bench module')
    relay.add_argument('port')
    relay.add_argument('plan', type=Path)
    relay.add_argument('--approve-plan', required=True, metavar='SHA256')
    send = commands.add_parser('send', help='send firmware bytes to the armed relay over BLE')
    send.add_argument('address')
    send.add_argument('image', type=Path)
    send.add_argument('--chunk', type=int, default=128)
    key = commands.add_parser('activation-key', help='create a private on-demand activation file')
    key.add_argument('path', type=Path)
    build = commands.add_parser('build-mcu', help='build a dedicated or on-demand B2500 relay')
    from devices.b2500.relay import DEFAULT_RADIO, RADIOS
    build.add_argument('--starting-radio', choices=RADIOS, default=DEFAULT_RADIO,
                       help='archive version of the installed FC41D firmware')
    build.add_argument('stock_mcu', type=Path)
    build.add_argument('image', type=Path)
    build.add_argument('output', type=Path)
    native = commands.add_parser('simulate-mcu', help='run both processors in strict Marsemu')
    native.add_argument('mcu', type=Path, help='maintenance image from build-mcu')
    native.add_argument('stock', type=Path, help='starting FC41D radio firmware')
    native.add_argument('image', type=Path)
    native.add_argument('--chunk', type=int, default=396)
    central = commands.add_parser('send-mcu', help='stream to the MF_B2500 maintenance service')
    central.add_argument('address')
    central.add_argument('image', type=Path)
    central.add_argument('--chunk', type=int, default=128)
    for command in (build, native, central):
        command.add_argument('--activation-file', type=Path,
                             help='enable on-demand mode with a file created by activation-key')
    args = parser.parse_args(argv)
    try:
        if args.command == 'activation-key':
            with os.fdopen(os.open(args.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as out:
                out.write(secrets.token_bytes(16))
            return
        activation = args.activation_file.read_bytes() if getattr(args, 'activation_file', None) else None
        if args.command == 'relay':
            plan = read_plan(args.plan.read_bytes(), args.approve_plan)
            import serial
            with serial.Serial(args.port, 115200, timeout=.1, write_timeout=5) as port:
                Bench(port).receive(plan, lambda: print('Ready. Connect to MF_FC41D now.', flush=True), progress)
            print('QFOTA submitted. Confirm the installed version after reboot.')
            return
        image = args.image.read_bytes()
        plan = Plan.from_image(image)
        if args.command == 'build-mcu':
            from devices.b2500.relay import build as build_relay
            result, manifest = build_relay(args.stock_mcu.read_bytes(), image, radio=args.starting_radio,
                                           activation=activation)
            with args.output.open('xb') as f:
                f.write(result)
            print(json.dumps(manifest, indent=2))
        elif args.command == 'simulate-mcu':
            from .native import simulate
            print(json.dumps(simulate(args.mcu.read_bytes(), args.stock.read_bytes(), image,
                                      args.chunk, progress, activation=activation), indent=2))
        elif args.command == 'prepare':
            raw = (json.dumps(asdict(plan), indent=2) + '\n').encode()
            with args.plan.open('xb') as f:
                f.write(raw)
            print(json.dumps(dict(image_sha256=plan.digest, plan_sha256=sha256(raw).hexdigest(),
                                  bytes=plan.size, blocks=len(plan.blocks)), indent=2))
        elif args.command == 'simulate':
            from .simulation import simulate
            print(json.dumps(simulate(args.stock.read_bytes(), image, args.chunk, progress), indent=2))
        else:
            asyncio.run(transfer(args.address, image, args.chunk, progress, native=args.command == 'send-mcu',
                                 activation=activation))
            if activation is not None:
                print('Every block acknowledged and normal BLE is advertising again. Verify the installed version.')
            else:
                print('Every block acknowledged. Check the relay and verify the installed version.')
    except (CalledProcessError, ImportError, OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
