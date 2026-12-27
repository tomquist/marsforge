"""Generate a standalone, offline dashboard of a captured simulation."""
import argparse
from html import escape
from pathlib import Path
import re
import time

from .monitor import dashboard, decode


def render(capture, title, limit=None):
    reports = {}
    for raw in capture.read_text(encoding='ascii').splitlines():
        group, data = decode(raw, limit)
        reports[group] = time.monotonic(), data
    if not reports:
        raise ValueError('empty capture')
    html = dashboard(reports)
    html = html.replace('<meta http-equiv="refresh" content="5">', '')
    html = re.sub(r' · received [0-9]+s ago', '', html)
    return html.replace('HMA-1 / READ ONLY', 'HMA-1 / OFFLINE SNAPSHOT').replace(
        '<h1>B2500 monitor</h1>', '<h1>B2500 monitor</h1><p>' + escape(title) + '</p>')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--title', default='Recorded measurements')
    parser.add_argument('--spread-limit', type=int)
    args = parser.parse_args()
    try:
        page = render(args.capture, args.title, args.spread_limit)
        with args.output.open('x', encoding='utf-8') as target:
            target.write(page)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
