"""Exercise the B2500 MCU bootloader in Marsemu. No physical transport."""
import argparse
import sys
from functools import reduce
import json
from operator import xor
from pathlib import Path
import struct

from . import build, profile

HEADER = 0x7000
APP = 0x7800
PAGE = 2048
BLOCK = 128
RECORD = 0x3B800


# Three bootloader revisions with the same BLE transfer framing. Offsets
# are polling loops that Marsemu may sleep through until an interrupt.
LOADERS = {
    '9e16b03780504859b40e18b52da9ba0fefee5a87222fb3dd7b580d3d864cd095': (0x303C, 0x3318),
    '1dfd738e2960c8061f89ef13cc89dfb665840557ec993f39dd3b52e60eb84868': (0x32A0, 0x35AA),
    '0a8bbcb23f659cc7078eec3608c2990a1eee37283a4d1e8ef03558ca98783b35': (0x2FDC, 0x32C6),
}


def package(image, *, extended=False):
    """Split a verified B2500 v3 layout file into its transfer header and application."""
    if extended:
        from .integrated import LIMIT
        if len(image) != LIMIT:
            raise ValueError("unexpected integrated image size")
    elif not APP < len(image) <= profile.SIZE or len(image) % PAGE:
        raise ValueError("unexpected file size")
    header = image[HEADER:HEADER+8]
    app = image[APP:]
    if int.from_bytes(header[:4], "little") != len(app) or header[4:] != build.checksum(image):
        raise ValueError("invalid application size or checksum")
    return header, app


def _frame(command, body):
    # The loader counts the 128 data bytes separately from the length field.
    length = 8 if command == 0x51 else len(body) + 4
    frame = bytes([0x73, length, command]) + body
    return frame + bytes([reduce(xor, frame)])


def _ack(command, payload):
    frame = b"\x73" + struct.pack(">HBB", 6 + len(payload), command, 0) + payload
    return frame + bytes([reduce(xor, frame)])


def _simulate(direction, source, target, *, interrupt=False, pending=True, checkpoint=None, probe=False, instrument=None, strict=False, extended=False):
    from marsemu import Emulator
    from marsemu.fc41d.net import Network

    header, app = package(target, extended=extended)
    device = Emulator(source, profile="b2500-v3", cpi=8, idle_skip=not (probe or strict),
                      **({"strict": True} if strict else {}), uid=bytes(range(12)),
                      network=Network(http="offline", mqtt="offline", sockets="offline"))
    cpu = device.machine

    def findings():
        if not strict:
            return {}
        violations = cpu.violations()
        if not cpu.strict or any(not v['note'] for v in violations):
            raise ValueError(f"{direction}: strict loader failure {violations}")
        return dict(strict=True, violations=violations)

    # In the bootloader only, let Marsemu sleep through repeated timer polls.
    for offset in () if strict else LOADERS[build.digest(target[:HEADER])]:
        cpu.set_idle_loop(cpu.flash_base + offset)
    # Model a pending BLE recovery at power-on in a fresh emulator. This is
    # the only fixture write. The MCU handles all subsequent flash operations.
    record = bytearray(source[RECORD:RECORD+48] if len(source) > RECORD else source[HEADER:HEADER+48])
    struct.pack_into("<I", record, 16, 2)
    if pending:
        cpu.load_flash(bytes(record), RECORD)
    if instrument:
        instrument(cpu)
    replies = []
    entered = []
    entry = int.from_bytes(app[4:8], "little") & ~1
    cpu.add_code_hook(entry, lambda m: entered.append(m.reset_count))
    device.on("ble_notify", lambda uuid, payload: replies.append((uuid, bytes(payload))))
    device.run(15, until=lambda: device.fc41d.ble_adv)
    if not device.fc41d.ble_adv:
        raise ValueError("bootloader did not advertise")
    device.ble_connect()
    device.run(0.7)

    def send(command, body, expected):
        replies.clear()
        device.ble_write(_frame(command, body))
        device.run(2, until=lambda: bool(replies))
        if replies != [("ff02", _ack(command, expected))]:
            raise ValueError(f"{direction}: missing or invalid acknowledgement for command {command:#x}")
        device.run(0.005)

    send(0x3A, b"\0\2", b"\1\0")
    send(0x50, header, b"OK")
    if checkpoint:
        checkpoint(0, cpu.flash_bytes())
    if probe:
        if entered or cpu.fault or cpu.reset_count != 1 or cpu.bus.get("FLASH")._warned:
            raise ValueError("unexpected application entry, flash warning, reset or CPU fault during handshake")
        return cpu.flash_bytes(), {**findings(), "handshake": True, "time": round(device.time, 3)}
    for pos in range(0, len(app), BLOCK):
        address = struct.pack("<I", pos)
        send(0x51, address + app[pos:pos+BLOCK], address)
        end = pos + BLOCK
        if end % (PAGE * 9) == 0:
            print(f"{direction}: {end}/{len(app)} bytes", file=sys.stderr, flush=True)
        if end % PAGE == 0:
            start = end - PAGE
            if cpu.read(cpu.flash_base + APP + start, PAGE) != app[start:end]:
                raise ValueError(f"{direction}: page readback failed at {start:#x}")
            if checkpoint:
                checkpoint(end // PAGE, cpu.flash_bytes())
            if interrupt and source[APP+start:APP+end] != app[start:end]:
                # Power loss after the first page which differs from stock.
                # Preserve all on-chip flash bytes, including loader state.
                partial = cpu.flash_bytes()
                if partial[APP:len(target)] in (source[APP:len(target)], app):
                    raise ValueError("fixture requires a multi-page patch")
                return partial, dict(**findings(), direction="power cut", blocks=end//BLOCK,
                                     page_count=end//PAGE, flash_sha256=build.digest(partial),
                                     pending=int.from_bytes(partial[RECORD+16:RECORD+20], "little"))
    if interrupt:
        raise ValueError("fixture did not reach a changed page")
    resets = cpu.reset_count
    send(0x52, b"", b"\1")
    device.run(5, until=lambda: bool(entered))
    actual = cpu.flash_bytes()
    if (entered != [resets + 1] or cpu.reset_count != resets + 1 or actual[:APP] != source[:APP] or
            actual[APP:len(target)] != app or actual[RECORD+16:RECORD+20] != bytes(4)):
        raise ValueError(f"{direction}: reboot or final flash verification failed")
    return actual, dict(**findings(),
                direction=direction, input_sha256=build.digest(source), target_file=build.digest(target),
                flash_sha256=build.digest(actual), final_ack=replies[0][1].hex(), app_entry=hex(entry),
                installed_app=build.digest(actual[APP:len(target)]), bytes=len(app),
                blocks_acknowledged=len(app)//BLOCK, pages_read_back=len(app)//PAGE,
                reset=True, pending_cleared=True, bootloader_and_header_preserved=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--direction", choices=("install", "restore", "both", "interrupted"), default="both")
    parser.add_argument('--strict', action='store_true', help='strict chip model without loader idle shortcuts')
    args = parser.parse_args()
    try:
        stock, patched = build.check(args.bundle)
        args.strict = args.strict or build.read_json(args.bundle/'manifest.json')['options'].get('reclaim_flash', False)
        if build.digest(stock[:HEADER]) not in LOADERS:
            raise ValueError("unsupported bootloader fingerprint")
        results = []
        installed = stock[:APP] + patched[APP:]
        if args.direction == "interrupted":
            partial, cut = _simulate("install", stock, patched, interrupt=True, strict=args.strict)
            results.append(cut)
            print(json.dumps(cut), file=sys.stderr, flush=True)
            # Cold boot from the interrupted image without re-seeding update mode.
            restored, result = _simulate("recover", partial, stock, pending=False, strict=args.strict)
            if restored[:len(stock)] != stock:
                raise ValueError("stock recovery failed")
            results.append(result)
        if args.direction in ("install", "both"):
            installed, result = _simulate("install", stock, patched, strict=args.strict)
            results.append(result)
        if args.direction in ("restore", "both"):
            restored, result = _simulate("restore", installed, stock, strict=args.strict)
            if restored[:len(stock)] != stock:
                raise ValueError("stock file readback mismatch")
            results.append(result)
        print(json.dumps(results, indent=2))
    except (OSError, ValueError, ImportError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
