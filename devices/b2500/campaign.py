"""Marsemu loader qualification. All transfers stay inside the emulator."""
import argparse
from multiprocessing import Pool
import json
from pathlib import Path
from . import ota, staged
from .catalog import CATALOG
from .build import build, digest
from .matrix import RECIPE


def ble(source, target, original, direction):
    from .ota import APP, PAGE, RECORD
    states = {}
    def observe(page, flash):
        split = APP + page * PAGE
        if (flash[:APP] != original[:APP] or flash[APP:split] != target[APP:split] or
                flash[split:len(target)] != source[split:len(target)]):
            raise ValueError(f'flash prefix, loader or untouched suffix mismatch at page {page}')
        if int.from_bytes(flash[RECORD+16:RECORD+20], 'little') != 2:
            raise ValueError(f'pending state missing on page {page}')
        states.setdefault(digest(flash), []).append(page)
    output, result = ota._simulate(direction, source, target, checkpoint=observe)
    if sum(map(len, states.values())) != result['pages_read_back'] + 1:
        raise ValueError('incomplete page observations')
    result['cut_states'] = states
    return output, result


def exercise(item):
    sha, path = item
    if CATALOG[sha]["app"] == staged.APP:
        from .stagecuts import exercise as run_staged
        return run_staged(item)
    stock = path.read_bytes()
    if digest(stock) != sha:
        raise ValueError('wrong stock fingerprint')
    candidate, _ = build(stock, RECIPE)
    report = dict(stock=sha, patched=digest(candidate), name=CATALOG[sha]['name'])
    installed, report['install'] = ble(stock, candidate, stock, 'install')
    restored, report['restore'] = ble(installed, stock, stock, 'restore')
    if restored[:len(stock)] != stock:
        raise ValueError('distribution restore mismatch')
    return report


def safe(task):
    cold, item = task
    try:
        if cold:
            from .cold import exercise as reboot
            return reboot(item)
        return exercise(item)
    except Exception as exc:
        return dict(stock=item[0], error=str(exc))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--jobs', type=int, default=2)
    parser.add_argument('--limit',type=int)
    parser.add_argument("--staged", action="store_true")
    parser.add_argument("--cold", action="store_true")
    parser.add_argument("--resume", action="store_true",help="reuse reports from this same run")
    args = parser.parse_args()
    if args.cold and args.staged:
        parser.error("--cold is only used for BLE")
    if args.jobs < 1 or (args.limit is not None and args.limit < 1):
        parser.error('jobs and limit must be positive')
    if args.out.exists() and not args.resume:
        parser.error('select a new directory or explicitly resume this run')
    args.out.mkdir(parents=True,exist_ok=True)
    from .differential import revision
    info=dict(marsemu=revision(), recipe=RECIPE, mode='cold' if args.cold else 'staged' if args.staged else 'ble')
    marker=args.out/'run.meta'
    if marker.exists():
        if not info['marsemu'] or json.loads(marker.read_text())!=info:
            parser.error('cannot resume with a different or unknown revision, mode or recipe')
    elif any(args.out.iterdir()):
        parser.error('unknown output directory')
    else:
        marker.write_text(json.dumps(info))
    items = []
    for sha, entry in CATALOG.items():
        if entry['app'] != (staged.APP if args.staged else ota.APP) or entry['layout'] != 'standard':
            continue
        path = next((args.archive/n for n in entry['files'] if (args.archive/n).is_file()),None)
        if path is None:
            parser.error('missing '+entry['name'])
        existing=args.out/(sha+'.json')
        if existing.exists():
            report=json.loads(existing.read_text())
            source=path.read_bytes()
            if (report.get('stock')!=sha or digest(source)!=sha or
                    report.get('patched')!=digest(build(source,RECIPE)[0]) or
                    not all(k in report for k in (['cold'] if args.cold else ['install','restore']))):
                parser.error('invalid existing record '+sha)
            continue
        items.append((args.cold,(sha,path)))
    failures=0
    with Pool(args.jobs,maxtasksperchild=2) as pool:
        for report in pool.imap_unordered(safe,items[:args.limit]):
            sha=report['stock']
            print(sha,report.get('error','ok'),flush=True)
            if 'error' in report:
                failures+=1
            else:
                temp = args.out/(sha+'.tmp')
                temp.write_text(json.dumps(report)+'\n')
                temp.replace(args.out/(sha+'.json'))

    if failures:
        parser.error(f'{failures} runs failed, see stdout')

if __name__ == '__main__':
    main()
