# B2500 firmware features

[Overview](../../README.md) · [Build and test](start.md) · [Technical reference](README.md)

The B2500 has two processors. The **battery controller** manages charging,
power output and battery measurements. The **FC41D** handles Wi-Fi and
Bluetooth. Marsforge customizes the battery controller. Most features work
with the original FC41D software in the simulator.

[Home Assistant](#home-assistant) · [Battery cells](#battery-cells) · [Power output](#power-output) · [Local data](#local-data) · [Connections](#connections) · [Dashboard and updates](#dashboard-and-wi-fi-module-updates)

The sections below follow the builder. **Bold names** match the options
in the browser. The short names in parentheses are for the command line.
Unless marked otherwise, these features are available on HMA-1 V230.7 and
V232.2. The [connection settings](#connections) section also covers older versions.

## Home Assistant

### Show battery readings (`discovery`)

The battery announces itself to Home Assistant and sends readings
automatically. Home Assistant groups them under one device. The basic
configuration adds 29 sensors.

- **Battery** — charge percentage, capacity, voltage and current.
- **Power** — readings from each of the two solar inputs and two outputs.
- **Cells** — voltage of each of the 14 cells in the main battery, the
  controller's balancing requests and status from the battery monitor.
- **Temperature and radio** — lowest and highest reported temperatures,
  two raw heatsink readings and Wi-Fi signal strength.

Set the reporting interval to **10–30 seconds**. The default is 10 seconds.
Home Assistant marks readings unavailable after 90 seconds without fresh
data. A shorter interval gives more frequent updates and uses more radio time.

This option includes [local reporting](#local-data). It adds no Home
Assistant controls. The battery's existing command channel remains active,
so restrict who can send messages to it.

### Change battery settings (`controls`)

This option includes the readings above, a sensor for the difference between
the highest and lowest cell voltages, and five controls. The five controls
come together in the current firmware.

| Control | Effect | After restart |
| --- | --- | --- |
| Full battery passthrough | Selects the path solar power takes when the battery is full. Turning it off selects the other path. Either path may export power. | Saved |
| Surplus feed-in | Allows surplus power onto the grid. The control is disabled in Home Assistant by default. | Saved |
| Charge first | Gives charging priority. Turning it off allows charging and discharging at the same time. | Check again |
| Adaptive power | Uses a configured meter to adjust output as household demand changes. | Check again |
| Discharge depth | Sets how much of the battery can be used, from 0 to 100%. Higher values allow deeper discharge. | Check again |

**Passthrough and export are separate settings.** Passthrough selects a
power path. Feed-in sets permission to export. A reported setting alone
cannot establish how much electricity is flowing. Use an independent
meter and export protection. Avoid rapidly switching the two saved
settings in automations because each change can write to flash memory.

[Control protocol and readback](controls.md) · [Power routing experiments](passthrough.md)

## Battery cells

Balancing reduces differences between cell voltages. The battery monitor
can discharge selected cells slightly while the others catch up. Marsforge
reports what the controller requests and what the monitor may be doing.
It cannot start balancing, select cells or change safety thresholds.

**Read balancing requests** (`balance`) adds the controller's list of
selected cells to the cell report. An empty list is possible during
automatic balancing because the monitor can act on its own.

**Read both heatsink sensors** (`heatsink`) adds the electrical readings
from the two temperature sensors. These numbers need calibration before
they can be interpreted as degrees.

Both options are available individually on V232.2. V230.7 includes them
with local reporting.

**Estimate cell balancing** (`forecast`) reports who controls balancing,
the battery monitor's voltage threshold and which cells may be balancing.
It also adds a warning when the gap between the highest and lowest cell
voltages reaches a value you choose, from **1 to 500 mV**.

For example, cells at 3.30 V and 3.35 V differ by 50 mV. With the default
50 mV warning, that difference triggers an alert. It doesn't mean balancing
has started or that either cell is faulty. This feature includes the five
Home Assistant controls because the firmware uses their reporting code.

**Show more cell readings** (`details`, V232.2) adds the lowest and
highest cell voltages, temperature warnings and the estimated number of
cells balancing. It includes the balancing estimates. Neither estimate
measures actual balancing current.

[Balancing estimates](balance-forecast.md) · [Detailed readings](cell-diagnostics.md)

## Power output

The B2500 has two ways to decide how much power to supply. A timed
schedule requests a set output. Adaptive mode uses a meter to follow
household demand. The following settings affect different modes.

### Solar passthrough

**Control direct solar passthrough** (`passthrough`) lets you ask the
controller to send sunlight straight to the inverter before the battery
is full. Use a timed schedule for this feature. The meter-controlled mode
has its own power decisions.

| Choice | Behavior |
| --- | --- |
| `direct` | Request the same switch sequence normally used after charging ends, even at partial charge. |
| `off` | Block the direct path. The inverter can still receive power from the normal outputs. |
| `auto` | Leave the decision to the original firmware. |

In the simulator, leave **Full battery passthrough** off (`fktc=0`) to
select the direct path and enable **Surplus feed-in** (`tc_dis=0`) to
permit export. The new setting leaves both of these saved preferences
alone. A direct request stays pending while either preference blocks it.

Allow about 40 seconds. The controller checks the request for 10 seconds,
switches off both sets of converters and waits 30 seconds before closing
the direct switches. **Power output can stop during the change.** The
direct path could export power beyond the scheduled output. Zero watts
on the converter display cannot establish zero export.
[What the simulator measures](passthrough.md#independent-routing-tests)

### Charging and battery output

Each option works on its own. The percentages refer to the main battery.
For a 20–80% range, choose **Keep a battery reserve** and **Limit solar
charging**. There must be at least two percentage points between them.

| Builder option | Effect |
| --- | --- |
| **Keep a battery reserve** (`reserve`) | At 20% or less, stop supplying the inverter from the battery. Allow it again at 22%. |
| **Limit solar charging** (`ceiling`) | At 80% or higher, stop both solar converters. Allow charging again at 78%. |
| **Pause solar charging** (`pause-charge`) | Keep both solar converters off regardless of charge level. The battery can still power the inverter. |
| **Pause battery output** (`pause-discharge`) | Keep both battery outputs off. The battery can still charge from solar. |

The two-point gap prevents repeated switching near a limit. Setting the
reserve to 0% or the ceiling to 100% removes that extra limit. Pauses take
priority over the percentages. With both pauses, standby still draws
power. Neither pause blocks direct solar passthrough. To stop that path
too, select `off`. These settings leave the battery protections in place.
They cannot isolate the battery electrically.

### Changing the settings over MQTT

The builder choices above are the startup settings. Add **Change power
settings over MQTT** (`power-controls`) to change them until restart.
This requires a private broker. The new settings use one command on the
existing battery topic and have no Home Assistant discovery entities.
The separate combined web dashboard and Bluetooth relay image uses the
same flash space and cannot include these changes.

For example, build a simulated battery that normally uses a 20–80% range.

```sh
python -m marsforge b2500 compose "$stock" reserve ceiling power-controls --set mqtt_host=mqtt.home.arpa --output limited
```

Generate a complete replacement for the current settings. This example
keeps the limits, requests direct solar and pauses battery output.

```sh
python -m marsforge b2500 power-command --reserve 20 --ceiling 80 --passthrough direct --pause-discharge
```

The command prints `cd=91,p=2012080`. It sends nothing. For a simulation,
pass the printed string to `device.control.mqtt_inject(topic, payload)`
using the battery's actual `/App/…/ctrl` subscription. Use a trusted,
access-controlled broker and never retain power commands. Anyone with
publish access can replace the whole setting. Omitted switches default
to automatic routing, no pauses and no extra limits. A bare
`power-command` therefore prints `cd=91,p=0000000`. Restarting restores
the build settings. There is no separate acknowledgement or timeout.
A command can be lost. In simulation check the switch states and repeat
the same complete setting if needed. Never rely on an MQTT pause for
electrical safety.

### Timed operation

**Lower the factory output setting** (`schedule`, V232.2) changes the
first all-day schedule used when factory defaults load. Replace the
original 800 W with **50–255 W**. The builder suggests 100 W.

This change works independently. It leaves saved schedules alone and
doesn't limit the output of adaptive mode.

### Meter-based operation

**Leave some household demand to the grid** (`grid`) changes how the
controller responds to meter readings. A working meter and adaptive mode
are required for the change to take effect. Turning on adaptive mode in
Home Assistant is a separate action.

| Setting | Range | Effect |
| --- | --- | --- |
| Grid import target | 0–100 W | The amount of household demand the grid should cover. At 450 W demand and a 30 W target, the inverter aims to supply 420 W. |
| Tolerance above target | 0–15 W | With a 30 W target and 5 W tolerance, a reading of 34 W won't cause an increase in output. The controller can still reduce output immediately. |
| Upward correction limit | 50–800 W, or 0 to disable | Limits the size of the increase requested from the controller on each adjustment. A smaller value can slow the response to a sudden load. |

The default target is 30 W with both optional adjustments disabled.
None of these settings caps inverter output or guarantees zero export.

On V232.2, a fixed target requires local reporting and works without
Home Assistant. On V230.7, it also brings in balancing estimates, Home
Assistant readings and all five controls.

**Adjust the grid target in Home Assistant** (`live`, V232.2) adds two
controls for the target and tolerance. Changes last until restart, when
the values in the firmware take effect again. This option includes the
detailed cell readings and their dependencies. It uses space previously
occupied by periodic uploads to the manufacturer, so those uploads stop.

[Meter response](regulation.md) · [Live adjustments](live-control.md)

## Local data

**Send readings to a local MQTT server** (`local`) lets your own software
request battery, cell and electrical reports in JSON. Choose this by itself
if your software already asks for readings. Add **Show battery readings**
for automatic publication and Home Assistant discovery.

The battery needs two services on the local network. The **MQTT server**
passes messages between the battery and other software. The **time service**
answers the battery's clock requests. Missing clock replies can delay meter
updates or prevent reports from arriving. The [simulator walkthrough](start.md)
provides both services for a test.

Local reporting also adds balancing requests and both raw heatsink readings.
The builder includes the following network changes automatically.

- **Change the MQTT server** (`broker`) sets the server address and port.
  The example is `mqtt.home.arpa` on port `8883`. For local reporting,
  use a private IPv4 address or a hostname ending in `.home.arpa` or `.test`.
  The radio keeps its existing credentials and encryption settings.
- **Rename MQTT topics** (`topics`) changes the shared prefix for commands
  and replies. Home Assistant builds require `marsforge` here. Home Assistant's
  own discovery prefix stays `homeassistant`.
- **Redirect web requests** (`http`) changes where the battery sends its
  clock and reporting requests. Home Assistant builds use `home.arpa`.
  The regional prefix remains, so an EU device asks `eu.home.arpa` for the time.
- **Omit identifying details from time requests** (`privacy`) removes the
  device ID and version information from that request. V232.2 also offers
  this change separately. Other requests can still identify the battery.

Changing servers may interrupt the manufacturer's app. HTTP remains
unencrypted. Redirecting requests alone does not ensure the battery will
work with all internet access blocked.

[Message formats](local-mqtt.md) · [Local clock setup](reliability.md) · [Home Assistant discovery](discovery.md)

## Connections

These three settings are available across the recognized B2500 application
versions, including those without Home Assistant support.

- **Change how often Bluetooth announces the battery** (`bluetooth`).
  Choose 100–999 radio units. A larger value can make the battery take
  longer to appear nearby. The update program keeps its own interval.
- **Change how often MQTT checks an idle connection** (`keepalive`).
  Choose 10–99 seconds. More frequent checks can reveal lost connections
  sooner and generate more traffic.
- **Redirect web requests** (`http`). Enter the domain without the region.
  HMA-1 V230.7 and V232.2 allow up to 12 characters. Other supported
  versions require exactly 12.

### Diagnostic and reliability changes

**Fix a duplicate field name** (`report`) renames the second `h2` in a
diagnostic report to `h3`. Software that keeps only the last value for
each name can then read both values. Check existing integrations that
expect the old names.

The following options are specific to V232.2.

- **Shorten the wait for the time server** (`timeout`) changes the 60-second
  wait to 10–59 seconds. A slow reply may be missed.
- **Pause extra reports during energy saves** (`quiet`) lets the battery
  finish saving its energy totals before sending more Home Assistant
  messages. Updates may arrive later. It requires the balancing estimate
  feature and its controls.
- **Retry energy saves when the radio is busy** (`retry`) adds a retry to
  the pause above. A power cut during a delay could lose recent totals.

## Dashboard and Wi-Fi module updates

These builds use the battery controller's limited memory differently.
They have their own build commands and require additional files. They
are available for HMA-1 V230.7 and V232.2.

- **[Read-only dashboard](web.md)** serves a page from the controller.
  It shows charge, current, voltage, solar inputs, outputs and cell
  voltages. A browser refreshes the readings every ten seconds.
- **[Bluetooth updater](../fc41d/README.md)** lets the controller forward
  an update to the FC41D Wi-Fi module over Bluetooth. Normal radio
  communication pauses during the transfer and resumes afterward. This
  feature cannot install the initial battery controller firmware.
- **[Combined firmware](integrated.md)** adds the five writable battery
  controls to the dashboard and includes Home Assistant, meter-based
  adjustments and the Bluetooth updater. Dashboard writes require the
  battery's MQTT connection to be ready.

All three replace periodic web uploads to the manufacturer. The dashboard
uses unencrypted HTTP. Keep it on an isolated test network and protect
the access key.

## MQTT settings for existing clients

For software that already reads the original B2500 message format,
you can change the connection settings alone. The following example
keeps the original format on V230.7 and V232.2. Save it as a JSON recipe
and use the [command-line builder](start.md#command-line-builds).

```json
{
  "mqtt_topic_root": "plant",
  "mqtt_keepalive_s": 30,
  "ble_advertising_units": 200
}
```

| Key | Accepted value | Effect |
| --- | --- | --- |
| `mqtt_topic_root` | 1–11 ASCII letters, digits, underscores or hyphens | Routes both stock topic families to one broker namespace. |
| `mqtt_keepalive_s` | Integer 10–99 | Requests this MQTT keepalive interval in seconds from the FC41D, stock 60. Shorter intervals can help detect stale sessions at the cost of more idle traffic. |
| `ble_advertising_units` | Integer 100–999 | Sets both FC41D advertising interval parameters to this raw value, stock 150. The radio determines the resulting cadence. |

The ranges reflect the available space and fixed field widths. The BLE
setting affects the application only. The bootloader keeps its own defaults.

### Routing

For the example above, a broker client sends requests to
`plant/HMA-1/App/<device-id>/ctrl` and receives telemetry on
`plant/HMA-1/device/<device-id>/ctrl`. The patch updates ten strings, including
the incoming topic checks, MQTT subscriptions, self-check publications and
telemetry destinations. The topic change requires matching client settings
and broker ACLs. The stock app may lose access. A topic prefix offers no
authentication. Keep write access to the App topic restricted.

In an offline Marsemu run with these three options, the MCU configured
keepalive 30 and BLE parameters 200,200. After subscribing under `plant`,
it answered `cd=13` with cell voltages, `cd=16` with electrical measurements
and `cd=01` with runtime status. These checks cover the UART commands and
emulated MQTT traffic. Radio timing, broker disconnect detection and real
TLS handshakes remain untested.
