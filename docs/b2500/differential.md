# Stock and candidate differential tests

The runner verifies the input bundle by rebuilding it, then starts two
independent Marsemu B2500 instances with identical starting charge, simulated
UID, solar generation, house load and fault schedule. It executes both real
MCU images with the stock FC41D model, simulated MQTT, HTTP and sockets
offline, and AFE protection enabled. It never writes to a battery. The
calibration target is Marsemu commit `c6917e9c7df6e7b0d642bda9de7eaca9751c7291`.
Run these commands from the workshop root in the Marsemu Python environment.

```sh
python -m b2500 build "$B2500_STOCK" recipes/b2500/observatory.json obs-v232
python -m b2500.differential obs-v232 > pair-v232.json
python -m b2500 build "$B2500_V230" recipes/b2500/lab.json lab-v230
python -m b2500.differential lab-v230 --extensions 1 > pair-v230.json
```

Use new bundle directories and output files. A successful comparison exits
zero. A review result exits one and preserves the JSON report. Other errors
may abort before writing JSON. A match establishes agreement within the
chosen scenario and tolerances only. Stock and candidate can share defects.

## Simulated timeline

The default starting pack has 14 cells, 50 Ah and 50% SOC. Each solar
input starts at 300 W peak. Phase A starts with 400 W of house load. Up
to two optional 50 Ah extensions start at the same SOC as the main pack.
The test requests runtime, cell and electrical reports 6, 9 and 12 seconds
after each subscription. These are read requests. No power-control commands
are sent. The house load change exercises the meter model. The firmware can
ignore it when configured for a fixed timer.

| Simulated seconds | Stimulus |
|---|---|
| 27–29 | Remove both solar inputs, then restore |
| 30–32 | Increase house load to 780 W |
| 33–35 | Disconnect inverter 1 |
| 36 | Disconnect MQTT, requiring the MCU to resubscribe |
| 38–40 | Simulate corrupt AFE response CRCs |
| 42–44 | Open the first pack temperature sensor |
| 46–49 | Override cell 4 measurement to 3,950 mV |
| 51–54 | Open the first heatsink sensor at 4,095 ADC counts |
| 56–59 | Disconnect extension 1 if present |
| 61–64 | Disconnect extension 2 if present |
| 70 | End the short trial |

A sensor override changes the measured value, leaving the modeled cells
intact. The AFE model starts with a 4,100 mV overvoltage threshold and a
40 s delay, and firmware may reprogram it. The cell pulse is a disagreement
test. `ov_observed_both` says whether an overvoltage trip was actually seen
in both runs. An absent trip does not demonstrate protection under sustained
overvoltage. Similarly, an injected read fault does not prove that the MCU
polled the affected register during that interval.

## Reading the comparison

* `stock` and `candidate` give the image SHA-256, simulated CPI, changes
  in final flash pages, startup and reconnect times, event application
  times, report groups, AT command counts without arguments, and GPIO
  edges. Flash page offsets are hexadecimal. Final readback cannot detect
  temporary writes or count erase cycles.
* `comparison.pairs` counts paired observations. Each checkpoint is
  `[second, stock, candidate]` with a row of
  `[AC watts, pack amps, FET mask, trip names, effective balancing mask]`
  for each side. Checkpoints cover the first 70 seconds. Regression
  checks use all samples, including those omitted from the checkpoints.
* `comparison.peaks` lists maximum absolute paired differences.
  Tolerances are engineering choices for detecting regressions in this
  model. They are 20 W AC and per DC output, 30 W aggregate and per PV
  input, 0.6 A pack current, 0.3 V pack voltage, 30 mV per cell and
  0.2 percentage points of charge. Pack current, voltage and SOC limits
  also apply to extensions. FET states, active trips and balance masks
  must match exactly. Inspect `differences` and `first_s` for deviations.
* `pins` compares PB6, PB7 and PB12–15 transitions individually, preserving
  order and polarity per pin and allowing 100 ms of timing drift.
  The GPIO watcher observes output register changes between scheduled
  samples. It cannot establish physical switching or capture analog glitches.
* Both sides must finish, avoid MCU faults, halts, unexpected resets,
  refused flash operations, distribution changes and bad AFE write CRCs,
  and restore MQTT runtime, electrical and cell telemetry. The requested patch's extra field
  names must appear. A runtime message may be unsolicited. Use the
  [paired startup trial](verification.md) for additional content checks.
* AFE trips must occur and clear in each trial. Directional charge and
  discharge current during corresponding protection trips, balancing
  during thermal trips and current from disconnected extensions trigger
  review. The sample-level allowance is 0.1 A. The main pack also gets a
  [per-tick check](protection.md) with no allowance for current in a
  blocked direction. `comparison.integrated_before_trip` records current
  from intervals ending exactly on a trip transition, verified against
  the starting gate state. Older archived reports retained the strict
  sample-level findings. Recorded SP extrema are sample
  bounds in the N32's 144 KiB SRAM. This does not measure stack high-water
  marks, heap usage, interrupt latency or real MCU utilization.

## Continuous stress and accelerated endurance

```sh
python -m b2500.differential obs-v232 --seconds 750 --extensions 2 --soc 80 > stress.json
python -m b2500.soak --days 30 > model-endurance.json
```

Continuous mode keeps both MCUs alive and repeats the fault timeline every
75 seconds. Use 70 or 75 plus multiples of 75 simulated seconds. Sampling
defaults to 100 ms. `--period-ms` accepts 20, 50, 100, 200, 500 or 1000.
Coarser intervals can miss transients. The two workers spool paired readings
to temporary files, so budget about 2 MB per 100 simulated seconds at the
default rate, plus space for extension packs and the final report. The
emulator can run much slower than real time. An interrupted run cannot
resume from these sample files.

The separate accelerated soak compares three continuously evolved Marsemu
LFP pack models to equivalent packs saved and reloaded daily through
Marsemu's PackStore. Its 60 s integration steps cycle solar surplus, night
loads and ambient temperature over a repeating week. The three packs are
independent cases, initially at 50%, 90% and 10% SOC and 50, 35 and 50 Ah.
Every step checks for nonfinite state, SOC bounds, agreement after daily
reloads and charge conservation including the model's cell excess term.
The 1e-7 Ah tolerance checks numerical bookkeeping. Zero-current minutes
include time spent at model capacity limits. This endurance test has no
MCU, AFE, inverter, OTA, physical aging or lifetime model. It cannot stand
in for running the firmware over the same period.

## Recorded V232 findings

The [V232 comparison](../../verification/b2500/v4/differential.json) kept the strict
**review** result. In 700 paired samples there were no stock-to-patched
power, voltage or current deviations beyond tolerance. AC output agreed
at every sample, the largest PV difference was 2.6 W and main-pack
current differed by up to 0.06 A. Across six monitored GPIO bits, each
controller generated 21 output-register transitions. The largest timing
difference was 4.066 ms. Both resubscribed after the MQTT disconnect
and produced runtime, cell and electrical reports. Their AT command
counts differed for QISEND. That variation is visible in the report.

| Simulated time | AFE trips | FET mask | Stock current | Candidate current |
|---|---|---|---|---|
| 44.0 s | Cold charge and discharge | 0 | +3.56 A | +3.56 A |
| 44.1 s | Cold charge and discharge | 0 | 0 A | 0 A |
| 47.0 s | Overvoltage | 1 | +2.51 A | +2.46 A |
| 47.1 s | Overvoltage | 1 | 0 A | 0 A |

The strict rule flagged both onset samples in each run. The two
controllers returned to an untripped state at the same sample times,
46.0 and 49.2 s. Shared findings still need review. The newer model's
`B2500Plant._tick` calculates accepted pack current using the starting
FET mask, integrates one interval and then updates the AFE state. A
sample can therefore contain the previous interval's current and the
new gate state. The observations cannot measure a real FET's latency.

`comparison.trip_samples` stores the sample at each AFE trip change and
the next sample in the first cycle, as [seconds, trip names, FET mask,
amps]. The `samples_sha256` hashes cover the complete sample streams
as newline-terminated compact JSON with sorted keys.

The [30-day model soak](../../verification/b2500/v4/differential-soak.json) passed
129,600 paired one-minute pack steps and 30 daily reloads. Maximum
charge accounting error was below 5.2e-12 Ah.

## V230 and the extension pack

The [V230 run](../../verification/b2500/v4/differential-v230.json) added one extension
and disconnected it at 56–59 s in simulation. The same two onset samples
required review on each side. The current fell from +1.58 A to zero on
the sample after the cold trip and from +1.12 A to zero on the sample
after the overvoltage trip. No current was observed in the disconnected
extension during the checked samples. Among 700 paired readings the peak
main and extension current differences were each 0.12 A. Maximum total PV
difference was 11.4 W. AC output did not differ. Trip and release times
matched the V232 results.

The V230 candidate issued one fewer QHTTPCFG, QHTTPPOST and QHTTPREAD,
and two more QISEND commands than stock during this window. These are
command counts, independent of successful delivery. Their cause is
unresolved. Servers are emulated and the lab recipe changes endpoints.
Do not infer network equivalence from matching electrical behavior.

## Inspecting adjacent plant ticks

```sh
python -m b2500.trip_edges
```

The [plant-only probe](../../verification/b2500/v4/differential-edges.json) uses the
default AFE EEPROM, 180 W of modeled solar input and a 10 ms plant
step. It runs with no MCU and records FET masks both before and after each
step. The cold fault used an open NTC for 3 s. To cross the default
overvoltage threshold and timer, the second run injected 4,200 mV for
41 s into the modeled reading, unlike the shorter firmware trials.

| Trip | Trip tick | FET mask change | Current at that tick | Current one tick later |
|---|---|---|---|---|
| Cold | 5.00 s | 3 → 0 | +3.68913 A | 0 A |
| Overvoltage | 43.00 s | 3 → 1 | +3.68798 A | 0 A |

No tick showed current opposite to what the starting FET state allowed.
This reproduces the model's sample ordering in both cases. It does not
resolve hardware timing, so the two firmware reports retain their review
flags.
