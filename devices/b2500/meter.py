"""Offline Marsemu CT002 load-step test for the B2500 v2."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from .bridge import SOURCES, Adapter, decode


def fixture(source, watts, now):
    """Render a fresh single-phase reading in the selected meter's format."""
    if source == "ha":
        return {"state": str(watts / 1000), "attributes": {"unit_of_measurement": "kW"},
                "last_updated": datetime.fromtimestamp(now, timezone.utc).isoformat()}
    if source == "shelly-pro":
        return {"a_act_power": watts, "b_act_power": 0, "c_act_power": 0}
    return {"emeters": [{"power": watts}, {"power": 0}, {"power": 0}]}


def simulate(firmware, topic_root, loads, delay_ms=0, source="local", reserve_w=0, require_discovery=False, uid=None,
             radio=None, diagnostics=None, probe=None):
    from marsemu import B2500, House, configure_self_consumption, connect_house

    if reserve_w and (source == "local" or not 0 < reserve_w <= 100 or min(loads) - reserve_w < 50):
        raise ValueError("use an adapter and a reserve of 1..100 W leaving at least 50 W per step")
    # By default Marsemu derives the MCU UID from the image hash. Pin it
    # for paired comparisons so a firmware edit does not change devices.
    battery = B2500(str(firmware), pv=[300, 300], control_kwargs={"uid": uid, "fc41d": radio})
    try:
        house = House({"A": loads[0]})

        def reading():
            now = round(battery.time, 3)
            return decode(source, fixture(source, house.grid()["A"] - reserve_w, now), now)

        callback = "local" if source == "local" else Adapter(reading, "112233445566")
        meter = connect_house(battery, house, meter=callback, reply_delay=delay_ms / 1000)
        subscriptions = []
        battery.control.on("mqtt_subscribe", subscriptions.append)
        configs, states = set(), set()
        if require_discovery:
            def observe(topic, payload):
                if topic.startswith("homeassistant/sensor/"):
                    configs.add(topic)
                elif topic.startswith("mf/"):
                    states.add(topic)
            battery.control.on("mqtt_publish", observe)
        configure_self_consumption(battery)
        battery.run(60, until=lambda: bool(subscriptions))
        if not subscriptions or not subscriptions[0].startswith(f"{topic_root}/HMA-1/App/"):
            raise RuntimeError(f"No subscription under {topic_root}/HMA-1/App/")
        if diagnostics is not None:
            diagnostics.update(subscribed_s=round(battery.time, 3), topic=subscriptions[0])
        for load in loads:
            house.loads["A"] = load
            start = battery.time
            polls = meter.polls
            replies = callback.replies if source != "local" else 0
            settled = 0
            while battery.time - start < 150:
                battery.run(1)
                error = house.grid()["A"]
                answered = meter.polls > polls if source == "local" else callback.replies > replies
                if answered and abs(error - reserve_w) <= 15:
                    settled += 1
                    if settled == 3:
                        break
                else:
                    settled = 0
            sample = {
                "load_w": load,
                "target_import_w": reserve_w,
                "ac_w": round(battery.ac_power, 1),
                "grid_w": round(error, 1),
                "polls": meter.polls - polls,
                "elapsed_s": round(battery.time - start, 1),
                "settled": settled == 3,
            }
            if require_discovery:
                sample.update(config_topics=len(configs), state_topics=len(states))
            yield sample
            if not sample["settled"]:
                raise RuntimeError("CT did not settle within 150 simulated seconds")
        if require_discovery:
            ident = subscriptions[0].split("/")[3]
            if (configs != {f"homeassistant/sensor/{ident}/{i}/config" for i in range(29)}
                    or states != {f"mf/{ident}/{kind}" for kind in (1, 13, 16)}):
                raise RuntimeError("incomplete MQTT discovery during CT load steps")
        if probe:
            diagnostics['protection'] = probe(battery)
    finally:
        if diagnostics is not None:
            cpu = battery.control.machine
            diagnostics.update(resets=cpu.reset_count - 1, fault=str(cpu.fault) if cpu.fault else None,
                               subscriptions=len(subscriptions))
        battery.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("firmware", type=Path)
    parser.add_argument("--topic-root", required=True)
    parser.add_argument("--source", choices=("local", *SOURCES), default="local")
    parser.add_argument("--loads", nargs="+", type=int, default=[200, 450, 250])
    parser.add_argument("--delay-ms", type=int, default=0)
    parser.add_argument("--reserve-w", type=int, default=0, help="simulated grid import target")
    parser.add_argument("--require-discovery", action="store_true",
                        help="also require all sensor and report topics during the run")
    parser.add_argument("--uid", type=bytes.fromhex, help="12-byte emulated MCU ID in hex for paired runs")
    args = parser.parse_args()
    if args.uid is not None and len(args.uid) != 12:
        parser.error("UID must be exactly 12 bytes")
    if not all(50 <= w <= 700 for w in args.loads):
        parser.error("Use 50..700 W per step")
    if not 0 <= args.delay_ms <= 1000:
        parser.error("Use 0..1000 ms per reply")
    try:
        for sample in simulate(args.firmware, args.topic_root, args.loads, args.delay_ms, args.source, args.reserve_w,
                               args.require_discovery, args.uid):
            print(json.dumps(sample), flush=True)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
