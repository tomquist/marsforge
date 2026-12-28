"""One inbound HTTP connection on the virtual LAN of a stock FC41D."""
from http.client import HTTPResponse
from io import BytesIO


class WebPeer:
    """Drive the TCP client only. The caller advances the simulated device."""

    def __init__(self, radio, port=80):
        self.data = bytearray()
        self.closed = False
        self.connection = radio.lan.connect(port)
        self.connection.on_data = self.data.extend
        self.connection.on_close = self._closed

    def _closed(self):
        self.closed = True

    def send(self, request):
        # The LAN queues bytes until the handshake completes.
        self.connection.send(request)

    def close(self):
        self.connection.close()

    def makefile(self, mode):
        # HTTPResponse expects a socket. Only the captured wire data is read.
        return BytesIO(self.data)

    def response(self):
        if not self.closed:
            raise TimeoutError(f'HTTP connection still open after {len(self.data)} bytes')
        result = HTTPResponse(self)
        result.begin()
        return result
