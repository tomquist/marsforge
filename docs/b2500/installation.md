# External programmer preparation

**Hardware path untested.** The verified installation target is Marsemu.
This export is for a qualified bench technician with a matching N32G452
programmer and independent recovery capability. It does not communicate
with a probe. There is no validated field installation or OTA procedure.
Never upload a raw .bin or .hex file through the vendor app.

A battery can deliver hazardous current even when the front panel is off.
Follow the manufacturer's isolation and service procedures. Do not work on
an energized battery. Use an isolated controller on a bench. Stop if the
target, power arrangement, flash geometry, permitted read access or recovery
procedure is uncertain. Do not unlock a protected target or mass erase it.

1. Independently confirm HMA-1 V230 or V232, 256 KiB internal flash starting at
   0x08000000 and 2048-byte erase pages. The exporter assumes Marsemu's
   N32G45x geometry. Confirm the actual part against its documentation.
2. With the target halted, use the programmer's supported read function to
   save two independent raw dumps of the entire flash. Compare them and
   preserve an offline copy. Back up any separate configuration storage
   according to the service procedure. The stock file in the bundle alone
   cannot replace a device backup.
3. Build and verify the recipe in Marsemu first. Export using the unchanged
   256 KiB backup. The first 192 KiB must match stock exactly. If this check
   fails, stop and identify the difference.

```sh
python -m b2500.programmer lab device-backup.bin --export lab/pages
```

4. Review the printed page list and both Intel HEX files. They include
   complete changed pages only, including the application metadata page.
   The final 64 KiB and bootloader are excluded. Use a programmer that
   preserves gaps and erases only explicitly listed pages. Some tools erase
   a contiguous range spanning a sparse file. Confirm the erase plan before
   any write. Keep the CPU halted and stable power throughout programming.
   The install file is `lab/pages/install.hex`. The process is not atomic.
5. Before reset, read all 256 KiB back to a **new** file. Check the entire
   result, including untouched regions.

```sh
python -m b2500.programmer lab device-backup.bin --verify-install after.bin
```

6. For rollback on the same board with unchanged surrounding flash, apply
   `lab/pages/restore.hex` with the same page restrictions, then read the
   full image back again while halted.

```sh
python -m b2500.programmer lab device-backup.bin --verify-restore restored.bin
```

A mismatch requires investigation while halted. The sparse restore file
cannot repair unrelated changes or an accidental mass erase. After a boot,
settings may have changed, so compare those separately before considering
recovery. A byte match proves only the flash content. Verify startup, sensor
readings and protections independently on a suitable test rig before service.
