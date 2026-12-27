# Bundle preflight and recovery rehearsal

Run these checks offline before reviewing any physical installation.
**The result always says `physical_install: blocked`.** There is no
connection to a probe, battery or server. A zero exit code means that the
requested checks on local files passed. It gives no approval to flash a
controller. Preflight is a separate command and cannot enforce the behavior
of other tools.

## Check the exact bundle

```sh
python -m b2500.preflight bundle
python -m b2500.preflight --archive "$B2500_ARCHIVE"
```

The first command requires the workshop's stock, patched and manifest files.
The second command regenerates the portable recipe for every application in
the [catalog](../../devices/b2500/catalog.json) using the first listed filename for each
fingerprint. It works in temporary private directories. The
[static review](../../verification/b2500/v4/preflight-catalog.json) covered 96 distinct
applications and explicitly excluded three migration tools. No boot,
transfer or power-loss test is implied by these checks.

The reviewer reproduces the build and compares the entire image and
manifest. It checks the stock fingerprint, application stack and reset
vectors, the first 256 bytes of the vector area, declared patch extents,
image size and actual changed page offsets. For images with a loader it
also checks the loader fingerprint, length, complemented byte sum and
preservation of the rest of the metadata. Early single images have no
known container checksum. If `active.bin` exists it must equal stock or
the candidate. Use a private, trusted directory with inputs that remain
unchanged throughout review.

## Interpret risk

The highest review category present determines the recipe classification.
The categories describe requested options and remain conservative even if
an option happens to equal the factory value. Unknown options fail closed.
Even a simple change may affect timing or battery behavior.

| Category | Options | Additional review |
|---|---|---|
| literal | BLE advertising interval, MQTT keepalive, duplicate diagnostic key | Timing, parsing and existing consumers |
| communications | Topic root, HTTP domain, timeout and private clock | Endpoint ownership, privacy, compatibility and reconnection |
| native_code | MQTT host or port, heatsink ADC | Executable changes, memory, stack, timing and network behavior |
| emulator_only | AFE balance status | Hardware timing and bus safety remain unresolved. Programmer file checks are refused. |

The portable option set is available across all 96 application builds.
Programmer file review is narrower. It supports the two exact HMA-1
V230 and V232 stock fingerprints without the experimental balance patch.
The [combined profile](../../verification/b2500/v4/preflight-observatory.json) illustrates
the restriction.

## Rehearse on synthetic input

Use the Python environment with [Marsemu](https://github.com/tomquist/marsemu)
installed. Substitute your exact V230 and V232 distributions and unused
output directories.

```sh
python -m b2500 build "$B2500_V230" recipes/b2500/lab.json review230
python -m b2500 build "$B2500_STOCK" recipes/b2500/extended.json review232
python -m b2500.preflight review230 --marsemu
python -m b2500.preflight review232 --marsemu
```

Each run starts two fresh emulators with the same synthetic identity and
captures both flash images after 5 ms. It creates temporary sparse Intel
HEX artifacts, decodes them independently and checks all changed pages.
The rehearsal applies the records in memory. After each simulated page
erase and each 16-byte record in both directions it overlays the complete
restore pages on a copy and compares every byte with the initial backup.

| Marsemu c6917e9 fixture | Changed pages | File boundaries checked |
|---|---:|---:|
| [V230 lab](../../verification/b2500/v4/preflight-v230.json) | 9 | 2,322 |
| [V232 extended](../../verification/b2500/v4/preflight-v232.json) | 11 | 2,838 |

These counts describe coverage of the file contents. The modeled restore
assumes a functioning external programmer capable of replacing each
specified page. No MCU runs while pages are overlaid. The check cannot
establish hardware erase granularity, behavior during an interrupted erase,
flash endurance, bootability, device accessibility after damage or OTA
recovery. See the [loader experiments](ota.md) separately.

## Check existing backup files

See the [bench prerequisites](installation.md) first. Only use existing
authorized, independent readbacks from the same isolated controller. Keep
the files and reports private. Never pass a vendor distribution as a full
backup. An export directory must contain the workshop's `install.hex`
and `restore.hex`.

```sh
python -m b2500.preflight bundle --backups first.bin second.bin
python -m b2500.preflight bundle --backups first.bin second.bin \
  --pages bundle/pages --require-rehearsal
python -m b2500.preflight bundle --backups first.bin second.bin \
  --pages bundle/pages --require-rehearsal --installed after.bin --restored restored.bin
```

The first command generates both HEX files in memory. Use the second to
check actual exports. The optional final checks compare full halted
readbacks taken before application execution. Missing optional readbacks
appear as null. The synthetic mode cannot satisfy `--require-rehearsal`.

Checks require two distinct 256 KiB files with identical bytes and an
exact stock prefix. The V230/V232 recovery state word must be zero or
erased. Unrecognized or pending states block review. Both HEX files must
match the canonical export, cover only the exact changed pages and
preserve the loader and final 64 KiB. Duplicate, truncated, out-of-range,
misordered or corrupted records fail. A copied file can match another
file perfectly. Files alone cannot prove independent acquisition, correct
board identity, separate calibration backups, a working physical recovery
path, trusted firmware origin, or electrical safety.

If a check fails, investigate the discrepancy. Do not edit the manifest,
substitute backup data or clear update state to make the check pass.
