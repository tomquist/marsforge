"""Run a registered MCU family's command line interface."""
import argparse
from importlib import import_module

from devices import FAMILIES


def main(argv=None):
    parser = argparse.ArgumentParser(prog="marsforge", description=__doc__)
    parser.add_argument("family", choices=sorted(FAMILIES))
    parser.add_argument("arguments", nargs=argparse.REMAINDER, help="use FAMILY --help for commands")
    args = parser.parse_args(argv)
    cli = import_module(FAMILIES[args.family] + ".__main__")
    return cli.main(args.arguments, prog=f"marsforge {args.family}")


if __name__ == "__main__":
    raise SystemExit(main())
