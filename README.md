# Marsforge

Build and verify MCU firmware patches for Marstek and Hame energy storage systems. Marsforge matches a stock image by SHA-256, applies a device-specific recipe and checks the result against a reproducible build.

**B2500 is the first supported family.** The toolkit targets the controller MCU. [Marsmod](https://github.com/tomquist/marsmod) covers the Wi-Fi module and [Marsemu](https://github.com/tomquist/marsemu) provides hardware simulation.

**Experimental.** Installation and rollback commands operate on local files or the emulator. Hardware deployment remains unverified. In particular, simulated interruptions during V119 update metadata writes left the controller in the loader for the full 30-second observation window.

## Native web dashboard

[Build a read-only dashboard](docs/b2500/web.md) for B2500 V230.7 or V232.2.
The MCU serves the page and live measurements through an unmodified FC41D.
This experimental standalone build needs a trusted LAN and replaces periodic
vendor HTTP reporting.

The [combined Marsemu profile](docs/b2500/integrated.md) adds writable
dashboard settings, Home Assistant discovery, adaptive power and the BLE
relay to one image. The experimental MCU transfer includes five additional
flash pages. Use the paired install and restore simulation to verify that
rollback clears the embedded credentials. Hardware use remains unverified.

## FC41D Bluetooth updates

[Stream an OTA image over BLE](docs/fc41d/README.md) through B2500 V230.7 or V232.2. The on-demand profile restores normal BLE automatically after a transfer or timeout. It disables periodic vendor HTTP reporting. Dedicated maintenance builds and an isolated UART bench relay are also available.

## Native MQTT and Home Assistant

HMA-1 V230.7 and V232.2 can publish measurements and announce 29 Home Assistant
sensors directly from the MCU. Both support five writable settings and
adaptive power with a build-time grid import target. See the [V230.7 radio
tests](docs/b2500/discovery.md#v2307-verification) and use the
[profile guide](docs/b2500/native-profiles.md) to choose a recipe.

| Goal | Recipe | Guide |
| --- | --- | --- |
| Request JSON reports | `local.json` | [Local MQTT](docs/b2500/local-mqtt.md) |
| Publish measurements | `discovery.json` | [LAN setup and discovery](docs/b2500/discovery.md) |
| Configure passthrough and charge priority | `controls.json` | [Control semantics](docs/b2500/controls.md) |
| Set a grid import target at build time | `adaptive.json` | [Adaptive power](docs/b2500/regulation.md) |
| Reduce initial scheduled output | `quiet-start.json` | [Startup behavior](docs/b2500/cell-diagnostics.md) |
| Monitor individual cells and thermal flags | `cell-diagnostics.json` | [Balancing history](docs/b2500/balance-history.md) |
| Adjust import target and deadband over MQTT | `live-control.json` | [Live grid controls](docs/b2500/live-control.md) |

These profiles require a local clock responder and a compatible MQTT connection.
The grid target cannot prevent export. Review [CT002 startup behavior](docs/b2500/adaptive.md)
and [protection timing](docs/b2500/protection.md) before simulating a device.

## Try it without firmware

Run from the repository root with Python 3.11 or newer. These commands use the standard library.

```sh
python -m marsforge --help
python -m marsforge b2500 --help
python -m b2500.monitor tests/b2500/lab.txt
python -m tools.verify b2500
```

Open the [version explorer](verification/b2500/v4/index.html) locally after cloning. Search by filename or hash, filter by available flash padding and inspect recovery results. The [size table](verification/b2500/v4/space.csv) covers the portable recipe and three advanced builds.

## Build a B2500 bundle

Supply your own original firmware. The [firmware profile](docs/b2500/firmware-profiles.md) determines which options and recipes appear in `inspect`. The portable recipe changes the MQTT keepalive and BLE advertising interval. Review the plan before building. Use a fresh output directory for each build.

```sh
export B2500_STOCK=/path/to/stock.bin
python -m marsforge b2500 inspect "$B2500_STOCK"
python -m marsforge b2500 plan "$B2500_STOCK" recipes/b2500/portable.json
mkdir -p local
python -m marsforge b2500 build "$B2500_STOCK" recipes/b2500/portable.json local/portable
python -m marsforge b2500 check local/portable
python -m b2500.space --bundle local/portable
```

Keep bundles, backups and private recipes outside version control. Use `recipes/b2500/` for B2500 recipes. The family CLI is also available as `python -m b2500`.

## Coverage and limitations

The [portable qualification campaign](docs/b2500/qualification.md) compared early boot on 96 distinct applications. It exercised simulated install and stock restoration on 25 BLE builds and 67 staged builds. Four early versions support file replacement only. Three migration utilities are excluded. Advanced patches have narrower version support.

- [B2500 guide](docs/b2500/README.md) and [version compatibility](docs/b2500/compatibility.md)
- [Flash budgets](docs/b2500/space.md), [preflight](docs/b2500/preflight.md) and [OTA recovery](docs/b2500/ota.md)
- [Balancing telemetry](docs/b2500/balance.md), [passthrough](docs/b2500/passthrough.md) and [local diagnostics](docs/b2500/monitor.md)
- [Differential tests](docs/b2500/differential.md) and [fault injection](docs/b2500/trace.md)

For standard reports, use [hm2mqtt](https://github.com/tomquist/hm2mqtt). The optional [V232 local MQTT experiment](docs/b2500/local-mqtt.md) lets the MCU emit JSON directly for Home Assistant.

## Development

Run `python -m unittest discover` for the available tests and `python -m tools.verify` to audit every registered family. Tests requiring private images, Marsemu or local network services skip when unavailable. See the [reproduction guide](docs/b2500/qualification.md#reproduce) to run the emulator campaign and [adding a device family](docs/device-families.md) to extend Marsforge.
