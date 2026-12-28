# CT002 startup and adaptive power on V232.2

The [local JSON](local-mqtt.md) and [discovery](discovery.md) recipes share
the same correction to MCU startup. Both remain emulator experiments.
Timing on a physical FC41D, slow LAN clock responses and board recovery
still need hardware validation.

## What failed

On simulated MCU `f8621cea4503c5895d14a866`, the [original local builds](../../verification/b2500/discovery/meter.json)
both delivered 0 W at the 151-second sample with a 200 W load. Stock
delivered 201 W after 45 seconds. Replaying only the private clock and
domain changes reproduced the radio stall. Changing only the topic root
did not. The fault could occur without any discovery traffic.

In the [startup traces](../../verification/b2500/clock-startup.json),
both images subscribed at 18.36 seconds. Stock sent a meter poll at
23.00, configured the clock URL at 23.12 and started the HTTP request at
23.20. The old local build polled at 23.02, then stopped sending radio
commands for about 15 seconds. The pairing request arrived at 23.36.
The controller did not reset. The delay-only diagnostic build in this
trace moved the clock URL to 21.08 and read the response at 21.52.

The HTTP and meter tasks share the AT command dispatcher. The V232
scheduler skips meter handling when the clock task enters steps 11, 1
or 3. Entering step 11 while a meter transaction owns the dispatcher
can leave that transaction waiting for the very task the scheduler
just skipped. The dispatcher waits for a timeout when the next call
presents a different command. This is sensitive to small timing changes.

## Correction

* At image offset `0x12AE4` the local builds set the clock delay to
  three seconds. This leaves more time before meter configuration.
* The call at `0x12AE8` checks the transaction timer at `0x20007DBC`
  and cached command length at `0x20007DC6` before calling the existing
  clock timer. If either is busy it returns false, leaving meter service
  enabled for another pass. It never clears another task's transaction.
* The [24-byte check](../../devices/b2500/native/clock.s) occupies
  `0x2F790..0x2F7A7` inside the shortened cell report. It fits between
  the MQTT command strings and the interval constant. The image size
  and remaining trailing padding are unchanged. Reproduce the assembly
  with `python -m tools.build_discovery`.

The patch changes no meter commands, output limits, balancing rules or
protection thresholds. The harness keeps Marsemu's normal five-second
pairing delay and sends adaptive mode two seconds later.

## Reproduce the paired tests

Use [Marsemu c6917e9](qualification.md#reproduce) and an unmodified V232.2 image.
The work directory contains private firmware. Keep it outside version
control. Run from the repository root.

```sh
python -m tools.paired "$B2500_STOCK" local/paired --workers 4 --count 24
```

Add `--resume` only for an interrupted run with unchanged test code.
The report is `local/paired/report.json`. A failed comparison exits with
status 1. To run just the original failing device use `--count 1`.
The [separate protection investigation](protection.md) reproduces the
longer fault sequence.

For each hardware profile the harness cold-boots stock, local JSON and
discovery using the same 12-byte MCU ID and radio settings. The original
three MCU IDs share the default radio. The other 21 use distinct synthetic
Wi-Fi and BLE addresses because Marsemu's MCU ID alone does not ensure a
different MQTT identity. The suite includes all-zero, all-one and mixed
boundary IDs plus 18 deterministic generated IDs. These are test inputs
and do not constitute a statistical sample of hardware.

Each run requests 200, 450 and 250 W loads with two 300 W solar inputs.
A step requires a meter poll and three consecutive one-second samples
within 15 W of zero grid exchange. The recorded error is the settled
sample, not a bound on transient output. Discovery must also deliver
29 configuration topics and all three state topics. After the steps the
harness opens the NTC input, restores it, raises cell 4 to 3,950 mV and
restores it. It checks all 800 ten-millisecond intervals, including trip
and release, and records unexpected resets, faults and resubscriptions.

## Results

[All 72 runs](../../verification/b2500/paired.json) on Marsemu
`c6917e9c7df6e7b0d642bda9de7eaca9751c7291` passed. The 24 MCU IDs
produced 22 distinct MQTT identities. All 216 load steps settled.
No unexpected MCU reset, fault or resubscription was observed. Every
discovery run published the full set of configurations and state topics.

| Build | Largest settled error | First step including setup | Largest delay vs paired stock step | Total meter polls |
|---|---:|---:|---:|---:|
| Stock | 9.3 W | 45 s | — | 1,176 |
| Local JSON | 9.3 W | 44–45 s | 1 s | 1,194 |
| Discovery | 9.3 W | 45 s | 0 s | 1,198 |

The discovery scheduler in commit `c44bd9f` made 923 polls and
took up to two seconds longer than stock to settle. With
[meter priority](discovery.md#meter-priority), all 72 discovery steps
matched the stock settling times to one-second resolution. The 200,
450 and 250 W steps took 45, 6 and 5 seconds respectively. The
first step includes startup. Across the three steps each discovery
run had one more or one fewer poll than its stock counterpart.

The unchanged stock and local JSON rows were reused from the same
Marsemu revision and image hashes. All 24 discovery runs were repeated.
The [fixed-window test](discovery.md#polling-measurements) independently
reran all three images and the prior discovery version on one MCU ID.
It compares poll spacing with immediate and delayed meter replies.

On the original failing ID, final samples for the 200, 450 and 250 W
steps were 201.0, 459.3 and 251.1 W on stock, 201.4, 451.8 and 258.6 W
on local JSON, and 199.4, 453.1 and 251.1 W on discovery.

Across 57,600 post-load intervals, no current flowed in a prohibited
direction. [The monitor evidence](protection.md) explains the direction
check, including reverse flow seen in the prior build.
Separate simulated installation and stock restoration passed for
[local JSON](../../verification/b2500/local-json/ota.json) and
[discovery](../../verification/b2500/discovery/ota.json). Each direction
acknowledged 1,296 blocks and read back 81 pages. Those installation tests
ran once per build, independently of the device-ID sweep.
