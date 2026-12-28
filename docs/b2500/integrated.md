# Combined B2500 controller for Marsemu

This profile runs the dashboard, adaptive power, MQTT discovery and an
on-demand BLE update relay in one HMA-1 MCU image. It works with the stock
FC41D AT interface. The browser connects to the module on port 80. The
MCU supplies the page, validates settings and returns measurements.

**Emulator only. Do not install on a battery.** The ordinary MCU image ends
at file offset 0x30000. Discovery, the standalone HTTP server and the BLE
relay all use some of the same retired application code. The combined
builder links the web server and relay into a separate extension beginning
at 0x08030000 and ending before 0x08032800. This fits Marsemu's emulated
flash. The region has no verified hardware allocation, bootloader copy
contract or rollback path. The original application checksum covers only
the original application range. The SHA-256 printed by the builder covers
the complete file. Truncating the file would leave interrupt and task
vectors pointing into missing code.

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
python -m tests.fc41d.test_integrated "$STOCK" "$lab/combined.bin" "$lab/faults.json"
python -m tests.fc41d.test_integrated "$STOCK" "$lab/combined.bin" "$lab/radio.json" \
  --radio 202512040635.rbl
python -m tools.strict_comparison "$STOCK" meter > "$lab/stock-meter.json"
python -m tools.strict_comparison "$lab/combined.bin" meter > "$lab/meter.json"
python -m marsforge fc41d simulate-mcu "$lab/combined.bin" 202512040635.rbl \
  202409090159.rbl --activation-file "$lab/ble.mfkey" > "$lab/ble.json"
```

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

**Review required.** The controllers ran the combined features. Neither
passed all stock comparisons. The reports preserve the failures and
retries. Do not treat successful HTTP responses as proof of electrical
equivalence.

| Measurement | V230.7 | V232.2 |
| --- | ---: | ---: |
| Extra flash bytes in the tested image | 8,864 | 8,572 |
| Gzip page bytes | 2,477 | 2,477 |
| Discovery entities on each stock FC41D | 52 | 52 |
| Confirmed web settings on each radio | 5/5 | 5/5 |
| Final grid import in the meter test | 29.7 W | 29.7 W |
| Peak PB14 transition difference in the fault run | 282 ms | 423 ms |
| HTTP test meter polls, 2025 radio, stock / combined | 28 / 27 | 28 / 27 |
| Longest poll gap, 2025 radio, stock / combined | 1.7 / 1.9 s | 1.7 / 1.7 s |
| Peak matched AC difference, 2025 radio | 17.8 W | 18.9 W |
| Peak matched AC difference, 2024 radio | 125.5 W | 13.0 W |

The fault runs reproduced all 15 PB14 transitions in sequence, but the
maximum time shifts exceeded the 100 ms limit. The recorded cold and
overvoltage protection transitions matched stock. Both controllers
responded to all six MQTT queries, including after the forced disconnect.
The separate meter runs made 57 polls against 58 on stock and finished
near the requested 30 W import. Stock finished at −0.7 W. On V230.7 the
combined controller still measured 12.5 W at the 80-second sample before
reaching 30.1 W at 85 seconds.

The HTTP comparison reports preserve sample-timing warnings, including
a raw 44.3 W peak AC difference on V230.7 with the 2025 radio. Matching
the exact battery integration step reduced this to 17.8 W. The V230.7
poll gap still exceeded the cadence limit. V232.2 needed one test-client
retry to restore discharge depth via MQTT.

The `radio-2024` captures repeat the HTTP scenario in a fresh, provisioned
boot with the target radio already installed. Use `--radio 202409090159.rbl`
to repeat them. MQTT restoration needed a retry for adaptive power and
depth on V230.7 and depth on V232.2. All final settings matched the initial
values. V230.7 exceeded the 20 W AC limit at eight matched observations
starting at 31.9 seconds. Peak current and per-output differences were
2.93 A and 65.7 W. The original 2024 firmware pairings also recorded UART
overruns on the stock side. The combined images reported no UART losses
in these paired windows.

The test client waits for the full announcement set before issuing MQTT
commands. On V230.7 only 43 of 52 entities had arrived at the initial
check. Its scheduler defers discovery during repeated changes of the
output enables. Continuous switching may prolong that deferral. Command
retries are performed by the test client, not automatically by the MCU.

Repeating the V230.7 / 2024 comparison with `--idle` and no browser
requests reproduced the 125.5 W difference at the same time. HTTP client
traffic is not required to reproduce it. The cause remains unresolved.
The idle trace, like the loaded trace, includes a 54.971 ms difference in
the first PB14 transition. This observation alone does not establish a
cause. Resolve this and the fault-recovery timing differences before any
hardware testing involving live outputs.

Both final MCU images installed the 679,696-byte 2024 radio target in
Marsemu. Each transfer used 443 acknowledged blocks and 1,771 BLE data
writes. Both returned to the original normal advertisement and answered
the device-information query before and after maintenance. Neither MCU
reset, lost UART bytes or reported an AFE trip during these transfers.
No physical flash or real battery was used.
