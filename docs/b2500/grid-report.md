# Comparing adaptive power in strict Marsemu

Compare the original HMA-1 V232.2 image with the local MQTT recipe.
For the grid report use no layout flag for adaptive power or quiet startup,
`--detail` for cell diagnostics and `--live` for live grid controls.
Give each run a fresh directory. Keep the report outside
those directories. Set `--target` to the candidate recipe's `grid_import_w`.

```sh
python -m tools.strict_matrix "$B2500_STOCK" lab-stock
python -m tools.strict_matrix lab-bundle/patched.bin lab-local
python -m tools.grid_report lab-stock lab-local --target 30 > grid.json
```

All three commands accept the same optional `--ids` list. The default is
`0 1 2 6 7 8`. Each index selects a reproducible MCU UID, radio configuration
and SRAM seed. The first three profiles share a radio and can share an MQTT
identifier. Compare `identities` with `devices` to see how many distinct
subscriptions were actually tested.

The 90-second scenario starts with a 200 W load and two 300 W PV inputs.
Pairing starts at 35 s. Adaptive mode requests follow at 39 and 43 s.
The load rises to 450 W at 55 s and drops to 250 W at 75 s. Four windows
cover samples 1–35, 36–55, 56–75 and 76–90 respectively. The report includes
changes in the MCU's raw CT status byte so phase detection can be compared
with load steps.

* Positive grid readings mean import. Each negative sample contributes its
  magnitude for one second to the export estimate. Short transients can be
  missed. Peaks and watt-hours are sampled estimates.
* `settled_after_step_s` is the first second after the last load change
  when grid power stays within 15 W of the target through the end, with at
  least five consecutive samples. A null result means insufficient evidence
  of settling. Stock uses a 0 W target. The last ten seconds also have mean
  absolute error and maximum absolute error against each image's own target.
* Deltas subtract stock from candidate. A negative poll delta means fewer
  polls. A negative export delta means less estimated energy sent to the grid.
  Check each identity as well as the summary. Successful analysis alone
  establishes neither performance parity nor protection against export.

The comparison requires the selected rows on both sides, matching hardware
and MQTT identifiers, one emulator revision and one candidate image. It checks
the strict comparison rules, final adaptive CT002 readback, ongoing polling,
discovery identifiers, trace completeness and five-second load totals. A
failed validation exits with an error. Preserve both raw directories so
unexpected findings can be investigated.
