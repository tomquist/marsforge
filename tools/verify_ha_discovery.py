"""Explicit, isolated Home Assistant Core replay of the B2500 Marsemu capture.

In a fresh Python 3.12 virtual environment install:
  pip install homeassistant==2024.12.5 paho-mqtt==1.6.1 amqtt==0.11.3 ifaddr==0.2.0 securetar==2024.11.0
Run this file from the repository root with --expiry to check the 90 s timeout.
Only loopback listeners are used. No physical battery or live credentials.
"""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import re
import tempfile
from types import MappingProxyType

import paho.mqtt.client as mqtt
import yaml
from amqtt.broker import Broker
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.helpers import device_registry, entity_registry

HOST = "127.0.0.1"
PORT = 28787
CAPTURE = Path("verification/b2500/discovery/broker.json")
SHA256 = "3fa7d6808a88e66c0a56b80de527cecacad68a50cbb1226c8d80617af15525cd"


CONTROLS_SHA = "36fbe180088e4c2444a4d88d37f542bb92e87dfea1a368d208efc8d9f138b3df"


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_capture(path):
    raw = path.read_bytes()
    # Discovery payloads include Jinja templates. Reject all other inputs.
    counts = {
        SHA256: 29,
        "52d94b3ba7aebe394103357f7e0d97ad5e1eaf6cd92489147d9b3add992e1bf0": 29,
        CONTROLS_SHA: 35,
        "76e04d0b2abceaa7d5b85b990f987702caf16d5e06b0eab63c389d62285b3558": 52,
        "2ca1f7ca5d234d02e27d7c661c512a6c5f3c09e920e643db1f716527bf114aed": 56,
        "96dac7938cb81e43f7f966de6d1f3181362f41ef86d4465c7bb026722ba1fc0e": 58,
    }
    count = counts.get(hashlib.sha256(raw).hexdigest())
    check(count, "unrecognized discovery capture")
    configs, states = {}, {}
    for row in json.loads(raw):
        topic = row["topic"]
        if row["phase"] == "late" and row["retain"] and topic.startswith("homeassistant/"):
            configs[topic] = row["payload"]
        elif row["phase"] == "live" and topic.startswith("mf/"):
            states[topic] = row["payload"]
    check(len(configs) == count and len(states) == 3, "missing retained configs or live reports")
    expected = {}
    for payload in configs.values():
        cfg = json.loads(payload)
        if "cmd_t" in cfg:
            continue
        if cfg["name"] == "Cell spread":
            cells = json.loads(states[cfg["stat_t"]])[1:15]
            expected["B2500 Cell spread"] = (str(max(cells) - min(cells)), "mV")
            continue
        index = int(re.search(r"value_json\[(\d+)\]", cfg["val_tpl"])[1])
        frame = json.loads(states[cfg["stat_t"]])
        check(cfg["exp_aft"] == 90, "unexpected expiry")
        expected["B2500 " + cfg["name"]] = (str(frame[index]), cfg["unit_of_meas"])
    return configs, states, expected


async def wait_for(predicate, message):
    for _ in range(120):
        if predicate():
            return
        await asyncio.sleep(0.1)
    raise RuntimeError(message)


async def check_commands(hass, broker, publisher, states):
    topic = next(t for t in states if t.endswith("/1"))
    runtime = json.loads(states[topic])
    ident = topic.split("/")[1]
    command = f"marsforge/HMA-1/App/{ident}/ctrl"
    # Exercise the range calculation and exclude the two unused cell slots.
    cells_topic = topic[:-1] + "13"
    cells = json.loads(states[cells_topic])
    cells[1:17] = [3300] * 13 + [3375, 0, 0]
    publisher.publish(cells_topic, json.dumps(cells))
    await wait_for(lambda: any(s.attributes.get("friendly_name") == "B2500 Cell spread"
                               and s.state == "75" for s in hass.states.async_all("sensor")),
                   "incorrect main pack spread")
    publisher.publish(cells_topic, states[cells_topic])
    registry = entity_registry.async_get(hass)
    entities = {}
    live = len(runtime) == 90 and runtime[85] == 6
    for key in [*range(30, 35), *([56, 57] if live else [])]:
        domain = "number" if key >= 34 else "switch"
        uid = f"mf_{ident}_{key}"
        entities[key] = registry.async_get_entity_id(domain, "mqtt", uid)
        check(entities[key], f"missing {uid}")
    export = entities[33]
    check(registry.async_get(export).disabled_by == entity_registry.RegistryEntryDisabler.INTEGRATION,
          "export switch enabled by default")
    registry.async_update_entity(export, disabled_by=None)
    await hass.config_entries.async_reload(registry.async_get(export).config_entry_id)
    await wait_for(lambda: all(hass.states.get(e) for e in entities.values()), "missing controls")
    received = []
    publisher.on_message = lambda c, u, msg: received.append(msg.payload.decode())
    publisher.subscribe(command)
    await wait_for(lambda: command in broker._subscriptions, "missing command subscription")
    for value in (1, 0):
        for key, index in enumerate((84, 8, 21, 82, 13), 30):
            runtime[index] = (80 if value else 100) if key == 34 else (1-value if key == 33 else value)
        if live:
            runtime[86:88] = [30, 0] if value else [65, 4]
        await wait_for(lambda: bool(broker._subscriptions.get(topic)), "missing runtime subscription")
        publisher.publish(topic, json.dumps(runtime))
        await asyncio.sleep(0.5)
        publisher.publish(topic, json.dumps(runtime))
        await wait_for(lambda: all(hass.states.is_state(entities[k], "on" if value else "off")
                                   for k in range(30, 34)) and
                       hass.states.get(entities[34]).state in (str(runtime[13]), str(float(runtime[13]))),
                       f"readback mismatch {value} {[hass.states.get(e).state for e in entities.values()]}")
        numbers = {34: 100 if value else 80}
        if live:
            await wait_for(lambda: all(float(hass.states.get(entities[k]).state) == runtime[k+30]
                                       for k in (56, 57)), "live control readback mismatch")
            numbers.update({56: 65 if value else 30, 57: 4 if value else 0})
        for key, entity in entities.items():
            if key in numbers:
                await hass.services.async_call("number", "set_value",
                    {"entity_id": entity, "value": numbers[key]}, blocking=True)
            else:
                await hass.services.async_call("switch", "turn_off" if value else "turn_on",
                                               {"entity_id": entity}, blocking=True)
        await wait_for(lambda: len(received) >= len(entities) * (1 if value else 2), "missing MQTT commands")
        check(hass.states.is_state(entities[30], "on" if value else "off"), "optimistic readback")
    check(command not in broker._retained_messages, "retained write")
    check(received == [cmd for v in (0, 1) for cmd in (
        f"cd=38,fktc={v}", f"cd=17,md={v}", f"cd=18,md={v}",
        f"cd=31,touchuan_disa={1-v}", f"cd=19,md={100-20*v}",
        *([f"cd=90,i={65-35*v}", f"cd=90,d={4-4*v}"] if live else []))], "unexpected payloads")
    return received


async def replay(broker, hass, publisher, states, expected, expiry):
    config = {
        "homeassistant": {"country": "DE", "time_zone": "UTC", "latitude": 52.5,
                          "longitude": 13.4, "elevation": 0, "unit_system": "metric", "currency": "EUR"},
        "http": {"server_host": HOST, "server_port": PORT + 1},
    }
    Path(hass.config.config_dir, "configuration.yaml").write_text(yaml.safe_dump(config))
    loader.async_setup(hass)
    hass.config.skip_pip = True
    check(await bootstrap.async_from_config_dict(config, hass), "HA bootstrap failed")
    await hass.async_start()
    entry = config_entries.ConfigEntry(
        data={"broker": HOST, "port": PORT}, discovery_keys=MappingProxyType({}),
        domain="mqtt", minor_version=1, options={}, source="user",
        title="Loopback", unique_id=None, version=1,
    )
    await hass.config_entries.async_add(entry)
    check(entry.state == config_entries.ConfigEntryState.LOADED, "MQTT setup failed")
    # Entity creation can precede subscription. Replay the last complete readings
    # only after the actual HA client subscribes to all three topics.
    def sensors():
        return hass.states.async_all("sensor")

    await wait_for(lambda: len(sensors()) == len(expected) and states.keys() <= broker._subscriptions.keys(),
                   "missing sensors or MQTT subscriptions")
    for topic, payload in states.items():
        publisher.publish(topic, payload)
    await wait_for(lambda: all(s.state not in ("unknown", "unavailable") for s in sensors()),
                   "no state update")
    devices = [(d.name, d.manufacturer) for d in device_registry.async_get(hass).devices.values()]
    check(devices == [("B2500", "Marstek")], "device grouping failed")
    observed = {s.attributes["friendly_name"]: (s.state, s.attributes.get("unit_of_measurement") or "")
                for s in sensors()}
    check(observed == expected, f"sensor values or units differ: {observed}")
    report = {"homeassistant": "2024.12.5", "devices": devices, "sensors": observed}
    if len(expected) in (30, 47, 51):
        report["commands"] = await check_commands(hass, broker, publisher, states)
        report["synthetic_spread_mv"] = 75
    if expiry:
        await asyncio.sleep(93)
        report["expired"] = sum(s.state == "unavailable" for s in sensors())
        check(report["expired"] == len(expected), "one or more stale values still available")
    print(json.dumps(report, indent=2, sort_keys=True))


async def main(args):
    configs, states, expected = read_capture(args.capture)
    broker = Broker({
        "listeners": {"default": {"type": "tcp", "bind": f"{HOST}:{PORT}"}},
        "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}},
    })
    await broker.start()
    publisher = mqtt.Client()
    try:
        publisher.connect(HOST, PORT)
        publisher.loop_start()
        await wait_for(publisher.is_connected, "publisher could not connect")
        for topic, payload in configs.items():
            publisher.publish(topic, payload, retain=True)
        await wait_for(lambda: configs.keys() <= broker._retained_messages.keys(),
                       "broker did not retain configs")
        with tempfile.TemporaryDirectory() as tmp:
            hass = core.HomeAssistant(tmp)
            try:
                await replay(broker, hass, publisher, states, expected, args.expiry)
            finally:
                await hass.async_stop()
    finally:
        publisher.disconnect()
        publisher.loop_stop()
        await broker.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, default=CAPTURE)
    parser.add_argument("--expiry", action="store_true")
    asyncio.run(main(parser.parse_args()))
