"""Private vendor HTTP upload states retired by the integrated dashboard."""
from core.bundles import digest
from .profile.targets import BASIC, LOCAL

# File offsets. The HTTP task starts immediately after the private parser.
# Its clock request and POST completion states share a TBB dispatch table,
# a literal pool and an epilogue. Never allocate over those shared bytes.
_LAYOUTS = {
    BASIC.sha256: (0x13520, 0x13aac, 0x13ea8, 0x14246, 0x14300,
                   'c8dbdee35024029d3bdb165d77db985f18e9e56579a52d99b0fa7d7eab009da5'),
    LOCAL.sha256: (0x13730, 0x13ce4, 0x140c4, 0x1448e, 0x1454c,
                   'c5435f6863705795eb411cc960c95900a16a240eb8c6e20b55971822e4ea0bd7'),
}


def layout(image, target):
    """Return additional slots and edits paired with removing hooks.post_call."""
    parser, task, literals, reset, post, expected = _LAYOUTS[target.sha256]
    if digest(image[parser:post]) != expected:
        raise ValueError('unexpected HTTP task or parser')
    # State 2 no longer calls POST. That call was the only reachable
    # producer of the 3..10 upload states. Route even a stale upload state
    # to the existing state 11 retry path instead of executing payload data.
    table = task + 0x16
    states = bytes.fromhex('06 39 76 83 bb fd fc fb fa f9 f8 f7')
    changes = [(table, states, states[:3] + states[11:] * 9)]
    # Only the state 8 response handler called the private parser. The first
    # upload arm follows state 2's unconditional branch to the epilogue.
    # Preserve the state 11 branch, its destination and all of its literals.
    # The clock path uses 104 bytes starting at the shared literal pool.
    ranges = ((parser, task), (table+0x106, table+0x1ee),
              (table+0x1f2, literals), (literals+104, reset))
    return [(lo, hi-lo) for lo, hi in ranges], changes
