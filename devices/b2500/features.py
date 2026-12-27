"""Fixed-size HMA-1 V230/V232 application string edits. Offsets include the bootloader."""

import re

KEYS = frozenset({"mqtt_topic_root", "mqtt_keepalive_s", "ble_advertising_units"})

# Keep the firmware's printf parameters, line endings and terminating NUL.
# The same topic occurs in subscription, self-check, telemetry and input parsing.
_HAME = b"hame_energy"
_MARSTEK = b"marstek_energy"
_SUB = b'AT+QMTSUB=0,1,"%s/%%s/App/%%s/ctrl",0'
_ECHO = b'AT+QMTPUB=0,0,0,0,"%s/%%s/App/%%s/ctrl",5,"cd=01"'
_PUBLISH = b'AT+QMTPUB=0,0,0,0,"%s/%%s/device/%%s/ctrl",%%d,"%%s"'
_TOPIC_STRINGS = {
    0x18BBC: _SUB % _HAME + b"\r\n",
    0x18BFC: _SUB % _MARSTEK + b"\r\n",
    0x1AE90: _ECHO % _HAME + b"\r\n",
    0x1AED4: _ECHO % _MARSTEK + b"\r\n",
    0x1B7C8: _PUBLISH % _MARSTEK + b"\r\n",
    0x1B80C: _PUBLISH % _HAME + b"\r\n",
    0x290CC: _MARSTEK + b"/%s/App/%s/",
    0x2918C: _HAME + b"/%s/App/%s/",
    0x291B0: _MARSTEK + b"/%s/App/%s/",
    0x2F63C: _SUB % _MARSTEK + b',"marstek_energy/%s/App/%s/ctrl",0\r\n',
}


def _integer(options, name, low, high):
    value = options[name]
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer in {low}..{high}")
    return value


# Explicit offsets verified against both stock binaries. Never search and
# replace arbitrary occurrences (the bootloader shares the BLE string).
_V230 = {
    0xA3C8: 0xA268, 0x18BBC: 0x18970, 0x18BFC: 0x189B0, 0x1AC84: 0x1AA38,
    0x1AE90: 0x1AC44, 0x1AED4: 0x1AC88, 0x1B7C8: 0x1B57C, 0x1B80C: 0x1B5C0,
    0x290CC: 0x28CD8, 0x2918C: 0x28D98, 0x291B0: 0x28DBC, 0x2F63C: 0x2F390,
}


def edits(options: dict, version=232) -> list[tuple[int, bytes, bytes]]:
    """Return offset, expected and replacement for each non-default setting."""
    unknown = options.keys() - KEYS
    if unknown:
        raise ValueError(f"Unknown settings: {unknown}")
    result = []
    if "mqtt_topic_root" in options:
        root = options["mqtt_topic_root"]
        if not isinstance(root, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,11}", root):
            raise ValueError("mqtt_topic_root requires 1..11 ASCII letters, digits, '-' or '_'")
        for offset, template in _TOPIC_STRINGS.items():
            old = template + b"\0"
            new = old.replace(_HAME, root.encode()).replace(_MARSTEK, root.encode())
            if old != new:
                result.append((offset, old, new.ljust(len(old), b"\0")))
    if "mqtt_keepalive_s" in options:
        seconds = _integer(options, "mqtt_keepalive_s", 10, 99)
        if seconds != 60:
            fmt = b'AT+QMTCFG="keepalive",0,%d\r\n\0'
            result.append((0x1AC84, fmt % 60, fmt % seconds))
    if "ble_advertising_units" in options:
        units = _integer(options, "ble_advertising_units", 100, 999)
        if units != 150:
            fmt = b"AT+QBLEADVPARAM=%d,%d\r\n\0"
            result.append((0xA3C8, fmt % (150, 150), fmt % (units, units)))
    if version == 230:
        result = [(_V230[pos], old, new) for pos, old, new in result]
    return sorted(result)
