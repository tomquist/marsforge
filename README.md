# Marsforge

Marsforge lets you change how a B2500 home battery behaves and try the
result on a simulated battery. It builds a modified copy of your original
controller firmware. You can see individual cell voltages in Home Assistant,
try different power settings or open a dashboard in a browser.

**Can I install this on my battery?** Hardware installation and recovery
are unverified. Use the simulator only. A simulated power failure during
a V119 update left the controller stuck in its startup program for the
entire 30-second test. A working rollback on your computer cannot guarantee
recovery on a real battery.

## Where should I start?

| What you want | Start here |
| --- | --- |
| Standard readings without modifying firmware | [hm2mqtt](https://github.com/tomquist/hm2mqtt) |
| Understand what each patch changes and how to undo a trial | **[Choose a patch and try it locally](docs/b2500/start.md)** |
| See 29 sensors in Home Assistant | [Discovery](docs/b2500/discovery.md) |
| Change charging, passthrough or discharge settings | [Five controls explained](docs/b2500/start.md#what-the-five-switches-and-settings-actually-do) |
| Follow household demand while buying a little power from the grid | [Adaptive power](docs/b2500/regulation.md) |
| View readings in a browser | [Read-only dashboard](docs/b2500/web.md) |
| Combine the dashboard, controls, Home Assistant and Bluetooth radio updates | [Combined simulator build](docs/b2500/integrated.md) |
| Modify the Wi-Fi module itself | [Marsmod](https://github.com/tomquist/marsmod) |

The advanced features need **HMA-1 V230.7 or V232.2**. Other supported
versions offer basic timing changes. Use Python 3.11 or newer from the
project directory with your own original controller file.

```sh
python -m marsforge b2500 guide "/path/to/original.bin"
```

This checks your file and lists compatible recipes in plain language.
It writes nothing and contacts no device. To explore settings in a browser,
run `python -m b2500.workshop "/path/to/original.bin"` and open the
local address it prints. The workshop builds a private ZIP on your computer.
The dashboard runs inside the simulated battery.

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


## Development

Run `python -m unittest discover` for the available tests and `python -m tools.verify` to audit every registered family. Tests requiring private images, Marsemu or local network services skip when unavailable. See the [reproduction guide](docs/b2500/qualification.md#reproduce) to run the emulator campaign and [adding a device family](docs/device-families.md) to extend Marsforge.
