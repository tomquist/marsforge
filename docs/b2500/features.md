# V232 communications settings

The example below changes three application settings. Each one is optional.
Omit a key to preserve the stock setting.

```json
{
  "mqtt_topic_root": "plant",
  "mqtt_keepalive_s": 30,
  "ble_advertising_units": 200
}
```

| Key | Accepted value | Effect |
| --- | --- | --- |
| `mqtt_topic_root` | 1–11 ASCII letters, digits, underscores or hyphens | Routes both stock topic families to one broker namespace. |
| `mqtt_keepalive_s` | Integer 10–99 | Requests this MQTT keepalive interval in seconds from the FC41D, stock 60. Shorter intervals can help detect stale sessions at the cost of more idle traffic. |
| `ble_advertising_units` | Integer 100–999 | Sets both FC41D advertising interval parameters to this raw value, stock 150. The radio determines the resulting cadence. |

The ranges reflect the available space and fixed field widths. The BLE
setting affects the application only. The bootloader keeps its own defaults.

## Routing

For the example above, a broker client sends requests to
`plant/HMA-1/App/<device-id>/ctrl` and receives telemetry on
`plant/HMA-1/device/<device-id>/ctrl`. The patch updates ten strings, including
the incoming topic checks, MQTT subscriptions, self-check publications and
telemetry destinations. The topic change requires matching client settings
and broker ACLs. The stock app may lose access. A topic prefix offers no
authentication. Keep write access to the App topic restricted.

In an offline Marsemu run with these three options, the MCU configured
keepalive 30 and BLE parameters 200,200. After subscribing under `plant`,
it answered `cd=13` with cell voltages, `cd=16` with electrical measurements
and `cd=01` with runtime status. These checks cover the UART commands and
emulated MQTT traffic. Radio timing, broker disconnect detection and real
TLS handshakes remain untested.
