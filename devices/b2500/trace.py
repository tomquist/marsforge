"""Passively record B2500 measurement payloads and replay inputs in Marsemu."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from .local_json import as_pairs

# Preserve only numeric telemetry in its original wire units. Report groups
# use overlapping key names with different meanings, so never merge groups.
CELLS = {f"{p}{i:x}" for p in "abc" for i in range(16)}
REQUIRED = {"runtime": set("pe w1 w2 g1 g2".split()), "electrical": {"bv", "bc"},
            "cells": {f"a{i:x}" for i in range(16)}}
ALLOWED = {
    "runtime": REQUIRED["runtime"] | set("vv sv p1 p2 o1 o2 tl th tc tf tc_dis fktc sg lmf".split()),
    "electrical": REQUIRED["electrical"] | set("m1 m2 i1 i2 c1 c2 c3 c4 ntc1 ntc2".split()),
    "cells": CELLS | {"bal", "bstat"},
}
COMMAND = {"runtime": "cd=1", "electrical": "cd=16", "cells": "cd=13"}
MAX_MS = 7 * 86400 * 1000


def parse(payload):
    if len(payload) > 8192 or not payload.isascii():
        raise ValueError("invalid payload")
    payload = as_pairs(payload)
    pairs = [part.partition("=") for part in payload.strip().split(",")]
    keys = {k for k, sep, _ in pairs if sep}
    kinds = [name for name, required in REQUIRED.items() if required <= keys]
    if len(kinds) != 1:
        raise ValueError("ambiguous or unsupported report")
    kind, values = kinds[0], {}
    for key, sep, raw in pairs:
        if key not in ALLOWED[kind]:
            continue
        if key in values or not sep or not re.fullmatch(r"-?[0-9]{1,9}", raw):
            raise ValueError("invalid or duplicate field")
        values[key] = int(raw)
    if kind == "runtime" and not 0 <= values["pe"] <= 100:
        raise ValueError("invalid charge")
    return {"group": kind, "values": values}


def capture(stream, spacing_ms=None):
    """Time at the reader. A caller can explicitly synthesize offline time."""
    start = time.monotonic_ns()
    rows = []
    for line in stream:
        ms = (time.monotonic_ns() - start) // 1_000_000 if spacing_ms is None else len(rows) * spacing_ms
        if len(rows) >= 100000 or ms > MAX_MS or ms < 0:
            raise ValueError("trace exceeds limits")
        try:
            rows.append(dict(ms=ms, **parse(line)))
        except ValueError:
            raise ValueError(f"unsupported or malformed report at line {len(rows)+1}") from None
    if not rows:
        raise ValueError("empty trace")
    return normalize(rows)


def normalize(rows):
    start = rows[0]["ms"]
    return [dict(row, ms=row["ms"] - start) for row in rows]


def _unique(items):
    result = dict(items)
    if len(items) != len(result):
        raise ValueError("duplicate key")
    return result


def read(path, inputs=False):
    rows = []
    with path.open(encoding="ascii") as f:
        for i, line in enumerate(f, 1):
            try:
                if i > 100000 or len(line) > 8192:
                    raise ValueError
                row = json.loads(line, object_pairs_hook=_unique)
                ms = row["ms"]
                if type(ms) is not int or not 0 <= ms <= MAX_MS or (not rows and ms != 0):
                    raise ValueError
                if rows and (ms < rows[-1]["ms"] or (inputs and ms == rows[-1]["ms"])):
                    raise ValueError
                if inputs:
                    if set(row) != {"ms", "pv1_w", "pv2_w", "house_w"}:
                        raise ValueError
                    for k in ("pv1_w", "pv2_w", "house_w"):
                        if type(row[k]) is not int or not 0 <= row[k] <= (20000 if k == "house_w" else 2000):
                            raise ValueError
                else:
                    kind, values = row["group"], row["values"]
                    if set(row) != {"group", "ms", "values"} or not isinstance(values, dict):
                        raise ValueError
                    if not REQUIRED[kind] <= values.keys() <= ALLOWED[kind]:
                        raise ValueError
                    if not all(type(v) is int and abs(v) < 10**9 for v in values.values()):
                        raise ValueError
                    if not 0 <= values.get("pe", 0) <= 100:
                        raise ValueError
                rows.append(row)
            except (TypeError, KeyError, ValueError, RecursionError):
                raise ValueError(f"invalid record at line {i}") from None
    if not rows:
        raise ValueError("empty trace")
    return rows


def save(path, rows):
    with open(path, "x", opener=lambda name, flags: os.open(name, flags, 0o600)) as f:
        for row in rows:
            print(json.dumps(row, sort_keys=True), file=f)


def tolerance(kind, key):
    if kind == "cells" and key in CELLS:
        return 10  # mV
    if kind == "runtime":
        return {"pe": 1, "th": 2, "tl": 2, "w1": 10, "w2": 10, "g1": 10, "g2": 10}.get(key, 0)
    if kind == "electrical":
        if key.startswith("ntc"):
            return 25
        return 250 if key in ("bv", "i1", "i2", "m1", "m2") else 500
    return 0


def compare(reference, observed, jitter_ms):
    if not reference or not observed or jitter_ms < 0:
        raise ValueError("expected nonempty traces and nonnegative time tolerance")
    mismatches = []
    count = abs(len(reference) - len(observed))

    def mismatch(item):
        nonlocal count
        count += 1
        if len(mismatches) < 20:
            mismatches.append(item)

    compared = 0
    worst = {}
    for i, (a, b) in enumerate(zip(reference, observed), 1):
        kind = a["group"]
        if kind != b["group"]:
            mismatch([i, "group"])
            continue
        delta = abs(a["ms"] - b["ms"])
        worst["ms"] = max(worst.get("ms", 0), delta)
        if delta > jitter_ms:
            mismatch([i, "ms", delta])
        for key in sorted(a["values"].keys() | b["values"].keys()):
            field = f"{kind}.{key}"
            if key not in a["values"] or key not in b["values"]:
                mismatch([i, field, "missing" if key not in b["values"] else "extra"])
                continue
            compared += 1
            delta = abs(a["values"][key] - b["values"][key])
            worst[field] = max(worst.get(field, 0), delta)
            if delta > tolerance(kind, key):
                mismatch([i, field, delta])
    return dict(status="fail" if count else "pass", reference_rows=len(reference),
                observed_rows=len(observed), compared=compared, mismatches=count,
                first_mismatches=mismatches, max_abs_delta=worst, jitter_ms=jitter_ms)


def simulate(image, reference, conditions, soc, temp):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network
    from marsemu.plant.battery import LfpPack
    if not (0 <= soc <= 100 and -40 <= temp <= 85):
        raise ValueError("invalid initial conditions")
    if conditions[-1]["ms"] > reference[-1]["ms"]:
        raise ValueError("conditions extend past last report")
    first = conditions[0]
    pack = LfpPack(cells_n=14, capacity_ah=50, soc=soc / 100, temp_c=temp, ambient_c=temp)
    net = Network(http="offline", mqtt="offline", sockets="offline")
    device = B2500(image, pv=[first["pv1_w"], first["pv2_w"]], pack=pack,
                   control_kwargs=dict(network=net, uid=bytes(range(12))))
    pending, rows, topics = [], [], []
    house = House({"A": first["house_w"]})

    def stimulus(step):
        device.set_pv([step["pv1_w"], step["pv2_w"]])
        house.loads["A"] = step["house_w"]

    def ask(group):
        pending.append(group)
        device.control.mqtt_inject(topics[0], COMMAND[group])

    def subscribe(topic):
        if topics:
            return
        topics.append(topic)
        for step in conditions[1:]:
            device.sim.after(6 + step["ms"] / 1000, lambda s=step: stimulus(s))
        for row in reference:
            device.sim.after(6 + row["ms"] / 1000, lambda g=row["group"]: ask(g))

    def publish(topic, payload):
        if not pending or topic != topics[0].replace("/App/", "/device/"):
            return
        try:
            sample = parse(bytes(payload).decode("ascii"))
        except ValueError:
            return
        if sample["group"] == pending[0]:
            pending.pop(0)
            rows.append(dict(ms=round(device.time * 1000), **sample))

    try:
        connect_house(device, house)
        device.control.on("mqtt_subscribe", subscribe)
        device.control.on("mqtt_publish", publish)
        device.run(75 + reference[-1]["ms"] / 1000, until=lambda: len(rows) == len(reference))
        m = device.control.machine
        if device.sim.halted or m.fault or m.reset_count != 1:
            raise ValueError("simulated CPU fault or unexpected reset")
        if not rows:
            raise ValueError("no matching MQTT replies from simulated MCU")
        return normalize(rows)
    finally:
        device.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    record = modes.add_parser("record")
    record.add_argument("output", type=Path)
    record.add_argument("--spacing-ms", type=int)
    for name in ("compare", "replay"):
        sub = modes.add_parser(name)
        sub.add_argument("reference", type=Path)
        sub.add_argument("observed", type=Path)
        sub.add_argument("--jitter-ms", type=int, default=500)
        if name == "replay":
            sub.add_argument("--image", type=Path, required=True)
            sub.add_argument("--conditions", type=Path, required=True)
            sub.add_argument("--soc", type=int, required=True)
            sub.add_argument("--temp", type=int, required=True)
    args = parser.parse_args()
    try:
        if args.action == "record":
            rows = capture(sys.stdin, args.spacing_ms)
            save(args.output, rows)
            return
        reference = read(args.reference)
        if args.jitter_ms < 0:
            raise ValueError("invalid jitter")
        if args.action == "replay":
            if args.observed.exists():
                raise ValueError("choose a fresh output file")
            image = args.image.read_bytes()
            conditions = read(args.conditions, inputs=True)
            observed = simulate(image, reference, conditions, args.soc, args.temp)
            save(args.observed, observed)
        else:
            observed = read(args.observed)
        report = compare(reference, observed, args.jitter_ms)
        if args.action == "replay":
            report.update(image_sha256=hashlib.sha256(image).hexdigest(),
                          conditions=conditions, soc=args.soc, temp=args.temp)
        print(json.dumps(report, indent=2))
        if report["status"] == "fail":
            raise SystemExit(1)
    except (ValueError, OSError, ImportError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
