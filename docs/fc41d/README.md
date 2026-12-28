# FC41D updates over Bluetooth

**Bench experiment.** Firmware bytes travel over Bluetooth, with no HTTP server
or firmware URL. The FC41D sends phone writes to its UART. A relay on the
other end of that UART has to turn them into `AT+QFOTA` transactions. The
stock B2500 controller has no such relay. This implementation supplies a
Python relay for an isolated module and a Marsemu simulation. It does not
enable wireless installation on an unopened stock battery.

## Try it without hardware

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

## Wire protocol and observations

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
