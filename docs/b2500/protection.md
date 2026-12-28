# Interpreting B2500 protection trip currents

The [archived V232 discovery comparison](../../verification/b2500/discovery/differential.json)
reported charging in stock and patched firmware at 44 and 47 simulated
seconds. Those readings pair the **current over the preceding 10 ms**
with the **gate state at the end of those 10 ms**. To distinguish them
from continued charging, the [new probe](../../tools/protection.py)
records both gate states while each MCU runs the complete 70-second
[differential scenario](differential.md).

In Marsemu [c6917e9](https://github.com/tomquist/marsemu/blob/c6917e9c7df6e7b0d642bda9de7eaca9751c7291/marsemu/plant/b2500.py#L741-L785),
the plant uses the starting FET mask to pick the packs that can charge
or discharge. It integrates current for one 10 ms interval. Every tenth
interval the battery monitor evaluates its protections and updates the
FET mask. The ADC refresh comes last. The mask's low bit allows discharge
and the next bit allows charging.

## Reproduce

Use the [Marsemu checkout and dependencies](qualification.md#reproduce) and an
unmodified HMA-1 V232.2 image. All communications are simulated.

```sh
python -m tools.protection "$B2500_STOCK" --uid 000102030405060708090a0b > protection.json
python -m unittest tests.b2500.test_protection tests.b2500.test_differential
```

The report includes the image hashes, gate changes, adjacent ticks and
the two comparisons against the same stock run. The checks cover all
7,000 integration intervals per image and 700 paired samples per comparison.
The tool exits nonzero for protection failures or other differential
findings. It preserves current when reporting transitions.

* A trip must block the corresponding direction as soon as the battery
  monitor evaluates it. Even one 10 ms interval of current in the
  prohibited direction triggers review, including the release interval.
* For a sample exactly on a trip edge, the differential checker requires
  matching tick time, current, trip names, ending mask, an initially
  permitted direction and a newly blocked direction. Without those
  observations the original 0.1 A sample-level guard still applies.
* The adaptive meter matrix also injects an open first temperature
  sensor for three seconds and a 3,950 mV cell 4 reading for two seconds
  after the load steps. It checks all 800 intervals of an eight-second
  window. Relative transition times depend on the 100 ms measurement phase.

These observations apply to the model. They cannot establish real sensor
accuracy, electrical cutoff latency, hardware protection thresholds or
safe behavior of a physical battery.

## Discharging while overvoltage is active

During adaptive operation a charge FET can appear enabled even though
the pack is discharging. Marsemu's
[SH367309 model](https://github.com/tomquist/marsemu/blob/c6917e9c7df6e7b0d642bda9de7eaca9751c7291/marsemu/periph/sh367309.py#L292-L299)
implements the ENMOS setting, which enables that path when the sense
circuit reports discharge. The charge gate alone cannot tell us the
direction of flow.

The adaptive probe records these events in `ov_gate_ticks`. A charge
gate event during overvoltage requires review unless all of the following
are true for the observed phase of the interval.

* Overvoltage is the only trip and the gate mask is 3.
* Bit 6 of SCONF1 is set, the direction latch says discharge and the
  sampled sense voltage is below the negative detection threshold.
* Actual integrated pack current is strictly negative.

Zero, positive or nonfinite current with that gate enabled, missing
direction evidence, or another concurrent trip fails the check. The
[test suite](../../tests/b2500/test_protection.py) exercises these
cases and reproduces the gate change in the Marsemu front end.

For example, the earlier discovery build in commit `c44bd9f` with UID
`f8621cea4503c5895d14a866` recorded 26 such intervals from 6.870
through 7.120 s relative to fault injection. SCONF1 was `0x6E`,
direction was `0x40`, and net current ranged from −2.04 to −1.51 A.
The pack was discharging throughout those intervals.

## Results for UID 000102030405060708090a0b

In the [V232.2 run](../../verification/b2500/protection.json) stock,
local JSON and discovery showed the same transitions. All three passed
the directional checks for 420 charge-blocked intervals and 200
discharge-blocked intervals each.

| Fault | First trip | Mask change | Current in interval ending at trip | Next 10 ms | Release |
|---|---:|---|---:|---:|---:|
| Open sensor, cold charge and discharge protections | 44.000 s | 3 → 0 | +3.5615 A | 0 A | 46.000 s |
| Overvoltage | 47.000 s | 3 → 1 | +2.4589 A | 0 A | 49.200 s |

Both firmware comparisons passed. AC output matched stock across 700
paired samples per build. The largest pack-current differences were
0.04 A for local JSON and 0.02 A for discovery. The local JSON build
issued three fewer socket sends than stock. Discovery issued three fewer
socket sends and 29 additional MQTT publications. These counts describe
the simulated radio commands and cannot establish delivery.
