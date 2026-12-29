# Combined B2500 controller for Marsemu

This profile runs the dashboard, adaptive power, MQTT discovery and an
on-demand BLE update relay in one HMA-1 MCU image. It works with the stock
FC41D AT interface. The browser connects to the module on port 80. The
MCU supplies the page, validates settings and returns measurements.

**Emulator only. Do not install on a battery.** Both combined builds use
the stock 196,608-byte distribution. The first 28 KiB contain the unchanged
loader. The next 2 KiB hold the transfer header. The remaining 162 KiB are
the application, sent as 1,296 blocks across 81 pages. No extra pages are
required. Rollback uses the original stock package. The simulation also
recognizes earlier 206,848-byte experimental images and retains their
extended restore path so their five extra pages are cleared.

## Capacity and layout

The [B2500 hardware notes](https://github.com/tomquist/hm2500#readme)
identify an N32G452RCL7. In [Nations' ordering table, page 80](https://www.nationstech.com/uploads/Microcontrollers/N32G452xx_V3.5.0/2-Datasheet/EN_DS_N32G452_Series_Datasheet_V2.5.0.pdf#page=80)
the R means 64 pins and the following C denotes 256 KiB of flash.
That specifies chip capacity. The 64 KiB beyond the distributed image
also contains device state, including the update record at offset
`0x3b800`. The datasheet cannot identify which pages the vendor reserves,
the exact fitted part on every board, or the installed loader revision.

[The slot map](../../devices/b2500/compact.py) applies only to the two
fingerprinted stock inputs and the integrated local profile.

| Space available to the linker | V230.7 | V232.2 |
| --- | ---: | ---: |
| Duplicate model tables after alignment | 5,356 B | 5,356 B |
| Retired HTTP response parser and completion states | 2,974 B | 3,030 B |
| Retired HTTP upload code and formats | 1,560 B | 1,560 B |
| Unoccupied adaptive and tail slots | 732 B | 260 B |
| Total | 10,622 B | 10,206 B |

The builder checks six identical tables, retains one complete copy in the
application and points 11 model and region references to it. All 99 calls
previously redirected to the loader now keep their original destinations.
The linker rejects symbols outside the application. Both builds serve
the same gzip page from two fragments.

The local profile already disabled vendor POST uploads. The
[additional slots](../../devices/b2500/post_space.py) cover their private
response parser and upload states 3 through 10. The builder checks the
original bytes and redirects stale upload states to the existing state 11
retry path. The clock request, shared literals, return sequence and retry
handler remain intact.

**A matching loader digest is no longer required.** The application still
needs the B2500 v3 startup and OTA layout. The build report records
`loader_sha256` for the packaged stock input and sets
`requires_loader_match` to false. The [BLE loader check](loader-check.md)
remains useful for identifying older builds. It cannot certify hardware
compatibility or the installed loader bytes.

## Build

Use GNU Arm Embedded GCC 10.3.1 with objcopy and nm on PATH. Supply an
unmodified V230.7 or V232.2 MCU file, the version of the radio already
installed and the target radio package. The following example pins a
downgrade from the HMA-1 2025 radio to the 2024 test package.

```sh
python -m marsforge b2500 web-key web.mfkey
python -m marsforge fc41d activation-key ble.mfkey
python -m marsforge b2500 integrated-emu stock.bin recipes/b2500/adaptive.json \
  202409090159.rbl combined.bin --starting-radio 202512040635 \
  --key web.mfkey --activation-file ble.mfkey
```

Generate independent keys per image. Keep the output private because it
contains both keys. The BLE file contains 16 raw bytes. The web file holds
32 lowercase hexadecimal characters. Existing output files are never
overwritten. The example recipe uses mqtt.home.arpa on port 8883,
a local clock and a 30 W grid import target. See the [LAN setup](discovery.md)
and [radio update protocol](../fc41d/README.md).

## Dashboard and settings

Open the device address on an isolated LAN in the emulator and enter the
web token. The live page refreshes every ten seconds. Select a setting,
choose its value, press Apply and confirm. The MCU checks the runtime
report before acknowledging a write. If confirmation fails, check the
current value before repeating the command. A change to a routing preference
does not guarantee a particular power flow.

| Web control | POST path | Stored setting | Duration |
| --- | --- | --- | --- |
| Full battery passthrough | /set/0/0 or /set/0/1 | fktc | Flash |
| Charge first | /set/1/0 or /set/1/1 | cs | Session |
| Adaptive power | /set/2/0 or /set/2/1 | md | Session |
| Surplus feed-in | /set/3/0 permits, /set/3/1 inhibits | tc_dis | Flash |
| Discharge depth | /set/4/0 through /set/4/100 | do | Session |

Adaptive mode needs a working meter. Higher depth permits more discharge.
Only enable export where permitted and independently limited. The stock
battery monitor retains control of balancing and protections.

All settings and live requests require the exact HTTP header
`Authorization: Bearer <web-token>`. The server accepts an empty POST
with a numeric path. It builds one of five fixed commands and invokes the
stock parser locally. It requires the stock MQTT session to be ready.
No arbitrary AT commands or MQTT payloads are accepted by the HTTP handler.
The JSON array from [the standalone UI](web.md) gains five values in table
order. The fourth is the raw inhibit flag. HTTP 401 means authorization
failed, 400 means invalid control or value, 503 means MQTT is unavailable
and 409 means the stock report did not confirm the requested state.

HTTP is plaintext. Anyone who obtains the token can alter battery settings.
An attacker on the network could replace the page or replay commands.
Use one client on an isolated virtual network. Do not expose the port.
Protect the command topic separately and never retain MQTT commands.

## Sharing the radio

The BLE relay owns the UART during maintenance. The stock radio task and
web service resume after the normal restart. During ordinary operation the
MCU gives a pending browser request priority over new discovery messages
while retaining stock MQTT processing. It waits for the meter response
window to close before starting HTTP work. Radio traffic during a web
transaction can still be missed. The stock radio rejects inline MQTT
configuration JSON containing commas inside command strings. The combined
profile uses a space between the numeric command and named argument for
these five discovery templates.

A complete MQTT setter can arrive between the OK and the publish
acknowledgement of another command. The stock handler can skip that line.
The receiver tracks one pending value per discovered setting on the
subscribed device topic. After normal dispatch it checks the runtime
report and only applies a setting if the value still differs. The check
expires after 1.5 seconds. An HTTP write supersedes a pending check for
the same control. This cannot recover a message lost by the radio or a
line received while the socket handler owns the UART.

### Radio timing

Both versions use the stock five-second clock delay with the shared AT
transaction guard. During early radio setup the interrupt goes straight
to the stock receiver. The integrated receiver runs only once BLE or Wi-Fi
can use it. After serving the large gzip page, the socket handler allows
at least 150 ms from the close command for trailing notifications to drain.
Discovery waits for four seconds of stable output enables. Continued
switching can delay announcements.

* V230.7 reserves 800 ms during radio registration after the first idle
  charge save. The three solicited numeric reports include trailing JSON
  whitespace to approximate the original UART transmission times. The
  discovery and HTTP payloads stay compact. During discovery the stock
  reply guard uses 400 ms. The observer also tracks complete requests for
  reports 1, 13 and 16 and reissues a request once if the stock formatter
  has not handled it. Only one outstanding request per report is tracked.
* V232.2 reserves 1,040 ms before the socket status query when a
  previous listener is reconnecting and the meter is in setup state 30.
  Its compact cell reply has a 680 ms transmit guard. Other solicited
  replies retain about 500 ms and discovery keeps about 100 ms.

The web scratch structure begins at 0x20012000. The relay uses a separate
2 KiB area at 0x20015000. Only one interrupt handler is installed. It
dispatches to the active receiver and leaves the stock input path in
place while idle.

## Reproduce the strict runs

[Recorded comparisons](../../verification/b2500/integrated/) use Marsemu
`3d018331450172459a3811da10e9a695edf0781b` and the unmodified
`adaptive.json` recipe. Set up that checkout and the ARM toolchain on
PYTHONPATH and PATH respectively. Run from the repository root in an
environment with your own firmware files. Set `STOCK` to the exact MCU
input path. The following public keys are **test fixtures only**.

```sh
lab=$(mktemp -d)
python -c 'print(bytes(range(16)).hex())' > "$lab/web.mfkey"
python -c 'import sys; sys.stdout.buffer.write(bytes(range(16,32)))' > "$lab/ble.mfkey"
python -m marsforge b2500 integrated-emu "$STOCK" recipes/b2500/adaptive.json \
  202409090159.rbl "$lab/combined.bin" --starting-radio 202512040635 \
  --key "$lab/web.mfkey" --activation-file "$lab/ble.mfkey"
python -m marsforge b2500 integrated-ota-emu "$STOCK" "$lab/combined.bin" > "$lab/ota.json"
python -m tests.fc41d.test_integrated "$STOCK" "$lab/combined.bin" "$lab/faults.json"
python -m tests.fc41d.test_integrated "$STOCK" "$lab/combined.bin" "$lab/radio.json" \
  --radio 202512040635.rbl
python -m tools.strict_comparison "$STOCK" meter > "$lab/stock-meter.json"
python -m tools.strict_comparison "$lab/combined.bin" meter > "$lab/meter.json"
python -m marsforge fc41d simulate-mcu "$lab/combined.bin" 202512040635.rbl \
  202409090159.rbl --activation-file "$lab/ble.mfkey" > "$lab/ble.json"
```

To simulate installation onto the other supported MCU version, set
`OTHER_STOCK` to its original image. The test retains the resident loader
and header and uses the original resident application for rollback.

```sh
python -m marsforge b2500 integrated-ota-emu "$STOCK" "$lab/combined.bin" \
  --resident "$OTHER_STOCK" > "$lab/cross.json"
```

Set `B2500_V230` and `B2500_STOCK` to the V230.7 and V232.2 inputs, and
`B2500_INTEGRATED_230` and `B2500_INTEGRATED_232` to the corresponding
combined builds. Run the independent access trace and isolated dispatch tests
with `python -m unittest tests.b2500.test_loader_independence tests.b2500.test_post_space`.
The dispatch test stubs external calls and checks all 256 state bytes,
four return values and three RAM patterns per build in Unicorn.

Repeat for each supported MCU. The two comparison commands return nonzero
for any review issue. Inspect the JSON even on failure. The archive tests
check recorded evidence and are separate from these live comparisons.

* The 52-second stock comparison runs both processors with the stock 2025
  FC41D, an emulated house and a local virtual network. Only the candidate
  receives browser requests. Both get a stock MQTT query. The test freezes
  the paired trace before changing settings. It then verifies invalid
  requests, writes all five settings via HTTP, checks the MQTT state and
  uses the discovery payloads to restore the initial values. An unconfirmed
  MQTT write gets one test-client retry and remains a reported issue.
* The 70-second MCU comparison uses the AT model and injects a disconnect,
  invalid sensor CRC, temperature and voltage disturbances, PV and load
  changes. It records wall-clock sample boundaries and independent battery
  integration boundaries. All original comparison thresholds remain active.
* The 90-second meter test uses a second simulated ID and the radio model.
  It changes the load from 200 to 450 to 250 W with a CT002. Stock targets
  zero grid import. The example recipe targets 30 W.
* The BLE test starts with unprovisioned Wi-Fi and the normal stock BLE
  advertisement. The central reads device information, requests maintenance,
  transfers a pinned image, checks acknowledgements and waits for the radio
  bootloader to install it. It reconnects and reads device information again.
  This tests a stock BLE session in radio state 3. It does not demonstrate
  entry from an active Wi-Fi session or uninterrupted HTTP during FOTA.

## Verification results

All four MCU and radio combinations confirmed five web writes, published
52 discovery entities and restored the five original settings through MQTT
without a client retry. The combined controllers reported no UART loss in
these windows. Both stock comparisons using the 2024 radio recorded UART
overruns on the stock side. Repeat with `--radio 202409090159.rbl` to test
a fresh boot with that radio already installed.

| MCU | Stock FC41D | Meter polls, stock / combined | Longest gap, stock / combined | Peak AC difference, host / matched |
| --- | --- | ---: | ---: | ---: |
| V230.7 | 2024 | 23 / 25 | 3.3 / 1.5 s | 15.6 / 15.6 W |
| V230.7 | 2025 | 28 / 27 | 1.7 / 1.6 s | 20.9 / 17.8 W |
| V232.2 | 2024 | 23 / 26 | 3.3 / 1.5 s | 23.3 / 13.0 W |
| V232.2 | 2025 | 28 / 27 | 1.7 / 1.7 s | 17.8 / 18.9 W |

**The raw radio reports still say `review`.** See [the full 10 ms follow-up](#why-the-two-ac-warnings-appeared). Host samples sometimes capture
different numbers of 10 ms battery updates. Two host comparisons exceed
the 20 W AC threshold. The independent measurement records every tenth
battery update on each side. All 520 paired observations per radio run
meet the original limits at these matching steps. The largest timing error
at a battery update was under 1 microsecond in these runs. The archive
preserves both measurements. Neither establishes electrical equivalence
on a physical device.

The test client waits for all announcements before issuing MQTT commands.
Continuous output switching may defer discovery. The tests cover sequential
writes with readback, not general delivery under concurrent browser and
broker traffic.

In the 70-second fault tests both versions reproduced all 15 PB14
transitions. The maximum shifts were 48.7 ms on V230.7 and 54.9 ms on
V232.2, within the 100 ms limit. The cold and overvoltage trips and their
clear times matched stock, and all six MQTT queries got responses.
All 700 paired observations per version met the limits. The V230.7
candidate and both V232.2 traces retained host sampling warnings.

Repeating V230.7 with the 2024 radio and `--idle` (no browser requests)
gave the same 15.6 W peak as the web test. The first integrated prototype reached
125.5 W in both scenarios. All 520 matched idle observations now meet
the limits.

All four MCU install and restore cycles (each application on each resident
loader) completed in strict mode with no
violations. Each leg acknowledged 1,296 blocks and read back 81 pages.
V230.7 used 10,125 of the 10,622 reclaimed bytes and V232.2 used 9,696
of 10,206. The remaining bytes are fragmented and include alignment
padding. The restore started with the installed flash contents and recovered
the exact original file using the stock-length transfer.

Separate cross-version installs produced identical flash hashes to the
corresponding rollback tests. Both patched and stock applications answered
the BLE query on the opposite loader. V230.7 reported loader 108 and V232.2
reported 107. From application entry through the reply, the CPU trace
recorded no reads, writes or execution in the loader or its flash alias.
This trace covers startup and the query, not every possible instruction path.

The separate 90-second CT002 runs made 57 polls on each combined image
against 58 on stock. Final import was 31.9 W on V230.7 and 30.2 W on
V232.2 with a 30 W target. Both stock runs finished at −0.7 W with a
zero target.

Both MCUs installed the 679,696-byte 2024 radio target over BLE from the
2025 radio. Each transfer used 443 acknowledged blocks and 1,771 BLE data
writes. Both returned to their original advertisements and responded to
device-information queries before and after maintenance. Neither recorded
an MCU reset, UART loss, CRC error or AFE trip during the transfer.

## Why the two AC warnings appeared

Both 20 W threshold crossings came from comparing different battery updates.
The simulator updates the battery every 10 ms. The test asks for a reading
every 100 ms. When the tenth update lands a fraction of a microsecond
after the test asks, the reading still describes the ninth update. Rapid
changes in inverter output make even one missed update visible.

The follow-up runs recorded every update in the same 52-second strict
browser scenario. Each host reading was checked against the last update
actually completed on its side. All 5,200 updates per side were present
and within the existing timing tolerance. Matching uses the update number,
without searching for similar readings or shifting one trace to minimize error.

| MCU and radio | Stock and modified readings at the host deadline | Both at the previous update | Both at the intended update | Actual difference at that update |
| --- | --- | --- | --- | --- |
| [V230.7, 2025](../../verification/b2500/integrated/230-ac.json) | 67.2 and 88.1 W | 88.1 and 88.1 W at 25.89 s | 67.2 and 67.2 W at 25.90 s | 0 W |
| [V232.2, 2024](../../verification/b2500/integrated/232-ac.json) | 533.1 and 556.4 W | 533.1 and 533.1 W at 32.39 s | 556.0 and 556.4 W at 32.40 s | 0.4 W |

At 25.90 s the modified update ran 0.0069 microseconds late. At 32.40 s
the stock update ran 0.6806 microseconds late. Three V230.7 runs reproduced
the original host and aligned sample hashes on both sides. A separate
repeat had the same aligned hashes without the host warning. V232.2
reproduced the warning at the same time and magnitude, though the full
modified sample hashes differed from the original run.

The largest same-update difference anywhere in either follow-up was
18.9 W. Mean absolute differences were 0.599 W and 0.079 W respectively.
There are real differences below the threshold. Neither warning establishes
a power regression. The original reports remain unchanged and no threshold
was raised. This finding applies only to these simulated workloads.

To repeat, use the same test keys and input images as above. Pick the
command matching the build. The tool writes JSON to stdout and returns
nonzero for host warnings or a same-update exceedance. Look at
`warnings` for observed host mismatches, `exceedances` for all same-update
failures and `boundary_cases` for the adjacent readings. The `mixed` pairs
are hypothetical. The `host` pair is what the test actually read.

```sh
python -m tools.ac_timing "$STOCK" "$lab/combined.bin" 202512040635.rbl --focus 25.9
python -m tools.ac_timing "$STOCK" "$lab/combined.bin" 202409090159.rbl --focus 32.4
```
