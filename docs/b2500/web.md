# B2500 native web dashboard

The B2500 MCU holds the HTML, CSS and JavaScript and answers HTTP requests.
The stock FC41D provides Wi-Fi and TCP. No external page host, broker or
JavaScript library is needed to display the readings. The controller still
runs stock network startup. A cold start without vendor connectivity has
not been qualified.

This is a standalone experimental build for HMA-1 V230.7 and V232.2.
It replaces periodic vendor HTTP reporting. It retains the stock clock
query, MQTT client and BLE code. It does not include the separate Home
Assistant discovery, writable controls or on-demand BLE update builds.

## Build locally

Use Python and GNU Arm Embedded (tested with GCC 10.3.1, objcopy and nm).
Start from an exact, unmodified distribution for either supported version.

```sh
python -m marsforge b2500 web-key web.mfkey
python -m marsforge b2500 web stock.bin web.bin --key web.mfkey
```

Generate a fresh key for each device. The commands create private files
and refuse to overwrite existing output. Keep both files private. Anyone
with the image can read the key. To rotate it, build another image with a
new key. The build prints image hashes and flash usage. It never installs
anything. Hardware deployment is unverified.

## Use on an isolated LAN

Open `http://<device-ip>/` after the stock radio reaches its connected
state. Enter the 32 hexadecimal characters from the key file. The page
also accepts the token in a URL fragment and immediately removes the
fragment from the current history entry. Avoid sharing these links.
The dashboard refreshes every ten seconds. An offline indication means
the readings on screen may be stale.

**Plain HTTP exposes the token and readings to anyone observing traffic.**
A network attacker can also replace the public page. Restrict access to a
trusted, isolated network. Never forward port 80 to the internet.
The API has no write operations.

* `GET /` returns a gzip-compressed, self-contained page.
* `GET /live` expects the exact header `Authorization: Bearer <token>`.
  A missing or incorrect token returns 401. The JSON array consists of
  charge percent, pack millivolts, current in milliamps, PV watts for
  channels 1 and 2, output watts for channels 1 and 2, then fourteen cell
  voltages in millivolts. The browser computes totals and cell spread.
* Use one dashboard at a time. Each HTTP/1.x request must fit in one
  buffered read of 1,400 bytes. The server closes after each response.
  Fragmented requests, simultaneous clients and continuous traffic can
  lead to failed requests. Retry after the radio settles.

## Where it fits

The stock image remains 196,608 bytes. The builder checks the input
fingerprint, original instructions, unused tail bytes, slot bounds and
application checksum. It leaves the bootloader and HardFault handler alone.

| Region | V230.7 capacity | V232.2 capacity | Use |
| --- | ---: | ---: | --- |
| Retired HTTP reporting task | 2,404 | 2,404 | Server code and constants |
| Packed stock text tables | 1,212 | 1,212 | First gzip fragment |
| Private report strings | 948 | 948 | Remaining gzip bytes |
| Erased application tail | 1,208 | 524 | UART observer and field reader |

The text tables expand at startup. The MCU copies the two compressed
fragments directly into the HTTP response. The browser decompresses it.
A compile-time check caps the scratch structure at 8,704 bytes starting
at `0x20012000`. Confirm actual stack, heap and DMA use on a bench unit.

The MCU opens buffered listener 3 and waits for a receive indication
before issuing QIRD. It prefers a gap after a meter poll. The foreground
radio task temporarily gives the server the UART. TX interrupts pace the
response. The page uses hex QISEND chunks and restores text mode. Short
JSON replies use the normal text mode. Energy saves wait through radio
receive windows. Concurrent unsolicited BLE or MQTT messages may be lost
during a transaction. Recovery after a lost datatype command or radio
reset mid-request needs bench testing.

## Reproduce the comparisons

Use the Marsemu revision recorded in the reports. Set `B2500_V230` and
`B2500_STOCK` to the original V230.7 and V232.2 paths. Use the public
test fixture below only for the emulator. Never use its key on hardware.

```sh
python -m unittest tests.b2500.test_web_space tests.b2500.test_web_build
python -c 'print(bytes(range(16)).hex())' > fixture.mfkey
python -m marsforge b2500 web "$B2500_V230" candidate.bin --key fixture.mfkey
python -m tests.b2500.test_web_differential "$B2500_V230" candidate.bin > faults.json
python -m tests.fc41d.test_web "$B2500_V230" "$FC41D_STOCK" stock.json
python -m tests.fc41d.test_web candidate.bin "$FC41D_STOCK" candidate.json \
  --baseline stock.json --report http.json
```

Repeat in a fresh directory with `B2500_STOCK` for V232.2. The commands
return nonzero for a report requiring review. The 70-second MCU comparison
uses the radio model and injects PV, load, MQTT disconnect, CRC, temperature
and voltage disturbances. The separate 52-second test executes the stock
FC41D firmware and MCU together on Marsemu's virtual LAN. Only the patched
unit receives HTTP requests. Both receive a stock MQTT query at 49 seconds.

The reports retain the original 100 ms host observations in `comparison`.
The independent `integrations` comparison captures every tenth actual
battery simulation step. It records maximum deviation from the 10 ms
schedule in microseconds and checks each step for unsafe current flow.
This lets a reader distinguish a host sample taken just before a step
from a genuinely missed step. Neither comparison changes the original
thresholds.

## Results and release limitations

[Six stock comparisons](../../verification/b2500/web/) used strict Marsemu
`3d018331450172459a3811da10e9a695edf0781b` and one simulated device ID.
The 2025 radio is the HMA-1 release. The 2024 cross-family image provides
additional compatibility coverage. All 24 requests returned the expected
status and body. Each pairing received the exact page, four live snapshots
and one rejection. No final candidate reported UART loss, reset, halt,
unexpected flash page changes or an unhandled fault. On V232.2 a 100 ms
wait after releasing the socket lets the UART drain before a pending save.

| MCU | Stock radio | Polls stock / web | Longest gap stock / web | Peak AC difference at matched steps |
| --- | --- | ---: | ---: | ---: |
| V230.7 | 202409090159 | 23 / 25 | 3.3 / 1.5 s | 15.6 W |
| V232.2 | 202409090159 | 23 / 25 | 3.3 / 1.5 s | 13.0 W |
| V230.7 | 202512040635 | 28 / 28 | 1.7 / 1.7 s | 17.8 W |
| V232.2 | 202512040635 | 28 / 28 | 1.7 / 1.8 s | 18.9 W |

The separate fault runs matched all protection transitions, recovered all
six MQTT replies and stayed within the 100 ms GPIO limit. The largest PB14
difference was 1.683 ms on V230.7 and 56.454 ms on V232.2.

**All six reports remain in review.** Sampling on the host's 100 ms
deadline sometimes catches a different integration step. The largest
observed shift of a simulation step was under 0.71 microseconds. The raw
2024 comparisons exceeded the AC limit (44.3 W and 23.3 W) and stock lost
11 and 12 UART bytes. On V230.7 the raw current and DC limits also triggered.
The independent comparison of 520 matched observations per radio pairing
and 700 per fault run stayed within every threshold. The original host
checks remain active, so the opt-in live tests can fail on these warnings.
Run longer and concurrent traffic tests and validate on a bench before
considering deployment.
