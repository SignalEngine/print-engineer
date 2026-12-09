"""Relay so another machine can reach the cad viewer, which refuses any Host name but its own.

    python3 tools/viewer_relay.py --listen HOST:PORT --viewer HOST:PORT

The relay rewrites Host and drops Origin and Referer. That removes the viewer's host check: the long code in the link is
the only lock. Listen on a loopback address and share it over a private network only, never on the open internet."""
import argparse
import http.client
import http.server

DROPPED = ("host", "origin", "referer", "connection")


def address(text):
    host, _, port = text.rpartition(":")
    if not host or not port.isdigit():
        raise argparse.ArgumentTypeError(f"{text!r} is not HOST:PORT")
    return host, int(port)


def server(listen, viewer):
    class Relay(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _go(self):
            if "Transfer-Encoding" in self.headers:     # framed by Content-Length only; the viewer never streams uploads
                self.close_connection = True
                self.send_error(411, "send a Content-Length body")
                return
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) or None
            headers = {k: v for k, v in self.headers.items() if k.lower() not in DROPPED}
            headers["Host"] = f"{viewer[0]}:{viewer[1]}"
            upstream = http.client.HTTPConnection(*viewer, timeout=600)
            upstream.request(self.command, self.path, body, headers)
            reply = upstream.getresponse()
            self.send_response(reply.status)
            no_body = self.command == "HEAD" or reply.status < 200 or reply.status in (204, 304)
            chunked = reply.getheader("Content-Length") is None and not no_body
            for key, value in reply.getheaders():
                if key.lower() not in ("transfer-encoding", "connection"):
                    self.send_header(key, value)
            if chunked:
                self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            while data := reply.read1(65536):
                self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data) if chunked else data)
                self.wfile.flush()
            if chunked:
                self.wfile.write(b"0\r\n\r\n")
            upstream.close()

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = _go

        def log_message(self, *args):     # the link holds the code: never log it
            pass

    return http.server.ThreadingHTTPServer(listen, Relay)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--listen", type=address, required=True, help="HOST:PORT to listen on, e.g. a loopback address")
    parser.add_argument("--viewer", type=address, required=True, help="HOST:PORT of the cad viewer, as in its link")
    args = parser.parse_args(argv)
    server(args.listen, args.viewer).serve_forever()


if __name__ == "__main__":
    main()
