# Home Assistant controls for HMA-1 V230.7 and V232.2

The [controls recipe](../../recipes/b2500/controls.json) adds five settings
and a cell spread sensor to [native discovery](discovery.md). It targets
the exact V230.7 and V232.2 MCU images in the simulator. The radio
firmware stays unchanged. On V230.7 the MCU defers energy counter saves
during a [radio reply window](discovery.md#v2307-verification).

| Entity | Effect | Readback | Storage |
| --- | --- | --- | --- |
| Full battery passthrough | Selects full-pack routing preference. Off selects the alternate route, which can still export. | `fktc` | Flash |
| Surplus feed-in | Permits export when on. Disabled in HA by default. | `tc_dis` inverted | Flash |
| Charge first | Prioritizes filling the pack before discharging. Off allows simultaneous operation. | `cs` | Volatile command |
| Adaptive power | Enables meter-based regulation. Requires a configured meter. | `md` | Volatile command |
| Discharge depth | Sets depth of discharge from 0 to 100%. A higher value allows deeper discharge. | `do` | Volatile command |
| Cell spread | Highest minus lowest voltage across the main pack's 14 cells in mV. | Cell report | Read only |

The two routing settings can affect power flow immediately. Avoid cycling
flash settings in automations. Only permit export where allowed and
independently limited. Disabling an entity in HA leaves the device setting
unchanged. See [routing](passthrough.md) for what the flags establish.

## Balancing

Charge first can help the pack reach full charge. It cannot start a
balancing cycle. The stock monitor controls automatic balancing. The
reported mask can stay zero while the model bleeds a cell. Use the spread,
individual cell readings and [monitor flags](balance.md) together.
This build does not change bleed current, cell selection or thresholds.

## MQTT behavior and limitations

The MCU advertises 30 sensors, four switches and one number. The six extra
announcements occupy unused slots in the third discovery round. They use
the same meter deferrals and transmit guard. No extra state polling is needed.
HA sends a non-retained stock command to
`marsforge/HMA-1/App/<id>/ctrl` and reads the next periodic `mf/<id>/1`
report. Allow at least one full reporting interval. The control entities
can retain stale displayed values after a disconnect. Check the expiring
sensors for fresh readings before relying on a setting.

Use a private test broker. Restrict command publishes to trusted clients.
The stock parser accepts other commands on this same topic, so granting
write access grants more than these five actions. Restrict discovery writes
as well. Never retain commands. On rollback remove the retained configs for
this device from `homeassistant/<component>/<id>/<index>/config`.
Sensors use indices 0–29, switches 30–33 and the number 34. When returning
to sensor-only discovery clear just 29–34. Firmware rollback alone leaves
broker records and persistent settings intact.

## V230.7 emulator checks

Use the original V230.7 image and a fresh output directory for each build.
The stock comparison requests key-value reports. The MCU patches publish
their own JSON readbacks. Compare the five reported settings after each
round, including the inverted `tc_dis` value.

```sh
python -m tools.stock_controls "$B2500_V230"
python -m marsforge b2500 trial "$B2500_V230" recipes/b2500/controls.json lab-controls
python -m tools.verify_controls lab-controls --strict --trace
python -m tools.verify_controls lab-controls --strict --trace --retry-unconfirmed
python -m marsforge b2500 trial "$B2500_V230" recipes/b2500/adaptive.json lab-adaptive
python -m tools.verify_controls lab-adaptive --strict --trace
```

In strict Marsemu [stock](../../verification/b2500/compact-mqtt/stock-writes.json)
and the [adaptive build](../../verification/b2500/compact-mqtt/adaptive-write.json)
confirmed all five changes and restores on the first attempt. The
[controls-only build](../../verification/b2500/compact-mqtt/controls-write.json)
still reported `md=1` at 101.92 s after requesting `md=0`. One repeat
confirmed `md=0` at 113.66 s. None of these trials logged a UART loss.
The stock and controls-only command rounds start at 65 and 85 seconds.
The adaptive build waits ten seconds longer for its extra announcements.

The test client defaults to a single attempt. The optional
`--retry-unconfirmed` waits for a new report and repeats only mismatched
settings once. The MCU and Home Assistant do not retry automatically.
A missed readback is not proof that a command was lost. Avoid repeatedly
writing flash-backed settings.

## V232.2 emulator checks

Use the [discovery environment](discovery.md) and a fresh output directory.

```sh
python -m tools.build_discovery
python -m marsforge b2500 build "$B2500_STOCK" recipes/b2500/controls.json lab-controls
python -m b2500.verify "$B2500_STOCK" lab-controls/patched.bin --recipe recipes/b2500/controls.json
python -m tools.verify_controls lab-controls
python -m tools.discovery_broker lab-controls
python -m b2500.ota lab-controls
python -m tools.meter_cadence "$B2500_STOCK" --controls --delay 0
```

With the separate HA test environment run
`python tools/verify_ha_discovery.py --capture verification/b2500/controls/broker.json`.
This harness accepts only reviewed captures because discovery contains templates.

The [Marsemu c6917e9 results](../../verification/b2500/controls/) cover
both directions of each switch and changing depth from 100% to 80% and back.
The firmware returned all five initial settings in a subsequent report.
Home Assistant Core 2024.12.5 replayed the captured configs on loopback.
It emitted the same ten command payloads and measured a synthetic 75 mV
spread. The HA replay and Marsemu command trial run separately.
The CT002 check saw 53 polls in 60 seconds, matching sensor-only discovery
for one ID at zero reply delay. Stock saw 54. All three had a 1,120 ms
median gap and a 1,140 ms maximum. Simulated OTA and restore each verified
81 pages. Physical power routing, flash persistence across power loss,
radio timing, hardware recovery and protection behavior remain unverified.

The image stays at 196,608 bytes. The local cloud form is already constant,
so the controls build skips the old argument preparation and reuses two
instruction ranges while preserving the literal pool. The table leaves 19
bytes at the image end. The broker open command must fit in 48 bytes including
the terminator. Overlapping edits fail the build.
