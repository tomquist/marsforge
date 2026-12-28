# B2500 bootloader recovery in Marsemu

`b2500.ota` drives three stock MCU bootloader revisions over Marsemu's simulated BLE
link. It runs offline and works entirely in memory. It does not open a
physical BLE adapter, contact a server, change `active.bin` or send an image
to a battery. It does not update the FC41D Wi-Fi module.

## Run the round trip

Use the Python environment described in the [README](README.md) with
[Marsemu](https://github.com/tomquist/marsemu) installed. Use a fresh output
directory and your own stock HMA-1 V232 file. For other supported 0x7800 applications substitute `recipes/b2500/portable.json`.

```sh
python -m b2500 build "$B2500_STOCK" recipes/b2500/extended.json workshop
python -m b2500.ota workshop > roundtrip.json
```

The bootloader processes thousands of frames, so allow several minutes.
Progress goes to stderr. A nonzero exit means the test did not pass. The
default runs both directions sequentially. `--direction install` stops after
the first leg. `--direction restore` starts with a synthetic post-install
image containing the original header and patched application. Use the
default to prove the complete sequence with the flash actually produced
by the install leg.

Use `--direction interrupted` with a multi-page recipe to simulate a power
cut immediately after the first changed page. This starts a second emulator
with the partial flash and leaves the update record as found. It tries a
complete transfer of the stock application from the beginning. A completed
page boundary is only one possible interruption point. This does not model
a brownout during a flash erase or write.

## What is exercised

1. Reproduce the bundle and check the exact stock fingerprint and bootloader SHA-256.
2. Start a fresh emulated MCU with a **pending recovery** record in its
   configuration area. The fixture models the state after the request to
   update. It does not test how the vendor app initiates that request.
3. Wait for the real bootloader to advertise through Marsemu's FC41D model.
   Transfer the application in order. Check every reply, including the
   acknowledged offset and final success status. There is no automatic
   continuation on a lost or malformed reply.
4. Read each completed 2048-byte page back immediately. Require the firmware
   to restart once, clear the pending flag and reach the application reset
   handler. Verify the complete application again and check that all bytes
   preceding it are unchanged.
5. For the second leg, feed the entire 256 KiB flash readback from step 4
   into a new emulator. Set the pending recovery flag again. Repeat using
   stock and compare the entire distribution region against the original file.
   The rest of flash contains runtime records and is outside this equality
   check.

The simulator runs with eight clock cycles per instruction. Marsemu's
idle-loop optimization sleeps between interrupts in the bootloader's
millisecond delay and event polling loops. An observation hook records
entry to the application. Neither the bootloader nor its validation code
is edited. Run [the separate plant test](verification.md) for MQTT,
sensors and application behavior. This recovery test stops at app entry.

## Image and report

The V232 192 KiB distribution file contains three distinct regions.

| File offset | Size | Purpose |
|---|---:|---|
| `0x0000` | 28 KiB | MCU bootloader |
| `0x7000` | 2 KiB | Distribution header with little-endian application length and complemented byte sum |
| `0x7800` | 162 KiB | Application, transferred as 1,296 blocks forming 81 pages |

The code uses the length and checksum from the target header and packages
the application bytes in memory. The loader programs the application region
and keeps the original on-flash distribution header. A raw dump after the
first leg therefore differs from the patched distribution file at the
checksum field. Use the application digest to check that leg. In the JSON report `flash_sha256` hashes the complete
emulated flash. It should equal the following leg's `input_sha256` before
the fixture is rearmed. `target_file` hashes the complete distribution file.

The simulated transfer does not prove that a vendor client will accept
a custom image, that a particular battery supports this recovery flow,
or that interrupted writes are recoverable. There is no validated physical
OTA procedure here. Do not send these artifacts to hardware.

## Recorded round trip

The [V232 report](../../verification/b2500/ota-v232.json) covers the extended recipe on
Marsemu commit `5f222f3ea135450dfa5b287770ae6f50b5a464d8`. Install and
restore each acknowledged all 1,296 blocks, matched all 81 page readbacks,
returned the final success reply, cleared the pending state and entered the
application at `0x080079ac`. The restored first 192 KiB matched the stock
file byte for byte. The [plant report](../../verification/b2500/v232-extended.json)
exercises the same target distribution file separately.

The [power cut](../../verification/b2500/ota-interruption.json) stopped at block 96, after
page six. The pending value was still 2. A fresh emulator loaded this flash
unchanged and the bootloader accepted all 1,296 stock blocks. This recovery
needs a sender with a known good stock image. There is no automatic A/B swap.

The same interruption procedure restored stock after page three on
[V222.1](../../verification/b2500/ota-interruption-v222.json) and after page six on
[V230](../../verification/b2500/ota-interruption-v230.json) and
[HMJ-2 V118](../../verification/b2500/ota-interruption-hmj-v118.json). Each retained
pending state 2. Tests compare the recovered application digest, block
and page counts to the corresponding uninterrupted restore.

Other BLE round trips cover [V230](../../verification/b2500/ota-v230.json) with 81 pages,
[V222.1](../../verification/b2500/ota-v222.json) with 59 and [HMJ-2 V118](../../verification/b2500/ota-hmj-v118.json)
with 65. All page counts are per direction. These were the four v3.1 examples.
The [portable qualification campaign](qualification.md) extends portable transfers to all 25 builds.

## Earlier staged loader

For a 0x2800 application use a fresh bundle made with the portable recipe.

```sh
python -m b2500.staged bundle
```

Marsemu starts with the completed application download at 0x1e000 and
a pending record at 0x2000. The bootloader copies the application,
updates the header, resets and enters the new image. The test repeats
from the actual resulting flash with a staged stock application.
Both legs require identical loader bytes, the first 20 header bytes,
the full target application and a reset before entry. The rest of the
header page can differ, so `distribution_match` may be false. Staging
and configuration areas are outside the restoration check. This fixture
does not exercise the network download, power loss or a physical device.

[All 67 staged reports](../../verification/b2500/staged.jsonl) passed the application
comparison in both directions. All 67 had a different distribution
readback. In a separate V119 replay the 2,020 differing bytes were
confined to 0x201c through 0x27ff on the header page. Do not treat this
as a full device backup or restoration of user settings.
