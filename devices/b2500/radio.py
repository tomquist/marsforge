"""Defer V230.7 charge and discharge accounting during an MQTT reply.

The native publisher backdates TX_START by 399 or 400 ms. Accounting
can reach a save between a publish and the reply, even after the timer
guard checked for pending work. During ages 399..500 ms the shared retry
routine returns the pending state unchanged. The guard blocks more
publishes until the stock foreground loop retries the save. Other calls
to the same flash writer (including settings) remain untouched.
"""
from struct import pack

from .balance import _call
from .composition import RETRY
from .profile.targets import BASIC

ENTRY = 0x2FB90
SAVE = 0x25AB4
SITES = (0x1DBCE, 0x1DD66)
# Relocate only the literal pool of native/accounting.s. The first pointer
# names TX_BUSY. Its following halfword holds TX_START.
CODE = RETRY[:-12] + pack('<III', 0x20007C90, 0x20007872, 0x08000001 + SAVE)


def edits(image, options, target):
    if target is not BASIC or options.get('mqtt_discovery') is not True:
        return
    yield ENTRY, b'\xff' * len(CODE), CODE
    # Replace BL save + MOVS r0,#0. The original STRB stores either
    # the pending state (deferred) or zero (stock save completed).
    for site in SITES:
        yield site, _call(site, SAVE) + b'\0\x20', _call(site, ENTRY) + b'\0\xbf'
