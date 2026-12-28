# FC41D updates over Bluetooth

**Experimental.** Firmware bytes travel over Bluetooth, with no HTTP server
or firmware URL. The FC41D sends phone writes to its UART. A relay on the
other end of that UART has to turn them into `AT+QFOTA` transactions. The
stock B2500 controller has no such relay. Choose the native MCU relay below or the
[separate UART adapter](#isolated-radio-simulation) for an isolated module.
Neither option installs the initial MCU patch over Bluetooth.

## Native B2500 maintenance build

**Have an independent recovery path for both processors.** The maintenance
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

The stock MCU still powers up the module. At its version query the patch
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
