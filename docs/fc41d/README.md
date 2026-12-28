# FC41D updates over Bluetooth

**Experimental.** Firmware bytes travel over Bluetooth, with no HTTP server
or firmware URL. The FC41D sends phone writes to its UART. A relay on the
other end of that UART has to turn them into `AT+QFOTA` transactions. The
stock B2500 controller has no such relay. Choose the native MCU relay below or the
[separate UART adapter](#isolated-radio-simulation) for an isolated module.
Neither option installs the initial MCU patch over Bluetooth.

## On-demand updates on B2500 V230.7 and V232.2

This opt-in build normally runs the stock controller. A BLE request switches
the FC41D into the maintenance service for one transfer. The controller cycles
the radio alone, then restarts its normal radio task automatically. No MCU
reflash is required to exit. You still need a separate way to install the
initial MCU image and recover either processor. Use an isolated bench with
a stable power supply and no load. Physical installation remains unverified.

Build from an exact stock MCU file with GNU Arm Embedded GCC, objcopy and
nm on PATH. This is a standalone profile. It does not stack on top of a
Marsforge discovery or adaptive-power image. The patch keeps the normal
BLE service, clock and MQTT routines. **Periodic vendor HTTP telemetry
uploads are disabled even in normal mode.** Their code space and the space
saved by lossless packing of stock text tables hold the relay. The
on-demand profile uses 2 KiB of SRAM above the stock initial stack.

### Build and test

Generate a different private activation file per device. The example uses
the [community archive](https://github.com/sphings79/marstek-firmware-archiv)
HMA-1 radio 202512040635 as the starting version and 202409090159 as the
target. See [downgrade considerations](#testing-a-downgrade-in-marsemu).
Use an unprovisioned radio. The tests run offline and do not establish
reliability during concurrent Wi-Fi association.

```sh
python -m marsforge fc41d activation-key device.mfkey
python -m marsforge fc41d build-mcu stock.bin 202409090159.rbl integrated.bin \
  --starting-radio 202512040635 --activation-file device.mfkey
python -m marsforge fc41d simulate-mcu integrated.bin 202512040635.rbl 202409090159.rbl \
  --activation-file device.mfkey
```

The simulator reads the controller's device information, requests maintenance
on FF01, reconnects to the maintenance service, and verifies the installed
application. It then waits for the original BLE name and requests device
information again. Both processors run their firmware. Marsemu enforces
strict mode on the B2500 MCU. No host code writes to the MCU UART.

### Sending on an isolated bench

With the integrated controller already installed, supply the normal
`HM_B2500_…` address, the same activation file and the exact target RBL.

```sh
python -m pip install bleak
python -m marsforge fc41d send-mcu ADDRESS 202409090159.rbl --activation-file device.mfkey
```

The sender writes an activation request to FF01 and reconnects only when
the same address advertises `MF_B2500`. After the final staging acknowledgement
it watches for normal advertising. This requires a stable Bluetooth identifier.
Confirm the installed radio version independently. Returning to normal
advertising alone does not establish successful installation.

The activation file holds 16 random bytes. The trigger is `MF!:` followed
by 32 uppercase hexadecimal characters, with at most two seconds between
bytes. It is embedded in the MCU binary and sent in clear over the existing
radio UART. This is a replayable activation code. Anyone who obtains it
can interrupt service. Keep the key and patched image private. The MCU
independently checks the starting AT version and the pinned image chain.
Changing the authorized target requires a new MCU build.

The stock radio task pauses during maintenance. The watchdog and protection
loops continue running. The MCU waits five seconds with radio power off
before startup. A bad block, unexpected version or 45-second phase timeout
ends the session. A disconnect can leave the MCU waiting until timeout.
After completion or failure the MCU allows ten seconds for the radio before
cycling its power and re-entering stock startup. Do not remove power or
blindly repeat a transfer. There is no resume or automatic radio rollback.
Normal BLE and remote meter communication are unavailable during this window.

To repeat the recovery checks with the 2024 starting radio and the
202512040647 target, set the two MCU paths and both radio paths.

```sh
export B2500_V230=stock-v230.bin B2500_STOCK=stock-v232.bin
export FC41D_STOCK=202409090159.rbl FC41D_TARGET=202512040647.rbl
FC41D_RECOVERY=1 python -m unittest -v tests.fc41d.test_maintenance
```

### On-demand verification

The [four full strict-mode reports](../../verification/fc41d/on-demand.json)
cover the revised integrated builds at `6f6ef56`. They use Marsemu
`3d018331450172459a3811da10e9a695edf0781b`, a fixed emulator-only
activation fixture and 396-byte BLE writes. Each radio application matched
the intended bytes. Both device-info requests returned 92 bytes on every
run. No unexpected MCU resets, battery protection trips, AFE CRC errors
or strict errors occurred during the transfers. The radio restarts alone.
Each upgrade sent 682,928 bytes in 1,779 BLE writes and received 445 block
acknowledgements. Each downgrade sent 679,696 bytes in 1,771 writes and
received 443 acknowledgements. All four runs reported only DAC and ADC
clock notes, with no UART loss. The reported MCU hashes match the
normal-operation comparisons below in both directions.

| MCU | Radio change | Time from staging to normal BLE |
| --- | --- | ---: |
| V230.7 | 202409090159 to 202512040647 | 19.80 s |
| V230.7 | 202512040635 to 202409090159 | 20.40 s |
| V232.2 | 202409090159 to 202512040647 | 20.12 s |
| V232.2 | 202512040635 to 202409090159 | 20.68 s |

The final response can contain both OK and `+QFOTASTA:reboot` between
foreground calls. The on-demand relay recognizes that sequence. The
simulator rejects recovery later than 40 seconds after staging, so a
45-second phase timeout cannot pass the success test. Both MCUs also
passed rejection of a wrong activation code, corrupt frame recovery,
re-entry and automatic return after a partial block and BLE disconnect.

### Normal operation comparison

**Review required before hardware testing.** The [original V230.7](../../verification/fc41d/normal-230.json) and
[V232.2](../../verification/fc41d/normal-232.json) comparisons at `2977fe3`
showed a 0.58 s shift on PB14. The MQTT disconnect triggered radio setup.
At 44.33 s, stock V230.7 and the original integrated V232.2 sent
`AT+QBLEGATTSSRV` on the same scheduler pass as a charge accounting save.
Internal flash programming stalled UART reception. Losing the response
forced a retry. The other two images avoided that collision. This changed
when the controller handled MQTT requests after reconnecting and shifted
later output-enable edges.

The new builds coordinate accounting with the radio task. A pending
charge save gets priority over issuing a fresh command. An accounting
caller that yields keeps its original state and retries on a later pass.
V230.7 also reserves one second of radio setup time after the first idle
charge save during registration. This preserves the reconnect cadence
without losing a response. The wait only affects foreground radio work.
The patch does not change PB14, protection thresholds or control loops.

When V230.7 queues both discharge and output saves during a command
such as `AT+QSTAST`, the radio task reserves one 500 ms retry interval
from the start of the command. UART receive interrupts stay active.
Both versions defer the three accounting writes during the first 100 ms
of an outstanding AT command. Unrelated settings writes are unchanged.

Strict Marsemu `3d018331450172459a3811da10e9a695edf0781b` ran each stock
and integrated controller for 70 seconds with maintenance inactive and
the offline radio model. The scenario includes PV and load changes,
inverter loss, MQTT disconnect, AFE communication faults, an open
thermistor, cell overvoltage and a heatsink sensor fault.

| MCU and report | Peak PB14 shift | UART bytes lost, stock | UART bytes lost, integrated | MQTT resubscription, both |
| --- | ---: | ---: | ---: | ---: |
| [V230.7](../../verification/fc41d/timing-230.json) | 1.674 ms | 7 | 0 | 53.56 s |
| [V232.2](../../verification/fc41d/timing-232.json) | 0.134 ms | 0 | 0 | 52.14 s |

All 15 PB14 edges matched in order within the original 100 ms limit.
Both candidates matched the stock protection trips and release times,
changed the same flash pages, answered all six telemetry requests and
completed all 7,000 plant ticks. V230.7 passed. **V232.2 remains in
review** because its stock run recorded 6,999 ticks, with the first
timing discrepancy at 58.2 s. The integrated V232.2 had no flagged
differences of its own. These comparisons cover the emulator fixture,
not all hardware, device IDs or traffic patterns.

The same scenario with builds pinned for 202512040635 to 202409090159
also showed zero UART loss. Peak PB14 shifts were
[1.500 ms on V230.7](../../verification/fc41d/downgrade-timing-230.json)
and [0.133 ms on V232.2](../../verification/fc41d/downgrade-timing-232.json).
The V230.7 downgrade build also recorded 6,999 ticks, flagged at 56.5 s.
These comparisons exercise normal operation. Both revised 2024-to-2025
builds separately passed
the dual-processor recovery test with a wrong key, corrupt frame,
second activation and disconnect during a partial frame.

To investigate the tick warnings we repeated both affected images and
read `plant.m.clock.cycles` at each `_read_refs` call. Relative to the
expected 1,440,000 cycles per tick, each trace accumulated two cycles
of delay (13.9 ns at 144 MHz). The V230.7 downgrade gained one cycle
each at ticks 5,640 and 5,740. Stock V232.2 gained one each at ticks
5,814 and 5,816. Marsemu schedules each tick from the last callback,
placing tick 7,000 just beyond the 70 s cutoff. Both repeats produced
identical records to the first runs. The reports retain the warnings.

With the MCU paths above and `FC41D_TARGET` pointing to 202512040647,
run `FC41D_TIMING=1 python -m unittest -v tests.fc41d.test_timing`
to rebuild using the fixed test key (bytes 0 through 15) and repeat
the paired checks. Never use this key on hardware.

To repeat the normal-operation comparison for the selected stock and
integrated files, use the repository's differential runner from Python.

```python
from pathlib import Path
from devices.b2500.differential import analyze, exercise, revision

stock = exercise(Path("stock.bin").read_bytes(), strict=True)
candidate = exercise(Path("integrated.bin").read_bytes(), strict=True)
print(analyze(stock, candidate, 70, 100, 50, 0, {}, revision()))
```

## Transparent UART over BLE

On a connected, subscribed FF00 service, the FC41D accepts
`AT+QBLETRANMODE=ff02` with CRLF on its AT UART. FF01 writes already go to
the UART as raw bytes. This command makes the reverse direction transparent
too. UART data goes out as FF02 notifications, including literal AT commands.
A bare `+++` from the UART side returned `OK` and restored AT parsing without
disconnecting BLE. The test left 1.2 seconds of silence on either side of
the escape sequence. It did not establish the minimum guard time.

The bridge exposes the MCU-facing data stream. A phone cannot issue AT
commands to the radio just by sending them to FF01. Do not assume arbitrary
binary data containing the escape sequence, sustained throughput or message
boundaries are preserved. QFOTA needs AT mode, so the updater leaves the
bridge off. Exposing the live UART could disclose sensitive traffic.

The isolated radio probe checked both directions with NUL and 0xff bytes,
ordinary AT traffic and escape handling on the four archive packages.

```sh
FC41D_BRIDGE=202409090159.rbl:202512040635.rbl:202512040647.rbl:202512040649.rbl \
  python -m unittest -v tests.fc41d.test_transparent
```

## Dedicated B2500 maintenance build

Without `--activation-file`, the build is dedicated to maintenance. This
image takes over the radio at every boot. It stays in maintenance mode
after success, timeout or failure. Restore your saved normal MCU image
separately. Do not rely on cloud, normal BLE or MQTT to restore it.
Installing this image on a live battery is unverified. Keep the pack
off load and use an isolated test setup. No physical MCU installer is included.

Use exact HMA-1 V230.7 or V232.2 full stock MCU binaries and an independently
verified plain application OTA RBL. Put GNU Arm Embedded GCC, objcopy and
nm on PATH (tested with GCC 10.3.1). The build creates a new full MCU file
and prints its hashes and flash usage. Keep the original file for recovery.
The default starting radio is FC41DAAR18A04M02_HM.bin_202409090159.
Use `--starting-radio` to select the installed archive version when building
for another supported radio. The MCU checks the exact expected AT version
reply before staging. This check identifies a version string and cannot
authenticate the installed firmware. Keep Wi-Fi unconfigured.

```sh
python -m marsforge fc41d build-mcu stock-mcu.bin target.ota.rbl maintenance.bin
python -m marsforge fc41d simulate-mcu maintenance.bin stock-radio.rbl target.ota.rbl
```

The second command requires [Marsemu](https://github.com/tomquist/marsemu).
It runs the patched Cortex-M4 in strict mode with a battery plant and the
BK7231N radio executing its own firmware. The host writes FF01 and observes
FF02. Only the MCU drives the AT UART. Success requires each acknowledgement,
a byte-for-byte match of the bootloader's installed application, no unexpected
MCU reset, CPU fault, battery protection trip, AFE CRC error or strict error.
The report includes simulator notes. This checks installation through the
modeled bootloader. It cannot establish physical bootloader acceptance,
replacement application startup or compatibility with a specific pack.

On a prepared isolated bench with the maintenance MCU already running,
install Bleak and connect to the advertised `MF_B2500` within 45 seconds.
Use the address for that device and the exact RBL supplied to the builder.

```sh
python -m pip install bleak
python -m marsforge fc41d send-mcu ADDRESS target.ota.rbl --chunk 128
```

Use a chunk no larger than the negotiated ATT MTU minus three. The native
simulator defaults to 396 bytes. The last notification confirms staging only.
Verify the running radio independently. There is no resume or automatic
rollback. After interruption check both processors before restarting.
A fresh maintenance boot can erase staging again. The BLE service does
not authenticate the sender or provide confidentiality. Anyone nearby can
disrupt a transfer. Protect the bench and check the package source separately.

### What changes during the update

In dedicated mode the stock MCU still powers up the module. At its version query the patch
runs a foreground state machine and replaces the USART1 interrupt handler.
This dedicates the radio to the update, suspending normal Bluetooth, Wi-Fi,
meter communication via the radio and remote controls. Battery protection
and the watchdog retain their stock code. Two periodic energy-accounting
saves can remain pending while the MCU receives data. The scheduler can
retry during long outbound writes or when the session ends. A power cut
can lose pending accounting. No additional flash partition is required.
The relay reuses the cloud task slot and less than 2 KiB of radio RAM.

After checking the radio version the MCU configures FF00, initializes
QFOTA staging and starts advertising. Each FF01 frame consists of
`MFQ2`, little-endian 32-bit offset and total length, up to 1,536 RBL
bytes and the next frame's 32-byte SHA-256 digest. The final digest is
all zeroes. The build pins the first frame's digest and image length.
The MCU verifies each complete frame before issuing a write, waits for
the prompt, streams exactly the payload and waits for OK. It then notifies
FF02 with `MFQ2` and the cumulative little-endian 32-bit byte count.
Only the final acknowledged write permits `ota/done`. A bad digest or
45-second phase timeout ends the session. Never retry a write with an
uncertain result.

### Strict simulation results

[Four full installation reports](../../verification/fc41d/native.json)
record the exact hashes and simulator diagnostics from Marsemu
`3d018331450172459a3811da10e9a695edf0781b`. Each test started from
the 202409090159 radio and used 396-byte BLE writes with a shorter
last write in each frame. Times include MCU startup and OTA preparation.

| Target | Bytes | BLE writes | V230.7 | V232.2 |
| --- | ---: | ---: | ---: | ---: |
| 202512040647 | 682,928 | 1,779 | 239.96 s | 240.00 s |
| Local build | 563,152 | 1,467 | 201.60 s | 201.54 s |

All four installed applications matched the target. Each build used 2,344
bytes of the 4,540 or 4,560 available. The six DAC and ADC clock notes in
each report matched the corresponding stock startup probe, including
counts and timestamps. All builds reproduced byte for byte. The separate
fault checks below passed on the vendor target.

### Testing a downgrade in Marsemu

The [community archive](https://github.com/sphings79/marstek-firmware-archiv/tree/2be5a50ffe761af14cbf38d30f2b8ffaef3945cd/firmwares)
lists 202512040635 for HMA-1. The 202409090159 target appears under
HMJ-2 and VNSD-0. The archive has no separate 2024 HMA-1 radio package.

```sh
python -m marsforge fc41d build-mcu stock-mcu.bin 202409090159.rbl maintenance.bin --starting-radio 202512040635
python -m marsforge fc41d simulate-mcu maintenance.bin 202512040635.rbl 202409090159.rbl
```

Other starting options include 202512040647 (Venus) and 202512040649
(HMI-5). The HMI-5 package has a signature wrapper and carries exactly
the same application as 0647. Both reply with 0647. These identifiers
describe the starting package only. The target must still be a plain
application OTA RBL. A simulation cannot determine whether hardware
enforces a signature requirement or a rollback restriction.

[Strict downgrade results](../../verification/fc41d/downgrade.json)
show exact installed application matches for both V230.7 and V232.2
from each of 0635 and 0649. Each transfer used 1,771 BLE writes and
443 acknowledged blocks. The simulations took 238.76 to 240 seconds.
No MCU reset, AFE CRC error, protection trip or strict error occurred.

### Reproduce the fault checks

The opt-in tests replay a block on V230.7 and corrupt a block on V232.2.
Each case then sends the correct second block and checks that the MCU
stays stopped. On both versions another test pauses partway through
a block, sets NTC1 to 85 °C, checks both thermal cutoffs, cools the pack
and tries to finish after the timeout.

```sh
export B2500_V230=stock-v230.bin B2500_STOCK=stock-v232.bin
export FC41D_STOCK=stock-radio.rbl FC41D_TARGET=target.ota.rbl
FC41D_REJECTION=1 python -m unittest -v tests.fc41d.test_native
```

## Isolated radio simulation

Use the [Marsemu](https://github.com/tomquist/marsemu) Python environment.
Supply your own stock radio package and a compatible application OTA package.
No radio firmware is included. The initial radio package used for the tests
was `FC41DAAR18A04M02_HM.bin_202409090159`.

```sh
python -m marsforge fc41d simulate stock.rbl image.ota.rbl
```

Marsemu executes the stock BK7231N application. Its virtual BLE central
sends the image over FF01. The Python relay consumes the simulated UART
bytes. FF02 notifications acknowledge each accepted block. The test only
passes when the emulated bootloader installs the requested application and
its bytes compare equal. This does not test startup of the replacement
firmware or prove that a physical bootloader accepts an image. The B2500
MCU is outside this test.

## Bench procedure

Use only a disconnected development module, on a private bench, with a
known wired recovery path. Do not attach another UART driver to a battery
controller or work inside an energized pack. Use a known compatible image
and verify its source independently. Flashing an incompatible image can
leave the module unreachable. Some builds require vendor-signed updates.
This tool handles plain application OTA RBL files only. It does not convert
or remove signature wrappers. Do not use a raw flash dump, UF2 or MCU image.

1. On the sending computer install `bleak`. Generate the plan from the trusted
   file. Check the printed image digest against your intended build.
   The plan contains only the size and SHA-256 digests, including one per block.

   ```sh
   python -m pip install bleak
   python -m marsforge fc41d prepare image.ota.rbl plan.json
   ```

2. On the relay computer install `pyserial`. Copy the plan and independently
   confirm its printed plan digest. Use the FC41D AT UART at 115200 baud
   on a freshly booted, unprovisioned 202409090159 module. No other client
   may use the serial port. Starting the relay initializes OTA staging.
   It advertises `MF_FC41D` only after initialization.

   ```sh
   python -m pip install pyserial
   python -m marsforge fc41d relay /dev/ttyUSB0 plan.json --approve-plan "$PLAN_SHA256"
   ```

3. After the ready message, connect within 45 seconds. Use the Bluetooth
   identifier for that module. The default 128-byte writes require an ATT
   MTU of at least 131. Use `--chunk 20` on a smaller link. Larger chunks must
   fit the negotiated MTU minus three.

   ```sh
   python -m marsforge fc41d send "$BLE_ADDRESS" image.ota.rbl
   ```

4. Check the relay output and verify the running firmware after reboot.
   A final block acknowledgement confirms staging only. Even `ota/done`
   can return `OK` for an incomplete package that the bootloader rejects.

The transfer is not confidential. The plan pins the exact allowed bytes
but does not authenticate a Bluetooth peer or attest to firmware safety.
Keep other clients away. If a timeout, unexpected UART message, disconnect
or integrity failure occurs, stop. Check the module state before starting
a fresh session. There is no resume or automatic rollback. In particular,
a timeout after submission leaves installation status unknown.

## Bench adapter protocol and observations

* The relay initializes OTA before connecting. In Marsemu the erase took
  about eight seconds and interrupted a pre-existing BLE connection.
* Each frame is `MFQ1`, a little-endian 32-bit offset, a little-endian
  32-bit total length and up to 3,072 bytes. Only the last block can be
  shorter. FF01 writes are concatenated. A verified block causes one
  `AT+QFOTA="ota/write",N`, a wait for `>`, then exactly N raw bytes.
* After `OK` the relay notifies FF02 with `MFQ1` and the cumulative byte
  count. A missing or incorrect acknowledgement ends the session. Blind
  retries could append the same block twice.
* Only the complete approved image can trigger `AT+QFOTA="ota/done"`.
  Keep Wi-Fi unconfigured. A separate trial with concurrent association
  produced `+QFOTASTA:timeout` during a block. There was no automatic retry.

See [simulation results](../../verification/fc41d/) from Marsemu
`3d018331450172459a3811da10e9a695edf0781b`. Both full runs used a
384-byte BLE payload limit. A separate bench-adapter check used two blocks
at 128 bytes per BLE write. Physical BLE and UART hardware remain untested.
