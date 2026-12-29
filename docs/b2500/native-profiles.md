# Native profiles for HMA-1

These are examples used for repeatable tests. The [builder](start.md)
lets you combine features and saves the result as a JSON recipe. Keep the
original firmware for rollback.

* [Discovery](discovery.md) publishes local sensor data.
* [Controls](controls.md) adds two routing preferences, charge priority, adaptive mode and discharge depth.
* [Adaptive power](regulation.md) adds build-time grid settings and [balance forecasts](balance-forecast.md).
* [Quiet startup and cell diagnostics](cell-diagnostics.md) change the first schedule and radio timing.
* [Live control](live-control.md) lets the operator change target and deadband in RAM.

## Compatibility

V230.7 supports [request-driven reports](local-mqtt.md), [sensor discovery](discovery.md),
[controls](controls.md) and both adaptive recipes. Open **Settings** under **Leave some household demand to the grid** to adjust the values. The tuned example sets a
5 W deadband and a 150 W positive error cap. Live changes to those grid
settings, quiet startup and detailed cell diagnostics require V232.2.
All profiles support V232.2 stock SHA-256 `c7e818e2b0008533c19ae286f5d023e207e840ae7e2f6e171fe9cda22531eb2c`.
The [portable qualification matrix](qualification.md) covers a different set of patches.
No radio changes are required in the emulator. A physical radio still needs
compatible credentials, TLS and a reachable LAN broker. Do not rely on this
firmware to prevent export.

## Adaptive recipe

* [Flash reclamation](reclaim.md) provides 1,618 bytes in two ranges.
  The [allocation report](../../verification/b2500/v5/space.json) shows 1,272
  bytes reserved for this build and 346 bytes left in separate gaps. The
  196,608-byte file still ends with 19 bytes of padding. Provisioning data
  remains private and is restored in RAM at startup.
* [Adaptive power](regulation.md) aims for 30 W of grid import in the example
  recipe. The MCU applies a configurable correction to its selected meter reading.
  Setting all three grid parameters to zero removes this hook. The two optional
  limits affect positive corrections only. The original controller handles
  output limits, phase selection, diagnosis and missing readings.
* [Balancing](balance-forecast.md) reports whether the chip uses host control, its
  cached threshold, a per-cell estimate and a configurable spread warning.
  A nonzero estimate is a prediction. There is no measurement of the actual
  bleed current. The warning setting does not change any protection threshold.
* [Home Assistant](controls.md) gets 47 sensors and five controls over MQTT.
  Grid settings are read from flash. Choose [live control](live-control.md)
  to change the target and deadband during operation.
* The simulation console records up to 144 main-pack readings and 32
  changes in temperature, power limiting and spread alerts in memory.
  This history disappears when the console exits.

## Build a simulation bundle

Use the [Marsemu revision tested here](https://github.com/tomquist/marsemu/commit/0e5ccfba1d7cd7e023da01339292d5b6e116c9b4).
Run from the Marsforge root with Marsemu installed and a fresh output directory.
Use a private working directory. Generated bundles contain both images.

```sh
python -m marsforge b2500 inspect "$B2500_STOCK"
python -m marsforge b2500 trial "$B2500_STOCK" recipes/b2500/adaptive.json lab-adaptive
python -m b2500.space --bundle lab-adaptive
python -m b2500.console lab-adaptive/patched.bin --strict
```

In the console, try `step 60 400 300 300`, then `status`, `history` and `quit`.
The console communicates only with the emulator. To edit the recipe in a
browser, run `python -m b2500.workshop "$B2500_STOCK"` and open the loopback
URL it prints. Choose **Leave some household demand to the grid** and **Estimate cell balancing** to reproduce this example. This creates
a bundle without running verification. Use `python -m b2500.verify` with the
unpacked stock, patched image and recipe to test it.

## Discovery and operations

Follow the [LAN clock, MQTT and radio setup](discovery.md) and
[command permissions](controls.md). The firmware uses a fourth group of
discovery slots, keeping the three periodic report topics. The broker trial
observed the last announcement at 69.36 s. After rollback, remove obsolete
retained discovery configs. The adaptive profile adds sensor IDs 35–51. Keep IDs 0–34 if
returning to the controls recipe. Returning to stock requires clearing all
52 configs. Never retain a command.

| Report | New positions | Meaning |
| --- | --- | --- |
| `mf/<id>/13` | 51–54 | Host mode, threshold (mV), estimated mask, spread alert |
| `mf/<id>/1` | 85–89 | Marsforge version, import target, deadband, positive error cap, spread alert level |
| `mf/<id>/1` | Existing 40–42, 54, 45–46, 77, 81 | Meter connection, target, reading, state, temperature alarms, power limiting, meter type |

Only autonomous frames gain the new suffixes. A failed chip read can shorten a
cell frame. The discovery template then renders the missing fields as unknown.
Keep consumers compatible with the original on-demand layouts.

## Strict comparisons

[Recorded evidence](../../verification/b2500/v5/) uses offline Marsemu.
The paired runs fix device ID, randomized SRAM seed, plant and input timing
within each scenario. The comparison rejects additional strict findings,
unexpected resets, trips, balance writes and mismatched modeled masks.
Clock-off accesses at startup produced the same six notes at the same program
counters in stock and the adaptive profile. Neither run had a non-note violation.

| Scenario | Stock | Adaptive |
| --- | --- | --- |
| Uneven 95% pack, cell 4 at 100%, 65 s | Effective mask 8 after startup | All four forecasts matched mask 8. Maximum pack difference 1 mV. AC samples matched |
| 85 °C thermistor injection at 20 s, released at 39 s | Both FETs off and mask 0 at 22 s, recovery at 41 s | Same transitions and no host balance writes |
| Integrated 90 s load steps, 200 → 450 → 250 W | 58 meter polls, final −0.7 W | 57 polls, last three grid samples 27.7, 29.7 and 34.0 W |
| BLE loader, 1,296 blocks and 81 pages | Stock-to-stock reference | Install and restore verified. Simulated power loss after page 9 recovered to stock |

The meter test sends the same setup commands at fixed times. Marsemu's
automatic setup helper expects key-value responses and can resend setup when
it receives JSON. The integrated trial shows **substantial transient export**
before stable regulation. The [separate isolated test](regulation.md) also
found a 563.4 W export sample with both controllers. The 30 W setting is a
target, never an export interlock. One paired run cannot establish equivalent
meter performance across IDs, loads or reply delays.

The [broker capture](../../verification/b2500/v5/broker.json) was replayed
in Home Assistant Core 2024.12.5. The separate [command trial](../../verification/b2500/v5/controls.json)
injected the same payloads into the strict MCU and verified periodic readback.
A delayed meter slot can reclaim up to 450 ms during the next cycle. The adaptive
audit allows that plus 100 ms acquisition tolerance and checks cumulative
drift. The 10 s broker trial saw 9.72–10.66 s between runtime reports.

```sh
for scenario in meter uneven
do
  python -m tools.strict_comparison lab-adaptive/stock.bin "$scenario" > "stock-$scenario.json"
  python -m tools.strict_comparison lab-adaptive/patched.bin "$scenario" --baseline "stock-$scenario.json" > "adaptive-$scenario.json"
done
python -m tools.verify_controls lab-adaptive
python -m tools.discovery_broker lab-adaptive
python -m b2500.ota lab-adaptive --strict
python -m b2500.ota lab-adaptive --strict --direction interrupted
```

Use the [HA replay environment](discovery.md) for
`python tools/verify_ha_discovery.py --capture verification/b2500/v5/broker.json`.
Both transfer tests seed a pending update in the emulator. Recovery reboots
from the partially written flash without seeding a second pending record.
Hardware recovery, stack margins, real TLS, radio packet loss, electrical
behavior and arbitrary power cuts remain unverified.

## Recovery and open work

The [reconnect trial](../../verification/b2500/v5/reconnect.json) disconnected
the simulated radio at 33 s during initial discovery. The MCU subscribed
again at 49.68 s and completed all 52 announcements by 98 s. Run
`python -m tools.discovery_reconnect lab-adaptive` to repeat the test.

The clock-only test supplies a LAN time response
and verifies both subscriptions. One request six seconds after the second
subscription went unanswered under strict timing. The test allows one
additional status request after confirming reconnection. This retry is
in the test client only. A successful reconnect does not guarantee delivery
of each command. Verify a fresh runtime report before depending on a setting.

Before hardware evaluation, check radio traces during flash writes, independent
export limits, current and cell-voltage calibration, thermal trips under load,
stack margin and a tested recovery path for the exact controller and loader.
Keep physical programming blocked. The adaptive recipe covers one interrupted page boundary. See [live control](live-control.md) for all page boundaries on that profile. Balancing actuation, charge
ceilings, thermal derating, new routing algorithms and authenticated remote
terminal access remain outside this build. Hardware rollback and recovery still require independent verification.

### Radio receive loss during flash operations

The [75-second boot comparison](../../verification/b2500/v5/results.json)
exposed an additional strict-mode note at 44.534 s. The adaptive build had three USART1
receive losses during a flash operation. Stock had none. The
[controls image](../../verification/b2500/v5/radio-controls.json) had four
and the [same image with reclamation](../../verification/b2500/v5/radio-packed.json)
also had four. These are counts of receive losses, not a count of lost MQTT
commands. The matched load and uneven-pack scenarios used different inputs
and did not exhibit this note. All 52 configurations reached the broker
in the separate replay test. The potential loss of radio responses remains
a reason to withhold hardware deployment.

Reproduce the two isolation runs with the same UID and seed 0.

```sh
python -m tools.strict_radio "$B2500_STOCK"
python -m tools.strict_radio "$B2500_STOCK" --packed
```
