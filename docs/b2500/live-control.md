# Live grid controls

Use [live-control.json](../../recipes/b2500/live-control.json) for **HMA-1
V232.2 in Marsemu**. The MCU publishes 51 sensors and seven controls through
Home Assistant MQTT discovery. The two new number entities change how much
power the battery tries to leave for the grid. They work without rebuilding
the image or running a translator.

| Home Assistant entity | Range | Default | Example MQTT payload |
| --- | ---: | ---: | --- |
| Set import target | 0–100 W | 30 W | `cd=90,i=65` |
| Set import deadband | 0–15 W | 0 W | `cd=90,d=4` |

With those example settings, a 68 W import is close enough to 65 W for
the controller to skip increasing output. A reading below target still
allows an immediate downward correction. The settings apply to single-unit
adaptive operation. Stock phase checks, split control and battery protections
keep their existing logic. **Export is still possible**, especially during
phase checks and sudden load changes. Keep independent export protection.

## Connect and confirm

1. Set up the broker and LAN clock as described in [discovery](discovery.md).
   Use a private broker with publish permissions limited to trusted clients.
   The MCU adds no command authentication. Never retain commands.
2. Select adaptive mode with a supported meter. Set one number at a time
   and wait for its reported value before assuming the change took effect.
3. For direct MQTT, publish to `marsforge/HMA-1/App/<id>/ctrl`. Use the device
   ID from discovery. Send decimal integers without signs, spaces, leading
   zeros or trailing characters.
4. Check `mf/<id>/1`. Array index 85 identifies telemetry format 6. Indices
   86 and 87 contain the active target and deadband. They report settings,
   not measured grid flow.

The MCU stores both values in one aligned RAM word with a marker and a
complement check. Missing or invalid state selects the recipe defaults.
Treat changes as temporary and verify the readings after reconnect or reboot.
The ramp limit stays in the [recipe](regulation.md). Before switching to a
profile without these numbers, remove the retained discovery configurations
for IDs 56 and 57 on the broker.

This profile includes [cell diagnostics](cell-diagnostics.md) and the existing
[passthrough controls](controls.md). The balancing forecast remains read-only.
It removes the vendor telemetry upload task call to [reuse flash](reclaim.md).
The clock responder is still required. The image occupies 196,608 bytes and
uses 2,073 of 2,594 reclaimed bytes. The remaining 521 bytes are fragmented.

## Command delivery

In the [seven-control trial](../../verification/b2500/live-control/controls.json)
one command per second was too fast for reliable delivery. The 65 W command
sent at 90 seconds never reached the MCU command handler. At 101.36 seconds
the report still showed 30 W. A single retry reached the handler at 107 seconds
and the 113.66-second report confirmed all seven changes. Restoring all seven
settings succeeded on the first attempt. The trace locates the loss before
dispatch. Its cause is still unknown.

Only the test client retries when given `--retry-grid`. Omit that option to
reproduce the failure. In Home Assistant wait for fresh state before sending
another command. After a [disconnect](../../verification/b2500/live-control/reconnect.json)
at 33 seconds the device subscribed again at 49.64 seconds and completed all
58 announcements at 114.2 seconds.

## Reproduce the checks

Use a clean output directory and the original matching MCU image. Run these
commands from the repository root with Marsemu and its native guard installed.

```sh
python -m marsforge b2500 build "$B2500_STOCK" recipes/b2500/live-control.json lab-live
python -m b2500.space --bundle lab-live
python -m b2500.verify "$B2500_STOCK" lab-live/patched.bin --recipe recipes/b2500/live-control.json
python -m tools.live_trial lab-live
python -m tools.verify_controls lab-live --trace --retry-grid
python -m tools.discovery_reconnect lab-live
python -m tools.startup_matrix lab-live
python -m tools.protection_trial lab-live
python -m devices.b2500.balance_forecast lab-live
python -m tools.transfer_recovery lab-live
python -m tools.strict_matrix lab-live/stock.bin lab-stock-grid --ids 0 1 2 6 7 8 --workers 2
python -m tools.strict_matrix lab-live/patched.bin lab-live-grid --ids 0 1 2 6 7 8 --workers 2
python -m tools.grid_report lab-stock-grid lab-live-grid --live
```

The [recorded runs](../../verification/b2500/live-control/) use Marsemu
`3d018331450172459a3811da10e9a695edf0781b`. The comparison reuses
[stock traces](../../verification/b2500/v52/stock/) from the same revision.
Run `python -m unittest tests.b2500.test_control_evidence` to check the records
without a stock binary. The [Home Assistant replay](../../tools/verify_ha_discovery.py)
uses the saved broker capture and a separate local broker.

## What was measured

In the [live trial](../../verification/b2500/live-control/live.json), a
400 W household load and two 300 W PV inputs produced a 67.3 W grid reading
after the target changed to 65 W with a 4 W deadband. Four invalid commands
left the settings unchanged. Restoring 30 W and zero deadband produced a
final 29.3 W reading. Home Assistant Core 2024.12.5 generated both sets of
commands during replay and all 51 sensors expired when reports stopped.

The startup matrix compared 100 MCU and radio identities for 0.30 seconds
each. It checked application entry, protection state, switch state, balancing
and strict diagnostics before MQTT connected. A separate 85-second boot
comparison completed all 58 announcements without additional strict findings.
In the [uneven-pack test](../../verification/b2500/live-control/thermal.json)
an 85 °C input stopped balancing and opened both power paths at 22 seconds.
Stock and the live profile both returned to balancing cell 4 at 41 seconds.

[Injected faults](../../verification/b2500/live-control/protection.json)
included cell overvoltage, cell undervoltage and a hot thermistor. Each
32-second run checked 3,200 plant ticks under changing PV and load. Trip
transitions and switch states matched stock. The simulator recorded no
forbidden current or host writes to balancing registers.

### Grid response

The [six paired meter runs](../../verification/b2500/live-control/comparison.json)
used four distinct MQTT IDs. Over 90 seconds, the live build polled 57 times
in each run. Stock polled 58 times in five runs and 56 times in one.
Every live run ended at 29.7 W of import. Both profiles took up to five
seconds to settle after the load dropped from 450 W to 250 W.

| Sampled metric | Stock | Cell diagnostics | Live controls |
| --- | ---: | ---: | ---: |
| Peak export | 563.9 W | 513.8 W | 513.8 W |
| Mean exported energy per run | 2.322 Wh | 1.323 Wh | 1.323 Wh |
| Worst mean absolute error in final ten seconds | 1.79 W | 1.13 W | 1.13 W |

The [cell diagnostics runs](../../verification/b2500/v52/grid.json) used
the same initial schedule and 30 W target as live control. Sampled power
differed by up to 27.6 W between those two builds at second 51. The stock
schedule and target differ, so the improvement over stock cannot be
attributed to discovery. Sampling once per second can miss faster peaks.

### Simulated recovery

The [transfer test](../../verification/b2500/live-control/ota.json) starts
with a prepared pending update. It captures flash after the loader handshake
and after each of 81 pages in each direction. The 164 checkpoints represent
36 distinct flash states. The test reboots each state without rewriting
the pending flag. It completes a full stock transfer from one mixed image
per direction and checks the stock handshake without application writes
on the remaining states.

These checks cover this exact profile, image and emulated loader. They do
not cover power loss during a page write, electrical behavior, initiating a
real update, or physical access to recovery.
