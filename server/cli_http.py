"""Desktop CLI listener using Werkzeug's streaming WSGI request handler."""
from contextlib import ExitStack, contextmanager, suppress
from io import BufferedReader, RawIOBase
import signal
import socket
from socketserver import TCPServer
from threading import Condition, Event
from time import monotonic

from werkzeug.serving import ThreadedWSGIServer, WSGIRequestHandler


@contextmanager
def shutdown_signals():
    """Let the CLI main thread finish its normal cleanup on console/service stop."""
    stopping = False

    def request_stop(signum, frame):
        nonlocal stopping
        stopping = True

    signals = [signal.SIGINT, signal.SIGTERM]
    if hasattr(signal, "SIGBREAK"):
        signals.append(signal.SIGBREAK)
    with ExitStack() as restore:
        for sig in signals:
            previous = signal.signal(sig, request_stop)
            restore.callback(signal.signal, sig, previous)
        yield lambda: stopping


class _RequestInput(RawIOBase):
    """Poll for cancellation below the buffer used for headers and body data."""

    def __init__(self, connection, cancelled):
        super().__init__()
        self.connection = connection
        self.cancelled = cancelled

    def readable(self):
        return True

    def fileno(self):
        return self.connection.fileno()

    def readinto(self, buffer):
        idle = self.connection.gettimeout()
        deadline = monotonic() + idle
        try:
            while not self.cancelled.is_set():
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError("timed out")
                self.connection.settimeout(min(0.2, remaining))
                try:
                    return self.connection.recv_into(buffer)
                except TimeoutError:
                    # Retry the raw receive. No timeout reaches BufferedReader
                    # while it is assembling a partial line or body block.
                    continue
            raise ConnectionAbortedError("CLI listener stopped")
        finally:
            # Werkzeug writes responses through the same socket.
            self.connection.settimeout(idle)


class _DesktopRequestHandler(WSGIRequestHandler):
    def setup(self):
        super().setup()
        # No HTTP bytes have been read yet. Retain Werkzeug's response writer.
        self.rfile.close()
        self.rfile = BufferedReader(_RequestInput(self.connection, self.server.cancel_reads))


class DesktopHTTPServer(ThreadedWSGIServer):
    timeout = 0.25  # Check for shutdown even when no clients are connecting.

    def __init__(self, host, port, app):
        self._requests = set()
        self._changed = Condition()
        self.cancel_reads = Event()
        super().__init__(host, port, app, handler=_DesktopRequestHandler)

    def server_bind(self):
        # HTTPServer.server_bind also calls getfqdn(), which can stall startup.
        TCPServer.server_bind(self)
        if isinstance(self.server_address, tuple):
            self.server_name, self.server_port = self.server_address[:2]
        else:  # Existing --debug Unix socket mode has no TCP address.
            self.server_name, self.server_port = self.host, self.port

    def serve_until(self, stopping):
        while not stopping():
            with self._changed:
                # Leave excess connections in the listen backlog, before creating
                # threads. Slow streaming uploads share the CLI's 16 request slots.
                available = self._changed.wait_for(lambda: len(self._requests) < 16, self.timeout)
            if available and not stopping():
                self.handle_request()

    def process_request(self, request, client_address):
        # Keep the previous host's 120 s idle limit on socket I/O. A client
        # that stops sending headers or a body must eventually free its slot.
        request.settimeout(120)
        with self._changed:
            self._requests.add(request)
        super().process_request(request, client_address)

    def shutdown_request(self, request):
        # socketserver calls this on normal completion and on dispatch failure.
        try:
            super().shutdown_request(request)
        finally:
            with self._changed:
                self._requests.discard(request)
                self._changed.notify_all()

    def server_close(self):
        super().server_close()
        with self._changed:
            if self._changed.wait_for(lambda: not self._requests, timeout=5):
                return
            # A pending receive may outlive cross-thread shutdown on Windows.
            # Readers check this flag even if the socket never becomes ready.
            self.cancel_reads.set()
            for request in self._requests:
                with suppress(OSError):
                    request.shutdown(socket.SHUT_RDWR)
            if not self._changed.wait_for(lambda: not self._requests, timeout=1):
                self.log("warning", "%d HTTP request(s) still exiting", len(self._requests))
