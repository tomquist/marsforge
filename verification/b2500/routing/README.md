# HMA-1 power control verification

These comparisons use unmodified [Marsemu](https://github.com/tomquist/marsemu/tree/3d018331450172459a3811da10e9a695edf0781b)
in strict mode, seed 42, offline networking, a 14-cell main pack, two 300 W
panels and a 400 W house load. The candidate uses `power_controls=true`
and `mqtt_host=mqtt.home.arpa`. Both images receive the same messages
through the simulated FC41D. The loop records every power switch change
and samples the plant once per second.

| Scenario | V230.7 | V232.2 |
| --- | --- | --- |
| Direct route, SOC limits, release and cell overvoltage | [35%](230-route.json) | [76%](232-route.json) |
| One charge pause message at 35 s | [76%](230-single.json) | [35%](232-single.json) |
| Same message repeated at 36 s | [76%](230-repeat.json) | [35%](232-repeat.json) |

## Results

Both versions switched off the converters at about 42.09 seconds,
asserted PB13 and PB12 at 72.15 seconds and released them at 85.05
seconds. There was no overlap. With the temporary settings cleared,
simulated AC output returned to 759.6 W by the 149-second sample.
All four stock and candidate runs in this scenario tripped the battery
monitor's overvoltage protection in the fault test.

Startup switch timing differed by at most 0.129 ms. The largest sampled
startup AC difference was 2 W on V232.2. The controllers showed the
same six clock-access notes as stock. No run reported a CPU fault,
unplanned reset or additional strict-mode violation.

In both pause scenarios the charge pause sent at 35 seconds had no
observable effect by 36 seconds. Repeating the same payload at 36 seconds
stopped solar charging on both versions. Neither run showed a UART
overrun. The source of the missed command remains unresolved.

## Interpreting the results

The direct route is observable at the controller pins. Marsemu does not
simulate the HMA-1 electrical bypass. While PB12 and PB13 are high, the
zero converter measurements in the reports cannot tell you what the
inverter receives. Never use them to infer zero export.

In the 160-second runs, an invalid request precedes a request for direct
solar with export disabled. The test then enables surplus feed-in, waits
for the direct switches, blocks the path and exercises both pauses and
limits. The ceiling and reserve each equal the current SOC when tested.
At 125 seconds it clears the temporary controls. Just before the 150-second
sample it injects a 3950 mV reading for cell 1 and checks the monitor's
overvoltage flag against stock. This exercises one protection response.

The 65-second runs test charging and discharging independently with
the original timed output. In each single-send test the first pause
failed to take effect. The comparison records the failure and exits
with status 1. Treat the runtime settings as unacknowledged. A positive
return from MQTT injection only establishes that the simulated radio
accepted a message for delivery.

Each `edges` entry contains time in seconds, port B pin number and new
level. In the samples, `policy` contains the effective block mask, routing
choice, requested pause mask, reserve, ceiling, SOC latch mask and direct
request after checking preferences. Bit values 1, 2 and 4 block the solar
converters, battery outputs and direct switches respectively. Only the
emulator reads this private controller memory. `amps` is positive during
charging.

## Reproduction

Run from the Marsforge root with the Marsemu checkout on `PYTHONPATH`.
Set `B2500_V230` and `B2500_STOCK` to the two original files. Use the
appropriate SOC and flags from the table above. This example compares
V230.7 in the first scenario.

```sh
python -m tools.strict_routing "$B2500_V230" stock 35 > stock.json
python -m tools.strict_routing "$B2500_V230" candidate 35 > candidate.json
python -m tools.strict_routing "$B2500_V230" compare 35 --traces stock.json candidate.json
```

Append `--pauses` to each command for the repeated message or
`--pauses --single` for the one-message failure experiment.
Use `python -m unittest tests.b2500.test_routing` for controller-level
replays with supplied inputs, including the stock full-charge sequence,
SOC hysteresis and malformed messages. Rebuild the linked Thumb objects
with `python tools/build_routing.py` using Arm GNU 10.3.1.
