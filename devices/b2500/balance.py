"""Observe SH367309 balance activity on an uneven pack in offline Marsemu."""
import argparse
from collections import Counter
import hashlib
import json
import struct
import sys
from pathlib import Path
from .local_json import as_pairs
from .profile.targets import LOCAL


def _call(source, target):
    """Thumb BL encoding for local branches, within ±4 MiB."""
    delta = target - source - 4
    if delta & 1 or abs(delta) >= 1 << 22:
        raise ValueError("invalid branch")
    return struct.pack("<HH", 0xF000 | (delta >> 12 & 0x7FF), 0xF800 | (delta >> 1 & 0x7FF))


def edits(image, local=False, base=0x2FF80, *, layout=LOCAL.binding.telemetry):
    """Read BALANCEH/L and copy cached BSTATUS3 on cell reports."""
    hook = layout.cell_hook
    strlen, read16, sprintf = 0x7B34, layout.afe_read, layout.sprintf
    if (image[read16:read16 + 8] != bytes.fromhex("38b5 0546 0c46 0222") or
            image[hook+14:hook+18] != struct.pack('<I', 0x08000000 + layout.cells_format)):
        raise ValueError("unexpected AFE reader or cell report")
    # Call in place of strlen. R0 and R4 hold the destination on entry.
    # Preserve 8-byte stack alignment, use saved caller-scratch R3 as a
    # temporary halfword, skip the suffix on a read error or a long report.
    # For JSON keep the closing bracket until the AFE read succeeds.
    # R5 holds length - 1 so sprintf overwrites it, then return R5 + 1.
    save_length = bytes.fromhex("451e" if local else "0546")  # subs r5,r0,#1 or mov r5,r0
    return_length = bytes.fromhex("681c" if local else "2846")
    code = (
        bytes.fromhex("38b5 0446") + _call(base + 4, strlen)
        + save_length + bytes.fromhex("4108 b629 11d8 4120 6946")  # length >> 1 <= 182
        + _call(base + 20, read16)
        + bytes.fromhex("0028 0bd1 009a 92b2 054b 1b78 05a1 6019")
        + _call(base + 40, sprintf)
        + bytes.fromhex("2046") + _call(base + 46, strlen)
        + save_length + return_length + bytes.fromhex("38bd 6c780020")
        + (b",%d,%d]\0" if local else b",bal=%d,bstat=%d\0")
    )
    yield hook, _call(hook, strlen), _call(hook, base)
    yield base, image[base:base+len(code)] if base == layout.electrical_format + 128 else b"\xff" * len(code), code


def simulate(path, soc, high, seconds, lift=5, cpi=None, fixture=False):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network
    from marsemu.plant.battery import LfpPack
    from marsemu.periph.sh367309 import BALANCEH, BALANCEL
    if not (1 <= high <= 14 and 5 <= soc <= 100 and 0 <= lift <= 100 - soc and seconds > 0):
        raise ValueError("invalid cell, charge or duration")
    pack = LfpPack(cells_n=14, capacity_ah=50, soc=soc / 100)
    pack.cells[high - 1].soc = (soc + lift) / 100
    net = Network(mqtt="offline", http="offline", sockets="offline")
    image = path.read_bytes()
    device = B2500(image, pack=pack, pv=[300, 300],
                   control_kwargs={"network": net, "cpi": cpi, "uid": bytes(range(12))})
    afe = device.plant.afe
    reads = Counter()
    writes = []
    replies = []
    samples = []

    def mask():
        return (afe.regs[BALANCEH] << 8) | afe.regs[BALANCEL]

    original = afe._prepare_read

    def observe(reg, size):
        reads[reg, size] += 1
        if fixture and reg == BALANCEH and size == 2:
            # Inject synthetic host register values, independent of automatic balancing.
            afe.regs[BALANCEH:BALANCEL + 1] = (0x0108 if not replies else 0x2001).to_bytes(2, "big")
        original(reg, size)

    def write(reg, value):
        if reg in (BALANCEH, BALANCEL):
            writes.append(dict(t=round(device.time, 3), reg=hex(reg), value=value, mask=mask()))

    def publish(topic, payload):
        if payload.startswith((b"a0=", b"[13,")):
            fields = dict(p.split("=", 1) for p in as_pairs(payload.decode("ascii")).split(","))
            replies.append(dict(t=round(device.time, 3), mask=mask(), reported=fields.get("bal"), bstat=fields.get("bstat")))

    def subscribe(topic):
        for delay in (5, 10, 15, 25, 35, 45):
            device.sim.after(delay, lambda: device.control.mqtt_inject(topic, "cd=13"))

    afe._prepare_read = observe
    afe.write_hook = write
    try:
        connect_house(device, House({'A': 400}))
        device.control.on("mqtt_subscribe", subscribe)
        device.control.on("mqtt_publish", publish)
        for second in range(1, seconds + 1):
            device.run(1)
            if second % 5 == 0 or second == seconds:
                mv = [round(v * 1000) for v in pack.cell_voltages]
                sample = dict(second=second, balance_mask=mask(), min_mv=min(mv), max_mv=max(mv),
                              current_a=round(pack.current_a, 2), pack_v=round(pack.voltage, 3))
                if hasattr(afe, "balancing"):
                    # Model observations only. Do not publish these as MCU measurements.
                    sample.update(mode="host" if afe.regs[0] & 0x10 else "automatic",
                                  effective_mask=afe.balancing(), trips=sorted(afe.trips))
                    currents = device.plant._bleed() or [0] * len(mv)
                    sample["bleed_ma"] = [round(a * 1000, 3) for a in currents]
                samples.append(sample)
        return dict(sha256=hashlib.sha256(image).hexdigest(), soc=soc, raised_cell=high, lift=lift,
                    fixture=fixture, cpi=device.control.machine.cpi, seconds=seconds, samples=samples,
                    reads=[dict(register=hex(r), size=n, count=count) for (r, n), count in sorted(reads.items())],
                    balance_writes=writes, replies=replies, bad_crc=afe.bad_crc,
                    fault=device.control.machine.fault,
                    # Marsemu increments reset_count on initial boot as well.
                    reset_count=device.control.machine.reset_count,
                    resets=device.control.machine.reset_count - 1)
    finally:
        device.close()


def issues(result):
    """Distinguish a successful emulated readback from a timing failure."""
    errors = []
    if result["fault"] or result["resets"] or result["bad_crc"]:
        errors.append("unexpected MCU fault, reset or bad AFE write CRC")
    if result["seconds"] >= 30 and not result["replies"]:
        errors.append("no cell report within observation window")
    reads = sum(r["count"] for r in result["reads"] if r["register"] == "0x41" and r["size"] == 2)
    if result.get("fixture") and (reads < 2 or len(result["replies"]) < 2):
        errors.append("fixture requires two complete native register reads and replies")
    if reads:
        for response in result["replies"]:
            if response["reported"] != str(response["mask"]) or response["bstat"] is None:
                errors.append("native telemetry missing or inconsistent with the AFE")
                break
    return errors


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--soc', type=int, default=95)
    parser.add_argument('--lift', type=int, default=5, help="increase one cell by this many percentage points")
    parser.add_argument('--high-cell', type=int, choices=range(1, 15), default=4)
    parser.add_argument('--seconds', type=int, default=60)
    parser.add_argument('--fixture', action='store_true', help="simulate nonzero AFE register readbacks")
    parser.add_argument('--cpi', type=int, choices=range(1, 13))
    args = parser.parse_args()
    try:
        result = simulate(args.image, args.soc, args.high_cell, args.seconds,
                          args.lift, args.cpi, args.fixture)
        print(json.dumps(result, indent=2))
        if errors := issues(result):
            print(", ".join(errors), file=sys.stderr)
            raise SystemExit(1)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
