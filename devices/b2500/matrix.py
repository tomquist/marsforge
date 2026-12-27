"""Marsemu reset, image and FC41D contract checks across the pinned corpus."""
import argparse
from multiprocessing import Pool
import json
from pathlib import Path
import tempfile

from .build import activate, build, digest, save
from .catalog import CATALOG, commands, identify

RECIPE = dict(ble_advertising_units=200, mqtt_keepalive_s=45)


def exercise(image, entry):
    from marsemu import Emulator
    e = Emulator(image)
    if not e.profile.name.startswith('b2500'):
        raise ValueError(f'unexpected model {e.profile.name}')
    # A reset smoke test exercises the initial firmware instructions only.
    # It does not claim that the application reached the radio on its own.
    e.run(0.005)
    if not 0x08000000 <= e.machine.pc < 0x08000000 + len(image):
        raise ValueError(f'unexpected PC {e.machine.pc:#x}')
    if entry['layout'] == 'migration':
        return 'migration reset'
    # Feed the exact two literals read back from emulated flash to a
    # fresh FC41D parser on the same board. No network or MCU call injection.
    from marsemu.fc41d.module import Fc41d
    module = Fc41d(e.machine)
    responses = []
    module.send = lambda data, *args, **kwargs: responses.append(data)
    for offset, raw in commands(image, entry['app']):
        command = bytes(e.machine.read(e.base + offset, len(raw)))
        if command != raw:
            raise ValueError('flash readback mismatch')
        module.on_tx(command[:-1])
    if responses.count(b'\r\nOK\r\n') != 2 or module.mqtt[0].cfg.get('keepalive') != ['45']:
        raise ValueError('command parser mismatch')
    return 'reset + FC41D replay'


def check_one(pair):
    sha, path = pair
    stock = path.read_bytes()
    if digest(stock) != sha:
        raise ValueError(f'wrong source for {path.name}')
    entry = identify(stock)
    result = dict(stock=sha, layout=entry['layout'], name=entry['name'])
    if entry['layout'] == 'migration':
        result['check'] = exercise(stock, entry)
    else:
        image, manifest = build(stock, RECIPE)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)/'bundle'
            save(directory, stock, image, manifest)
            activate(directory)
            result['check'] = exercise((directory/'active.bin').read_bytes(), entry)
            result['patched'] = digest(image)
            activate(directory, rollback=True)
            if (directory/'active.bin').read_bytes() != stock:
                raise ValueError('rollback mismatch')
    return result


def staged_roundtrip(pair):
    from .staged import simulate
    sha, path = pair
    stock = path.read_bytes()
    if digest(stock) != sha:
        raise ValueError(f'wrong source for {path.name}')
    image, _ = build(stock, RECIPE)
    installed, first = simulate(stock, image)
    _, second = simulate(installed, stock)
    return dict(stock=sha, name=CATALOG[sha]['name'], patched=digest(image),
                install=first, restore=second)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--jobs', type=int, default=2)
    parser.add_argument("--staged", action="store_true", help="test legacy install and restore only")
    args = parser.parse_args()
    pairs = []
    for sha, entry in CATALOG.items():
        if args.staged and entry["app"] != 0x2800:
            continue
        paths = [args.root/name for name in entry['files']]
        path = next((p for p in paths if p.is_file()), None)
        if path:
            pairs.append((sha, path))
    if not pairs:
        parser.error('no known files in supplied firmware archive')
    with Pool(processes=args.jobs, maxtasksperchild=8) as pool:
        for report in pool.imap(staged_roundtrip if args.staged else check_one, pairs):
            print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
