# Local B2500 monitor

Run the monitor on the computer that receives the HMA-1 MQTT reports. It
provides a read-only terminal view and an optional dashboard. It does not open a
shell on the battery or change battery settings. All views use the same decoder.

## Replay Marsemu reports

Use the verifier's `--telemetry capture.txt` option, or supply a text file
of comma-separated MQTT payloads, one per line. Use a single battery per file
or input stream. For example, from this project directory run

```sh
python -m b2500.monitor capture.txt
python -m b2500.monitor capture.txt --web 8765
python -m b2500.monitor tests/b2500/cold.txt --spread-limit 20 --web 8765
python -m b2500.monitor tests/b2500/cold.txt --json
```

Open <http://127.0.0.1:8765/> on the same machine. The page refreshes
every five seconds and stays available after the file ends until Ctrl+C.
Use `--changes` to print only changed or newly unavailable fields in a
long-running terminal session, or `--json` for one decoded object per line.
Each section shows time since the monitor read the line, **including during
replay**. Meter diagnosis becomes stale after ten minutes and other sections after three minutes. The dashboard has no
login, so other users on the same computer can read it.

## What the reports mean

The monitor passively reads responses. An upstream application or emulator
must already request the report types you want. The field mappings follow
[marsmod's B2500 profiles](https://github.com/tomquist/marsmod/tree/main/devices).

| Request | View | Measurements |
| --- | --- | --- |
| `cd=1` | Runtime | Charge, capacity, PV and output power, pass-through, daily energy counters, temperature alarms, CT type and clip power, pack charge/discharge and undervoltage flags |
| `cd=13` | Cells | Up to three packs with min, max, mean, sum, spread and cell positions |
| `cd=16` | Electrical | Pack, extension, input and output voltages and currents, plus optional patched heatsink readings |
| `cd=28` | Meter diagnosis | Phase detection, detection failure flag and grid recharge mode |

## Cell and thermal diagnostics

The bar chart shows each cell's millivolts above the lowest voltage in that
pack. Each pack scales independently. When cells differ the monitor identifies
the first occurrence of each extreme. An internal missing reading suppresses
the pack statistics and triggers an incomplete-report flag. Two trailing zeros
are treated as 14-cell padding, which can hide two failed readings on a
16-cell pack. All-zero extension reports are ignored.

`--spread-limit MV` enables a local diagnostic when the highest and lowest
readings differ by at least that many millivolts. The 20 mV example exercises
the example capture. Choose your own threshold for monitoring. The monitor
cannot infer whether a balancer is running and sends no balancing commands.
Dashboard banners also report individual
fault flags. The terminal marks active problems with `!`.

If the firmware adds `ntc1` and `ntc2` to electrical reports, the monitor
shows raw ADC counts and estimates temperatures using the inverse of
Marsemu's `heatsink_adc` model (10 kΩ at 25 °C, B3950, 3.09 kΩ divider).
Counts at either rail (0 or 4095) have no temperature estimate. These readings
have no physical hardware calibration here.

## Emulator captures

For
`tests/b2500/cold.txt`, stock HMA-1 V232 ran with two extension packs, the host
pack temperature set to −10 °C and cell 04 set to 72% charge. The firmware
reported −12 °C minimum, a rated power limit and a 29 mV host spread. Both
To save a single offline dashboard without starting a server, run
`python -m b2500.snapshot tests/b2500/extended.txt report.html`. Use a new output
filename. Each section shows the last available sample for its report type.
Reports may have different timestamps.
