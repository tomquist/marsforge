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
python -m b2500.monitor capture.txt --export lab > publications.jsonl
python -m b2500.monitor tests/b2500/cold.txt --spread-limit 20 --web 8765
python -m b2500.monitor tests/b2500/cold.txt --json
```

Open <http://127.0.0.1:8765/> on the same machine. The page refreshes
every five seconds and stays available after the file ends until Ctrl+C.
Use `--changes` to print only changed or newly unavailable fields in a
long-running terminal session, or `--json` for one decoded object per line.
Each section shows time since the monitor read the line, **including during
replay**. A section becomes stale after three minutes. The dashboard has no
login, so other users on the same computer can read it.

## Live Home Assistant discovery

This example requires Mosquitto clients and a local broker already receiving
the device reports. Use the actual prefix and device ID from your broker. The
topic below matches the HMA-1 V232 Marsemu run. For a terminal-only stream,
omit `--publish garage` and `--web 8765`.

```sh
mosquitto_sub -h 127.0.0.1 -R -t "marstek_energy/HMA-1/device/${DEVICE_ID}/ctrl" |
  python -m b2500.monitor --publish garage --web 8765
```

Use a dedicated local account with read access to that one report topic and
publish access to the state and discovery topics below. Configure credentials
in the Mosquitto clients' protected configuration files. Discovery must be
enabled in Home Assistant's MQTT integration on that broker.

* Use a distinct, stable ID like `garage` for each battery. The monitor
  publishes retained discovery for each observed sensor once per process
  under `homeassistant/{sensor|binary_sensor}/b2500_garage/<key>/config`.
* JSON states under `b2500/garage/{runtime|cells|electrical|diagnosis}` are unretained.
  Each group expires independently after 180 seconds without an update, except for meter diagnosis (600 seconds).
  The publisher exits with an error on publication failure. Restart it to
  reannounce discovery.
* `--export garage` writes equivalent JSON lines locally. Each record contains
  a topic, payload object and retain flag. It makes no network requests.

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
Dashboard banners and Home Assistant problem entities also report individual
fault flags. The terminal marks active problems with `!`.

If the firmware adds `ntc1` and `ntc2` to electrical reports, the monitor
shows raw ADC counts and estimates temperatures using the inverse of
Marsemu's `heatsink_adc` model (10 kΩ at 25 °C, B3950, 3.09 kΩ divider).
Counts at either rail (0 or 4095) have no temperature estimate. These readings
have no physical hardware calibration here.

## Emulator captures

The lab fixture produces 74 entities before any heatsink extension. For
`tests/b2500/cold.txt`, stock HMA-1 V232 ran with two extension packs, the host
pack temperature set to −10 °C and cell 04 set to 72% charge. The firmware
reported −12 °C minimum, a rated power limit and a 29 mV host spread. Both
extensions had zero spread. With the example threshold the four replies yield
136 distinct entities. Discovery export was exercised offline. A live broker
and Home Assistant were not part of this test.

## Active polling with Home Assistant discovery

For one B2500 on a trusted local MQTT bridge, install paho-mqtt 2.x and run

```sh
python -m b2500.live plant "$DEVICE_ID" garage --web 8765
```

Replace plant with the topic root, DEVICE_ID with the actual 32-digit
lowercase hex ID, and garage with a unique lowercase discovery name.
This companion subscribes on 127.0.0.1:1883, requests cd=1, 13 and 16
at 60-second intervals and publishes the same discovery and state format
as the passive monitor. Add `--diagnosis` for cd=28, `--once` for one cycle
or `--interval 90` to change the poll interval. Optional `--port` selects
a different loopback listener. The client assumes a dedicated local bridge
with access controlled on the host. It needs permission to publish the
read queries to the battery App topic. Keep that topic private.

Only one poller should run per battery. The client discards retained reports.
Missing replies expire independently. Reconnection causes discovery to be
announced again. For a broker requiring credentials, use the Mosquitto
pipeline above or a dedicated authenticated upstream bridge.

To save a single offline dashboard without starting a server, run
`python -m b2500.snapshot tests/b2500/extended.txt report.html`. Use a new output
filename. Each section shows the last available sample for its report type.
Reports may have different timestamps.
