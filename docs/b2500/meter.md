# Offline CT002 load-step test

Use the Python environment that has Marsemu installed. From this project run

```sh
python -m b2500.meter patched.bin --topic-root plant
python -m b2500.meter patched.bin --topic-root plant --loads 150 400 200 --delay-ms 100
```

The test boots the supplied firmware with a simulated 14-cell battery, two
300 W PV inputs, two microinverters and a single-phase house. Marsemu's
`configure_self_consumption` sends the CT002 pairing and adaptive mode
commands to the MQTT topic the MCU actually subscribes to. The test checks
the expected topic root and HMA-1 identity. The in-process meter answers
the firmware's UDP polls with net house power. All connections stay inside
Marsemu and the test discards the emulated state on exit.

Each load must be 50–700 W. The optional meter reply delay is 0–1000 ms
of simulated time. At each step the test requires a fresh meter poll and
three consecutive one-second samples within ±15 W of zero grid exchange.
It exits with an error after 150 simulated seconds on a step without a
successful response. Positive grid power means import. The first elapsed
time includes pairing and adaptive mode setup after MQTT subscription.

This tests the existing V232 controller through patched communications.
See below for the companion adapters that translate other meter formats.

## Observed with the lab recipe

With HMA-1 V232 and no added delay, Marsemu recorded these values at
the end of each step. The MCU subscribed under `plant/HMA-1/App/`.

| Load (W) | AC output (W) | Grid (W) | CT polls | Simulated seconds |
| ---: | ---: | ---: | ---: | ---: |
| 200 | 201.0 | −1.0 | 39 | 45 |
| 450 | 459.3 | −9.3 | 5 | 6 |
| 250 | 251.1 | −1.1 | 5 | 5 |

## Run a different meter through the CT002 adapter

The companion bridge uses Marsemu's CT002 wire codec. It reads a JSON
snapshot on each eligible poll and replies as a single HME-4 meter.
Install Marsemu for both the bridge and the simulator. The adapter runs
on a separate computer. It does not modify the B2500's meter drivers.

| Source | Expected input | Phase mapping |
| --- | --- | --- |
| `shelly-em` | Shelly EM Gen1 `/status` | First `emeters[].power` on A. Second clamp ignored. |
| `shelly-3em` | Shelly 3EM Gen1 `/status` | First three `emeters[].power` values on A/B/C. |
| `shelly-pro` | Pro 3EM `/rpc/EM.GetStatus?id=0` | `a_act_power`, `b_act_power`, `c_act_power` on A/B/C. |
| `ha` | One Home Assistant REST sensor state | `state` in W or kW on A, with `attributes.unit_of_measurement` and timezone-aware `last_updated`. |

Use a **net grid power** measurement with positive import and negative
export. Verify phase order and sign before use. Example offline runs
generate readings in these formats from the simulated household grid.

```sh
python -m b2500.meter lab/active.bin --topic-root plant --source shelly-pro
python -m b2500.meter lab/active.bin --topic-root plant --source ha --loads 210 460 260
```

For a local bench, have an existing collector write each successful
measurement atomically to a private file. For example, on a trusted isolated
network with a Gen1 Shelly 3EM at 192.168.1.25, run in a private directory

```sh
while true; do
  curl -fsS --max-time 2 http://192.168.1.25/status -o grid.tmp && mv grid.tmp grid.json
  sleep 1
done
```

Start the bridge separately. Replace all example addresses. Use the battery's
BLE MAC from the CT poll, the battery's LAN IP and a unique meter MAC
configured on the battery as CT002. Stop other meter emulators first.

```sh
python -m b2500.bridge --source shelly-3em --input grid.json \
  --bind 192.168.1.10 --battery-ip 192.168.1.50 \
  --battery-mac c8478c000002 --meter-mac 112233445566
```

The example binds UDP 12345 for unicast. For broadcast discovery on an
isolated bench, binding 0.0.0.0 may be necessary. This listens on every
IPv4 interface. Firewall the port to the battery. IP and MAC filters cannot
authenticate UDP traffic. The bridge only answers matching HMA-1 polls for
its meter MAC or the all-zero discovery address. It assumes one battery,
reports a synthetic RSSI and omits multi-battery coordination.

A missing, invalid, oversized or older-than-five-second file suppresses the
reply. HA also requires a fresh sensor timestamp, so unchanged readings can
time out. Shelly freshness relies on file modification time. Never refresh
a cached sample on collection failure. A lost meter may leave the B2500
using its previous setpoint until its own timeout. Do not rely on the bridge
as an export limiter. Physical meter discovery and regulation are untested.

In Marsemu the HA kW fixture produced 210.4, 461.9 and 260.1 W of
simulated AC output for 210, 460 and 260 W loads. A separate UDP loopback
test with the Gen1 3EM fixture returned 200, −30 and 80 W on A/B/C
(250 W total) and stopped replying after the file became stale.
The Pro 3EM fixture reproduced the three results in the lab table above,
using the same battery firmware and household loads.
