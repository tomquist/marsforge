# Native MQTT discovery · HMA-1 V232.2

The [discovery recipe](../../recipes/b2500/discovery.json) makes the MCU
announce a B2500 device and 29 read-only sensors. It sends readings on its
own. A Home Assistant installation with MQTT discovery enabled needs no
per-sensor YAML, polling automation or translation service. The earlier
[local JSON](local-mqtt.md) recipe remains available for request-driven use.
Do not install its YAML alongside this experiment.

**Emulator only.** [CT002 adaptive mode failed on one tested device ID](#ct002-and-discovery-together). The controller still needs a radio that can connect to
the LAN broker. Changing the broker hostname does not provision TLS,
credentials or radio firmware. The loopback tests use Marsemu's broker
redirection. Real radio quoting, line lengths, authentication, stack margin,
sensor wiring and recovery remain unverified. External HEX export is blocked.

## What appears in Home Assistant

| Group | Readings |
|---|---|
| Battery | Charge, capacity, pack voltage and signed pack current |
| Power | Two solar inputs and two outputs |
| Cells | Fourteen main-pack voltages, host balance mask and monitor flags |
| Temperature | Coolest and warmest reported temperatures and two raw heatsink ADC counts |
| Radio | Wi-Fi signal strength |

The host balance mask cannot establish automatic bleed activity. Raw
heatsink values are ADC counts. The device does not advertise any control
switches. The original MQTT command topic still accepts device commands.
Restrict broker permissions to the intended device and subscribers.

## Protocol and timing

* The MCU checks that its 32-character ID matches the active subscription.
  It publishes retained configurations to
  `homeassistant/sensor/<id>/<index>/config` with device and unique IDs.
* Live arrays go to `mf/<id>/1`, `mf/<id>/13` and `mf/<id>/16` without
  retention. The first array element identifies the report. Refer to
  [the numeric layout](../../devices/b2500/local_json.py).
* Set `mqtt_publish_interval_s` to an integer from 10 through 30. The
  default 10-second target measured about 10.3 seconds between reports
  of the same kind. Actual timing depends on radio and foreground load.
  The scheduler uses 16 slots per cycle, three for reports and up to 13
  for announcements. It repeats announcements every 16 cycles and
  restarts the sequence on MQTT setup. A five-second quiet period at
  the start of each announcement round lets stock radio tasks run.
  Each new frame reserves about 100 ms of radio time. The stock
  command handlers keep their original transmit timing. A late subscriber gets retained
  definitions and waits for live data. Readings expire after 90 seconds.
* If you retire the experiment, clear the 29 retained configurations for
  that exact device on the test broker. A stock rollback does not clear
  retained messages. Keep the default discovery prefix for this profile.

## Flash and RAM

The [native C code](../../devices/b2500/native/discovery.c) calls the
existing MCU formatters and UART sender from the foreground MQTT task.
One formatted discovery template handles all sensors, including dynamically
numbered cells. The [example image](../../verification/b2500/discovery/space.json)
remains 196,608 bytes long. All offsets are relative to the stock file.

| Offset | Bytes used | Purpose |
|---|---:|---|
| 0x2F284 | 192 | Discovery JSON in the shortened runtime format |
| 0x2F4E8 | 127 | Relocated heatsink routine and new electrical format |
| 0x2F568 | 68 | Relocated balance routine after the heatsink data |
| 0x2F728 | 103 | MQTT commands in the shortened cell format |
| 0x2F7A8 | 2 | Slot interval in the same format |
| 0x2F940 | 519 | Foreground task in the old HTTP upload form |
| 0x2FE00 | 37 | LAN broker command in trailing padding |
| 0x2FE60 | 300 | Sensor descriptors in trailing padding |

These placements reuse 1,011 bytes inside the existing application. The
additional cost in trailing padding compared with local.json is 105 bytes.
187 bytes remain across three gaps, with 116 contiguous at the end.
The slot timer and counter use three bytes reserved by reducing the
normal 1,024-byte report buffer clear to 1,015 bytes. The full MQTT
initialization clear remains. The radio task and its busy flags are still
in use. The builder checks the exact image and limits each section.

The local profile redirects five HTTP URLs under home.arpa. Its old
telemetry POST body becomes `local=1`, leaving 620 bytes for the task.
HTTP requests can still occur and other requests may contain identifiers.
The clock service is still required. Use a private test network with
egress restricted. See [the clock dependency](local-mqtt.md#remaining-cloud-dependencies).

## Reproduce

Use the [pinned Marsemu setup](v4.md#reproduce) and your own V232.2 image.
The bundled Thumb sections contain only the custom routines and constants.
To rebuild and compare them, run `python -m tools.build_discovery` with
Arm GNU Embedded GCC 10.3.1 and arm-none-eabi-objcopy on PATH.

```sh
mkdir -p local
python -m marsforge b2500 trial "$B2500_STOCK" recipes/b2500/discovery.json local/discovery
python -m b2500.space --bundle local/discovery
python -m tools.discovery_reconnect local/discovery
python -m b2500.meter local/discovery/patched.bin --topic-root marsforge --require-discovery
python -m b2500.ota local/discovery
python -m b2500.differential local/discovery > local/comparison.json
```

The trial checks the actual MQTT retain flags, sensor identities, state
topics, timing and telemetry against the plant. The candidate receives no
poll requests. The differential test also exercises normal request traffic.
Its review outcome produces exit code 1.

With amqtt 0.11.3 and paho-mqtt 2.1.0, use a temporary loopback broker
to verify retained delivery and automatic updates.

```sh
python -m tools.discovery_broker local/discovery > local/broker.json
```

To replay the shipped capture in an isolated Home Assistant Core instance,
use a **separate** Python 3.12 environment with the pinned packages listed
in [the replay test](../../tools/verify_ha_discovery.py). Run from the
repository root. This is a one-shot validation tool.

```sh
python -m tools.verify_ha_discovery --expiry
```

## Verification

* [Autonomous trial](../../verification/b2500/discovery/results.json)
  produced three complete sets of readings, a fourth runtime frame and all 29 configurations
  in 60 simulated seconds. [The broker capture](../../verification/b2500/discovery/broker.json)
  includes repeated deliveries. A second client received 29 distinct
  retained topics and no retained state.
* [Home Assistant Core 2024.12.5](../../verification/b2500/discovery/home-assistant.json)
  registered one Marstek device. All 29 values and units matched the
  captured data. All 29 became unavailable after publication stopped.
* In the [disconnect run](../../verification/b2500/discovery/reconnect.json),
  MQTT was interrupted mid-announcement at 33 seconds. The MCU subscribed
  again at 48.60 seconds and reannounced all 29 sensors by 80.52 seconds
  without an extra reset.
* [Simulated BLE installation and stock restoration](../../verification/b2500/discovery/ota.json)
  each acknowledged 1,296 blocks and checked 81 application pages.
* [The 70-second paired run](../../verification/b2500/discovery/differential.json)
  needs review. AC power matched across 700 samples and both images showed
  current at the onset of a protection trip. The candidate issued 28 more
  MQTT publications and three fewer socket sends.


## CT002 and discovery together

Marsemu derives the emulated MCU ID from the firmware by default. Compare
the images with the same ID to avoid changing two things at once. The
[paired results](../../verification/b2500/discovery/meter.json) include
both the earlier local JSON build and this discovery build.

```sh
python -m marsforge b2500 build "$B2500_STOCK" recipes/b2500/local.json local/request
for id in 000102030405060708090a0b 78a1b9efa14ec350ac79eceb f8621cea4503c5895d14a866
do
  python -m b2500.meter local/request/patched.bin --topic-root marsforge --uid "$id"
  python -m b2500.meter local/discovery/patched.bin --topic-root marsforge --uid "$id" --require-discovery
done
```

With the first two IDs the discovery build tracked 200, 450 and 250 W
loads within 11 W at the settled samples, and published all 29 definitions
and three state topics. The first step took 44 seconds with 28 meter polls
versus 45 seconds with 39 polls on the request-driven build. Fewer polls
mean the radio timing still differs. The meter test uses Marsemu's default
simulated services. The autonomous trial uses only a local clock.

**Open regression.** For ID `f8621cea4503c5895d14a866`, the local JSON
and discovery recipes both failed at the first step. Output stayed at
0 W at the 151-second sample despite 119 and 106 polls respectively.
The discovery build repeated the failure with all 29 configurations
and three state topics present. Stock settled at 201 W after 45 seconds
and passed both later steps. The underlying cause is unresolved.
Reproduce the stock control with the same ID.

```sh
python -m b2500.meter "$B2500_STOCK" --topic-root marstek_energy --uid f8621cea4503c5895d14a866
```
