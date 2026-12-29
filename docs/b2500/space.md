# Firmware size and available space

The MCU workshop preserves the original distribution length. A stock V232
file contains 196,608 bytes, including 165,888 bytes of application code,
data and padding. Physical flash beyond the file includes runtime state.
Treat it as unavailable. On staged builds the stock loader also needs a
download area.

| Profile | Original trailing FF | Allocated from tail | Unallocated in tail | Largest gap | At EOF |
|---|---:|---:|---:|---:|---:|
| [V230 lab](../../verification/b2500/v4/space-v230.json) | 1,208 | 32 | 1,176 | 696 | 480 |
| [V232 extended](../../verification/b2500/v4/space-workshop.json) | 524 | 262 | 262 | 154 | 154 |
| [V232 combined](../../verification/b2500/v4/space-observatory.json) | 524 | 339 | 185 | 96 | 51 |

All figures are bytes for the shipped example recipes. An edit that
overwrites an existing same-length literal has zero growth. The V232
combined patch places a 32-byte broker command, a 230-byte heatsink
routine and format string, and a 77-byte balance routine at fixed offsets.
This leaves four gaps of 12, 96, 26 and 51 bytes. With a 63-character
host and the example port, the largest remaining gap falls to 51 bytes.
A gap may shrink further after alignment, branch reach, and reserved
data are considered. No tooling here treats a run of FF as authorization
to put new code there.

The [portable survey](../../verification/b2500/v4/space.json) used no new padding on
any of the 96 applications. Original tails range from 8 to 1,984 bytes.
HMB V141.11 has just 8, HMA V224.3 has 42, and HMJ V118 has 104.
The builder requires exact preimages, equal lengths and non-overlapping
edits. The size report counts all declared edit bytes as allocated even
when part of a payload itself consists of FF bytes.

## Screen a proposed feature

Enter a minimum tail gap in the [version explorer](../../verification/b2500/v4/index.html)
to filter the portable builds. A 512-byte routine would fit by raw length
on 79 of 96 images. A 1 KiB routine would fit on 51. No image has a full
2 KiB page of trailing padding. These counts ignore alignment and any
advanced patches. Use the actual recipe report before allocating space.

## Measure your own recipe

```sh
python -m b2500.space --stock "$B2500_STOCK" --recipe recipes/b2500/observatory.json
python -m b2500.space --bundle observatory
python -m b2500.space --archive "$B2500_ARCHIVE"
```

The [preflight](preflight.md) command includes this report. It cannot
establish RAM, stack or worst-case interrupt headroom.

## Scope

All figures apply to the B2500 controller. The Wi-Fi module has its own
storage, update mechanism and project. The two flash budgets are independent.
