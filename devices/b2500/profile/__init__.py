"""Marstek B2500 HMA-1 V230/V232, raw MCU flash image."""
import re
from struct import pack

from .targets import BASIC, LOCAL, TARGETS

STOCK = LOCAL.sha256
V230 = BASIC.sha256
VERSIONS = {sha: target.version for sha, target in TARGETS.items()}
SIZE = 0x30000
APP = 0x7800


def hostname(value, limit):
    if (not isinstance(value, str) or len(value) > limit or
            not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label)
                    for label in value.split('.'))):
        raise ValueError(f'expected a hostname or IPv4 address up to {limit} characters')
    return value.encode('ascii')


def _format_address(offset):
    """Load the selected command's flash address into r1 (Thumb MOVW, MOVT)."""
    def move(opcode, value):
        # T3 immediate split into imm4, i, imm3 and imm8.
        first = opcode | ((value >> 1) & 0x400) | (value >> 12)
        second = ((value & 0x700) << 4) | 0x100 | (value & 0xff)
        return pack('<HH', first, second)

    if not APP <= offset < SIZE:
        raise ValueError('MQTT command outside application')
    address = 0x08000000 + offset
    return move(0xf240, address & 0xffff) + move(0xf2c0, address >> 16) + b'\x00\xbf'


def network(image, options, mapping=LOCAL.communications):
    if 'mqtt_port' in options and 'mqtt_host' not in options:
        raise ValueError('mqtt_port requires mqtt_host')
    if 'mqtt_host' in options:
        host = hostname(options['mqtt_host'], 63)
        port = options.get('mqtt_port', 8883)
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError('invalid MQTT port')
        # Replace the three argument loads and ADR before sprintf with
        # a load of the mapped string address. The constant format
        # needs no varargs. Preserve the destination load and call.
        command = b'AT+QMTOPEN=0,"' + host + b'",' + str(port).encode() + b'\r\n\0'
        yield mapping.mqtt_open, bytes.fromhex('ef48 b0f8263b eb4a efa1'), _format_address(mapping.mqtt_command)
        yield mapping.mqtt_command, b'\xff' * len(command), command

    if 'http_domain' in options:
        domain = hostname(options['http_domain'], len('hamedata.com'))
        # Keep the region argument and every subsequent printf conversion.
        for offset, prefix in zip(mapping.urls, (b'%s', b'eu', b'%s', b'%s', b'%s'), strict=True):
            clock = offset == mapping.urls[-1]
            if clock and options.get('private_clock'):
                continue  # reliability.edits supplies the full URL
            start = (b'' if clock else b'AT+QHTTPCFG="url","') + b'http://' + prefix + b'.'
            end = image.index(b"\0", offset)
            old = image[offset:end]
            if not old.startswith(start + b"hamedata.com/"):
                raise ValueError("unexpected HTTP format")
            yield offset, old, old.replace(b"hamedata.com", domain).ljust(len(old), b"\0")
