"""Regression tests from an independent review of the page, the commands and the MCP server."""

import http.client
import json
import sqlite3
import threading

import pytest

from impact import cli, demo
from impact.adapters.engineering import EngineeringAdapter
from impact.facts import RefusedTransaction
from impact.mcp_server import reply_to
from impact.service import NotFound, Service
from impact.web.server import make_server

QUESTION = "shop-code:BRKT 001?"


@pytest.fixture
def told(tmp_path):
    """The whole demo story, applied and saved."""
    service = Service(tmp_path / "state", write=True)
    while change := service.next_change():
        service.run(demo.transaction_of(change), "B", True)
    yield service
    service.close()


def add(service, *events, known=None):
    service.engine.update({"known": known or service.engine.facts.clock, "events": list(events)},
                          "B")


def restrict(service, record):
    add(service, {"kind": "set_access", "record": record, "access": "restricted"})


# --- Restricted records stay hidden ------------------------------------------------------------
def test_replay_of_the_past_uses_todays_access(told):
    assert "DRAWING-001" in json.dumps(told.analyze("BRACKET-001", "A", "B"))
    restrict(told, "engineering:DRAWING-001")
    answer = told.analyze("BRACKET-001", "A", "B")
    assert answer["kind"] == "already happened" and "DRAWING-001" not in json.dumps(answer)


def test_matches_hide_what_leads_to_a_restricted_record(told):
    restrict(told, "engineering:DRAWING-001")
    text = json.dumps(told.matches(told.view()))
    assert "DRAWING" not in text and "DWG/BR-1" not in text and "title block" not in text
    hidden = [q for q in told.matches(told.view())["questions"] if q["state"] == "RESTRICTED"]
    assert hidden and all(q["used_by"] for q in hidden)
    with pytest.raises(ValueError, match="nothing you can see refers to"):
        told.review("shop-code:DWG/BR-1", "REJECTED", None, "guess")


def test_matches_hide_references_used_only_by_restricted_records(told):
    refs = {q["ref"]: q["used_by"] for q in told.matches(told.view())["questions"]}
    for record in refs[QUESTION]:
        restrict(told, record)
    assert QUESTION not in json.dumps(told.matches(told.view()))


def test_a_name_is_hidden_before_the_record_was_known(told):
    add(told, {"kind": "set_mapping", "ref": QUESTION, "record": "registry:LATER-1",
               "state": "CANDIDATE", "note": "early hint"})
    past = told.engine.facts.clock
    add(told, {"kind": "add_record", "record": "registry:LATER-1", "source": "registry",
               "type": "price", "access": "restricted"}, known="2026-06-01")
    view = told.view(None, past)
    assert "LATER-1" not in json.dumps(told.matches(view, None, past))
    assert "early hint" not in json.dumps(told.matches(view, None, past))


@pytest.mark.parametrize("state", ["CONFIRMED", "CANDIDATE", "REJECTED", "CONFLICTING"])
def test_refusals_do_not_tell_whether_a_record_exists(told, state):
    texts = set()
    for name in ("registry:PRICE-900", "registry:PRICE-901"):
        with pytest.raises(ValueError) as problem:
            told.review(QUESTION, state, name, "test")
        texts.add(str(problem.value).replace(name, "X"))
    assert len(texts) == 1


# --- Changes ---------------------------------------------------------------------------------------
def test_replay_when_the_new_revision_arrived_with_the_change(told):
    answer = told.analyze("STANDARD-100", "3", "4")
    assert answer["kind"] == "already happened"
    assert answer["from"] == "3" and answer["to"] == "4"


def test_a_change_needs_two_different_visible_revisions(told):
    with pytest.raises(ValueError, match="the same"):
        told.analyze("BRACKET-001", "B", "B")
    add(told, {"kind": "add_revision", "record": "engineering:BRACKET-001", "revision": "Z",
               "state": "DRAFT", "effective": "2099-01-01"})
    with pytest.raises(NotFound):
        told.analyze("BRACKET-001", "B", "Z")


def test_graph_leaves_out_removed_links(told):
    link = told.engine.facts.links_of["engineering:SHIM-004"][0]
    add(told, {"kind": "set_link_state", "link": link.id, "active": False})
    near = told.graph(told.view(), "engineering:SHIM-004")["nodes"]
    assert [node["id"] for node in near] == ["engineering:SHIM-004"]


# --- Dates --------------------------------------------------------------------------------------------
def test_decisions_learned_later_are_left_out(told):
    before = told.engine.facts.clock
    add(told, {"kind": "set_mapping", "ref": QUESTION, "record": None, "state": "REJECTED",
               "note": "later"}, known="2026-06-01")
    assert "later" in json.dumps(told.matches(told.view()))
    assert "later" not in json.dumps(told.matches(told.view(None, before), None, before))


@pytest.mark.parametrize("dates", [(None, None), ("2026-01-20", None), ("2026-02-10", "2026-02-10"),
                                   ("2026-01-20", "2026-02-10")])
def test_last_history_row_equals_the_explanation(told, dates):
    name = "engineering:ASSEMBLY-A"
    row = told.history(name, None, *dates)[-1]
    assert row["status"] == told.explanation(told.view(*dates), name)["status"]


def test_impossible_dates(told):
    for wrong in ("yesterday", "2026-13-01", 5):
        with pytest.raises(ValueError, match="is not a date"):
            told.view(wrong, None)
    with pytest.raises(ValueError, match="future"):
        told.review(QUESTION, "REJECTED", None, "x", known="2999-01-01")
    with pytest.raises(RefusedTransaction):
        told.review(QUESTION, "REJECTED", None, "x", known="2020-01-01")


# --- Saved state -----------------------------------------------------------------------------------------
def test_reading_never_changes_the_saved_file(told, tmp_path):
    folder = tmp_path / "state"
    told.close()
    before = (folder / "impact.db").read_bytes()
    reader = Service(folder, ("public", "restricted"))
    assert "registry:PRICE-900" in reader.engine.decisions
    reader.close()
    assert (folder / "impact.db").read_bytes() == before
    with pytest.raises(NotFound, match="impact demo"):
        Service(tmp_path / "nothing")
    assert not (tmp_path / "nothing").exists()
    told.engine.store.connection = sqlite3.connect(":memory:")      # for the fixture to close


def command(capsys, *words):
    code = cli.main([str(word) for word in words])
    return code, capsys.readouterr().err


def test_problems_are_one_clear_line(capsys, tmp_path):
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "impact.db").write_bytes(b"not a database" * 100)
    plain = tmp_path / "plain.txt"
    plain.write_text("x")
    for words, text in ((("explain", "X", "--state", broken), "cannot be used"),
                        (("explain", "X", "--state", plain), "is a file"),
                        (("demo", "--as-of", "2026-01-01"), "does not use this date"),
                        (("mcp", "--known", "2026-01-01"), "does not use this date"),
                        (("demo", "--csv", "--output", tmp_path / "no" / "x.csv"), "not exist"),
                        (("analyze", "BRACKET-001", "A", "A"), "the same")):
        code, error = command(capsys, *words)
        assert code == 2 and text in error and len(error.splitlines()) == 1


def test_an_occupied_output_file_stops_the_decision(capsys, tmp_path):
    state, plain = tmp_path / "state", tmp_path / "plain.txt"
    plain.write_text("x")
    code, error = command(capsys, "matches", "--reject", QUESTION, "--note", "n", "--state", state,
                          "--output", plain)
    assert code == 2 and "already exists" in error and not state.exists()


# --- Servers survive odd input -------------------------------------------------------------------------------
@pytest.mark.parametrize("line", [
    b"[1]", b"5", b"null", b"\xff\xfe", b"[" * 100000, b'{"id":1}', b'{"id":1,"method":[1]}',
    b'{"id":1,"method":"tools/call","params":[1]}',
    b'{"id":1,"method":"tools/call","params":{"name":["x"]}}',
    b'{"id":1,"method":"tools/call","params":{"name":"impact_graph","arguments":[1]}}',
    b'{"id":1,"method":"tools/call","params":{"name":"impact_explain",'
    b'"arguments":{"record":["x"]}}}',
    b'{"id":1,"method":"tools/call","params":{"name":"impact_records",'
    b'"arguments":{"as_of":"soon"}}}'])
def test_mcp_answers_every_malformed_message(told, line):
    reply = reply_to(told, line)
    assert "error" in reply or reply["result"]["isError"]
    json.dumps(reply)


@pytest.fixture
def server(tmp_path):
    server = make_server(tmp_path / "state", ("public",), 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()
    server.worker.submit(server.page.service.close).result()
    server.worker.shutdown()


def post(server, path, text, size=None):
    port = server.server_address[1]
    link = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    link.putrequest("POST", path)
    link.putheader("Content-Type", "application/json")
    link.putheader("Content-Length", size or str(len(text)))
    link.endheaders(text)
    reply = link.getresponse()
    found = json.loads(reply.read())
    link.close()
    return reply.status, found


def test_web_answers_odd_requests(server):
    review = {"ref": QUESTION, "state": "REJECTED"}
    for body in ({**review, "note": 5}, {**review, "note": "n", "record": [1]}, {}):
        assert post(server, "/api/review", json.dumps(body).encode())[0] == 400
    assert post(server, "/api/apply", b"[" * 15000)[0] == 400
    assert post(server, "/api/apply", b"", size="\u00b2")[0] == 413


def test_web_reports_another_writer(server, tmp_path):
    other = Service(tmp_path / "state", write=True)
    other.run(demo.transaction_of(other.next_change()), "B", True)
    other.close()
    status, found = post(server, "/api/apply", b"{}")
    assert status == 409 and "Start the server again" in found["error"]


def test_a_port_belongs_to_one_server(server):
    with pytest.raises(OSError):
        make_server(None, ("public",), server.server_address[1])


# --- Adapters refuse what they do not know ------------------------------------------------------------------------
@pytest.mark.parametrize("change,text", [
    (lambda d: d["uses"][0].update(revision_rule="lastest"), "lastest"),
    (lambda d: d["uses"][0].update(parent="NOBODY"), "unknown parent"),
    (lambda d: d["items"][0]["revisions"][0].update(status="odd"), "odd")])
def test_unknown_words_in_a_source(tmp_path, change, text):
    data = json.loads((demo.FOLDER / "engineering.json").read_text())
    change(data)
    (tmp_path / "engineering.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match=text):
        EngineeringAdapter(tmp_path / "engineering.json")
