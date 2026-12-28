"""Stop-and-wait BLE transport for a locally authorized FC41D UART relay."""
from dataclasses import dataclass
from hashlib import sha256
from struct import Struct, unpack_from
from zlib import crc32

BLOCK = 3072
LIMIT = 0xAE000
HEADER = Struct('<4sII')
MAGIC = b'MFQ1'
ACK = Struct('<4sI')
INIT = b'AT+QFOTA="ota/init"'
DONE = b'AT+QFOTA="ota/done"'


@dataclass(frozen=True)
class Plan:
    size: int
    digest: str
    blocks: tuple[str, ...]

    @classmethod
    def from_image(cls, image):
        if not 96 < len(image) <= LIMIT or image[:4] != b'RBL\0':
            raise ValueError('expected a complete FC41D application OTA RBL')
        crc, _, raw, size, header_crc = unpack_from('<5I', image, 76)
        if (image[12:16] != b'app\0' or not raw or len(image) != size + 96 or
                crc32(image[:92]) != header_crc or crc32(image[96:]) != crc):
            raise ValueError('invalid application header, size or CRC')
        return cls(len(image), sha256(image).hexdigest(),
                   tuple(sha256(image[i:i+BLOCK]).hexdigest() for i in range(0, len(image), BLOCK)))


def frames(image):
    Plan.from_image(image)
    for offset in range(0, len(image), BLOCK):
        data = image[offset:offset+BLOCK]
        yield HEADER.pack(MAGIC, offset, len(image)) + data, ACK.pack(MAGIC, offset + len(data))


class Relay:
    """One session. The UART callback must return only after the requested response."""
    def __init__(self, plan, command):
        self.plan = plan
        self.command = command
        self.state = 'new'
        self.offset = 0
        self.hash = sha256()

    def initialize(self):
        if self.state != 'new':
            raise ValueError('session already started')
        self.state = 'failed'
        self.command(INIT + b'\r\n', b'OK\r\n', 30)
        self.state = 'receiving'

    @property
    def frame_size(self):
        return HEADER.size + min(BLOCK, self.plan.size - self.offset)

    def accept(self, frame):
        if self.state != 'receiving':
            raise ValueError('inactive session')
        self.state = 'failed'
        if len(frame) != self.frame_size or HEADER.unpack_from(frame) != (MAGIC, self.offset, self.plan.size):
            raise ValueError('unexpected frame length, offset or image')
        data = frame[HEADER.size:]
        if sha256(data).hexdigest() != self.plan.blocks[self.offset // BLOCK]:
            raise ValueError('block differs from approved image')
        self.command(f'AT+QFOTA="ota/write",{len(data)}\r\n'.encode(), b'>\r\n', 5)
        self.command(data, b'OK\r\n', 10)
        self.hash.update(data)
        self.offset += len(data)
        ack = ACK.pack(MAGIC, self.offset)
        self.command(b'AT+QBLEGATTSNTFY=ff02,8,' + ack.hex().encode() + b'\r\n', b'OK\r\n', 5)
        self.state = 'staged' if self.offset == self.plan.size else 'receiving'

    def finish(self):
        if self.state != 'staged' or self.hash.hexdigest() != self.plan.digest:
            self.state = 'failed'
            raise ValueError('incomplete or incorrect image')
        self.state = 'failed'
        self.command(DONE + b'\r\n', b'OK\r\n', 20)
        self.state = 'submitted'
