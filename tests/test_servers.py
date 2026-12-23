"""The local web server and the MCP server, over their real interfaces."""

import http.client
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from impact.web.server import make_server

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=[("public",)], ids=["public"])
def server(request):
    server = make_server(None, request.param, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def ask(server, path, body=None, **headers):
    port = server.server_address[1]
    link = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    if body is None:
        link.request("GET", path, headers=headers)
    else:
        link.request("POST", path, json.dumps(body),
                     {"Content-Type": "application/json", **headers})
    reply = link.getresponse()
    text = reply.read().decode()
    link.close()
    return reply, text


# --- Web ---------------------------------------------------------------------------------------
def test_listens_on_loopback_only(server):
    assert server.server_address[0] == "127.0.0.1"


@pytest.mark.parametrize("path", ["/", "/app.js", "/graph.js", "/charts.js", "/style.css"])
def test_assets_are_bundled(server, path):
    reply, text = ask(server, path)
    assert reply.status == 200 and "http://" not in text.replace("http://www.w3.org/2000/svg", "")
    assert "https://" not in text and "default-src 'none'" in reply.getheader(
        "Content-Security-Policy")


def test_other_hosts_and_origins_are_refused(server):
    assert ask(server, "/api/overview", Host="example.invalid")[0].status == 403
    assert ask(server, "/api/apply", {}, Origin="http://example.invalid")[0].status == 403
    assert ask(server, "/api/apply", {}, **{"Content-Type": "text/plain"})[0].status == 403


def test_a_refusal_always_arrives(server):
    """Unread request data once turned some refusals into a reset connection."""
    for _ in range(200):
        reply, _ = ask(server, "/api/apply", {"pad": "x" * 5000}, Origin="http://example.invalid")
        assert reply.status == 403


def test_preview_then_apply(server):
    preview = json.loads(ask(server, "/api/preview", {"strategy": "D"})[1])
    assert not preview["committed"]
    before = json.loads(ask(server, "/api/overview")[1])
    assert before["next"]["title"] == preview["title"]
    applied = json.loads(ask(server, "/api/apply", {})[1])
    assert applied["committed"]
    assert [r["after"] for r in applied["changes"]] == [r["after"] for r in preview["changes"]]
    assert json.loads(ask(server, "/api/overview")[1])["next"] != before["next"]


def test_a_page_cannot_ask_for_more_access(server):
    reply, text = ask(server, "/api/overview?viewer=public,restricted")
    assert reply.status == 404 and "PRICE" not in text
    assert ask(server, "/api/explain?record=PRICE-900")[0].status == 404
    everything = "".join(ask(server, path)[1] for path in (
        "/api/overview", "/api/matches", "/api/graph?record=QUOTE-300&depth=5",
        "/api/explain?record=QUOTE-300", "/api/export.csv", "/api/history?record=QUOTE-300"))
    assert "PRICE-900" not in everything


@pytest.mark.parametrize("path,body,code", [
    ("/api/nothing", None, 404), ("/api/explain", None, 400), ("/api/review", {}, 400),
    ("/api/apply", {"strategy": "Z"}, 400), ("/api/apply", [], 400),
    ("/../cli.py", None, 404), ("/api/graph?record=BRACKET-001&depth=x", None, 400)])
def test_bad_requests_get_an_error_not_a_crash(server, path, body, code):
    reply, text = ask(server, path, body)
    assert reply.status == code and json.loads(text)["error"]
    assert ask(server, "/api/overview")[0].status == 200


# --- MCP ------------------------------------------------------------------------------------------------
def talk(*messages, state=None):
    words = [sys.executable, "-m", "impact.cli", "mcp"] + (["--state", str(state)] if state else [])
    text = chr(10).join(m if isinstance(m, str) else json.dumps(m) for m in messages) + chr(10)
    done = subprocess.run(words, input=text, capture_output=True, text=True, errors="replace",
                          timeout=60, env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
    assert done.returncode == 0, done.stderr
    return [json.loads(line) for line in done.stdout.splitlines()]


def tool(number, name, **given):
    return {"jsonrpc": "2.0", "id": number, "method": "tools/call",
            "params": {"name": name, "arguments": given}}


def test_mcp_conversation():
    replies = talk(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        tool(3, "impact_analyze", record="BRACKET-001", old="A", new="B"),
        tool(4, "impact_records"), tool(5, "impact_explain", record="PRICE-900"),
        tool(6, "impact_apply"), "not json", tool(7, "impact_explain", record="X", more=1))
    by_id = {reply["id"]: reply for reply in replies}
    assert all(t["annotations"]["readOnlyHint"] for t in by_id[2]["result"]["tools"])
    analysis = json.loads(by_id[3]["result"]["content"][0]["text"])
    assert not analysis["committed"]
    assert sum(r["after"] == "OUTDATED" for r in analysis["changes"]) == 5
    records = json.loads(by_id[4]["result"]["content"][0]["text"])
    assert all(row["status"] != "OUTDATED" for row in records)     # the preview left no trace
    assert all(by_id[n]["result"]["isError"] for n in (5, 6, 7))
    assert by_id[None]["error"]["code"] == -32700
