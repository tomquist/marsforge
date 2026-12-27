"""Offline-only experiment for HMA-1 surplus and full-pack routing under the stock timer."""
import argparse
from pathlib import Path

from . import passthrough_lab


def simulate(path):
    passthrough_lab.simulate(path, 100, adaptive=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    simulate(parser.parse_args().image)
