"""A web page for this computer only. It listens on the loopback address and nowhere else."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .. import demo, exports
from ..algorithms import STRATEGIES
from ..facts import RefusedTransaction
from ..service import NotFound, Service

STATIC = Path(__file__).with_name("static")
EXAMPLES = Path(__file__).parents[1] / "examples"
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/graph.js": ("graph.js", "text/javascript"),
         "/charts.js": ("charts.js", "text/javascript"), "/style.css": ("style.css", "text/css")}
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
          "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
LARGEST_BODY = 20000


# --- Answers -----------------------------------------------------------------------------------
class Page:
    """Turns requests into plain data. All calls run on one thread, because SQLite wants that."""

    def __init__(self, state: Path | None, viewer: tuple[str, ...]) -> None:
        self.state, self.viewer = state, viewer
        self.service = Service(state, viewer, write=True)

    def _view(self, query: dict):
        """A page may look with less access than the server was given, never with more."""
        labels = tuple(query["viewer"].split(",")) if query.get("viewer") else self.viewer
        if not set(labels) <= set(self.viewer):
            raise NotFound("this server was not started with that access label")
        return self.service.view(query.get("as_of"), query.get("known"), labels), labels

    def get(self, path: str, query: dict):
        service = self.service
        if path == "/api/overview":
            view, labels = self._view(query)
            following = service.next_change()
            dates = sorted({t["known"] for t in service.engine.store.transactions()})
            return {"records": service.records(view), "clock": service.engine.facts.clock,
                    "dates": dates, "viewer": labels, "access": self.viewer,
                    "next": {"title": following["title"], "known": following["known"]}
                    if following else None, "saved_in_folder": self.state is not None,
                    "strategies": {key: module.NAME for key, module in STRATEGIES.items()}}
        if path == "/api/explain":
            view, _ = self._view(query)
            return service.explanation(view, service.find(view, query["record"]), 10)
        if path == "/api/graph":
            view, _ = self._view(query)
            return service.graph(view, service.find(view, query["record"]),
                                 min(5, max(1, int(query.get("depth", 1)))))
        if path == "/api/history":
            _, labels = self._view(query)
            view = service.view(viewer=labels)
            return service.history(service.find(view, query["record"]), labels,
                                   query.get("as_of"), query.get("known"))
        if path == "/api/matches":
            return service.matches(self._view(query)[0], query.get("as_of"), query.get("known"))
        if path == "/api/measured":
            return {name: json.loads(file.read_text(encoding="ascii")) if file.exists() else None
                    for name in ("benchmark", "trace") for file in [EXAMPLES / f"{name}.json"]}
        if path == "/api/compare":
            following = service.next_change()
            if following is None:
                raise NotFound("every demo change is applied, so there is nothing to compare")
            return {"title": following["title"],
                    "rows": service.compare(demo.transaction_of(following))}
        if path in ("/api/export.csv", "/api/export.html", "/api/export.json"):
            rows = service.records(self._view(query)[0])
            return {"csv": lambda: exports.as_csv(rows),
                    "html": lambda: exports.as_html("Record status", rows,
                                                    "Synthetic demonstration data."),
                    "json": lambda: exports.as_json(rows)}[path.rsplit(".", 1)[1]]()
        raise NotFound("no such page")

    def post(self, path: str, body: dict):
        service, strategy = self.service, body.get("strategy", "E")
        if strategy not in STRATEGIES:
            raise ValueError("strategy must be one of A to F")
        if path in ("/api/preview", "/api/apply"):
            following = service.next_change()
            if following is None:
                raise NotFound("every demo change is already applied")
            answer = service.run(demo.transaction_of(following), strategy, path == "/api/apply")
            return {"title": following["title"], "known": following["known"], **answer}
        if path == "/api/analyze":
            return service.analyze(body["record"], body["old"], body["new"], strategy)
        if path == "/api/review":
            return service.review(body["ref"], body["state"], body.get("record"),
                                  body.get("note", ""), strategy)
        if path == "/api/reset":
            if self.state is not None:
                raise ValueError("a saved state folder is append-only; start without --state")
            service.close()
            self.service = Service(None, self.viewer)
            return {"reset": True}
        raise NotFound("no such action")


# --- HTTP ------------------------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "impact"
    sys_version = ""
    timeout = 20

    def _allowed(self) -> bool:
        """Refuse other host names (DNS rebinding) and requests started by other sites."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (
            origin is None or origin in {f"http://{host}" for host in hosts})

    def _send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        for name, value in (("Content-Type", f"{kind}; charset=utf-8"),
                            ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                            ("Content-Security-Policy", POLICY),
                            ("X-Content-Type-Options", "nosniff"),
                            ("Referrer-Policy", "no-referrer")):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _answer(self, work, *words) -> None:
        try:
            found = self.server.worker.submit(work, *words).result()
            if isinstance(found, str):
                kind = "text/html" if found.startswith("<!doctype") else "text/plain"
                self._send(200, found.encode(), kind)
            else:
                self._send(200, json.dumps(found).encode(), "application/json")
        except NotFound as problem:
            self._fail(404, str(problem))
        except KeyError as problem:
            self._fail(400, f"missing input {problem}")
        except (RefusedTransaction, ValueError, TypeError) as problem:
            self._fail(400, str(problem))
        except sqlite3.Error:
            self._fail(409, "the saved state is busy, or another program changed it. Nothing was "
                            "saved. Start the server again")
        except Exception as problem:  # noqa: BLE001
            print(f"internal error: {problem!r}", file=sys.stderr)
            self._fail(500, "internal error")

    def _fail(self, code: int, text: str) -> None:
        self._send(code, json.dumps({"error": text}).encode(), "application/json")

    def do_GET(self) -> None:
        if not self._allowed():
            return self._fail(403, "refused")
        address = urlsplit(self.path)
        if address.path in FILES:
            name, kind = FILES[address.path]
            return self._send(200, (STATIC / name).read_bytes(), kind)
        query = {key: values[0] for key, values in parse_qs(address.query).items()}
        return self._answer(self.server.page.get, address.path, query)

    def do_POST(self) -> None:
        size = self.headers.get("Content-Length", "")
        # Read the body before any answer. Closing with unread data resets the connection, and
        # the sender would see a broken link instead of the refusal.
        size = int(size) if size.isascii() and size.isdigit() and len(size) < 10 else None
        text = self.rfile.read(min(size, LARGEST_BODY)) if size is not None else b""
        if not self._allowed() or self.headers.get("Content-Type") != "application/json":
            return self._fail(403, "refused")
        if size is None or size > LARGEST_BODY:
            return self._fail(413, "request too large")
        try:
            body = json.loads(text)
        except (ValueError, RecursionError):
            return self._fail(400, "not valid JSON")
        if not isinstance(body, dict):
            return self._fail(400, "expected one JSON object")
        return self._answer(self.server.page.post, urlsplit(self.path).path, body)

    def log_message(self, *_) -> None:
        """Stay quiet. Requests are not logged."""


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this option would let two servers listen on the same port.
    allow_reuse_address = os.name != "nt"


def make_server(state: Path | None, viewer: tuple[str, ...], port: int) -> LocalServer:
    server = LocalServer(("127.0.0.1", port), Handler)
    server.worker = ThreadPoolExecutor(max_workers=1)
    try:
        server.page = server.worker.submit(Page, state, viewer).result()
    except BaseException:
        server.server_close()
        server.worker.shutdown()
        raise
    return server


def serve(state: Path | None, viewer: tuple[str, ...], port: int) -> int:
    server = make_server(state, viewer, port)
    print(f"Open http://127.0.0.1:{server.server_address[1]}  (Ctrl+C stops it)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        server.worker.submit(server.page.service.close).result()
        server.worker.shutdown()
    return 0
