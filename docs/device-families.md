# Adding a device family

Use a short lowercase family identifier. Run all commands from the repository root. Start with a read-only identification command and a known image fingerprint.

| Directory | Responsibility |
|---|---|
| `core/` | Hashing, JSON parsing, bundle storage, reproducibility checks and atomic emulator activation |
| `patches/` | Shared fixed-length edits with preimage and overlap checks |
| `devices/<family>/` | Image catalog, layout, checksum, supported options, MCU routines, bootloaders and emulator adapters |
| `recipes/<family>/` | Example settings targeting that family's supported builds |
| `verification/` | Shared record checks and per-family simulation evidence |
| `tools/` | Cross-family commands |
| `tests/<family>/` | Device regression tests and synthetic fixtures |
| `docs/<family>/` | Setup, supported versions, recovery and known limitations |

1. Implement `devices/<family>/__main__.py` with `main(argv=None, *, prog=None)`. The dispatcher forwards the remaining arguments and a display name for argparse. Keep optional emulator imports local to commands that need them.
2. Keep device addresses, reserved regions and integrity checks inside the family. For fixed-size changes, call `patches.apply_edits(image, changes, start)` with triples of offset, original bytes and replacement bytes. Verify all regions and apply the family's checksum rules.
3. Supply a deterministic `build(stock, options)` returning image bytes and a JSON-compatible manifest containing the options. Pass that function to `core.bundles.check` and `core.bundles.activate`. Activation writes only the local active image.
4. Implement a runnable `devices.<family>.qualification` module that checks the recorded evidence by default and accepts `--archive PATH` for local verification. Return a failure status on audit errors. Document the distinction between incomplete coverage and a failed check.
5. Register the module path in [devices.FAMILIES](../devices/__init__.py). Test unknown fingerprints, preimage mismatches, reproducibility and restoration. Keep hardware claims limited to what was measured.

The B2500 [builder](../devices/b2500/build.py) and [qualification audit](../devices/b2500/qualification.py) show how the first family uses these interfaces. Its loader offsets and battery behavior apply only to the identified devices.
