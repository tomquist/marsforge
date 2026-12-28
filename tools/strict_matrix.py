"""Fixed-time strict CT002 load steps across reproducible MCU and radio identities."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
from tools.grid_report import IDS
from tools.paired import hardware
from tools.strict_comparison import run


def trial(job):
    image, out, index = job
    spec = hardware(index)
    result = run(image.read_bytes(), 'meter', index + 5, hardware=spec)
    path = out / f'{index}.json'
    with path.open('x') as stream:
        json.dump(result, stream, indent=2)
        stream.write('\n')
    return index


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--ids', nargs='+', type=int, default=IDS)
    parser.add_argument('--workers', type=int, default=3)
    args = parser.parse_args()
    if args.workers < 1 or min(args.ids) < 0 or len(set(args.ids)) != len(args.ids):
        parser.error('specify unique nonnegative hardware indices and a positive worker count')
    if any((args.output / f'{i}.json').exists() for i in args.ids):
        parser.error('one or more output files already exist')
    args.output.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for index in pool.map(trial, [(args.image, args.output, i) for i in args.ids]):
            print(index, flush=True)
