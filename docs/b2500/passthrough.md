# Solar routing and surplus feed-in

[Choose routing, pauses and charge limits](features.md#solar-passthrough)

## Independent routing tests

[Strict comparisons and reproduction instructions](../../verification/b2500/routing/README.md)

The experimental power controls change the controller's decision to
start the direct route. They do not change the stored charge estimate,
cell thresholds or the two persistent preferences described below.

For both HMA-1 builds, the strict Marsemu tests replay the original timer
routine with two simulated 35 V panel readings. With the full-charge bit
set and 100% charge, the original code drops PB6, PB7, PB14 and PB15 after
10 seconds. PB13 and PB12 rise after another 30 seconds. At 35% with the
full-charge bit clear, stock leaves the converters on. Marsforge in
`direct` repeats the original full-charge sequence at 35%. In `off` it
blocks the direct route even with the full-charge bit set. This test
supplies the controller's input fields and timer ticks directly.

The separate whole-device comparison boots each image normally and sends
the same MQTT commands to stock and modified controllers. It records
every switch change, checks the main battery's charge estimate, and
injects a cell overvoltage at the end. Unmodified Marsemu has no HMA
direct path model. **These tests verify switch commands only.** A wiring
diagram or measurements at the panel, inverter and battery terminals are
needed to validate the electrical path.

The runtime message is `cd=91,p=RCDLLHH`. R selects automatic (0), blocked
(1) or direct (2). C and D each pause charging or battery output when 1.
LL and HH are two decimal digits each. 00 disables the corresponding
extra limit. Malformed commands and invalid ranges leave the last accepted
settings in place. The MCU applies the limits before dispatching its power
state and filters each driver call. Releasing a pause returns control to
the original converter startup logic.

## Original routing preferences

The HMA-1 exposes two persistent settings. The input flags describe
what the controller reports at the time of a reading.

| Reading or control | Meaning |
| --- | --- |
| `surplus` | `ON` permits surplus feed-in. This maps to **zero** in `tc_dis` and in `cd=31,touchuan_disa=0`. |
| `fktc` | Full-pack routing preference set with `cd=38,fktc=0` or `1`. The [protocol notes](https://github.com/tomquist/hm2mqtt/blob/main/docs/b2500.md) associate 1 with measured converter operation and 0 with direct routing on some builds. |
| `input1` and `input2` | Bit 1 of the respective `p1` and `p2` runtime fields. Even a high flag cannot establish actual power flowing through a physical switch. |
| `ct_status` | Runtime `c1`. The protocol notes associate 12 with full-pack pass-through. |
| `measured_pv_w` and `measured_output_w` | Sums of the two MCU input and output power readings. A direct path may bypass those measurements. |

## Local control

Use a trusted loopback MQTT broker with this device's command and telemetry
topics and `paho-mqtt` 2.x. Replace `DEVICE_ID` with the lowercase 32-hex
ID from the subscription. Set `--port` if the broker uses a different port.
The first command only reads. The others **write persistent settings**.

```sh
python -m b2500.passthrough local plant DEVICE_ID
python -m b2500.passthrough local plant DEVICE_ID --set ON
python -m b2500.passthrough local plant DEVICE_ID --surplus OFF
```

`--set OFF` selects `fktc=0`. It does **not** disable export.
Enabling feed-in requires `--surplus ON --allow-export`. Only use that
setting where exporting is permitted and independently controlled.
Changing either flag can affect power flow immediately. There is no
command here to force an individual relay, override full-charge detection
or change a protection threshold.

The client reads current state, sends at most one setting command, and
reads again. It rejects ambiguous, retained or incomplete reports and
restricts writes to HMA-1 runtime releases V230.7 and V232.2. The MQTT
protocol has no request ID and no transactional write acknowledgment.
Stop other controllers before use. After a timeout, check state before
retrying. Never automate repetitive flash writes.

## Reproduce the emulator experiments

Run with Marsemu in the Python environment. Each command starts with
fresh emulated state. The first experiment leaves the timer in control
and reads the flags eight seconds after each change. The other two pair
a simulated CT002, select adaptive mode, and sample at approximately
4, 14 and 24 simulated seconds after each setting change.

```sh
python -m b2500.fullpack experiment/active.bin
python -m b2500.passthrough_lab experiment/active.bin --soc 100
python -m b2500.passthrough_lab experiment/active.bin --soc 50
```

The V232 extended image was tested with two 300 W PV sources and one
14-cell pack. The adaptive runs use a 200 W house load. Grid power is
positive for import. Battery current is positive while charging. Each
scenario enables surplus, selects `fktc=1`, restores `fktc=0`, then
restores the original surplus-disabled state. Each read checks both
settings. The scenarios only write supported commands to the emulator.

Marsemu models PB6/7 as PV converter enables and PB14/15 as output
enables on this board. It models PB12 direct switching on the older
V1 hardware. On this HMA-1 board the experiment can observe PB12/13 but
the plant lacks a corresponding direct PV-to-inverter path. Treat any
power reading during asserted bypass signals as incomplete. The test
cannot certify physical export limits or safe disconnection.

For an opt-in end-to-end loopback test install `amqtt` and `paho-mqtt` 2.x.
Use an image with topic root `plant`. The test opens a temporary broker
on 127.0.0.1 port 28733 and runs the same client against emulated firmware.

```sh
B2500_PASSTHROUGH_IMAGE=lab/patched.bin python -m unittest tests.b2500.test_passthrough_broker
```

### Observations

The V230.7 lab firmware passed the loopback test. Its consecutive
`(surplus, fktc)` reports were `(OFF, OFF)`, `(ON, OFF)`, `(ON, ON)`,
`(ON, OFF)` and `(OFF, OFF)`. Both input flags stayed clear in these
50% SOC samples. This proves the broker path and readback for both settings.

On the [stock timer](../../verification/b2500/fullpack.jsonl) the V232 extended build
reported 763.8 W simulated AC eight seconds after disabling surplus.
Its default timer targets 800 W DC. The setting does not cancel the
timer or guarantee zero grid export.

With adaptive control, the [50% trace](../../verification/b2500/passthrough-50.jsonl)
and [100% trace](../../verification/b2500/passthrough-100.jsonl) show similar AC output.
Here are the samples about 24 seconds after each change.

| Surplus | fktc | AC at 50% | AC at 100% | Battery current at 100% |
| --- | --- | ---: | ---: | ---: |
| On | 0 | 200.2 W | 200.2 W | +5.96 A |
| On | 1 | 199.8 W | 200.2 W | +5.97 A |
| On | 0 restored | 198.2 W | 200.2 W | +5.88 A |
| Off restored | 0 | 200.6 W | 198.2 W | +6.01 A |

Both runs kept the input bypass flags clear and PB12/13 low at the
sample points. **A reported 100% SOC did not prove charge termination.**
The plant still showed positive charge current. These measurements
verify changes to the settings and demonstrate CT regulation. They leave
actual engagement of a direct route unverified.

The adaptive traces use Marsemu revision `5f222f3` and V232 extended
image SHA-256 `a93d83c4cb07b2814d2f68b7001a25d846118983a3dd8dcf23f15e0f7b9cff02`.
