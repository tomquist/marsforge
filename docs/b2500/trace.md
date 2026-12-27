# Passive observations and repeatable sensor tests

## Capture a reference

Use an existing, authorized, single-device telemetry feed that emits one
plain HMA-1 runtime, electrical or 16-slot cell response per line. Record
independent test-bench inputs separately. The recorder reads stdin only.
It opens no device, MQTT or network connection and sends no commands.

```sh
python -m b2500.trace record bench.jsonl
```

Pipe the feed to that command or enter records line by line and send EOF.
The first sample sets time zero. Times are local arrival times in integer
milliseconds. Capture is buffered until EOF with limits of 100,000 samples
and seven days. The output must be a new file, mode 0600. A malformed or
unsupported line aborts the capture. Use only a filtered response stream,
never a mixed UART or broker log. Check that the source has no retained
messages or reports from another device.

The recorder preserves an allowlist of integer wire measurements grouped by
packet type. It strips identifiers, topic strings, URLs, network settings,
and unknown fields. It is not a general log scrubber. Household load patterns,
device release and measurement timing can be sensitive. Inspect any recording
before sharing it. Real captures are **not** included in this project.

## Replay against firmware

Supply a separate conditions file, one JSON object per line. Use the
[example](../../verification/b2500/v4/trace-inputs.jsonl) as a template. Start at zero and
advance strictly in milliseconds. Each row sets both available solar array
peak powers and the load on phase A. These are independent inputs. Do not
substitute measured converter output for available sunlight or grid exchange
for household load. Replay uses a fresh 14-cell, 50 Ah model. Initial charge
and temperature are explicit. Additional conditions are held until changed.

```sh
python -m b2500.trace replay bench.jsonl model.jsonl --conditions conditions.jsonl --image bundle/stock.bin --soc 50 --temp 25
python -m b2500.trace replay bench.jsonl patched.jsonl --conditions conditions.jsonl --image bundle/patched.bin --soc 50 --temp 25
python -m b2500.trace compare model.jsonl patched.jsonl --jitter-ms 500
```

Replay runs Marsemu with HTTP, MQTT and sockets offline. It sends fixed
read-only queries to the virtual MCU six simulated seconds after subscription,
then at the relative offsets of the reference. Each measurement is matched
by group and order. The first matching reply is time zero. Request timing
is inferred from reply timing. Do not infer bus latency or boot time from
these comparisons. Simultaneous or densely spaced samples can miss replies.
No configuration writes or recorded commands are replayed. First compare
stock hardware with stock emulation, and resolve differences before using
the same recording to evaluate a candidate. Check the MCU image separately
with the workshop's bundle verification. No hardware qualification is
implied by a match.

The exit code is 0 for a match, 1 for differences or 2 for invalid input or
an unavailable run. Added or missing fields, packet loss, reordered groups
and timing outside tolerance all fail. New telemetry fields are reported
even when an addition is intentional. Review the report rather than silently
ignoring those changes. These starter tolerances are software regression
settings, not validated instrument tolerances or battery protection limits.

| Group | Maximum absolute difference |
|---|---|
| Time | 500 ms by default |
| Runtime | 1 charge percentage point, 2 °C, 10 W per channel |
| Cell measurements | 10 mV per slot |
| Electrical | 250 mV, 500 mA, 25 raw heatsink ADC counts |
| Other retained fields | Exact match |

## Reproduce the included trace check

The reference is the workshop's previously collected V232 combined
Marsemu capture with explicitly synthesized three-second spacing.
Rebuild the combined recipe under the name `observatory` first.

```sh
python -m b2500.trace record reference.jsonl --spacing-ms 3000 <verification/b2500/combined.txt
python -m b2500.trace replay reference.jsonl observed.jsonl --conditions verification/b2500/v4/trace-inputs.jsonl --image observatory/active.bin --soc 50 --temp 25
```

See the [reference](../../verification/b2500/v4/trace-reference.jsonl), [fresh replies](../../verification/b2500/v4/trace-observed.jsonl)
and [comparison](../../verification/b2500/v4/trace.json). All 81 retained values matched exactly. The largest time difference was
20 ms. The check covers only those three reports. It cannot establish agreement with physical sensors.

## Protection model fault campaign

```sh
python -m b2500.faultfarm > farm.json
```

[Campaign results](../../verification/b2500/v4/faultfarm.json) concern Marsemu c6917e9.
The campaign uses the B2500 plant's sensor conversion and independent
SH367309 front-end instances with Marsemu's **default** EEPROM. It executes
no controller firmware. Only the front-end clock advances. The pack state
is frozen and specified sensor offsets are injected. The results test
the emulator's interlocks and delays. They do not measure actual battery
limits or the MCU's handling of a fault.

* Sweep all 14 cell inputs at one mV below, exactly on and one mV above
  the default model's low and high thresholds for 399 and 400 cycles.
* Exercise open and shorted thermistors on all three inputs just before
  and at the model's 20-cycle trip delay.
* Combine a sustained high voltage on each cell with a failed thermistor.
* Repeat across five starting charge levels (0, 5, 50, 95 and 100%) and
  three sensed current offsets (−5, 0, +5 A). Return sensors to a nominal
  50% pack and verify recovery on each of the next 20 measurement cycles.

Each 100 ms cycle checks the expected trips and FET state, including the
model's charge-path behavior while discharging. It also checks that
temperature trips inhibit balancing. The report lists trip counts,
up to 20 counterexamples and a deterministic SHA-256 over all outcomes.
Any mismatch returns exit code 1. Changes to the emulator's default EEPROM
or semantics require reviewing the assumptions.

## Converter and dropout tests

```sh
python -m b2500.faultfarm --plant > dynamics.json
```

[Plant scenarios](../../verification/b2500/v4/faultfarm-plant.json) advance the battery and
converter model in 10 ms increments with fixed virtual controls and no MCU.
Each run lasts 20 simulated seconds. The v1 model uses its direct PV2
path. The v3 model uses both converters and both outputs with zero, one or
two extensions. The extensions begin at 5% and 95% when present.
At 13 seconds the model loses sunlight, one inverter, all extensions and
a pack thermistor. At 16 seconds the conditions return to nominal.

Each step checks modeled AC power bounds, finite current, pack current
against the FETs at the start of the step, disconnected equipment and
the v1 panel power limit. Each case must produce power, register both
relevant thermal trips and clear those trips after recovery. The recovery
window is shorter than inverter startup. Output restart is outside the
scope of this check. Direct PV2 routing in Marsemu's v1 model is specific
to that generation. Nothing here proves physical v2 or v3 bypass.
