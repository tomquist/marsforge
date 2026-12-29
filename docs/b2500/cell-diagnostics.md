# Quiet startup and cell diagnostics

**Simulation only, HMA-1 V232.2.** Both profiles build on [adaptive power](native-profiles.md).
They preserve the stock loader and use the existing Wi-Fi firmware. They
require the same local MQTT broker, radio credentials and LAN clock.
Keep independent export protection in place. Never use a simulated
recovery result as evidence of a physical recovery path.

## Example builds

The [builder](start.md) also lets you lower the factory schedule by itself
on V232.2. Select **Lower the factory output setting**. The two examples
below pair that change with other features for testing.

| Recipe | First schedule when defaults load | MQTT entities | Reclaimed space remaining |
| --- | ---: | ---: | ---: |
| [Adaptive](../../recipes/b2500/adaptive.json) | 800 W | 52 | 346 bytes |
| [Quiet startup](../../recipes/b2500/quiet-start.json) | 100 W | 52 | 274 bytes |
| [Cell diagnostics](../../recipes/b2500/cell-diagnostics.json) | 100 W | 56 | 158 bytes |

All three files are 196,608 bytes. The spare bytes are spread across gaps.
The allocator rejects overlaps, including the two different locations of
the 72-byte radio guard. The original adaptive image still builds byte for byte.

Both recipes set `default_schedule_w` to 100. This replaces the 800 W
constant in the first factory schedule at file offset `0x1645e`. Allowed
values are integer watts from 50 through 255. Omit the option for stock
defaults. This affects the initial all-day **timed** schedule, including
operation without a meter. Existing saved schedules can still request
higher output. The setting does not cap adaptive power or its diagnostic
pulses. It can reduce output for users who rely on timed mode.

Both recipes enable `quiet_discovery`. The [foreground dispatcher](../../devices/b2500/native/quiet.s)
checks both stock energy accounting timers before entering the additional
MQTT scheduler. At timer ages 850–1049 ms or while a save is pending it
runs only the stock MQTT task. Otherwise it enters the usual scheduler,
which also runs that task first. The dispatcher has no RAM writes.
A change in charging direction can cause an unscheduled save. The guard
cannot guarantee lossless reception.

## Cell diagnostics

With `balance_detail` enabled, the MCU appends four values to periodic
`mf/<id>/13` packets and advertises four retained Home Assistant sensors.
IDs 0–51 keep the original meanings. The four extra announcements take
slots 67–70 of the discovery cycle. Periodic readings use the same three
topics. No additional polling is required.

| Discovery ID | Array index | Sensor | Meaning |
| --- | --- | --- | --- |
| 52 | 55 | Thermal flags | Low four bits of cached BSTATUS2. Any set bit clears the estimate |
| 53 | 56 | Lowest voltage | Minimum of reported main cells 1–14 in mV |
| 54 | 57 | Highest voltage | Maximum of reported main cells 1–14 in mV |
| 55 | 58 | Est. balance count | Number of set bits in the estimated balance mask |

The native formatter reads the same cached status and cell report as the adaptive profile.
There are no new chip transactions. Failed reads may omit the suffix.
A positive count means cells appear eligible for balancing. Actual bleed
current is unknown. The [simulation console](balance-history.md) tracks
per-cell estimates, thermal blocks and uncertain intervals. The five
[existing controls](controls.md) are unchanged.

When returning to adaptive or quiet startup, clear the four extra retained configs at
`homeassistant/sensor/<id>/<52..55>/config`. On return to stock clear all
56, using the original sensor, switch or number domain. Use empty retained
configuration messages only. Never retain device commands.

## Reproduce

Use the [tested Marsemu revision](https://github.com/tomquist/marsemu/commit/3d018331450172459a3811da10e9a695edf0781b)
with its native Cortex-M4 guard built. Run from the repository root in an
environment with Marsemu installed. Use fresh private output directories.
The workshop at `python -m b2500.workshop "$B2500_STOCK"` also offers all
three recipes. A build alone performs no emulator checks.

```sh
python -c 'from marsemu.core import guard; assert guard.ON_INSN'
python -m tools.build_discovery
python -m marsforge b2500 build "$B2500_STOCK" recipes/b2500/cell-diagnostics.json lab52
python -m marsforge b2500 check lab52
python -m b2500.space --bundle lab52
python -m b2500.verify "$B2500_STOCK" lab52/patched.bin --recipe recipes/b2500/cell-diagnostics.json
python -m tools.strict_matrix "$B2500_STOCK" stock-runs
python -m tools.strict_matrix lab52/patched.bin detail-runs
python -m tools.grid_report stock-runs detail-runs --detail
python -m devices.b2500.balance_forecast lab52
python -m tools.discovery_broker lab52
python -m tools.verify_controls lab52
python -m b2500.ota lab52 --strict
python -m b2500.ota lab52 --strict --direction interrupted
```

The [grid comparison](grid-report.md) uses six MCU identities and four
distinct MQTT IDs. It pairs identical hardware, loads, command times and
strict SRAM seeds. Export energy uses one-second samples. Peaks between
samples can be larger. A 90-second test cannot establish long-term behavior.

## Isolating the radio collision

The stock controller saves energy totals when a charge or discharge state
ends. A timer guard cannot predict this case. Two extra strict 75-second
runs kept the 800 W default to reproduce the collision. Both used the same
400 W load, simulated radio and local clock. The [baseline](../../verification/b2500/v52/no-retry.json)
recorded three unread USART1 bytes during flash operations at 33.526 s.
The [retry](../../verification/b2500/v52/retry-result.json) recorded none.
Both erased the same 33 regions in the same order. The affected erase pair
moved from approximately 33.52 to 33.56 s on the simulator's sampling clock.
These are lost bytes, not a count of lost commands.

The separate [radio experiment](../../recipes/b2500/radio-retry.json)
enables `accounting_retry` with adaptive telemetry and the timer guard.
The [56-byte routine](../../devices/b2500/native/accounting.s) runs only at
the two energy accounting save calls. It returns the existing pending
state when the radio is busy and its timer age is 399–500 ms. The native
publisher backdates this timer by 399 or 400 ms. Other traffic can enter
the same window. The next foreground pass retries. Outside the window
the routine calls the original save and returns zero. This preserves the
original pending-state machine without a spin loop. A power cut during a
deferral could lose a recent update. The test did not verify saved counter
values after a cut, nor guarantee progress under repeated timer restarts.
The quiet startup and cell diagnostics presets leave this experiment disabled.

```sh
python -c 'import json; d=json.load(open("recipes/b2500/radio-retry.json")); del d["accounting_retry"]; print(json.dumps(d))' > no-retry.json
python -m tools.strict_radio "$B2500_STOCK" --recipe no-retry.json
python -m tools.strict_radio "$B2500_STOCK" --recipe recipes/b2500/radio-retry.json
```

## Recorded checks

The [cell diagnostics evidence](../../verification/b2500/v52/) is for image
`368a1933eb2dd4d139da085ac32eeca5b2ee33c446419e4bd145ba0bf8fb72cb`.
The [quiet startup matrix](../../verification/b2500/v51/) uses earlier Marsemu revision
`0e5ccfba1d7cd7e023da01339292d5b6e116c9b4` with its own paired stock runs.

* Both 85-second boot trials had six types of clock notes. Cell diagnostics added no
  strict findings. Both reported 532 W solar input. The broker saw a 100 W
  first schedule in all five runtime packets. With a nominal 10-second
  interval those packets were 10.50–12.78 s apart during discovery.
  The final retained announcement arrived at 80.62 s.
* Home Assistant Core 2024.12.5 replay grouped the 51 sensors under one
  device. All 51 became unavailable after the expiry window. Five controls
  produced both command sets. The broker logged two unbroadcast-message
  warnings at shutdown. A separate MCU trial changed and restored all
  five settings with readbacks at 101.34 s and 115.00 s. Neither test
  proves that a live broker will deliver every command.
* Stock and cell diagnostics both cleared the mask and turned off both FETs at 22 s
  during the 85 °C thermistor injection. Both restored mask 8 and both FETs
  at 41 s after release. The MCU issued no host balance writes.
* Strict loader install, restore and interrupted recovery each acknowledged
  1,296 blocks and read back 81 pages on the **completed** transfer.
  The cut occurred after 144 blocks (page 9). The partial flash retained
  pending state 2. A fresh emulator recovered the stock application without
  reseeding the pending record. Initial entry into the loader still uses
  a simulated pending record. No hardware installation was performed.

To replay the reviewed broker capture use the isolated environment in
[discovery.md](discovery.md) and run
`python tools/verify_ha_discovery.py --capture verification/b2500/v52/broker.json --expiry`.

### Adaptive power results

The [six cell diagnostics pairs](../../verification/b2500/v52/grid.json) used a fresh
configuration, two 300 W PV inputs and a CT002. Across this particular
90-second 200 → 450 → 250 W scenario the lower factory setting eliminated
sampled export through second 55. Timing of phase detection remained
important. Export still peaked at 513.8 W just after the last step. The
test combines the new schedule and the 30 W target, so the total difference
cannot be attributed solely to the adaptive algorithm.

| Across six runs | Stock | cell diagnostics |
| --- | ---: | ---: |
| Mean sampled export | 2.322 Wh | 1.323 Wh |
| Worst sampled export | 563.9 W | 513.8 W |
| Time to settle after final load change | 5 s | 5 s |
| Worst mean absolute error over final 10 s against own target | 1.79 W | 1.13 W |
| Meter polls | 58 on five, 56 on one | 57 on all six |

All cell diagnostics runs ended at 29.7 W of import with a 30 W target. Each had
56 discovery IDs and a final CT002 adaptive-mode readback. The 15 W
settling tolerance requires at least five consecutive samples. Expect
different results with other loads, stored schedules, meters and radios.

## Separate V230.7 regression check

The full project run completed 189 tests with one error. The older V230.7
loopback passthrough test observed `fktc=ON` after requesting OFF. It passed
in a separate isolated run and failed again in the complete run. The cause
is unresolved. Neither V232.2 recipe applies to that image. The test still
requires readback and does not repeat the write automatically. The successful
V232.2 trial cannot establish reliable command delivery on V230.7.
