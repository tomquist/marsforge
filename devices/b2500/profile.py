"""Marstek B2500 HMA-1 V230/V232, raw MCU flash image."""
import re

STOCK = 'c7e818e2b0008533c19ae286f5d023e207e840ae7e2f6e171fe9cda22531eb2c'
V230 = '73d8f642a08dfed39b4f64090fb85d81498ca91f812fb22de657dcafd95a1a3f'
VERSIONS = {V230: 230, STOCK: 232}
SIZE = 0x30000
APP = 0x7800


def hostname(value, limit):
    if (not isinstance(value, str) or len(value) > limit or
            not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label)
                    for label in value.split('.'))):
        raise ValueError(f'expected a hostname or IPv4 address up to {limit} characters')
    return value.encode('ascii')


def network(image, options, version=232):
    if 'mqtt_port' in options and 'mqtt_host' not in options:
        raise ValueError('mqtt_port requires mqtt_host')
    if 'mqtt_host' in options:
        host = hostname(options['mqtt_host'], 63)
        port = options.get('mqtt_port', 8883)
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError('invalid MQTT port')
        # Replace the three argument loads and ADR before sprintf with
        # MOVW r1,#0xfe00 / MOVT r1,#0x0802 / NOP. The constant format
        # needs no varargs. Preserve the destination load and call.
        command = b'AT+QMTOPEN=0,"' + host + b'",' + str(port).encode() + b'\r\n\0'
        yield (0x1851e if version == 230 else 0x1876a), bytes.fromhex('ef48 b0f8263b eb4a efa1'), bytes.fromhex('4ff60061 c0f60201 00bf')
        yield 0x2fe00, b'\xff' * len(command), command

    if 'http_domain' in options:
        domain = hostname(options['http_domain'], len('hamedata.com'))
        # Keep the region argument and every subsequent printf conversion.
        for offset, prefix in [(0x2f7f8, b'%s'), (0x2f840, b'eu'), (0x2f890, b'%s'),
                               (0x2f8e8, b'%s'), (0x2fbac, b'%s')]:
            if offset == 0x2fbac and options.get('private_clock'):
                continue  # reliability.edits supplies the full URL
            if version == 230:
                offset -= 0x2ac
            start = (b'AT+QHTTPCFG="url","' if offset not in (0x2fbac, 0x2f900) else b'') + b'http://' + prefix + b'.'
            end = image.index(b"\0", offset)
            old = image[offset:end]
            if not old.startswith(start + b"hamedata.com/"):
                raise ValueError("unexpected HTTP format")
            yield offset, old, old.replace(b"hamedata.com", domain).ljust(len(old), b"\0")
