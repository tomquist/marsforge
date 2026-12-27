"""Fingerprint B2500 images and build portable, application-only literal edits."""
import hashlib
import json
from pathlib import Path
import re
import struct

from .features import _integer
from .profile import hostname

CATALOG = json.loads(Path(__file__).with_name('catalog.json').read_text())
PORTABLE = {'ble_advertising_units', 'mqtt_keepalive_s', 'http_domain'}


def identify(image):
    entry = CATALOG.get(hashlib.sha256(image).hexdigest())
    if not entry:
        raise ValueError('unknown stock image fingerprint')
    app = entry['app']
    if app:
        size, checksum = struct.unpack_from('<II', image, app-2048)
        if size > len(image)-app or checksum != (~sum(image[app:app+size]) & 0xffffffff):
            raise ValueError('invalid stock application checksum')
    return entry


def commands(image, app):
    patterns = [rb'AT\+QBLEADVPARAM=\d{3},\d{3}\r\n\x00',
                rb'AT\+QMTCFG="keepalive",0,\d{2}\r\n\x00']
    for pattern in patterns:
        matches = list(re.finditer(pattern, image[app:]))
        if len(matches) != 1:
            raise ValueError('expected one application command')
        yield app + matches[0].start(), matches[0].group()


def portable(image, entry, options):
    if entry['layout'] == 'migration':
        raise ValueError('migration utility, no normal battery application to patch')
    if options.keys() - PORTABLE:
        raise ValueError('this build supports BLE interval, keepalive and HTTP domain only')
    app = entry['app']
    (ble, adv), (mqtt, keep) = commands(image, app)
    if 'ble_advertising_units' in options:
        value = _integer(options, 'ble_advertising_units', 100, 999)
        yield ble, adv, f'AT+QBLEADVPARAM={value},{value}\r\n\0'.encode()
    if 'mqtt_keepalive_s' in options:
        value = _integer(options, 'mqtt_keepalive_s', 10, 99)
        yield mqtt, keep, f'AT+QMTCFG="keepalive",0,{value}\r\n\0'.encode()
    if 'http_domain' in options:
        domain = hostname(options['http_domain'], 12)
        if len(domain) != 12:
            raise ValueError('portable HTTP domain must be exactly 12 ASCII characters')
        for match in re.finditer(rb'(?<=\.)hamedata\.com(?=/)', image[app:]):
            yield app + match.start(), match.group(), domain
