"""Audit recorded qualification results for one or all registered families."""
import argparse
import subprocess
import sys

from devices import FAMILIES


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("family", nargs="?", choices=sorted(FAMILIES))
    parser.add_argument("--archive", help="rebuild against the selected family's local archive")
    args = parser.parse_args()
    if args.archive and not args.family:
        parser.error("--archive requires a family")
    for name in [args.family] if args.family else sorted(FAMILIES):
        command = [sys.executable, "-m", FAMILIES[name] + ".qualification"]
        if args.archive:
            command.extend(["--archive", args.archive])
        result = subprocess.run(command)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
