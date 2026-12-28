"""Reviewed application slots for the standalone B2500 web server.

All offsets are relative to the stock distribution. Retire only the vendor
HTTP report task and its private strings. Keep the date query, radio startup,
meter, MQTT, BLE and fault handlers. Never expand the distribution file.
"""
from core.bundles import digest
from . import reclaim
from .balance import _call
from .profile.targets import BASIC, LOCAL, TARGETS
from .relay import BINDINGS, HOOKS


def layout(target):
    """Return file offset and available byte count per linker section."""
    if target is not BASIC and target is not LOCAL:
        raise ValueError('web UI requires V230.7 or V232.2')
    post = HOOKS[target.sha256].post
    # The final four bytes before the next function are the HardFault
    # handler referenced from vector 0x780c. They are never spare space.
    fault = BINDINGS[target.sha256].end - 4
    urls = target.communications.urls
    tail = 0x2FB48 if target is BASIC else 0x2FDF4
    return {
        'post': (post, fault - post),
        'packed': (reclaim.layout(target).base, reclaim.CAPACITY),
        'format': (urls[0], urls[-1] - urls[0]),
        'tail': (tail, 0x30000 - tail),
    }


def edits(stock, sections):
    """Yield fixed-length edits for internally linked bytes and UI fragments."""
    target = TARGETS.get(digest(stock))
    slots = layout(target)
    if not isinstance(sections, dict) or sections.keys() - slots.keys():
        raise ValueError('unexpected web section')
    for key, data in sections.items():
        if type(data) is not bytes or len(data) > slots[key][1]:
            raise ValueError(f'invalid or oversized web section {key}')

    # As in the integrated BLE relay, leave stock clock state 2 intact.
    site = HOOKS[target.sha256].post_call
    yield site, _call(site, slots['post'][0]), bytes.fromhex('00bf00bf')
    yield from reclaim.edits(stock, dict(local_json=True, reclaim_flash=True),
                             sections.get('packed', b''))
    # All references to the four report URLs and the POST format lie
    # inside 'post'. The fifth URL starts exactly at the end of 'format'.
    for name in ('post', 'format', 'tail'):
        data = sections.get(name, b'')
        if data:
            pos, _ = slots[name]
            old = b'\xff' * len(data) if name == 'tail' else stock[pos:pos+len(data)]
            yield pos, old, data
