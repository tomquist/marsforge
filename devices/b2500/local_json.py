"""V232 numeric MQTT frames for local consumers. Array element zero is the report ID."""
import json

RUNTIME = ("p1 p2 w1 w2 pe vv sv cs cd am o1 o2 do lv cj kn g1 g2 b1 b2 md "
           "d1 e1h e1m f1h f1m h1 d2 e2h e2m f2h f2m h2 d3 e3h e3m f3h f3m h3 "
           "sg sp st tl th tc tf id a0 a1 a2 l0 l1 c0 c1 bc bs pt it m0 m1 m2 m3 "
           "d4 e4h e4m f4h f4m h4 d5 e5h e5m f5h f5m h5 lmo lmi lmf uv sm bn ct_t tc_dis ws fktc").split()
CELLS = [f"{pack}{i:x}" for pack in "abc" for i in range(16)]
ELECTRICAL = ("p1 p2 m1 m2 c1 c2 w1 w2 e1 e2 o1 o2 i1 i2 c3 c4 g1 g2 sg sp st ps "
              "bb bv bc sb sv sc lb lv lc ct_t").split()
FIELDS = {1: RUNTIME, 13: CELLS, 16: ELECTRICAL + ["ntc1", "ntc2"]}


def unpack(line):
    row = json.loads(line)
    if (not isinstance(row, list) or not row or
            any(type(n) is not int or not -(2**31) <= n < 2**31 for n in row)):
        raise ValueError("invalid numeric frame")
    keys = FIELDS.get(row[0])
    if row[0] == 13 and len(row) == 51:
        keys = CELLS + ["bal", "bstat"]
    if not keys or len(row) != len(keys) + 1:
        raise ValueError("unknown report or invalid length")
    return dict(zip(keys, row[1:]))


def frame(number, count):
    return b"[" + str(number).encode() + b",%d" * count + b"]"


def edits(image):
    for offset, number in [(0x2F180, 1), (0x2F690, 13)]:
        old = image[offset:].split(b"\0", 1)[0]
        fmt = frame(number, len(FIELDS[number]))
        if number == 1:
            # Consume the fc string argument without emitting any text. Every
            # later integer must keep its original position in sprintf's varargs.
            before_id = len(frame(1, RUNTIME.index("id"))) - 1
            fmt = fmt[:before_id] + b"%.0s" + fmt[before_id:]
        if old.count(b"%d") != fmt.count(b"%d") or old.count(b"%s") != fmt.count(b"%.0s") or len(fmt) >= len(old):
            raise ValueError("unexpected report layout")
        yield offset, old, fmt.ljust(len(old), b"\0")


def as_pairs(line):
    """Reuse the existing report decoders for native numeric MQTT frames."""
    if line.lstrip().startswith("["):
        return ",".join(f"{key}={value}" for key, value in unpack(line).items())
    return line
