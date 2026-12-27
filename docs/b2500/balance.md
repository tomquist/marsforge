# Reading the B2500 balance registers

**V232 emulator experiment only.** The `balance_status` option adds a read
on the AFE bus during each cell request. The patch contains no AFE writes.
Physical bus arbitration, timing, available stack and the mapping of mask
bits to wired cells have not been verified on hardware.

## Run the experiment

Use the project's Marsemu Python environment and an exact V232 image.
Start in the project directory with a fresh output directory.

```sh
printf '%s\n' '{"balance_status":true}' > balance-lab.json
python -m b2500 build "$B2500_STOCK" balance-lab.json balance-lab
python -m b2500 install-emu balance-lab
python -m b2500.balance balance-lab/stock.bin --soc 50 --lift 0 --seconds 32
python -m b2500.balance balance-lab/stock.bin --soc 95 --lift 5 --seconds 32
python -m b2500.balance balance-lab/active.bin --soc 95 --lift 5 --seconds 32
python -m b2500.balance balance-lab/active.bin --soc 95 --lift 5 --seconds 30 --fixture
```

The runner uses two 300 W PV inputs and a 400 W load. By default cell 4
starts five percentage points above its peers. Select any of the 14 cells with
`--high-cell`. A write hook captures every accepted balance-register write,
including pulses that would disappear between five-second samples. The read
list groups transactions by start register and byte count. The runner requests
`cd=13` over offline MQTT, then records the AFE mask at each reply alongside
the value returned by the MCU. Omit `--cpi` for standard Marsemu timing.
The command prints one JSON result and exits with an error on unexpected
reset or fault, bad write CRC, missing replies in a run of 30 seconds or
longer, or mismatched register readback. The fixture requires two replies.

`--fixture` supplies known nonzero register values **in the emulated AFE**.
The first read returns 0x0108 and subsequent reads return 0x2001. This tests
byte order and repeated reads without commanding any balance hardware.
Marsemu revision c6917e9 models automatic balancing and cell bleed current.
The new samples distinguish the host register pair (`balance_mask`) from
the cells selected by the model (`effective_mask`). The latter depends
on host versus automatic mode and temperature trips. `bleed_ma` lists
the simulated bleed current per cell, using the plant's resistance and
duty cycle. These are emulator observations. The MCU reports only the
host mask and cached status. A zero host mask is inconclusive in automatic
mode. Injected values can affect simulated charge in host mode.

## What changes in the cell report

* `bal` is the unsigned big-endian BALANCEH/L pair at 0x41–0x42.
  The monitor shows set bits as positions 1 through 16, starting at the least
  significant bit. The physical board may skip inputs.
* `bstat` is the last BSTATUS3 byte cached by the MCU. The monitor decodes
  bits 0 and 1 as discharge and charge FET state, and bits 6 and 7 as discharge
  and charge current detection. This sample can predate the balance read.
* If the read fails or the original report exceeds 365 bytes both fields are
  omitted. Missing telemetry is unknown. Voltage spread alerts remain separate.

## Patch review

The application calls its cell formatter at 0x1B67E. It clears a 1,024-byte
payload area starting at 0x2000DFAD and a 2,048-byte AT area at 0x2000E3AD
(0x1B56A–0x1B57A). The patch replaces the final length call at 0x1B0D2
with a branch to 77 bytes of code and literals at 0x2FF80. The routine uses
a 16-byte stack frame with 8-byte alignment, calls stock length code, and invokes the
existing two-byte register reader at 0x2ACB4. A successful read appends up to
20 bytes with the stock formatter at 0x26B54 and recomputes the length. The
maximum extended payload including its terminator is 386 bytes. The cached
status location 0x2000786C follows the stock read at 0x0AAAC.

The Unicorn tests in `tests/b2500/test_balance.py` exercise the added Thumb code
with controlled call results. They cover the maximum suffix, the length guard,
a read failure and stack restoration. The tests do not establish worst-case
stack usage inside the nested stock routines.


## Verification evidence

Run `python -m unittest tests.b2500.test_balance` with `B2500_STOCK` pointing to
stock V232. The isolated Marsemu test loads the patched image, initializes
the stock CRC lookup table from flash, seeds synthetic cell and status
readings and enters the original cell formatter directly. It runs the
firmware's own I²C driver and CRC check against the modeled SH367309. The
result was 299 bytes, ending in `,bal=264,bstat=131`, with exactly one
read of the pair at 0x41 and zero AFE writes. This test exercises the
formatter independently of boot, MQTT and scheduler timing.

The [full boot at default timing](../../verification/b2500/balance-boot.json) ran for 30
simulated seconds with a 95% pack, a full fourth cell and the fixture enabled.
The patched firmware read register 0x41 twice, two bytes per read. MQTT
reported `bal=264,bstat=131` at 23.78 s and `bal=8193,bstat=131` at
28.76 s. Both masks matched the fixture. The trace showed no balance writes,
bad write CRCs, faults or additional resets. As in Marsemu's survey tool,
`resets` excludes the initial power-on counted by `reset_count`. This is a
successful readback test with synthetic masks. The emulated firmware did
not produce either nonzero mask by itself.

Earlier timing experiments at `--cpi 6` recorded the [even 50% pack](../../verification/b2500/balance-even.json),
[95% with one full cell](../../verification/b2500/balance-high.json),
[the patched 95% case](../../verification/b2500/balance-native.json) and
[the patched fixture case](../../verification/b2500/balance-fixture.json). These runs had no MQTT replies during the 32-second observation window.
The 95% run showed 255 mV spread. Neither stock run wrote the balance pair.
The timing experiments cannot validate the new telemetry path. Use the
default CPI for a normal boot.

## Automatic balancing in the newer model

The [c6917e9 run](../../verification/b2500/latest/balance.json) used the combined V232
recipe, a 95% pack with cell 4 at 100%, standard timing and no injected
mask. All six five-second samples showed automatic mode, host mask 0
and effective mask 8. Only cell 4 had modeled bleed current, from 5.538
to 5.568 mA. The MCU sent two cell reports with `bal=0,bstat=131`.
It never wrote a host mask during the test. The model calculates automatic
balancing using its programmed voltage threshold. These readings cannot
establish the resistor value, cell mapping or thresholds of a physical pack.

```sh
python -m b2500.balance observatory/active.bin --soc 95 --lift 5 --seconds 30
```
