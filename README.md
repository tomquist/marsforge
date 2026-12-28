# Marsforge

Build and verify MCU firmware patches for Marstek and Hame energy storage systems. Marsforge matches a stock image by SHA-256, applies a device-specific recipe and checks the result against a reproducible build.

**B2500 is the first supported family.** The toolkit targets the controller MCU. [Marsmod](https://github.com/tomquist/marsmod) covers the Wi-Fi module and [Marsemu](https://github.com/tomquist/marsemu) provides hardware simulation.

**Experimental.** Installation and rollback commands operate on local files or the emulator. Hardware deployment remains unverified. In particular, simulated interruptions during V119 update metadata writes left the controller in the loader for the full 30-second observation window.

## V5.2 experimental build

[Compare the V232.2 recipes](docs/b2500/v52.md). V5.2 lowers the initial
timed schedule to 100 W, adds four native Home Assistant sensors and tracks
per-cell balancing estimates in the simulator. The grid target cannot prevent
export. These builds are for emulator testing only.

## V5 experimental build

[HMA-1 V232.2](docs/b2500/v5.md) adds a native grid import target, cell
balancing estimates and alerts, a local recipe editor and 52 MQTT discovery
entities. Read the strict-mode comparisons and startup export warning before
using the simulation bundle.

## Native Home Assistant discovery

The opt-in [V232.2 controls build](docs/b2500/controls.md) adds full-battery
routing, surplus feed-in, charge priority, adaptive power, discharge depth
and cell voltage spread in emulation.

The experimental [V232.2 discovery recipe](docs/b2500/discovery.md) sends
29 sensor definitions and periodic readings from the MCU through MQTT.
Home Assistant Core recognized one device and all 29 sensors in replay.
The firmware still needs a local clock responder and a compatible MQTT
connection. This recipe is restricted to emulation. See the
[CT002 startup fix and stock comparisons](docs/b2500/adaptive.md) and
[protection timing analysis](docs/b2500/protection.md).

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

Supply your own original firmware. The portable recipe changes the MQTT keepalive and BLE advertising interval. Review the plan before building. Use a fresh output directory for each build.

```sh
export B2500_STOCK=/path/to/stock.bin
python -m marsforge b2500 inspect "$B2500_STOCK"
python -m marsforge b2500 plan "$B2500_STOCK" recipes/b2500/portable.json
mkdir -p local
python -m marsforge b2500 build "$B2500_STOCK" recipes/b2500/portable.json local/portable
python -m marsforge b2500 check local/portable
python -m b2500.space --bundle local/portable
```

Keep bundles, backups and private recipes outside version control. The original `python -m b2500` entry point remains available. Recipe paths now start with `recipes/b2500/`.

## Coverage and limitations

The [v4 campaign](docs/b2500/v4.md) compared early boot on 96 distinct applications. It exercised simulated install and stock restoration on 25 BLE builds and 67 staged builds. Four early versions support file replacement only. Three migration utilities are excluded. Advanced patches have narrower version support.

- [B2500 guide](docs/b2500/README.md) and [version compatibility](docs/b2500/compatibility.md)
- [Flash budgets](docs/b2500/space.md), [preflight](docs/b2500/preflight.md) and [OTA recovery](docs/b2500/ota.md)
- [Balancing telemetry](docs/b2500/balance.md), [passthrough](docs/b2500/passthrough.md) and [local diagnostics](docs/b2500/monitor.md)
- [Differential tests](docs/b2500/differential.md) and [fault injection](docs/b2500/trace.md)

For standard reports, use [hm2mqtt](https://github.com/tomquist/hm2mqtt). The optional [V232 local MQTT experiment](docs/b2500/local-mqtt.md) lets the MCU emit JSON directly for Home Assistant.

## Development

Run `python -m unittest discover` for the available tests and `python -m tools.verify` to audit every registered family. Tests requiring private images, Marsemu or local network services skip when unavailable. See the [reproduction guide](docs/b2500/v4.md#reproduce) to run the emulator campaign and [adding a device family](docs/device-families.md) to extend Marsforge.
