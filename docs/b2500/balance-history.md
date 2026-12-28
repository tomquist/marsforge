# Cell balancing over time in the simulation console

Run an [image with balance forecasts](balance-forecast.md) in strict Marsemu with an uneven
14-cell pack. The simulated main pack starts at 95% charge, except cell 4 at
100%. Set `--period` to the recipe's `mqtt_publish_interval_s` (default 10).

```sh
python -m b2500.console lab-quiet/patched.bin --strict --uneven-pack --period 10
```

At the prompt, enter `step 45 400 300 300`, then `balance`. The console
compares the firmware's estimate with the chip model at each autonomous
cell publication. For example, mask 8 selects cell 4. A zero host mask
in `plant` is possible even while the simulated chip balances automatically.
Use `history` for timestamped reports and `status` for chip findings.

## Reading the report

- `window_s` runs from the first to last retained report. The console keeps
  at most 144 samples from this device in memory. It discards earlier samples
  if time runs backwards. No time after the last sample counts toward dwell.
- `estimated_eligible_s` counts intervals between adjacent reports where the
  same cell was eligible at both ends. The cell may have changed state
  between samples. These estimates cannot measure physical bleed time,
  current or energy.
- `unknown_s` counts intervals where a cell changed state, its voltage was
  exactly the automatic threshold at either end, or the model disagreed for
  that cell. Invalid or missing forecasts, mode or threshold changes and
  gaps over 1.5 report periods make the interval unknown for all cells.
  Remaining time corresponds to matching inactive endpoints.
- `model_mismatches` counts reports with a different mask, including possible
  threshold rounding. Check `model_comparisons` for how many forecasts could
  be checked. Prior firmware without estimates yields no comparisons.
- With detailed cell reports, `thermal_interlock` means the latest fresh
  sample has nonzero temperature flags. `estimated_thermal_block_s` counts
  intervals with an interlock at both ends, excluding gaps and changes in
  balancing mode or threshold. It is null without detailed reports. Check
  `thermal_reports` for coverage.
- `stale` clears the current estimate after 1.5 periods. `latest_model` and
  `latest_spread_mv` describe the last sample, which can be old.
  `persistent_spread` requires at least three consecutive recent reports
  with the firmware's spread warning active and no long gap. A single high
  reading can be a short load transient. Neither warning diagnoses damage.

The command sends no requests, changes no settings and never drives the
balance switches. The optional test runs a 65-second uneven-pack simulation
with seed 5 and a fixed MCU identity. Use a 10-second recipe for this test.

```sh
B2500_BALANCE_IMAGE=lab-quiet/patched.bin python -m unittest tests.b2500.test_balance_history
```

The strict test on the quiet startup image `aa5579926319af95159eaa617fca8782d8f8907bcf8bb8e8c64ccf131037673a`
with Marsemu `0e5ccfb` received three forecasts in 65 seconds. All three
matched the model's cell 4 mask. The reports spanned 24.16 seconds, all
estimated eligible for cell 4. The last spread was 287 mV and the persistent
warning appeared. This older image has no thermal detail. Synthetic cell diagnostics
frames test the separate thermal warning and gap handling.
