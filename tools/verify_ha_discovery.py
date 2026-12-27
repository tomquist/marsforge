"""Explicit, isolated Home Assistant Core replay of the V232 Marsemu capture.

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
from homeassistant.helpers import device_registry

HOST = "127.0.0.1"
PORT = 28787
CAPTURE = Path("verification/b2500/discovery/broker.json")
SHA256 = "8757e44faebe112fb6947a160c88cb0835bd09ebf923af9f84ffaadd450a1b22"


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_capture(path):
    raw = path.read_bytes()
    # Discovery payloads include Jinja templates. Reject all other inputs.
    check(hashlib.sha256(raw).hexdigest() == SHA256, "unrecognized discovery capture")
    configs, states = {}, {}
    for row in json.loads(raw):
        topic = row["topic"]
        if row["phase"] == "late" and row["retain"] and topic.startswith("homeassistant/sensor/"):
            configs[topic] = row["payload"]
        elif row["phase"] == "live" and topic.startswith("mf/"):
            states[topic] = row["payload"]
    check(len(configs) == 29 and len(states) == 3, "missing retained configs or live reports")
    expected = {}
    for payload in configs.values():
        cfg = json.loads(payload)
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

    await wait_for(lambda: len(sensors()) == 29 and states.keys() <= broker._subscriptions.keys(),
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
    if expiry:
        await asyncio.sleep(93)
        report["expired"] = sum(s.state == "unavailable" for s in sensors())
        check(report["expired"] == 29, "one or more stale values still available")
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
