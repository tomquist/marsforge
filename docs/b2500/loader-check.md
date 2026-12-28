# Checking the installed B2500 loader

The [current combined build](integrated.md) keeps its own code and data.
This optional diagnostic is particularly relevant to earlier Marsforge
builds that called fixed addresses in the resident loader, including
`bf2ba87`. A normal MCU update replaces only the application. The
loader bundled with a downloaded firmware file therefore cannot tell you
which loader is installed. This check is read-only and never initiates
an update. The combined profile remains emulator-only.

## BLE version screen

Supply the original stock file used to build the **intended** image and
the Bluetooth address or platform identifier of the battery. The stock
application must already be advertising. Install the optional Python
package `bleak` on a computer with Bluetooth.

```sh
python -m marsforge b2500 loader-check "$STOCK" --ble "$ADDRESS"
```

This subscribes to FF02 on service FF00 and sends only the device-info
request `73 06 23 04 01 53` to FF01. The response includes the application
version and a one-byte loader version rendered as decimal. The tool checks
the frame length, XOR checksum and model, and omits the serial and MAC
from its report. It expects one complete notification. A timeout, truncated
reply or unsupported model is inconclusive.

* Exit 1 means the reported version disagrees with the target.
* Exit 3 means the version agrees but the loader remains unverified.
* Exit 2 means the check failed or the input was invalid.

**No BLE result authorizes flashing.** The stock device-info query does
not include a digest. I found no documented stock BLE command to retrieve
one. The normal application copies the version from the update record at
flash address `0x0803b82a`, so this is metadata. The XOR checksum only
checks the frame.

## Exact offline comparison

If you already have a trusted readback from the same unit, supply exactly
28,672 bytes starting at `0x08000000`. Do not substitute bytes from a
download or use a procedure that unlocks or erases flash.

```sh
python -m marsforge b2500 loader-check "$STOCK" --readback loader.bin
```

Exit 0 means every supplied byte matches the expected loader. Exit 1
means a mismatch. The tool cannot establish the origin of the file or
certify hardware safety.

## Strict Marsemu results

With Marsemu `3d018331450172459a3811da10e9a695edf0781b` and the stock
2025 FC41D, we queried the two **stock** applications with their own and
each other's resident loader and header. This version survey used only stock applications.
See the integrated profile for independent cross-loader tests. The captured replies are regression fixtures
in [test_loader_check.py](../../tests/b2500/test_loader_check.py).

| Stock application | Loader from V230.7 | Loader from V232.2 |
| --- | ---: | ---: |
| V230.7 | 107 | 108 |
| V232.2 | 107 | 108 |

With the modeled radio, the V222.1 distribution also reported 107 after a
reset, with application field 223.1. The loader remained byte-identical.
The three loaders independently answered the same query in simulated
recovery mode with versions 107, 107 and 108 respectively.

| Distribution | Loader SHA-256 prefix | Formatter offset | Model table offset |
| --- | --- | --- | --- |
| V222.1 | `9e16b03780` | `0x29a8` | `0x3460` |
| V230.7 | `0a8bbcb23f` | `0x2948` | `0x3410` |
| V232.2 | `1dfd738e29` | `0x2c0c` | `0x3704` |

The offsets for V222.1 identify matching prefixes, not a supported target.
No collision was observed for 108 in this sample. That does not prove
uniqueness. An application with a diagnostic command could compute and
return a digest over BLE, but installing it would itself require a first
update. It cannot verify an untouched battery before that first update.
