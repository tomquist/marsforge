# Build your own B2500 firmware

Start with the original software for the battery controller. The Wi-Fi
module has its own firmware and takes a different file. You don't need
either device connected. This guide ends with a file you can test in a
simulator. There is no verified procedure for installing it on a real battery.

## 1. Open the builder

From the project folder, run this with Python 3.11 or newer. Replace the
path with your original file.

```sh
python -m b2500.workshop "/path/to/original.bin"
```

Open the address printed in your terminal. Keep the terminal open while
you use the page. Press Ctrl+C when you're done.

Marsforge checks the contents of the file to identify the exact firmware.
If it doesn't recognize yours, check that you have the original controller
file. Renaming it or choosing a similar version won't work.

## 2. Choose what to change

Tick the features you want. Open **Settings** under a feature to change its
values. Use **Review changes** to see the complete list before downloading.
You can go back with **Edit choices**.

Here's how that works on a B2500 running **HMA-1 V232.2**.

* If you want to see the battery in Home Assistant, tick **Show battery
  readings**. Marsforge includes the pieces that send those readings over
  your home network. You get readings without adding any switches.
* If you also want to lower the battery's initial timed output, tick
  **Lower the factory output setting**. Open its settings and enter, for
  example, 150 W. Both changes go in the same file.
* If you only want the 150 W setting, tick that box alone. You don't need
  Home Assistant, a local server or a meter for it. It changes the schedule
  used when defaults load. It won't overwrite a saved schedule or cap
  power in other modes.

You may see files called **recipes** elsewhere in the project. A recipe
is simply a saved list of settings. The examples in the repository are
combinations we've used for tests. You can make your own in the builder.

## 3. Check what else will change

Some features need other changes to work. Review **Required by your
choices** carefully, especially for changes that allow someone to control
the battery or change where it sends data.

### What do I need for Home Assistant?

The battery sends messages to a server on your network called an MQTT
broker. Home Assistant reads them from that server. Turn on MQTT discovery
in Home Assistant so the battery can introduce itself and its sensors.
You can change the server under **Change the MQTT server**. The address
shown is an example.

The battery also needs a [local time service](local-mqtt.md#remaining-cloud-dependencies).
Changing the server address doesn't set up either service or give the
Wi-Fi module new login details. The manufacturer's app may stop working.
Limit who can send commands to your MQTT server. Even with readings alone,
the original battery command channel remains open.

### What can I control?

**Change battery settings** adds five Home Assistant controls together.

* **Full battery passthrough** changes how the battery routes solar power
  when full. Either setting can still send power to the grid.
* **Surplus feed-in** gives permission to export extra power. Switching it
  off doesn't guarantee that export stops.
* **Charge first** prioritizes filling the battery over supplying the house.
* **Adaptive power** lets the battery use a meter to follow household demand.
* **Discharge depth** sets how much stored charge the battery may use.
  A higher percentage lets it drain further.

The first two settings write to permanent memory. Avoid changing them
repeatedly in an automation. The last three may reset on restart.

### Can I change how closely the battery follows my meter?

Yes. **Leave some household demand to the grid** sets a target. If your
house needs 450 W and you choose 30 W, the battery aims to supply 420 W.
A sudden drop in demand can still send power to the grid. The target
cannot enforce a zero-export limit.

On V232.2 you can set this target without adding Home Assistant controls.
It still requires local reporting. On V230.7 the available implementation
also includes balancing estimates and the five controls. Check the review
before accepting those extra changes.

### Can I turn on cell balancing?

No. Balancing helps keep individual cell voltages close together.
Marsforge can report which cells the controller asks to discharge and
estimate which cells may be balancing. It cannot confirm current actually
flows through them. Changing the warning level only changes when you get
a warning. The battery still decides when to balance.

### Why isn't the battery's own dashboard a checkbox?

The page you're using to build firmware runs on your computer. A dashboard
served by the battery itself needs a different build with extra files and
keys. The [read-only dashboard](web.md), [Bluetooth Wi-Fi module updater](../fc41d/README.md)
and [combined build](integrated.md) still have separate instructions.
The combined build includes a writable dashboard, Home Assistant, power
control and the Bluetooth updater. It replaces periodic uploads to the
manufacturer. You can't freely combine those builds with the checkboxes yet.

## 4. Download and check the files

Click **Download ZIP** and extract it into a new private folder, for example
`my-battery`. It contains the original (`stock.bin`), your modified copy
(`patched.bin`), your settings (`recipe.json`) and a record of what changed
(`manifest.json`). Don't share this folder. Firmware can contain credentials.

From the project folder, run the following with the path to the extracted folder.

```sh
python -m marsforge b2500 check my-battery
```

The check rebuilds your file and compares it with the download. A matching
file proves the build can be repeated. It doesn't test how the battery behaves.

## 5. Try a simulated installation

For V230.7 and V232.2, install [Marsemu](https://github.com/tomquist/marsemu)
in your Python environment and run the [simulated Bluetooth update](ota.md).

```sh
python -m b2500.ota my-battery --strict
```

The simulator installs your modified copy on a virtual battery and then
restores the original. Other versions use [different update methods](qualification.md).
The commands named `install-emu` and `rollback-emu` only switch a local
file called `active.bin`. Neither command flashes a device.

## Prefer a terminal?

Run `guide` to see the feature names available for your file. For example,
these commands preview the two V232.2 changes from step 2 and then save
them in a new folder. You can leave out either feature and its settings.

```sh
stock="/path/to/original.bin"
python -m marsforge b2500 guide "$stock"
python -m marsforge b2500 compose "$stock" discovery schedule --set default_schedule_w=150
python -m marsforge b2500 compose "$stock" discovery schedule --set default_schedule_w=150 --output my-battery
```

To repeat a build later, use the saved choices with the same original firmware.

```sh
python -m marsforge b2500 build "$stock" my-battery/recipe.json another-copy
```
