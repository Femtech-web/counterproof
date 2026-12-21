"""HTTP boundary for Exposure. One serialized state transition per request."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import sys
import threading
from urllib.parse import parse_qs, unquote, urlsplit

from storage import Store, can_write, check_target, write_route
import validation as v


class Server(ThreadingHTTPServer):
    request_queue_size = 128

    def __init__(self, address, filename):
        self.store = Store(filename)
        self.dashboard = Path(__file__).with_name("dashboard.html").read_bytes()
        self.lock = threading.Lock()
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_request(self, *args):
        # Avoid logging query strings and reduce noise under bulk scans.
        pass

    def read_body(self):
        lengths = self.headers.get_all("Content-Length", [])
        transfer = self.headers.get_all("Transfer-Encoding", [])
        if transfer:
            v.require(not lengths and len(transfer) == 1 and transfer[0].lower() == "chunked")
            chunks = []
            while True:
                line = self.rfile.readline(8192)
                v.require(line.endswith(b"\r\n"))
                size = int(line.partition(b";")[0], 16)
                v.require(size >= 0)
                if not size:
                    while True:
                        trailer = self.rfile.readline(8192)
                        v.require(trailer.endswith(b"\r\n"))
                        if trailer == b"\r\n":
                            return b"".join(chunks)
                chunks.append(self.rfile.read(size))
                v.require(self.rfile.read(2) == b"\r\n")
        if not lengths:
            return b""
        v.require(len(lengths) == 1 and lengths[0].isascii() and lengths[0].isdigit())
        length = int(lengths[0])
        data = self.rfile.read(length)
        v.require(len(data) == length)
        return data

    def authenticate(self, fleet):
        auth = self.headers.get_all("Authorization", [])
        scheme, _, value = auth[0].partition(" ") if len(auth) == 1 else ("", "", "")
        caller = fleet.callers.get(value)
        if caller is None and not value.isascii():
            # HTTPMessage decodes header bytes as Latin-1. Support UTF-8 senders too.
            try:
                caller = fleet.callers.get(value.encode("latin1").decode())
            except UnicodeError:
                pass
        if scheme.lower() != "bearer" or caller is None:
            raise v.Error(401, "unauthenticated")
        return caller

    @staticmethod
    def query(url):
        params = parse_qs(url.query, keep_blank_values=True)
        v.require(all(len(values) == 1 for values in params.values()))
        return {k: vs[0] for k, vs in params.items()}

    def dispatch(self, raw):
        url = urlsplit(self.path)
        path = unquote(url.path)
        store = self.server.store
        fleet = store.fleet
        if self.command == "GET":
            if path == "/health":
                return 200, v.encode({"status": "ok"})
            if path == "/dashboard":
                self.content_type = "text/html; charset=utf-8"
                return 200, self.server.dashboard
            if path == "/_test/export":
                return 200, v.encode(store.export())
            caller = self.authenticate(fleet)
            parts = path.split("/")
            if path == "/exposures" or (len(parts) == 3 and parts[1] == "deployments"):
                if caller != "ops" and not caller.startswith("team:"):
                    raise v.Error(403, "forbidden")
                if path == "/exposures":
                    result = fleet.exposures(caller, self.query(url))
                else:
                    fleet.check_deployment(parts[2], caller)
                    result = fleet.deployment(parts[2], self.query(url))
            elif path == "/summary" or (len(parts) == 3 and parts[1] == "advisories"):
                if caller != "ops":
                    raise v.Error(403, "forbidden")
                if path == "/summary":
                    result = fleet.summary(self.query(url))
                else:
                    fleet.check_advisory(parts[2])
                    result = fleet.advisory(parts[2])
            else:
                raise v.Error(404, "not_found")
            return 200, v.encode(result)

        if path == "/_test/reset":
            body = v.decode(raw)
            v.require(body is not None)
            store.replace(body)
            return 204, b""
        if path == "/_test/import":
            store.restore(v.decode(raw))
            return 204, b""

        caller = self.authenticate(fleet)
        action, target = write_route(path)
        if not can_write(action, caller):
            raise v.Error(403, "forbidden")
        check_target(fleet, action, target)
        keys = self.headers.get_all("Idempotency-Key", [])
        return store.post(path, action, target, keys[0] if len(keys) == 1 else None, v.decode(raw), caller)

    def respond(self):
        self.content_type = "application/json"
        # Read socket data outside the lock. Decode and validate after access checks.
        try:
            raw = self.read_body()
        except (ValueError, OverflowError, v.Error):
            self.close_connection = True
            raw = b""
        try:
            with self.server.lock:
                status, response = self.dispatch(raw)
        except v.Error as error:
            status, body = error.response()
            response = v.encode(body)
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Type", self.content_type)
            self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        if response:
            self.wfile.write(response)

    do_GET = do_POST = respond


if __name__ == "__main__":
    sys.set_int_max_str_digits(0)
    Server(("0.0.0.0", int(os.environ.get("PORT", "8080"))),
           os.environ.get("EXPOSURE_DB", "exposure.sqlite")).serve_forever()
