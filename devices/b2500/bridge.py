"""Translate fresh local meter snapshots into unicast HMA-1 CT002 replies."""
import argparse
from datetime import datetime
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import time

SOURCES = ("shelly-em", "shelly-3em", "shelly-pro", "ha")
MAX_AGE = 5


def _watts(value):
    if type(value) not in (int, float) or not -50000 <= value <= 50000:
        raise ValueError("invalid active power")
    return value


def decode(source, data, now):
    """Return signed watts for phases A/B/C. Reject malformed or stale inputs."""
    if not isinstance(data, dict):
        raise ValueError("expected an object")
    if source in ("shelly-em", "shelly-3em"):
        rows = data["emeters"]
        count = 1 if source == "shelly-em" else 3
        if not isinstance(rows, list) or len(rows) < count:
            raise ValueError("missing emeters")
        values = []
        for row in rows[:count]:
            if not isinstance(row, dict) or row.get("is_valid", True) is not True:
                raise ValueError("invalid channel")
            values.append(_watts(row["power"]))
    elif source == "shelly-pro":
        if data.get("errors"):
            raise ValueError("meter error")
        values = [_watts(data[f"{phase}_act_power"]) for phase in "abc"]
    elif source == "ha":
        stamp = data["last_updated"]
        if not isinstance(stamp, str):
            raise ValueError("invalid timestamp")
        updated = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if updated.tzinfo is None or not 0 <= now - updated.timestamp() <= MAX_AGE:
            raise ValueError("stale HA measurement")
        unit = data["attributes"]["unit_of_measurement"]
        if unit not in ("W", "kW") or not isinstance(data["state"], str):
            raise ValueError("expected a power sensor in W or kW")
        values = [_watts(float(data["state"]) * (1000 if unit == "kW" else 1))]
    else:
        raise ValueError("unknown source")
    return tuple(values + [0] * (3 - len(values)))


def snapshot(path, source, now):
    """The producer must replace the file atomically for each new reading."""
    with path.open("rb") as stream:
        age = now - os.fstat(stream.fileno()).st_mtime
        raw = stream.read(65537)
    if not 0 <= age <= MAX_AGE or len(raw) > 65536:
        raise ValueError("stale or oversize snapshot")
    return decode(source, json.loads(raw), now)


class Adapter:
    def __init__(self, read, meter_mac, battery_mac=None):
        self.read = read
        self.meter_mac = meter_mac
        self.battery_mac = battery_mac
        self.replies = 0

    def __call__(self, data, src):
        from marsemu.plant.venus3_cli import ct_fields, ct_payload
        if not 10 <= len(data) <= 256:
            return None
        fields = ct_fields(data)
        if not fields or len(fields) < 6 or fields[0] != "HMA-1" or fields[2] != "HME-4":
            return None
        if not re.fullmatch("[0-9A-Fa-f]{12}", fields[1]):
            return None
        if self.battery_mac and fields[1].lower() != self.battery_mac:
            return None
        if fields[3].lower() not in ("000000000000", self.meter_mac):
            return None
        # V232 prints one-digit XOR checksums padded with a space.
        checksum = data[-2:].lower()
        if checksum.startswith(b" "):
            checksum = b"0" + checksum[1:]
        if ct_payload(fields) != data[:-2] + checksum:
            return None
        try:
            watts = self.read()
        except (ValueError, KeyError, TypeError, OSError, OverflowError, RecursionError):
            return None
        counts = [str(int(fields[4] == phase)) for phase in "ABCD"]
        self.replies += 1
        response = ["HME-4", self.meter_mac, fields[0], fields[1]]
        response += [str(round(w)) for w in (*watts, sum(watts))]
        response += counts + ["-55", str(self.replies % 256)] + ["0"] * 10
        return ct_payload(response)


def mac(text):
    if not re.fullmatch("[0-9a-fA-F]{12}", text) or text == "000000000000":
        raise argparse.ArgumentTypeError("expected 12 nonzero-address hex digits, no separators")
    return text.lower()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=SOURCES, required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--bind", type=ipaddress.IPv4Address, required=True)
    parser.add_argument("--battery-ip", type=ipaddress.IPv4Address, required=True)
    parser.add_argument("--battery-mac", type=mac, required=True)
    parser.add_argument("--meter-mac", type=mac, required=True)
    args = parser.parse_args()
    if not args.battery_ip.is_private or args.battery_ip.is_unspecified:
        parser.error("choose a local battery address")
    if not args.bind.is_private:
        parser.error("choose a local interface")
    adapter = Adapter(lambda: snapshot(args.input, args.source, time.time()),
                      args.meter_mac, args.battery_mac)
    try:
        from marsemu.plant.venus3_cli import CT_UDP_PORT
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind((str(args.bind), CT_UDP_PORT))
            while True:
                data, peer = sock.recvfrom(257)
                if peer[0] != str(args.battery_ip):
                    continue
                reply = adapter(data, peer)
                if reply:
                    sock.sendto(reply, peer)
    except KeyboardInterrupt:
        return
    except (ImportError, OSError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
