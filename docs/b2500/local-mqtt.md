# Direct local MQTT on HMA-1 V232.2

**CT002 regression.** This recipe and the discovery build failed to deliver power on one simulated device ID where stock passed. See [the paired runs](discovery.md#ct002-and-discovery-together).

For automatic setup and periodic updates see [native MQTT discovery](discovery.md).

This is an opt-in MCU experiment for the exact stock fingerprint in
[the trial](../../verification/b2500/local-json/results.json). The MCU itself
formats numeric JSON arrays. Home Assistant can request and interpret
the readings through its MQTT integration. No translating process or
discovery publisher is involved. Keep the standard recipe for clients
such as hm2mqtt that expect the original key=value reports.

**Emulation only.** The stock radio still needs working credentials, TLS
and a trusted broker. Pointing the MCU at a different broker does not
provision any of these. Never forward vendor credentials to third parties.
Real hardware, radio authentication and a running Home Assistant instance
have not been validated. Physical page export is blocked for this recipe.

## Run the experiment

Use the [Marsemu checkout](v4.md#reproduce) and an empty output directory.

```sh
mkdir -p local
python -m marsforge b2500 trial "$B2500_STOCK" recipes/b2500/local.json local/json
python -m b2500.monitor local/json/capture.txt --json
python -m b2500.space --bundle local/json
```

[The recipe](../../recipes/b2500/local.json) moves the application MQTT
destination to mqtt.home.arpa on port 8883. It replaces the vendor domain
in five application HTTP URLs with home.arpa, retaining region prefixes.
The trial uses simulated MQTT and a single offline HTTP response for the
EU clock request. All other HTTP requests get 404 on the candidate.
The stock comparison uses Marsemu's usual simulated services.

The [captured reports](../../verification/b2500/local-json/capture.txt) show
50% charge, 532 W input, 90 W output and 46.326 V pack voltage.
A separate loopback broker test received all three native arrays using
Marsemu's broker redirection. This bypasses actual radio TLS provisioning.
The [size report](../../verification/b2500/local-json/space.json) shows 232 B
of trailing padding used, leaving 292 B across four gaps.

## Home Assistant example

The optional [package](local-mqtt.yaml) targets one 14-cell main pack.
It uses built-in MQTT actions and trigger-based template sensors. For a
local simulator connected to the same broker as Home Assistant, replace
both DEVICE_ID placeholders with the 32-character ID from the emulator's
subscription. Use a unique MQTT namespace and credentials scoped to this
device. The App topic accepts writes, so restrict publisher access.

If Home Assistant packages are enabled, put the YAML in the packages
directory. Otherwise include it under the existing homeassistant section
in configuration.yaml, adjusting the path as needed.

```yaml
homeassistant:
  packages:
    marsforge: !include local-mqtt.yaml
```

Validate configuration before reloading. The included automation requests
three reports once per minute, three seconds apart, without retaining
requests. Disable other pollers during the trial. The templates ignore
unrelated reports. Values may remain stale when messages stop. Do not
use them for safety or power control. The YAML and Jinja expressions
were tested against captured payloads outside Home Assistant.

## Wire format

Send to `marsforge/HMA-1/App/DEVICE_ID/ctrl` and subscribe to
`marsforge/HMA-1/device/DEVICE_ID/ctrl`. Index zero identifies the report.
The [field lists](../../devices/b2500/local_json.py) define all subsequent
positions. Do not combine positions across reports.

| Request | Array length | Selected zero-based indexes |
|---|---:|---|
| cd=1 | 85 | 3 and 4 solar watts, 5 charge percent, 17 and 18 output watts |
| cd=13 | 49 or 51 | 1–16 main cell mV, 17–48 extension slots, optional 49 host balance mask and 50 battery status |
| cd=16 | 35 | 24 pack mV, 25 pack mA, 33 and 34 raw heatsink ADC counts |

The runtime formatter splits hours and minutes and omits the fc string.
An unsuccessful balance read leaves a complete 49-element array. Missing
balance fields mean unknown. A zero mask does not rule out automatic
balancing. The firmware still uses the original read commands and other
message formats. There is no automatic Home Assistant discovery.

## Remaining cloud dependencies

The MCU still runs its HTTP routines. The clock request needs a valid
reply from the [local clock service](reliability.md) or an equivalent
responder. Configure local DNS and an isolated HTTP endpoint for the
regional hostname, such as eu.home.arpa. Serve only the expected clock
route and never proxy other requests upstream. The local domain also
receives other requests which may include identifiers. Restrict network
egress separately. A short emulation cannot prove absence of all cloud
traffic or long-term behavior without the vendor services.

In a 45-second negative trial with the same patched image, the emulator
returned HTTP 404 for every request. MQTT subscribed at 18.74 seconds.
The MCU attempted 46 HTTP GETs and produced none of the three requested
JSON replies. Removing the time service without replacing the retry logic
would break this workflow.
