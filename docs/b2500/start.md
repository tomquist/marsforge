# Build and test B2500 custom firmware

[Overview](../../README.md) · [Feature reference](features.md) · [Supported firmware](compatibility.md)

This walkthrough builds firmware that automatically publishes battery
readings for Home Assistant. It uses the original HMA-1 **V230.7** or
**V232.2** controller firmware. The first three steps work entirely on
your computer. The optional fourth step runs the modified firmware in
a virtual battery and checks the messages Home Assistant would receive.

**Use the simulator only.** There is no verified installation or recovery
procedure for a physical battery. Do not upload the generated files through
the manufacturer's app.

## 1. Open the firmware builder

You need Python 3.11 or newer, a copy of the
[Marsforge repository](https://github.com/tomquist/marsforge) and your
original B2500 controller firmware. Marsforge doesn't distribute the
manufacturer's firmware. The FC41D Wi-Fi module has a different firmware
file and is not the input for this build.

Open a terminal in the folder containing `marsforge.py`. Replace the path
below with the path to your original file. Keep the quotes if it contains
spaces.

```sh
python -m b2500.workshop "/path/to/original.bin"
```

Open the address printed in the terminal, normally
[http://127.0.0.1:8766/](http://127.0.0.1:8766/). Leave the terminal
running while you use the builder.

Check the version at the top of the page. The builder recognizes files
by their contents. An unknown file stops the build. If you see only
connection settings, your version supports those changes but lacks the
Home Assistant features used below.

## 2. Choose the features

Under **Home Assistant**, select **Show battery readings**. Leave the
reporting interval at 10 seconds for this test.

Click **Review changes**. The builder separates two lists.

- **Your choices** contains the features you selected.
- **Required by your choices** explains what else the controller needs.
  For this build it sends reports to a local message server and asks a
  local service for the time. The simulator supplies both in step 4.

Leave the example addresses in place for the simulation. The settings
include `mqtt.home.arpa` on port `8883` for messages and `home.arpa` for
web requests. These are local names. They won't create servers on your
home network or configure the Wi-Fi module's credentials.

### Combining features

Use **Edit choices** to add or remove a feature. For example, on V232.2
you can also select **Lower the factory output setting**, open **Settings**
under it and enter `150`. The resulting firmware reports to Home Assistant
and uses 150 W for the first timed schedule when defaults load. To change
only the schedule, clear **Show battery readings**. Review again and the
unneeded network changes disappear.

Some choices bring in controls with permission to change battery behavior.
The review flags these explicitly. See the [feature reference](features.md)
for the dependencies and effects. For the rest of this walkthrough,
select only **Show battery readings**.

## 3. Save and verify the build

Click **Download ZIP**. Extract it into a new folder called `my-battery`
inside the project folder. Press Ctrl+C in the terminal to stop the
builder. Keep the extracted files private because firmware can contain
credentials.

| File | Contents |
| --- | --- |
| `patched.bin` | The custom firmware to run in the simulator |
| `stock.bin` | The original firmware for comparison and simulated recovery |
| `recipe.json` | The complete list of selected settings, including dependencies |
| `manifest.json` | A record of which parts of the firmware changed and the fingerprints of both files |

Run this command from the project folder.

```sh
python -m marsforge b2500 check my-battery
```

On success, it prints a long string of letters and numbers. This identifies
the modified file. The check confirms that rebuilding from the recorded
settings produces the same file. The next step tests its behavior.

## 4. Test Home Assistant reporting in Marsemu

[Marsemu](https://github.com/tomquist/marsemu) runs the controller firmware
on a simulated B2500. This test starts a temporary MQTT server on your
computer and supplies simulated time replies. You don't need a running
Home Assistant instance, a real battery or access to your home MQTT server.

The commands below use a virtual Python environment in a macOS or Linux
shell. Git and internet access are needed to install the test software.
The Marsemu revision is pinned to the one used for this walkthrough.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install git+https://github.com/tomquist/marsemu@3d018331450172459a3811da10e9a695edf0781b amqtt==0.11.3 paho-mqtt==2.1.0
python -m tools.discovery_broker my-battery --strict > messages.json
```

Allow a few minutes. The test checks that readings arrive, that the
battery announces all expected sensors, and that a second client joining
later can still find them. A successful run saves the messages to
`messages.json`. Open the file in a text editor.

- Names starting with `homeassistant/sensor/` describe the sensors. The
  example build announces 29, including **Charge**, **Solar 1** and
  **Pack voltage**.
- Names starting with `mf/` carry current readings. The three endings
  `/1`, `/13` and `/16` identify general status, cell voltages and electrical
  measurements.

The temporary server shuts down at the end of the test. The simulated
device won't appear in your own Home Assistant instance. The
[Home Assistant integration notes](discovery.md) explain the messages,
network requirements and behavior when readings stop.

## Simulated installation and recovery

With Marsemu installed, run the following to exercise the controller's
Bluetooth update process on a virtual B2500.

```sh
python -m b2500.ota my-battery --strict
```

The test installs the custom firmware and then restores the original
on the same virtual battery. It can take several minutes. It never uses
your computer's Bluetooth adapter.

A successful run prints two results, `install` and `restore`. Each should
show `"violations": []` and `"pending_cleared": true`. The simulator also
checks that the restored file matches the original byte for byte. See the
[recovery test guide](ota.md) for interruption tests.

The separate `install-emu` and `rollback-emu` commands only change which
file is saved as `active.bin` in a build folder. They do not run the update
procedure.

## Command-line builds

The browser and terminal use the same feature names and dependency rules.
The terminal accepts the short names from the [feature reference](features.md).
Use a new folder for each build.

```sh
stock="/path/to/original.bin"
python -m marsforge b2500 guide "$stock"
python -m marsforge b2500 compose "$stock" discovery
python -m marsforge b2500 compose "$stock" discovery --output readings
```

The first command lists supported changes. The next previews the selection.
Adding `--output` saves the files. To combine readings with the 150 W
factory schedule on V232.2, run the following.

```sh
python -m marsforge b2500 compose "$stock" discovery schedule --set default_schedule_w=150 --output readings-and-schedule
```

A **recipe** is a saved configuration. You can reuse the one you just
made or adapt an example from [the recipe library](../../recipes/b2500/).
To reproduce the first build with the same original firmware, run
`python -m marsforge b2500 build "$stock" readings/recipe.json another-copy`.

## Other builds

The [read-only dashboard](web.md), [Bluetooth Wi-Fi module updater](../fc41d/README.md)
and [combined firmware](integrated.md) use separate build commands. Each
guide lists the extra tools, firmware files and keys it needs.
