# MCU qualification

**Hardware release blocked.** These tests use emulated B2500 controllers and
local files. They cannot establish electrical safety, physical flash behavior,
recovery access, radio compatibility, or safe operation of a connected battery.
There is no physical flashing command. The radio firmware remains separate.

Open the [version explorer](../../verification/b2500/v4/index.html) locally and enter the stock
SHA-256. Match the exact build, recipe, board and loader before interpreting a
result. The [space report](space.md) measures the MCU image for each recipe.

## What was exercised

The [portable recipe](../../recipes/b2500/portable.json) changes the MCU's existing MQTT
keepalive and BLE advertising literals. It uses no extra flash. The archive has
139 paths, 96 unique applications and three excluded migration programs.
Version-specific native routines have their own results and size budgets.

| Applications | Procedure | Limit |
|---:|---|---|
| 25 | [BLE loader](../../verification/b2500/v4/ble.jsonl) receives the patched application, then stock from the resulting state. Check block acknowledgements, page contents, pending flag and reset. | Emulated stock radio with a prepared pending update. No live BLE delivery. |
| 67 | [Staged loader](../../verification/b2500/v4/staged.jsonl) copies a completed download, resets and starts the target. Repeat for stock. | Starts after download. Header padding, staging and settings can differ from factory flash. |
| 4 | [File activation and restoration](../../verification/b2500/v4/single.jsonl) with fresh emulator instances. | No verified OTA loader. |

All 96 early boot comparisons passed. The 92 loader round trips covered
10,426 application pages and 10,610 boundary observations, including
the starting states. The 368 additional cold boots comprise 100 BLE
handshakes and 268 staged restarts. The BLE runs verified 48,896
acknowledged blocks of 128 bytes across both directions.

For each loader transfer, record the full flash hash before copying and after
each completed application page, including staged padding. Identical states
share a cold boot trial. The [BLE recovery probes](../../verification/b2500/v4/cold.jsonl)
independently reconstruct each interrupted state, cold boot without rearming
the pending flag, and require a recovery handshake and stock header ACK.
The audit matches these states to the live transfers by full flash hash.
A probe stops before retransmitting the application. The uninterrupted
round trips cover complete transfers separately. Staged trials restart the
copy from each distinct additional state and compare the resulting flash
with uninterrupted completion. This covers page boundaries for this recipe.
It does not cover every instruction, voltage transient or interrupted write.

## Where the tests found risk

* [V119 metadata](../../verification/b2500/v4/write-legacy.json) deserves special attention.
  On both install and rollback, the loader recovered the target after
  erasure and partial programming at 0x3000. Interrupting the header erase
  or write at 0x2000 produced a different result. All four cold boots had
  correct application bytes, mismatched metadata and no application entry
  in [3 seconds](../../verification/b2500/v4/write-legacy-short.json) or 30 seconds. All
  ended at PC 0x08000674 in the loader without a CPU fault. This is a
  recovery gap in simulation. Permanent hardware failure is unproven.
* [V232 application cuts](../../verification/b2500/v4/write-ble.json) reached the recovery
  handshake after erasing or partially writing the first changed page.
* [Paired fault runs](differential.md) on V230 and V232 need review. The
  model showed current at certain trip edges on both stock and patched runs.
  V230 also had different network command counts. The longer model soak
  tests plant persistence separately from MCU execution.
* [Passthrough](experiments.md) needs independent power measurement.
  Acknowledgement alone did not establish that export stopped. Balancing
  telemetry does not establish safe control of cell balancing.

## Additional evidence

* [Early boot](../../verification/b2500/v4/paired.jsonl) compares all 96 pairs at 2 ms intervals
  for 10 ms. Checks include PC, cycles, resets, interrupts, six GPIO outputs,
  faults, RAM and changed flash pages. A copied legacy header checksum is
  normalized only when the header matches the image and both magic words.
  This window can cover just the loader.
* [File corruption tests](../../verification/b2500/v4/negative.json) rejected 1,044 bad
  inputs while preserving the active file. [Preflight](preflight.md)
  evaluates recovery files and image identity without writing hardware.
* [Trace comparison and fault injection](trace.md) cover model behavior and
  replay. The included reference is simulated. Real synchronized hardware
  traces and a verified independent recovery path remain outstanding.

## Reproduce

Use the workshop root, a clean Python environment with the dependencies
in [the setup guide](README.md), and a local archive with the catalog paths.
Use a clean checkout of Marsemu at the tested upstream commit.

```sh
git clone https://github.com/tomquist/marsemu.git ../marsemu-portable
git -C ../marsemu-portable checkout --detach c6917e9c7df6e7b0d642bda9de7eaca9751c7291
python -m pip install -e ../marsemu-portable
python -m b2500.qualification --archive "$B2500_ARCHIVE" --html checked.html
python -m b2500.sweep "$B2500_ARCHIVE" fresh-output --jobs 4
```

The first Python module audits the included evidence and rebuilds target
hashes. Omit the archive flag to check records alone. The sweep runs the
portable campaign and produces fresh-output/index.html. Use --resume on the
same directory only with unchanged code and inputs. Optional reports for
advanced recipes, fault injection and mid-write tests run independently.

```sh
python -m b2500 build "$HMA_V119" recipes/b2500/portable.json case119
python -m b2500.writecuts case119 > legacy-cuts.json
python -m b2500 build "$B2500_STOCK" recipes/b2500/extended.json case232
python -m b2500.writecuts case232 > ble-cuts.json
python -m unittest discover
```

Here HMA_V119 and B2500_STOCK point to stock HMA V119 and HMA V232.2
files respectively. Keep locally generated bundles and backup files private.
