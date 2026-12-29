# Marsforge

Marsforge lets you change the software that runs inside a Marstek or Hame
B2500 home battery. You give it a copy of the manufacturer's firmware,
choose what you want to change in a browser, and get a modified copy
back. Your original file stays untouched.

For example, you could make the battery report the voltage of each cell
to Home Assistant. You could also change how it responds to a power meter,
or do both in the same file.

**Can I install it on my battery?** We test with a simulated battery.
Installation and recovery on real hardware are still unverified. Use
Marsforge for experiments on your computer.

## Can I mix and match?

Yes. Select as many compatible features as you want. Before you download
the file, Marsforge shows which changes you chose and which ones it had to
add to make them work.

For example, you can get Home Assistant readings without adding switches.
If you also want to change battery settings from Home Assistant, Marsforge
includes the readings automatically. The five controls currently come
together. You can't add just the passthrough switch.

The available choices depend on your original file. **HMA-1 V230.7 and
V232.2** support Home Assistant and power settings. Other recognized
versions mostly offer connection settings, such as how often the battery
announces itself over Bluetooth.

## Try it locally

Download or clone this repository. Open a terminal in the project folder.
Use Python 3.11 or newer and replace the example path with the original
B2500 controller firmware. Marsforge doesn't include the manufacturer's files.

```sh
python -m b2500.workshop "/path/to/original.bin"
```

Open the address printed in the terminal. The builder runs on your
computer. You don't need a battery connected to explore the choices or
build a file.

**[How to choose features, review the changes and test your build](docs/b2500/start.md)**

If you only want standard battery readings in Home Assistant,
[hm2mqtt](https://github.com/tomquist/hm2mqtt) can provide them without
changing the battery firmware.

## For developers

[Technical reference](docs/b2500/README.md) · [Supported firmware](docs/b2500/compatibility.md) ·
[Simulator tests](docs/b2500/qualification.md) · [Adding a device family](docs/device-families.md)

The builder changes the battery controller. [Marsmod](https://github.com/tomquist/marsmod)
covers the Wi-Fi module. [Marsemu](https://github.com/tomquist/marsemu)
simulates both. Run `python -m unittest discover` for the available tests.
