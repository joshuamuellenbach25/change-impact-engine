"""A read-only MCP server over standard input and output. Standard library only.

It answers questions about the synthetic demo or a state folder. No tool can save anything.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from . import __version__
from .algorithms import STRATEGIES
from .service import NotFound, Service

PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")    # newest first
TEXT = {"type": "string"}
DATES = {"as_of": {**TEXT, "description": "In force on this date, YYYY-MM-DD"},
         "known": {**TEXT, "description": "Known by this date, YYYY-MM-DD"}}


def tool(name: str, description: str, properties: dict, required: tuple[str, ...]) -> dict:
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties,
                            "required": list(required), "additionalProperties": False},
            "annotations": {"readOnlyHint": True, "openWorldHint": False}}


TOOLS = [
    tool("impact_records", "List records with their status (synthetic demo data by default).",
         dict(DATES), ()),
    tool("impact_analyze", "Preview what follows when one revision replaces another. "
         "Nothing is saved.", {"record": TEXT, "old": TEXT, "new": TEXT, "strategy": {
             **TEXT, "enum": list(STRATEGIES)}}, ("record", "old", "new")),
    tool("impact_explain", "Explain one record: status, reasons, evidence paths, next action.",
         {"record": TEXT, **DATES}, ("record",)),
    tool("impact_graph", "Records around one record.", {"record": TEXT, "depth": {
        "type": "integer", "minimum": 1, "maximum": 5}}, ("record",)),
    tool("impact_history", "How the answer for one record changed over time.",
         {"record": TEXT, **DATES}, ("record",)),
    tool("impact_matches", "Uncertain identities and the review history.", {}, ()),
]


# --- Tools ---------------------------------------------------------------------------------
def call(service: Service, name: str, given: dict):
    listed = next((item for item in TOOLS if item["name"] == name), None)
    if listed is None:
        raise NotFound(f"no tool called {name}")
    rules = listed["inputSchema"]
    if not isinstance(given, dict):
        raise ValueError("arguments must be an object")
    unknown = given.keys() - rules["properties"].keys()
    missing = set(rules["required"]) - given.keys()
    if unknown or missing:
        raise ValueError(f"unknown inputs {sorted(unknown)}, missing inputs {sorted(missing)}")
    wrong = [key for key, value in given.items()
             if type(value) is not (int if key == "depth" else str)]
    if wrong:
        raise ValueError(f"inputs of the wrong type: {sorted(wrong)}")
    if name == "impact_analyze":
        strategy = given.get("strategy", "E")
        if strategy not in STRATEGIES:
            raise ValueError("strategy must be one of A to F")
        return service.analyze(given["record"], given["old"], given["new"], strategy)
    view = service.view(given.get("as_of"), given.get("known"))
    if name == "impact_records":
        return service.records(view)
    if name == "impact_matches":
        return service.matches(view)
    record = service.find(view, given["record"])
    if name == "impact_explain":
        return service.explanation(view, record)
    if name == "impact_history":
        return service.history(record, None, given.get("as_of"), given.get("known"))
    return service.graph(view, record, min(5, max(1, given.get("depth", 2))))


# --- Protocol -----------------------------------------------------------------------------------
def failure(number, code: int, text: str) -> dict:
    return {"jsonrpc": "2.0", "id": number, "error": {"code": code, "message": text}}


def answer(service: Service, message) -> dict | None:
    """One JSON-RPC reply, or None for a notification."""
    if not isinstance(message, dict):
        return failure(None, -32600, "one message object per line")
    if "id" not in message:
        return None
    reply = {"jsonrpc": "2.0", "id": message["id"]}
    method, given = message.get("method"), message.get("params") or {}
    if not isinstance(given, dict):
        return failure(message["id"], -32602, "params must be an object")
    if method == "initialize":
        wanted = given.get("protocolVersion")
        reply["result"] = {"protocolVersion": wanted if wanted in PROTOCOLS else PROTOCOLS[0],
                           "capabilities": {"tools": {}},
                           "serverInfo": {"name": "cross-ontology-impact",
                                          "version": __version__}}
    elif method == "ping":
        reply["result"] = {}
    elif method == "tools/list":
        reply["result"] = {"tools": TOOLS}
    elif method == "tools/call":
        try:
            found = call(service, given.get("name", ""), given.get("arguments") or {})
            text, failed = json.dumps(found), False
        except (LookupError, TypeError, ValueError) as problem:
            text, failed = f"error: {problem}", True
        reply["result"] = {"content": [{"type": "text", "text": text}], "isError": failed}
    else:
        return failure(message["id"], -32601, f"unknown method {method}")
    return reply


def reply_to(service: Service, line: bytes) -> dict | None:
    """Answer one line. No message, however odd, may stop the server."""
    try:
        message = json.loads(line)
    except (ValueError, RecursionError):
        return failure(None, -32700, "not valid JSON")
    try:
        return answer(service, message)
    except Exception as problem:  # noqa: BLE001
        print(f"internal error: {problem!r}", file=sys.stderr)
        return failure(message.get("id"), -32603, "internal error")


def serve_mcp(state: Path | None, viewer: tuple[str, ...]) -> int:
    """Answer until the input ends. Saved state is read once, at the start."""
    service = Service(state, viewer)
    try:
        for line in sys.stdin.buffer:
            if not line.strip():
                continue
            reply = reply_to(service, line)
            if reply is not None:
                print(json.dumps(reply), flush=True)
    finally:
        service.close()
    return 0
