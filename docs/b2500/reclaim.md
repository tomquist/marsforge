# Reusing flash on HMA-1 V230.7 and V232.2

The V232.2 controls build leaves 19 bytes at the end of the image. Enabling
`reclaim_flash` in the local discovery build makes another **1,618 bytes**
available in two places inside the existing application. The image still
occupies 196,608 bytes. The bootloader, runtime storage and radio stay in place.
This is an experimental emulator profile.

File offsets exclude the end of each region.

| V230.7 | V232.2 | Capacity | Purpose |
| --- | --- | ---: | --- |
| `0x2e954..0x2ee10` | `0x2ec00..0x2f0bc` | 1,212 B | Packed stock strings leave room for linked MCU code and data |
| `0x14470..0x14606` | `0x146bc..0x14852` | 406 B | Local discovery removes redundant POST argument setup |

On V232.2, the first region also works with the request-driven local JSON profile.
The second requires discovery because that recipe sets the POST body to
the constant `local=1`. No space in either region should be inferred for
another firmware version.

The V230.7 adaptive build uses 1,280 of those bytes. The remaining
338 bytes are split across several gaps. It also leaves 560 unused bytes
of stock tail padding, including a contiguous 475 bytes at the end.
Use `python -m b2500.space --bundle lab-adaptive` to check a local build.

## Keeping the provisioning data intact

Three printable provisioning strings take up 5,572 characters plus terminators
and alignment in the input. Stock uses them during initialization. Removing
them would affect TLS provisioning. The builder reads the user's exact
stock image, verifies its digest and string layouts, and packs four
six-bit character indices into each three-byte word. Fixed trailing
padding characters come from the layout. The packed strings occupy 4,179
bytes. One alignment byte, 172 bytes of [Thumb code and lookup
table](../../devices/b2500/native/reclaim.s) and 16 bytes of alignment
bring the space used to 4,368 of the original 5,580 bytes.

The replacement runs in place of three string copies. It writes directly
to the same three destinations in the same order, then resumes stock
initialization and length stores. V230.7 calls the unpacker at `0x1631a`
and resumes at `0x16334`. V232.2 calls at `0x16566` and resumes at `0x16580`.
It uses 16 bytes of stack during expansion. The extra instructions can
shift startup timing. The credentials and provisioning behavior remain
sensitive. Packing is reversible. Keep both input and output images
private and exclude them from source control.

## Reusing the second POST path

The previous controls recipe already reused one block of argument setup
for the cloud form. Another caller constructs the same constant body. Its
argument stores contain two dispatch targets and a third branch reached by
three conditions. The new patch moves these jumps just before the released
range, rewrites both table entries and all three conditional branches,
and jumps directly to the existing format load. The destination buffer,
formatter, following code and other dispatch targets remain in place.

## Allocating sections and checking the build

[reclaim.allocate](../../devices/b2500/reclaim.py) accepts internal
sections and optional fixed file offsets for linked objects. It reserves
fixed sections first, then places remaining data largest first in aligned
gaps. It returns offsets and two payloads, rejecting collisions or overflow.
Instructions must be linked for the specified origin, including the
`0x08000000` flash base. No raw payloads or addresses are accepted from
a recipe.

Run the [reclamation tests](../../tests/b2500/test_reclaim.py) with
Unicorn, the GNU Arm assembler and objcopy on PATH, and `B2500_STOCK`
pointing to the V232.2 image.

```sh
python -m unittest -v tests.b2500.test_reclaim
```

These tests reassemble the routine, compare RAM below the stack after
executing the original and modified initialization with a nonzero fill,
verify the moved branch destinations, and execute both controls builds
through the POST formatter. They compare sensitive buffers in memory
without printing their contents. The instruction checks complement the
full-device strict runs. They cannot establish real stack headroom, TLS
connectivity, or behavior under every interrupt schedule.

For V230.7, set `B2500_V230` to the stock image and run
`python -m unittest tests.b2500.test_compact_power`. This checks the
reconstructed RAM against stock and verifies all relocated jump destinations.

## Strict comparison with the V232.2 controls recipe

[This run](../../verification/b2500/v5/reclaim-controls.json) enabled only
`reclaim_flash` on top of `recipes/b2500/controls.json`, leaving both
new regions unused. It isolates the flash changes from the adaptive features.
Marsemu `0e5ccfb`, strict seed 5, ran the same 65-second uneven-pack
scenario as the unmodified V232.2 image. All 13 five-second samples
matched stock on AC power, grid power and effective balance mask.
The largest pack voltage difference was 1 mV. The local build recorded
39 polls versus 38 on stock and sent 35 distinct discovery configs.
Neither run had an unexpected reset, MCU fault, protection trip or host
balance write. Both recorded the same six peripheral-clock notes with
matching counts and program counters. Their timestamps differed.
This stock comparison includes the effects of local MQTT and controls.

## Local grid controls

The V232.2 [live profile](live-control.md) also retires the vendor telemetry upload
call at file offset `0x13dec`. This frees two more regions for code and data,
`[0x1454c, 0x146b4)` (360 bytes) and `[0x14c48, 0x14eb0)` (616 bytes).
The task still handles disconnection, the idle state and timer reset. Keep the
clock responder running. Provisioning and time synchronization use separate
paths. Only the live profile makes this trade.
