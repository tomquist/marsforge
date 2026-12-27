# Comparing firmware with Marsemu

Use Python with [Marsemu](https://github.com/tomquist/marsemu) installed.
The test uses the Python API from commit `5f222f3ea135450dfa5b287770ae6f50b5a464d8`.
From this project, after building and activating the lab recipe, run

```sh
python -m b2500.verify lab/stock.bin lab/active.bin --recipe recipes/b2500/lab.json --telemetry runtime.txt
python -m b2500.monitor < runtime.txt
```

The optional telemetry file must be new. It receives three lines of simulated
device payloads. The JSON summary on stdout omits identifiers, credentials
and full HTTP queries. For a different configuration, give the verifier the
same recipe used at build time. It checks the stock hash and reproduces the
candidate byte for byte before running either image.

Two worker processes boot fresh B2500 models for 38 virtual seconds each.
Both use the same synthetic MCU identity, 300 W of available solar per input
and a 400 W house load. HTTP, MQTT and socket traffic stay in the emulator.
The verifier observes FC41D commands for BLE advertising, MQTT SSL mode,
keepalive, endpoint and the EU date request. It checks the subscription
and injects three read requests on the actual subscribed topic, starting
six seconds after subscription. It requires the device to publish runtime
(`cd=1`), cell (`cd=13`) and electrical (`cd=16`) reports on the matching
device topic. It checks 14 cell readings, charge and voltage against the
model, then compares charge and solar readings between runs.

This is a fresh-boot integration test. It exercises only the date URL among
the HTTP edits. Marsemu's simulated broker does not authenticate a real TLS
peer or validate your server configuration. The test does not exercise a
hardware installation, recovery after power loss, stored settings migration
or long-term battery behavior.

## Lab recipe result

The paired run passed for the HMA-1 V232 candidate with SHA-256
`098cc4c6705ed9742bff6ce6403bb9057628a91ab2f91c6eed2c6e298434d876`.

| Observed | Stock | Lab |
|---|---|---|
| MQTT open | AWS IoT eu-west-3, port 8883 | mqtt.test, port 8883 |
| MQTT SSL command | enabled | enabled |
| Topic root for requests and replies | marstek_energy | plant |
| MQTT keepalive | 60 s | 30 s |
| Date request host | eu.hamedata.com | eu.lab.test |
| BLE advertising parameters | 150,150 | 200,200 |
| Charge / solar / pack voltage | 50% / 532 W / 46.326 V | 50% / 532 W / 46.326 V |
| Replies decoded | 3 of 3 | 3 of 3 |

## Extended checks

The [V230 lab comparison](../../verification/b2500/v230-lab.json) and
[V232 extended comparison](../../verification/b2500/v232-extended.json) include hashes
and observed AT commands. In both tests stock and candidate returned
50% charge, 532 W solar input and 46.326 V pack voltage.
The V232 extended image SHA-256 is
`76023b271fc797eff4d0b34906d1ab621fc27390262e1d88ebae856b684f1f4b`.

The V232 heatsink patch extends the electrical formatter stack frame
by eight bytes and uses two extra integer arguments. A short Thumb routine
reads the ADC2 DMA buffer at 0x20007e98, slots 3 and 4. In a separate
[thermal test](../../verification/b2500/thermal.txt), setting the channels to 22 and 38 °C
produced 3225 and 2664 counts. Reversing the input temperatures reversed
the MCU's results. The [extended capture](../../tests/b2500/extended.txt) shows both
at 3129 counts at the default 25 °C. These are simulation results. Check
buffer space, stack headroom, radio packet length and thermistor calibration
on the target before relying on them.

The optional duplicate-label repair changes the tail of a diagnostic
format string from h1,h2,h2 to h1,h2,h3. Only the string edit was verified.
The third field's semantics and downstream client compatibility remain
unconfirmed. Omit the option for clients that depend on the old spelling.

## Running all tests

Use a Python 3.12 environment with Marsemu, paho-mqtt 2.1.0 and amqtt
0.11.3. Set B2500_STOCK to the V232 stock path and B2500_V230 to the V230
stock path. After a successful V232 extended trial, run

```sh
B2500_BROKER_IMAGE=experiment/active.bin B2500_MARSEMU=1 python -m unittest discover -v
```

The broker test starts a temporary MQTT server on 127.0.0.1:28731.
Marsemu redirects the emulated FC41D to that broker. Paho polls the MCU
for three reports and publishes Home Assistant discovery. A second client
checks all 78 discovery topics and samples each state group. The test
also toggles the full-battery flag on and off with readback, and serves
the private clock response inside Marsemu. This tests MQTT interoperability.
No external cloud endpoint, physical radio, real TLS handshake or Home
Assistant instance participates. The reconnect test uses a separate offline
Marsemu instance. Without these environment variables, firmware-specific
tests skip automatically.
