"""Bind HTTP sockets without a reverse lookup of their numeric address."""
from socketserver import TCPServer


def bind_without_reverse_dns(server):
    TCPServer.server_bind(server)
    if isinstance(server.server_address, tuple):
        server.server_name, server.server_port = server.server_address[:2]
    else:  # Werkzeug's explicit Unix socket mode.
        server.server_name, server.server_port = server.host, server.port


def make_threaded_server(host, port, application):
    # Keep Werkzeug optional until a host actually selects this backend.
    from werkzeug.serving import ThreadedWSGIServer

    class NumericThreadedServer(ThreadedWSGIServer):
        def server_bind(self):
            bind_without_reverse_dns(self)

    return NumericThreadedServer(host, port, application)
