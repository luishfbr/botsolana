import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from botsolana.dashboard.health import is_healthy


class _Ok(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200 if self.path == "/healthz" else 404)
        self.end_headers()

    def log_message(self, *_args: object) -> None:
        return


def test_healthy_when_endpoint_answers() -> None:
    server = HTTPServer(("127.0.0.1", 0), _Ok)
    thread = threading.Thread(target=server.handle_request)
    thread.start()
    try:
        assert is_healthy(server.server_address[1])
    finally:
        thread.join()
        server.server_close()


def test_unhealthy_when_nothing_listens() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    assert not is_healthy(port)
