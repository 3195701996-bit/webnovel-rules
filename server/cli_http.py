"""Desktop CLI listener using Werkzeug's streaming WSGI request handler."""
from contextlib import ExitStack, contextmanager, suppress
import signal
import socket
from socketserver import TCPServer
from threading import Condition

from werkzeug.serving import ThreadedWSGIServer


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


class DesktopHTTPServer(ThreadedWSGIServer):
    timeout = 0.25  # Check for shutdown even when no clients are connecting.

    def __init__(self, host, port, app):
        self._requests = set()
        self._changed = Condition()
        super().__init__(host, port, app)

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
            # Wake stalled socket reads/writes so upload handlers can release
            # their staging files before the CLI invokes the runtime stop hooks.
            for request in self._requests:
                with suppress(OSError):
                    request.shutdown(socket.SHUT_RDWR)
            if not self._changed.wait_for(lambda: not self._requests, timeout=1):
                self.log("warning", "%d HTTP request(s) still exiting", len(self._requests))
