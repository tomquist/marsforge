# Marsforge

Marsforge is **custom firmware for Marstek and Hame B2500 home batteries**.
It gives you local access to battery measurements and settings through
Home Assistant or a built-in web dashboard. It also extends the battery's
power management and shows how individual cells behave during charging
and discharging.

**Experimental · Simulator only.** Installation and recovery on physical
batteries have not been verified.

[Feature reference](docs/b2500/features.md) · [Build and test guide](docs/b2500/start.md) · [Supported firmware](docs/b2500/compatibility.md)

## Features

### Home Assistant and local monitoring

- **Automatic discovery.** Home Assistant can find the battery and its
  sensors through MQTT. The battery publishes its own data, so you don't
  need a translation service or a separate configuration for each sensor.
- **Live measurements.** Track charge level, capacity, voltage, current,
  temperature, Wi-Fi signal, both solar inputs and both outputs.
- **Battery controls.** Change charging priority, discharge depth,
  meter-based power control, full-battery passthrough and surplus feed-in.
  You can also enable monitoring alone.
- **Local data access.** Other software on your network can request
  battery, cell and electrical readings in JSON.

### Power management

- **[Solar passthrough](docs/b2500/features.md#solar-passthrough).** Request
  the direct solar path before the battery fills, block that path or let
  the battery decide. The simulator verifies when the switches operate.
  Actual inverter power on this path is unknown.
- **Charge limits.** Set a reserve for the evening and a maximum charge
  level. Pause solar charging or battery output independently. You can
  change all of these settings over local MQTT.

- **Grid import target.** Set how much household demand the grid should
  cover while the battery supplies the rest. Adjust how the controller
  responds to small fluctuations and sudden increases in demand.
- **Live adjustments.** Change the target and tolerance in Home Assistant
  without rebuilding the firmware.
- **Default output.** Reduce the initial 800 W timed schedule without
  changing existing saved schedules.

### Cell monitoring and diagnostics

- See all 14 main battery cell voltages, the highest and lowest readings,
  and the difference between them.
- Set an alert for an unusually large voltage difference.
- Inspect balancing requests and estimate which cells may be balancing.
  The battery's own electronics still decide when to balance.
- Read temperature warnings and both raw heatsink sensor values.

### Web dashboard and Bluetooth updates

- **Built-in dashboard.** View live readings in a browser using the
  battery's Wi-Fi module. A combined build adds the five battery controls,
  Home Assistant integration and meter-based power adjustments.
- **Bluetooth updates for the Wi-Fi module.** Transfer firmware to the
  FC41D, the chip that handles Wi-Fi and Bluetooth. The controller returns
  to normal operation after maintenance.

### Connectivity, privacy and fixes

- Choose an MQTT server, rename message topics and redirect web requests
  to local services.
- Omit device identifiers and firmware versions from requests for the time.
- Adjust Bluetooth advertising, MQTT connection checks and the time
  allowed for a reply from the time server.
- Correct a duplicated diagnostic field name and reduce conflicts between
  radio traffic and saving energy totals.

## Firmware support

**HMA-1 V232.2** supports the widest range of features. **HMA-1 V230.7**
supports most of the same changes. For other recognized B2500 versions,
Marsforge offers connection settings only.

| Feature | V230.7 | V232.2 | Other supported versions |
| --- | :---: | :---: | :---: |
| Bluetooth interval, MQTT connection checks and web server address | Yes | Yes | Yes |
| Local data, Home Assistant sensors and controls | Yes | Yes | — |
| Solar passthrough, pauses and charge limits | Yes | Yes | — |
| Grid import target set in firmware | Yes | Yes | — |
| Live grid adjustments and lower default output | — | Yes | — |
| Cell voltages, balancing estimates and voltage alerts | Yes | Yes | — |
| Temperature warnings and estimated balancing cell count | — | Yes | — |
| Web dashboard and Bluetooth Wi-Fi module updates | Yes | Yes | — |

Support means the feature can be built for a recognized firmware file.
Some features share code and must be enabled together. The
[feature reference](docs/b2500/features.md) explains these dependencies.

## Getting started

You need Python 3.11 or newer and the original firmware file for your
B2500 controller. Download or clone this repository, open a terminal in
the project folder and replace the example path with your file's location.

```sh
python -m b2500.workshop "/path/to/original.bin"
```

Open the address printed in the terminal. Select the features you want,
review any required additions and download your build. The
[step-by-step guide](docs/b2500/start.md) shows how to verify it and run
the modified firmware on a simulated battery.

Home Assistant integration needs a local MQTT server and time service.
Redirecting traffic can interrupt access through the manufacturer's app.

The dashboard and Wi-Fi updater need separate build steps. Use the
[read-only dashboard](docs/b2500/web.md), [Bluetooth updater](docs/fc41d/README.md)
or [combined firmware](docs/b2500/integrated.md) instructions for those builds.

## Companion tools

These run on your computer. The [battery monitor](docs/b2500/monitor.md)
displays saved reports and the [meter adapter](docs/b2500/meter.md)
translates readings from Shelly EM, Shelly 3EM and Home Assistant into
the CT002 format the battery understands.

## Project resources

- [Technical documentation](docs/b2500/README.md) includes firmware internals, test results and recovery experiments.
- [Marsemu](https://github.com/tomquist/marsemu) simulates the battery and its controllers.
- [hm2mqtt](https://github.com/tomquist/hm2mqtt) provides standard readings in Home Assistant with the manufacturer's firmware.
- [Marsmod](https://github.com/tomquist/marsmod) customizes the Wi-Fi module itself.
- [Adding a device family](docs/device-families.md) covers extending Marsforge beyond the B2500.
