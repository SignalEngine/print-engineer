import http.client
import http.server
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import viewer_relay  # noqa: E402


class Viewer(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = f"{self.headers['Host']} {self.headers.get('Origin')} {self.path}".encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def serving(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_host_is_rewritten_and_origin_dropped():
    viewer = serving(http.server.ThreadingHTTPServer(("127.0.0.1", 0), Viewer))
    relay = serving(viewer_relay.server(("127.0.0.1", 0), viewer.server_address))
    try:
        c = http.client.HTTPConnection(*relay.server_address, timeout=10)
        c.request("GET", "/x?t=1", headers={"Host": "phone.example", "Origin": "https://phone.example"})
        assert c.getresponse().read().decode() == f"127.0.0.1:{viewer.server_address[1]} None /x?t=1"
    finally:
        relay.shutdown()
        viewer.shutdown()


def test_both_addresses_are_required():
    for argv in ([], ["--listen", "127.0.0.1:1"], ["--listen", "1234", "--viewer", "127.0.0.1:1"]):
        with pytest.raises(SystemExit):
            viewer_relay.main(argv)


class NotModified(Viewer):
    def do_GET(self):
        self.send_response(304)
        self.end_headers()


def test_304_gets_no_body_and_chunked_upload_is_refused():
    viewer = serving(http.server.ThreadingHTTPServer(("127.0.0.1", 0), NotModified))
    relay = serving(viewer_relay.server(("127.0.0.1", 0), viewer.server_address))
    try:
        c = http.client.HTTPConnection(*relay.server_address, timeout=10)
        c.request("GET", "/x")
        r = c.getresponse()
        assert r.status == 304 and r.getheader("Transfer-Encoding") is None and r.read() == b""
        c = http.client.HTTPConnection(*relay.server_address, timeout=10)
        c.request("POST", "/x", body=iter([b"hello"]), encode_chunked=True)
        assert c.getresponse().status == 411
    finally:
        relay.shutdown()
        viewer.shutdown()
