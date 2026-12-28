# Native grid import policy on HMA-1 V232.2

The experimental [adaptive recipe](../../recipes/b2500/adaptive.json) changes the
error seen by the stock adaptive controller. A positive import target
leaves some household demand to the grid. For example, when the house
uses 450 W and the target is 30 W the controller aims for about 420 W AC.
This is a feedback target. It cannot guarantee zero export or enforce an
inverter power ceiling.

## Recipe settings

The recipe supplies integer defaults in watts. [Live control](live-control.md) can override the target and deadband during a session. Home Assistant's existing
Adaptive power switch still turns adaptive mode on and off.

| Parameter | Values | Effect |
| --- | --- | --- |
| `grid_import_w` | 0–100 | Subtract this from the selected signed import reading |
| `grid_deadband_w` | 0–15 | Ignore small positive errors up to this amount |
| `grid_ramp_w` | 0 or 50–800 | Limit each **positive error** passed to the controller. 0 disables the cap. |

With all three values zero the builder omits both the hook and helper.
A 30 W target, 10 W deadband and 200 W cap give a correction of zero at
40 W import, +11 at 41 W, +200 at 450 W and −80 at 50 W export. Negative
errors never encounter the deadband or the cap. The stock regulator can
scale the correction, so the cap specifies neither a power limit nor a
slew rate in watts per second.

## What changes in the MCU

After the stock phase selector loads a signed reading into register R6,
a Thumb call at image offset `0xBD9A` applies the correction and repeats
the displaced configuration load. The [84-byte helper](../../devices/b2500/native/regulation.s)
writes no memory. Raw CT telemetry, pairing, missing-meter handling,
stock clamps and fault paths remain in place. The helper passes the
reading through for adaptive mode off, CT status above 4, split mode,
multiple controllers or absolute readings above 8192 W. The last guard
avoids introducing overflow in downstream signed arithmetic. It does
not validate the meter. Sensor failure, stale data and overrange
behavior still depend on stock firmware.

## Replay

Use Marsemu revision `0e5ccfba1d7cd7e023da01339292d5b6e116c9b4`.
The isolated test inserts only the same position-independent helper in
unused stock padding at `0x2FE30` in memory. The integrated recipe places
it in reclaimed space at `0x2F030`. The two placements cannot be mixed.

```sh
python -m unittest tests.b2500.test_regulation
python -m tools.regulation_trial "$B2500_STOCK" --target 30
```

The [paired traces](../../verification/b2500/regulation.json) sample grid
exchange and cumulative meter polls at one-second intervals from t=1 s.
Both use strict mode, seed 0, the same synthetic UID, two 300 W solar
inputs, the standard CT002 setup helper and the same load steps. This
trial covers the import target. The optional deadband, cap, guards and
boundary values are tested separately by executing the Thumb code in
Unicorn. A [second integrated recipe](../../recipes/b2500/adaptive-tuned.json)
uses a 5 W deadband and 150 W cap together with the 30 W target. Its
[strict trial](../../verification/b2500/v5/tuned-meter.json) ended at
33.6 W versus −0.7 W on stock. This short run does not establish a
benefit over the default recipe or cover all setting combinations.

| Load | Stock last three samples (W) | 30 W target last three samples (W) |
| --- | --- | --- |
| 450 W at 76–78 s | 0.7, 1.7, −0.8 | 32.1, 34.1, 34.9 |
| 250 W at 88–90 s | −2.0, −2.5, 2.9 | 31.0, 30.1, 27.8 |

Both runs recorded 58 polls, six clock notes, no strict errors and no
unexpected resets. Both also reached **563.4 W of export** in a startup
sample with only 200 W of load. The import bias did not prevent that
transient. Do not rely on this experiment for export protection.

The isolated runs used passive debugger hooks to inspect the raw CT
reading and the modified error. The replay script omits those observers.
For the complete adaptive build, use the separate strict meter trial. Marsemu's
stock setup helper parses key-value replies and may resend setup commands
when presented with adaptive JSON.
