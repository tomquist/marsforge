"""Fixed-size HMA-1 V230/V232 application string edits. Offsets include the bootloader."""

import re

from .profile.targets import LOCAL

KEYS = frozenset({"mqtt_topic_root", "mqtt_keepalive_s", "ble_advertising_units"})

# Keep the firmware's printf parameters, line endings and terminating NUL.
# The same topic occurs in subscription, self-check, telemetry and input parsing.
_HAME = b"hame_energy"
_MARSTEK = b"marstek_energy"
_SUB = b'AT+QMTSUB=0,1,"%s/%%s/App/%%s/ctrl",0'
_ECHO = b'AT+QMTPUB=0,0,0,0,"%s/%%s/App/%%s/ctrl",5,"cd=01"'
_PUBLISH = b'AT+QMTPUB=0,0,0,0,"%s/%%s/device/%%s/ctrl",%%d,"%%s"'
_TOPIC_STRINGS = (
    _SUB % _HAME + b"\r\n",
    _SUB % _MARSTEK + b"\r\n",
    _ECHO % _HAME + b"\r\n",
    _ECHO % _MARSTEK + b"\r\n",
    _PUBLISH % _MARSTEK + b"\r\n",
    _PUBLISH % _HAME + b"\r\n",
    _MARSTEK + b"/%s/App/%s/",
    _HAME + b"/%s/App/%s/",
    _MARSTEK + b"/%s/App/%s/",
    _SUB % _MARSTEK + b',"marstek_energy/%s/App/%s/ctrl",0\r\n',
)


def _integer(options, name, low, high):
    value = options[name]
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer in {low}..{high}")
    return value


def edits(options: dict, mapping=LOCAL.communications) -> list[tuple[int, bytes, bytes]]:
    """Return offset, expected and replacement for each non-default setting."""
    unknown = options.keys() - KEYS
    if unknown:
        raise ValueError(f"Unknown settings: {unknown}")
    result = []
    if "mqtt_topic_root" in options:
        root = options["mqtt_topic_root"]
        if not isinstance(root, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,11}", root):
            raise ValueError("mqtt_topic_root requires 1..11 ASCII letters, digits, '-' or '_'")
        offsets = (*mapping.subscriptions, *mapping.echoes, *mapping.publications,
                   *mapping.parsers, mapping.dual_subscription)
        for offset, template in zip(offsets, _TOPIC_STRINGS, strict=True):
            old = template + b"\0"
            new = old.replace(_HAME, root.encode()).replace(_MARSTEK, root.encode())
            if old != new:
                result.append((offset, old, new.ljust(len(old), b"\0")))
    if "mqtt_keepalive_s" in options:
        seconds = _integer(options, "mqtt_keepalive_s", 10, 99)
        if seconds != 60:
            fmt = b'AT+QMTCFG="keepalive",0,%d\r\n\0'
            result.append((mapping.keepalive, fmt % 60, fmt % seconds))
    if "ble_advertising_units" in options:
        units = _integer(options, "ble_advertising_units", 100, 999)
        if units != 150:
            fmt = b"AT+QBLEADVPARAM=%d,%d\r\n\0"
            result.append((mapping.advertising, fmt % (150, 150), fmt % (units, units)))
    return sorted(result)
