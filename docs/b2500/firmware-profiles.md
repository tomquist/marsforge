# Firmware profiles

Run `python -m marsforge b2500 inspect "$B2500_STOCK"` to see which settings
and bundled recipes apply to an exact stock image. The command tries recipes
in memory. It does not write an image or contact a device.

| Stock image | Recipes | Native discovery |
| --- | --- | --- |
| HMA-1 V230.7 | `keepalive.json`, `portable.json`, `lab.json`, `local.json`, `discovery.json`, `controls.json`, `adaptive.json`, `adaptive-tuned.json` | Up to 47 sensors and 5 controls |
| HMA-1 V232.2 | All 16 bundled recipes | Yes |
| 94 other known applications | `keepalive.json` and `portable.json` | No |
| Three migration utilities | None | No |

The `options` list names supported keys. Dependencies and value limits still
apply. The `recipes` list reports successful builds. A build result says
nothing about physical installation or electrical safety.

## How a build selects addresses

1. The [catalog](../../devices/b2500/catalog.py) checks the SHA-256 of the
   full stock file and the application checksum when present. A filename,
   release number or similar layout cannot select a different profile.
2. [Targets](../../devices/b2500/profile/targets.py) bind each detailed
   fingerprint to a frozen communications map. V230.7 and V232.2 share
   the same implementation for the broker, HTTP URLs, MQTT topics,
   keepalive, BLE interval and duplicate report field. Each map supplies
   exact offsets. The broker patch loads the address of the mapped string.
3. The [memory maps and linker scripts](../../devices/b2500/native/bindings/)
   bind stock functions and data locations for each target. The shared discovery,
   balance forecast and grid policy C files contain no absolute addresses.
4. [Generated sections](../../devices/b2500/native/objects/)
   carry the stock SHA-256 and source hashes. The builder checks the
   selected object's digest, target and inputs before applying it.
   Clock, balance and temperature hooks use the selected telemetry layout.
   Each target has its own control formatter and adaptive hook. V230.7
   and V232.2 use different registers at the grid correction site.
   Live grid changes and detailed cell diagnostics require V232.2.
5. The builder checks original bytes, lengths, overlap and application
   boundaries. The [preflight](preflight.md) and page exporter use a
   separate explicit permission in the target registry. A new profile
   defaults to no page export.

## Adding a target

Start with the exact catalog entry. Establish the offsets and original
bytes for each shared edit independently. Keep the portable path if a
communications mapping is incomplete. Add a separate binding only after
checking its RAM ownership, stock calling conventions, section sizes and
hook locations. Port the relevant assembly and placement checks before
exposing native options. Never reuse generated code from another fingerprint.

Use a separate stock and candidate simulation with matching initial conditions.
Check the MCU's outgoing commands, all three telemetry replies, protection
state and strict diagnostics. Repeat the loader and recovery tests for
that image before making any claim about OTA support.

## Regression checks

```sh
python -m tools.build_discovery
python -m unittest tests.b2500.test_profiles
python -m tools.verify b2500 --archive "$B2500_ARCHIVE"
```

The first command requires the ARM GCC toolchain. The second runs the archive
comparison when `B2500_ARCHIVE` is set and checks mismatched images when
`B2500_V230` and `B2500_STOCK` point to the respective originals.

The [build baseline](../../verification/b2500/profiles/builds.json) comes
from commit `2abb39c`. Each recipe digest covers a sorted JSON map from
stock SHA-256 to the image and manifest hashes. There are 207 successful
bundled builds and two additional builds using the lab recipe with
`fix_duplicate_h2`. The five [V230.7 native builds](../../verification/b2500/compact-mqtt/)
are checked separately against their own hashes.

The [strict communications runs](../../verification/b2500/profiles/communications.json)
cover stock and the lab recipe on both detailed profiles. Each ran for
45 simulated seconds under Marsemu `3d01833`. Each received runtime, cell
and electrical reports without extra strict findings. These runs exercise
the shared communications patch. They do not test control delivery or OTA.
