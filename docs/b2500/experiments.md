# Offline control and battery experiments

Use a fresh Marsemu instance for each experiment. No physical control
signals, cloud requests or persistent configuration are involved.

```sh
python -m b2500.fullpack experiment/active.bin
python -m b2500.balance experiment/active.bin --soc 95 --high-cell 4 --seconds 45
python -m b2500.meter experiment/active.bin --topic-root plant --source ha --reserve-w 40 --loads 210 460 260
python -m b2500.thermal experiment/active.bin
```

## Full battery

The first command seeds a full pack, changes surplus feed-in using cd=31,
toggles full-battery behavior using cd=38, then restores both settings.
Each operation checks the runtime response. The [V232 extended run](../../verification/b2500/fullpack.jsonl) used the final recipe. The MCU
reported 100% and acknowledged both flags. The simulated AC output was
still 763.8 W eight seconds after disabling feed-in again. Acknowledgment
is insufficient to infer actual routing or a guaranteed export limit.
Do not use these commands as an emergency stop.

## Balancing

The second command raises one simulated cell by five percentage points
and reads BALANCEH and BALANCEL directly from the emulated SH367309 every
five seconds. A [write hook](balance.md) also captures short pulses. The original 45-second run observed a zero mask throughout. The test
does not establish the manufacturer's balancing thresholds or prove the
absence of balancing at other times. It never writes either register.
Use the monitor's per-pack spread alerts for real measurements.

## Grid import target

The last meter option subtracts a positive reserve from the **simulated**
grid reading before the adaptive controller sees it. Only the simulator
supports this experiment. At a 40 W import target the extended V232 build
settled at 43.3, 27.5 and 40.2 W for the three loads. Each endpoint met
the ±15 W acceptance criterion for three consecutive simulated seconds.
The live bridge always forwards actual measurements.

## Thermal channels

The thermal test sets ADC2 channels 8 and 9 to distinct temperatures,
requests cd=16, swaps them and repeats. It verifies both readings against
the plant's thermistor model. Hardware calibration is unknown.
