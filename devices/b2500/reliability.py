"""HMA-1 cloud clock privacy and FC41D HTTP timeout settings."""

from .profile import hostname
from .profile.targets import LOCAL

KEYS = frozenset({"private_clock", "http_timeout_s"})

_DATE = (b"http://%s.hamedata.com/app/neng/getDateInfo%s.php?"
         b"uid=%s&fcv=%s&aid=%s&sv=%d&sbv=%d&mv=%d\0")


def edits(options, *, target=LOCAL):
    """Use the complete validated recipe to compose the hostname with privacy."""
    changes = []
    private = options.get("private_clock", False)
    if type(private) is not bool:
        raise ValueError("private_clock must be a boolean")
    if private:
        domain = hostname(options.get("http_domain", "hamedata.com"), 12)
        # Keep both region substitutions. Extra arguments to sprintf are unused.
        url = _DATE.split(b"?")[0].replace(b"hamedata.com", domain) + b"?clock=1\0"
        changes.append((target.communications.urls[-1], _DATE, url.ljust(len(_DATE), b"\0")))
    if "http_timeout_s" in options:
        if target is not LOCAL:
            raise ValueError("unmapped HTTP timeout")
        timeout = options["http_timeout_s"]
        if type(timeout) is not int or not 10 <= timeout <= 59:
            raise ValueError("http_timeout_s must be an integer in 10..59")
        # Cloud clock path observed at startup. Leave other HTTP commands unchanged.
        for offset, verb in ((0x12CC8, b"GET"), (0x12CF4, b"READ")):
            fmt = b"AT+QHTTP" + verb + b"=%d\r\n\0"
            changes.append((offset, fmt % 60, fmt % timeout))
    return sorted(changes)
