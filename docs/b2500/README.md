# B2500 MCU firmware workshop

Use [native discovery](discovery.md) on HMA-1 V230.7 and V232.2. See [native profiles](native-profiles.md) and [live grid controls](live-control.md) for HMA-1 V232.2.

Build a custom B2500 MCU image locally, compare it with stock in
[Marsemu](https://github.com/tomquist/marsemu), then inspect the resulting
telemetry. Inspired by the [Venus D project](https://github.com/sphings79/marstek-venus-d-custom-firmware).
This project uses the B2500's own firmware, AT commands and MQTT protocol.
It ships no vendor binary. **Experimental, verified in emulation only.**

View offline dashboards built from the [extended firmware capture](../../verification/b2500/dashboard.html)
or the [cold three-pack simulation](../../verification/b2500/cold.html). The dashboards
include the actual simulated readings and do not require a web server.

**Full-pack caution.** In the [passthrough experiment](experiments.md)
the MCU acknowledged disabling surplus feed-in but simulated AC power
remained high at the next reading. Verify power flow independently.

## Qualification

Open the [offline version explorer](../../verification/b2500/v4/index.html), search by
filename or stock hash, and inspect the method and coverage for that image.
Read the [qualification results and reproduction guide](qualification.md) before relying on any test.

* [Capacity](space.md) reports image growth and padding per recipe.
* [Preflight](preflight.md) checks image identity and file recovery readiness.
* [Paired fault runs](differential.md) compare MCU and plant behavior.
* [Trace replay and sensor scenarios](trace.md) cover passive comparisons.

**No physical deployment is qualified.** A power cut during a metadata
rewrite is a separate failure case from an interruption between pages.
The dashboard includes a dedicated check for this risk.

## Marsemu version

See the [upstream compatibility check](latest.md) for the tests repeated
on revision `c6917e9`. The original reports remain available for comparison.

## Start with your version

Run `python -m b2500 inspect "$B2500_STOCK"` from this directory.
The [version list](compatibility.md) covers 139 filenames, 96 distinct
applications and three migration tools. Unknown fingerprints are rejected.
For any supported application, use an empty output path and run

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

## Try it

Run from the repository root with Python 3.11+ and your own stock image.
The builder, monitor and programmer export use the standard library.
The emulator commands need a Python environment with Marsemu installed.
For the V232 examples, set the path to your own firmware. See [Marsemu setup](qualification.md#reproduce).

```sh
export B2500_STOCK=/path/to/20250811142555618dc1427.bin
```

### Combined V232 experiment

[observatory.json](../../recipes/b2500/observatory.json) combines all eleven options.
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

## What changes in the MCU

For the two advanced profiles, choose a subset of [the lab recipe](../../recipes/b2500/lab.json) or start with
[keepalive only](../../recipes/b2500/keepalive.json). Unknown keys, duplicates, oversized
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
| mqtt_controls | [V232 native HA controls](controls.md) with runtime readback and cell voltage spread. |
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

The workshop leaves power limits, safety protections, balancing, battery
algorithms and firmware update logic unchanged. There is no on-device shell. The workshop dashboard, builder and meter adapters run on the host. Short boot tests cannot establish long-term reliability.
