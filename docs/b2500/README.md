# B2500 technical reference

[Project overview](../../README.md) · [Firmware features](features.md) · [Build and test guide](start.md)

This reference covers the B2500 controller, its communication with the
FC41D radio and the tests used to evaluate modified firmware. Hardware
installation and recovery remain unverified.

## Documentation by subject

| Subject | Implementation and test notes |
| --- | --- |
| Firmware files | [Supported versions](compatibility.md), [feature availability by file](firmware-profiles.md), [flash space](space.md) and [space reclamation](reclaim.md) |
| Home Assistant | [Local messages](local-mqtt.md), [sensor discovery](discovery.md), [writable settings](controls.md) and [time service](reliability.md) |
| Power management | [Full-battery routing](passthrough.md), [meter startup](adaptive.md), [grid target](regulation.md), [live settings](live-control.md) and [comparison results](grid-report.md) |
| Cell monitoring | [Balancing requests](balance.md), [estimates](balance-forecast.md), [additional readings](cell-diagnostics.md) and [simulation history](balance-history.md) |
| Built-in services | [Read-only dashboard](web.md), [Wi-Fi module updater](../fc41d/README.md) and [combined build](integrated.md) |
| Update and recovery | [Bootloader identification](loader-check.md), [simulated Bluetooth updates](ota.md), [recovery rehearsal](preflight.md) and [external programmer preparation](installation.md) |
| Test methods | [Version coverage](qualification.md), [comparison with original firmware](differential.md), [fault injection](trace.md) and [battery protection timing](protection.md) |

## Recorded examples

View offline dashboards built from the [extended firmware capture](../../verification/b2500/dashboard.html)
or the [cold three-pack simulation](../../verification/b2500/cold.html). The dashboards
include the actual simulated readings and do not require a web server.

**Full-pack caution.** In the [passthrough experiment](experiments.md)
the MCU acknowledged disabling surplus feed-in but simulated AC power
remained high at the next reading. Verify power flow independently.

## Test coverage

Open the [offline version explorer](../../verification/b2500/v4/index.html)
locally to look up a file by name or SHA-256. The broad
[qualification campaign](qualification.md) tested connection timing changes.
Its results do not cover every custom feature combination. Each feature's
test notes identify the builds and simulator versions used.

The [earlier simulator compatibility check](latest.md) covers revision
`c6917e9`. The [combined firmware tests](integrated.md#verification-results)
and [getting-started example](start.md) use revision `3d01833`.

## Original firmware and update methods

Run these examples from the project root using Python 3.11 or newer.
Replace the example path with the original controller file.

```sh
export B2500_STOCK="/path/to/original.bin"
python -m marsforge b2500 guide "$B2500_STOCK"
python -m marsforge b2500 inspect "$B2500_STOCK"
```

The guide lists individual features. The JSON from `inspect` identifies
the file, lists supported settings and reports which example recipes
compile. A recipe is a saved configuration. You can also use
[`compose` to combine individual features](start.md#command-line-builds).
The examples below use the original recipe interface to reproduce earlier
experiments.

The [version list](compatibility.md) covers 139 filenames, 96 distinct
applications and three migration tools. Unknown fingerprints are rejected.
For any supported application, choose a folder name that does not exist yet.

```sh
python -m b2500 build "$B2500_STOCK" recipes/b2500/portable.json bundle
```

* [Install and roll back in Marsemu](ota.md) with `python -m b2500.ota bundle`
  for offset 0x7800 or `python -m b2500.staged bundle` for 0x2800.
  Single images have file activation only. No physical OTA transport is included.
* [Observe balancing](balance.md) with the V232 MCU patch in
  [balance.json](../../recipes/b2500/balance.json). [Control routing](passthrough.md)
  with separate surplus and full-pack settings on V230.7 and V232.2.
* The MCU communicates with the radio using existing AT commands.
  The radio firmware is independent. See [Marsmod](https://github.com/tomquist/marsmod)
  for FC41D work. The BLE recovery tests use Marsemu's stock radio model.

## Reproducing earlier builds

These experiments use the example files in [recipes/b2500](../../recipes/b2500/).
Use a new folder for each output. Building and checking files uses the
Python standard library. The simulations require [Marsemu](https://github.com/tomquist/marsemu).

### V232.2 diagnostic reports

[observatory.json](../../recipes/b2500/observatory.json) combines eleven connection and diagnostic settings.
It uses offline test endpoints and is restricted to emulation. The
[paired run](../../verification/b2500/combined.json) returned [three MQTT replies](../../verification/b2500/combined.txt)
with 532 W solar, 46.326 V pack voltage, balance mask 0, AFE status 131
and both heatsink ADC counts at 3129. See the [combined snapshot](../../verification/b2500/combined.html).

```sh
python -m b2500 trial "$B2500_STOCK" recipes/b2500/observatory.json observatory
```

### One-command trial

For V232 the extended recipe includes heatsink telemetry, a private clock
query and shorter clock timeouts. For V230 use `recipes/b2500/lab.json`.
Start with an unused directory.

```sh
python -m b2500 trial "$B2500_STOCK" recipes/b2500/extended.json experiment
python -m b2500.console experiment/active.bin
```

The trial builds both files, compares stock and candidate in Marsemu,
writes `results.json` and `capture.txt`, then activates the verified image.
At the prompt try `read electrical`, `read cells`, `plant`,
`step 10 400 150 200`, `passthrough on` and `quit`. This terminal runs a
fresh offline simulation. No commands go to real hardware.

For a **local web builder**, use `python -m b2500.workshop "$B2500_STOCK"`
then open http://127.0.0.1:8766/ on that computer. Select the patches and
download a ZIP of the stock and patched images, manifest and recipe.
After extracting to a private folder run `python -m b2500 check FOLDER`.
Use the extracted recipe with `trial` in a new directory to verify it.
The builder serves one fixed stock image and keeps builds in memory. Other
local users can access it while it runs, so stop it when finished.

### Manual workflow

The example targets reserved test domains. It will interrupt real cloud access.
Start with a new output directory. Plan prints the changed ranges and hashes.
Build saves unmodified stock, patched firmware and a JSON manifest.
Check reproduces the build from the manifest and compares every byte.

```sh
python -m b2500 plan "$B2500_STOCK" recipes/b2500/lab.json
python -m b2500 build "$B2500_STOCK" recipes/b2500/lab.json lab
python -m b2500 check lab
python -m b2500 install-emu lab
python -m b2500.verify lab/stock.bin lab/active.bin --recipe recipes/b2500/lab.json --telemetry lab/capture.txt
python -m b2500.monitor lab/capture.txt --web 8765
```

Visit http://127.0.0.1:8765/ on the same host. Stop the monitor with Ctrl+C.
Use `python -m b2500.monitor tests/b2500/lab.txt` for an immediate terminal replay
of the three simulated reports, even without firmware or Marsemu.

```sh
python -m b2500.meter lab/active.bin --topic-root plant
python -m b2500.passthrough simulate lab/active.bin
python -m b2500 rollback-emu lab
python -m marsemu run lab/active.bin -t 25
python -m unittest discover
```

Activation atomically switches the file used on the **next** emulator boot.
Stop the emulator before switching. Rollback restores the stock binary.
Persisted emulator settings, if used, have their own lifecycle. Keep a separate
copy before upgrading. The [external programmer workflow](installation.md)
covers hardware preparation and readback. The [OTA tests](ota.md) are simulations.

## Recipe settings

Use `guide` and `compose` to [combine features](start.md) for your version. The table below describes the saved JSON keys. Unknown keys, duplicates, oversized
fields, a no-op build and overlapping edits fail closed.

| Option | Behavior |
|---|---|
| mqtt_host | Override the application QMTOPEN host with up to 63 ASCII characters. |
| mqtt_port | Integer 1–65535 with mqtt_host, defaults to 8883. |
| http_domain | Replace hamedata.com in five application URLs with up to 12 ASCII characters. Region prefixes remain, e.g. eu.lab.test. |
| mqtt_topic_root | 1–11 letters, digits, underscores or hyphens for incoming and outgoing topics. |
| mqtt_keepalive_s | 10–99 seconds. |
| ble_advertising_units | 100–999 for both advertising parameters. |
| fix_duplicate_h2 | Set true to rename the second h2 to h3 in a diagnostic format string. |
| balance_status | V232 or V230 local recipes, emulator only. Read the AFE balance mask in cd=13. |
| heatsink_adc | V232 or V230 local recipes. Set true to add two raw ADC readings to cd=16. |
| mqtt_discovery | [Native discovery](discovery.md) with retained sensor configuration and periodic state. |
| mqtt_controls | [Native HA controls](controls.md) with runtime readback and cell voltage spread. |
| mqtt_publish_interval_s | Discovery cycle target from 10 to 30 seconds. |
| local_json | [Local MQTT recipe](local-mqtt.md) only. Emit numeric JSON for three MQTT reports. |
| private_clock | V232 or V230 local recipes. Set true to remove the clock query ID and version fields. |
| http_timeout_s | V232 only. Integer 10–59 for clock HTTP GET and READ. |

See the [clock setup and reconnect test](reliability.md) and
[extended firmware checks](verification.md).

The broker change leaves stock TLS settings and credentials in place. Only use
endpoints you own and trust. A real broker must satisfy the module's TLS and
client authentication requirements. This tool does not provision certificates.
The HTTP requests are still plaintext and may carry identifiers. Redirecting
URLs does not guarantee offline operation. Use network isolation for that.
Review broker ACLs, especially who can publish to the App topic. Keep any
backup, firmware, state directory and capture private.

## Companion tools

* [Local diagnostics](monitor.md) display captured reports in a terminal or browser.
* [Paired boot](verification.md) checks command output and replies against
  the plant. The [meter bridge](meter.md) adapts Shelly and Home Assistant
  readings to CT002. Try a simulated import target or inspect the AFE
  balance registers with the [offline experiments](experiments.md).
* The passthrough test reads the full-battery flag, enables it, reads it back
  and restores the default in a fresh emulator. For a trusted local MQTT
  bridge on 127.0.0.1:1883, install paho-mqtt 2.x and run
  `python -m b2500.passthrough local plant DEVICE_ID` with the actual
  32-character lowercase hex device ID. This reads the flag. Adding
  `--set ON` or `--set OFF` requests a persistent change only when needed.
  It requires a fresh runtime report and checks the next reported value.
  The protocol has no request ID. Use one controller and check independently
  after a timeout. Avoid repeated writes. The flag selects full-pack behavior
  during surplus feed-in. It cannot force either input into bypass at will.
  Check local export limits. Physical behavior and real-device broker control remain
  unverified.

## Porting and scope

Advanced profiles for 196608-byte stock images by SHA-256

* V230 `73d8f642a08dfed39b4f64090fb85d81498ca91f812fb22de657dcafd95a1a3f`
* V232 `c7e818e2b0008533c19ae286f5d023e207e840ae7e2f6e171fe9cda22531eb2c`

This is B2500 hardware v2, Marsemu profile b2500-v3. The app starts at
offset 0x7800. The bootloader stays intact. The builder updates the
little-endian complemented byte sum at 0x7004 over 0x7800 through EOF.
The MQTT edit loads the constant command at 0x0802FE00 into the formatter
at 0x1876A (V232) or 0x1851E (V230). The original destination and call remain. See [profile bindings](../../devices/b2500/profile/)
and [communication settings](features.md). Each new patch supplies the
offset, expected bytes and same-length replacement. Add a profile with
independently verified offsets, layout and tests for another build.
Never substitute a new hash into this profile.

The exact changes depend on the selected features. The grid target
changes how the controller responds to meter readings. The default
schedule changes the initial timed output. Balancing reports and alerts
leave cell selection and protection thresholds under the original
battery monitor's control.

The [built-in dashboard](web.md) runs on the battery controller.
The firmware builder, [report viewer](monitor.md), [meter adapters](meter.md)
and [simulation console](balance-history.md) run on the computer. The
console does not provide a shell on the battery.

Marsforge draws inspiration from the [Venus D custom firmware project](https://github.com/sphings79/marstek-venus-d-custom-firmware).
