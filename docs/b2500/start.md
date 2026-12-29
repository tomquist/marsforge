# Which B2500 patch should I try?

**If you want to install on a real battery, stop here.** Marsforge can build
and test firmware on your computer. There is no verified hardware install
or emergency recovery procedure. A power cut during an update can leave the
battery unable to start its main software.

If your goal is to see standard readings in Home Assistant, try
[hm2mqtt](https://github.com/tomquist/hm2mqtt) first. It can translate the
existing reports without replacing the battery controller software.

## Pick an outcome

A **recipe** is a complete set of changes applied to the original firmware.
Choose one. Start from the original again to try another. A recipe that
includes another recipe's features already contains the settings it needs.

| I want to… | Choose | What changes and what to watch for |
| --- | --- | --- |
| Learn the build process | **portable** | Changes the MQTT idle check to 45 seconds and Bluetooth advertising to 200 radio units. It may take longer to find the battery. No new sensors. |
| See the battery appear in Home Assistant | [discovery](discovery.md) | Adds 29 sensors, including all 14 cell voltages. Publishes readings every 10 seconds by default. No new switches. |
| Change battery settings in Home Assistant | [controls](controls.md) | Adds five settings to discovery and shows the gap between the highest and lowest cell voltages. See below before enabling automations. |
| Use a little grid power to reduce accidental export | [adaptive](regulation.md) | Includes controls and balancing estimates. With a meter and a 450 W load, the example aims for 420 W from the inverter and 30 W from the grid. Export remains possible. |
| Try a less aggressive response | [adaptive-tuned](regulation.md) | Same target. Ignores up to 5 W above it and limits each upward correction request to 150 W. Output may catch up more slowly. |
| Check readings in a browser | [Standalone dashboard](web.md) | Read-only on a trusted network. Replaces periodic vendor uploads. No MQTT setup needed to view the page. |
| Use the browser, Home Assistant, adaptive power and Bluetooth radio updates together | [Combined build](integrated.md) | Includes five writable settings, 47 sensors and a relay to update the Wi-Fi chip. Requires separate keys, a radio update file and an ARM compiler. Replaces periodic vendor uploads. |
| Send a Wi-Fi chip update over Bluetooth | [Radio relay](../fc41d/README.md) | The controller forwards the update to the radio. Normal communication pauses during maintenance. This does not install the controller firmware itself. |

The browser and radio builds have their own instructions. They do not appear
as JSON recipes in the workshop. All rows except **portable** require the
exact HMA-1 V230.7 or V232.2 file. File names alone can be misleading.

### What the five switches and settings actually do

* **Full battery passthrough** selects how power is routed when the battery
  is full. Either route can still send power to the grid.
* **Surplus feed-in** gives permission to export extra power. Switching it
  off does not prove that power flow stopped. Measure at the grid connection.
* **Charge first** prioritizes filling the battery. It cannot force cell balancing.
* **Adaptive power** lets the existing controller follow a configured meter.
  The adaptive recipe also changes how much it aims to draw from the grid.
* **Discharge depth** sets how much stored charge may be used. A larger
  percentage allows deeper discharge.

The first two settings write to flash. Avoid frequent automatic changes.
The last three commands can be lost on restart. None replaces an independent
export limit. The [balancing estimates](balance-forecast.md) predict which
cells might be discharging to equalize voltage. They cannot confirm current
flow or select cells to discharge.

### Before choosing a local MQTT recipe

MQTT is the messaging system between the battery and Home Assistant. You
need a private server (the broker), a radio able to sign in, local DNS and
a [clock service](local-mqtt.md#remaining-cloud-dependencies). Changing the
server name does not set up credentials. The vendor app may stop working.
Limit who can send commands even if you only add sensors. The original
command channel remains available. The [clock privacy patch](reliability.md)
removes device and version details from the time request only. Other
requests may still identify the device and HTTP traffic remains unencrypted.

## Build and undo a first trial

Use Python 3.11 or newer from the project directory. Supply your own original
controller file. The following steps need no battery, Bluetooth or simulator.
They use a new temporary directory so a previous build stays untouched.

**1. Check your file.** Replace the path with your original file. If the
fingerprint is unknown, stop. Renaming a file cannot make it compatible.

```sh
export B2500_STOCK="/path/to/original.bin"
python -m marsforge b2500 guide "$B2500_STOCK"
```

**2. Choose a recipe.** For a browser form run
`python -m b2500.workshop "$B2500_STOCK"` and open the local address it
prints. Extract the downloaded ZIP to a new private folder, stop the workshop
with Ctrl+C and set `bundle` to that folder. Skip to step 3.

For the terminal route, try the small timing change first. Replace
`portable.json` with a filename from the guide for a different trial.

```sh
recipe=recipes/b2500/portable.json
bundle="$(mktemp -d)/trial"
python -m marsforge b2500 plan "$B2500_STOCK" "$recipe"
python -m marsforge b2500 build "$B2500_STOCK" "$recipe" "$bundle"
```

**3. Verify and switch files.** Run each command only if the previous one
succeeds. The check rebuilds the modified file and verifies that it matches.
The next two commands select the modified file, then restore the original.
The final comparison prints nothing on success.

```sh
python -m marsforge b2500 check "$bundle"
python -m marsforge b2500 install-emu "$bundle"
python -m marsforge b2500 rollback-emu "$bundle"
cmp "$bundle/active.bin" "$B2500_STOCK"
```

Keep the folder private. It contains the original (`stock.bin`), the
modified copy (`patched.bin`), your choices (`recipe.json`) and a record
of the build (`manifest.json`). Only `active.bin` changes when switching.
This does not run the controller, erase saved settings or remove retained
Home Assistant announcements from a broker.

**4. Optional simulated update.** With [Marsemu](https://github.com/tomquist/marsemu)
installed, use `python -m b2500.ota "$bundle" --strict` for the supported
[Bluetooth loader versions](ota.md), including V230.7 and V232.2. This
runs the actual update code in a virtual battery and restores the original.
Other versions have [different recovery options](qualification.md).

## More specialized recipes

| Recipe | Why choose it | Availability |
| --- | --- | --- |
| keepalive | Only change the idle connection check to 45 seconds. More frequent checks cost a little network traffic. | All supported applications |
| [local](local-mqtt.md) | Request machine-readable readings from your own software instead of waiting for automatic reports. | Both HMA-1 versions |
| lab | Test a different broker, topic names, HTTP server and connection timing. The example uses test addresses. | Both |
| [balance](balance.md) | Read the balancing request and monitor status without adding Home Assistant. | V232.2 |
| [quiet-start](cell-diagnostics.md) | Includes adaptive. Changes the first factory schedule from 800 W to 100 W and delays reports during saves. Existing schedules still apply. | V232.2 |
| [cell-diagnostics](cell-diagnostics.md) | Includes quiet-start. Adds low and high cell voltage, thermal warnings and an estimated count of balancing cells. | V232.2 |
| [live-control](live-control.md) | Includes cell-diagnostics. Change the grid target and tolerance in Home Assistant until restart. Disables vendor telemetry uploads. | V232.2 |
| [radio-retry](cell-diagnostics.md) | Test deferring energy counter saves while the radio is busy. A power cut could lose a recent update. | V232.2 |
| sensors | Adds two raw heatsink readings to lab. They need calibration to show degrees. | V232.2 |
| extended | Adds clock privacy, a shorter timeout and a fix for a duplicated diagnostic field name to sensors. Check existing parsers. | V232.2 |
| observatory | Adds balancing status to extended. Still uses test servers. | V232.2 |

For individual switches see the [settings reference](README.md) and
[exact firmware support](firmware-profiles.md).
