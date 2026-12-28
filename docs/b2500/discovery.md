# Native MQTT discovery · HMA-1 V230.7 and V232.2

For writable settings and cell voltage spread see the [controls recipe](controls.md).

The [discovery recipe](../../recipes/b2500/discovery.json) makes the MCU
announce a B2500 device and 29 read-only sensors. It sends readings on its
own. A Home Assistant installation with MQTT discovery enabled needs no
per-sensor YAML, polling automation or translation service. The earlier
[local JSON](local-mqtt.md) recipe remains available for request-driven use.

**Emulator only.** The controller still needs a radio that can connect to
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
  default 10-second target measured about 10.0–10.2 seconds between reports
  of the same kind. Actual timing depends on radio and foreground load.
  The scheduler uses 16 slots per cycle, three for reports and up to 13
  for announcements. It repeats announcements every 16 cycles and
  restarts the sequence on MQTT setup. A five-second quiet period at
  the start of each announcement round lets stock radio tasks run.
  Each new frame reserves about 100 ms of radio time. The stock
  command handlers keep their original transmit timing. A late subscriber
  gets retained definitions and waits for live data. Readings expire after 90 seconds.
* If you retire the experiment, clear the 29 retained configurations for
  that exact device on the test broker. A stock rollback does not clear
  retained messages. Keep the default discovery prefix for this profile.

## V230.7 verification

The [V230.7 runs](../../verification/b2500/compact-mqtt/) use strict Marsemu
`3d018331450172459a3811da10e9a695edf0781b` and the same sensor definitions
as V232.2. Use the complete `local.json`, `discovery.json`, `controls.json`,
`adaptive.json` or `adaptive-tuned.json` recipe. Live grid commands and
standalone sensor patches require V232.2.

### Radio and flash timing

The original sensor build could start a flash erase during a USART1 reply.
A guard on new publications could not protect a reply already in flight.
Extending the startup delay to ten seconds [lost 12 bytes in a sensor
test](../../verification/b2500/compact-mqtt/long-delay-fixture.json).
The current code keeps the five-second delay.

V230.7 discovery builds now check the stock transmitter at the two
energy-counter save sites. If the busy flag is 1 and the nonzero timestamp
is 399–500 ms old, the MCU leaves that save pending. The next foreground
pass checks again. Otherwise it calls the stock save function. This adds
56 bytes and leaves interrupts, protection logic and the Wi-Fi firmware alone.

In a paired 75-second run the [previous build](../../verification/b2500/compact-mqtt/erase-before.json)
lost three bytes at 33.524 s. The [updated build](../../verification/b2500/compact-mqtt/erase-after.json)
lost none. Both runs erased the same 33 pages in order. Only two timestamps
changed, from 33.52 s to 33.56 s. The [sensor fixture](../../verification/b2500/compact-mqtt/fixture-fixed.json)
also went from four lost bytes to zero. The [stock comparison](../../verification/b2500/compact-mqtt/discovery-fixed.json)
shows no additional strict notes. Other flash operations and different radio timings can still overlap.

### Original integration captures

The [broker](../../verification/b2500/compact-mqtt/broker.json) received four
reports of each type in 65 seconds, with intervals of 9.80 to 11.30 seconds.
The scheduler allows 450 ms of catch-up plus 100 ms of sampling tolerance.
The verifier checks cumulative timing from every report. A separate disconnect
at 33 seconds led to resubscription at 49.68 seconds and all announcements
by 88.38 seconds. Home Assistant Core replay checks discovery of 29 sensors
and expiry after 90 seconds without fresh data.

The fixture supplies two different simulated heatsink temperatures and
two synthetic balance register masks. The resulting raw counts were
3,286 and 2,394. The MCU reported both masks without writing the balance
registers. This checks register reporting, not physical bleed current.

```sh
python -m marsforge b2500 trial "$B2500_V230" recipes/b2500/local.json lab-reports
python -m marsforge b2500 trial "$B2500_V230" recipes/b2500/discovery.json lab-sensors
python -m tools.strict_radio "$B2500_V230" --recipe recipes/b2500/discovery.json
python -m tools.telemetry_trial lab-sensors
python -m tools.discovery_reconnect lab-sensors --strict
python -m tools.discovery_broker lab-sensors --strict
python tools/verify_ha_discovery.py --capture verification/b2500/compact-mqtt/broker.json --expiry
```

## Meter priority

The scheduler checks the shared AT command timer and pending command
length, the receive notification and the CT002 state before sending a
frame. The meter task gets priority during sends and reads. During the
900 ms wait between polls, only the first 740 ms are eligible for
discovery. This leaves room for the transmit guard before the next poll.
During a missing meter's 2,700 ms reply timeout the scheduler permits
transmission from 500 through 2,500 ms. A notification from a meter
still takes priority.

A deferred slot keeps its original deadline if it is at most 450 ms
late. A longer delay starts a fresh interval to avoid a burst of
queued messages. These checks also apply to periodic state data. The
[linked code tests](../../tests/b2500/test_scheduler.py) exercise the
boundaries and 16-bit timer rollover.

## V232.2 polling measurements

The [fixed-window test](../../verification/b2500/discovery/cadence.json)
counts actual CT002 requests from second 30 up to, but excluding, second
90 on UID `f8621cea4503c5895d14a866`. The 200 W load changes to 450 W
at 65 seconds and 250 W at 78 seconds. All runs use the same timeline.
The 20 ms simulator steps limit the timing resolution.

| Build | Polls, immediate reply | Longest gap | Polls, 150 ms reply | Longest gap |
|---|---:|---:|---:|---:|
| Stock | 54 | 1.14 s | 41 | 5.04 s |
| Local JSON | 53 | 1.14 s | 53 | 1.18 s |
| Discovery before this change | 39 | 3.38 s | 51 | 2.84 s |
| Discovery with meter priority | 53 | 1.14 s | 53 | 1.24 s |

Gaps are between consecutive polls inside the window. Counts also depend
on the phase of the first poll. With immediate replies, all four builds
had a median gap of 1.12 s. The old scheduler missed entire polls during
announcements. The new build matched the local JSON count with both
reply delays. With no meter answering, it announced all 29 sensors by
52.82 s and sent six readings on each of the three state topics in 90 s.

Run `python -m tools.meter_cadence "$B2500_STOCK"` for the current three
builds. To include the prior version, append `--previous PATH` with the
V232 discovery image built from commit `c44bd9f`. The tool checks its hash.
The [adaptive sweep](adaptive.md) separately measures settling time over
24 paired MCU IDs.

## V232.2 flash and RAM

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
| 0x2F790 | 24 | Clock and meter transaction check |
| 0x2F7A8 | 2 | Slot interval in the same format |
| 0x2F940 | 599 | Foreground task in the old HTTP upload form |
| 0x2FE00 | 37 | LAN broker command in trailing padding |
| 0x2FE60 | 300 | Sensor descriptors in trailing padding |

These placements reuse 1,115 bytes inside the existing application. The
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

## Reproduce on V232.2

Use the [pinned Marsemu setup](qualification.md#reproduce) and your own V232.2 image.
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
  produced four complete sets of readings and all 29 configurations
  in 60 simulated seconds. [The broker capture](../../verification/b2500/discovery/broker.json)
  includes repeated deliveries. A second client received 29 distinct
  retained topics and no retained state.
* [Home Assistant Core 2024.12.5](../../verification/b2500/discovery/home-assistant.json)
  registered one Marstek device. All 29 values and units matched the
  captured data. All 29 became unavailable after publication stopped.
* In the [disconnect run](../../verification/b2500/discovery/reconnect.json),
  MQTT was interrupted mid-announcement at 33 seconds. The MCU subscribed
  again at 48.60 seconds and reannounced all 29 sensors by 80.08 seconds
  without an extra reset.
* [Simulated BLE installation and stock restoration](../../verification/b2500/discovery/ota.json)
  each acknowledged 1,296 blocks and checked 81 application pages.
* [The per-tick comparison](protection.md) confirmed that current at
  the instant of a protection trip belonged to the preceding interval.
  AC power matched across 700 paired samples per build. The [earlier
  report](../../verification/b2500/discovery/differential.json) preserves
  the original warning for the previous discovery image.

## CT002 and discovery together

See [adaptive mode](adaptive.md) for the startup correction, the original
regression and paired load and protection tests against stock.
