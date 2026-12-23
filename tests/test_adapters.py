"""One contract for all three adapters, and the synthetic story they tell together."""

import hashlib

import pytest

from impact import demo
from impact.adapters import ADAPTERS, NotSupported
from impact.demo import changes, first_transaction, load_adapters, transaction_of
from impact.engine import ImpactEngine
from impact.explain import explain

SHARED = load_adapters()


@pytest.fixture(params=ADAPTERS)
def adapter(request):
    return SHARED[request.param]


# --- The shared contract -----------------------------------------------------------------------
def test_records_have_the_common_shape(adapter):
    records = adapter.list_records()
    assert records and len({item.id for item in records}) == len(records)
    for item in records:
        assert item.id == f"{adapter.source}:{item.native_id}"
        assert item.source == adapter.source and item.type and item.title
        assert adapter.get_record(item.id) is item
        assert adapter.get_links(item.id) == item.links
        for link in item.links:
            assert link.dependent == item.id and link.target_ref and link.link_type


def test_revisions_or_an_honest_refusal(adapter):
    for item in adapter.list_records():
        if not adapter.capabilities["revision_history"]:
            with pytest.raises(NotSupported):
                adapter.get_revisions(item.id)
            continue
        revisions = adapter.get_revisions(item.id)
        assert item.revision in {row.revision for row in revisions}
        assert len({row.revision for row in revisions}) == len(revisions)


def test_provenance_points_into_the_file(adapter):
    for item in adapter.list_records():
        place = adapter.get_provenance(item.id)
        assert place.file == adapter.path.name and place.observed and "[" in place.location


def test_capabilities_have_the_same_names(adapter):
    assert adapter.capabilities.keys() == ADAPTERS["registry"].capabilities.keys()


def test_unknown_record_is_an_error(adapter):
    with pytest.raises(KeyError):
        adapter.get_record("nobody:nothing")


def test_adapters_do_not_write(adapter):
    before = hashlib.sha256(adapter.path.read_bytes()).hexdigest()
    adapter.events()
    assert hashlib.sha256(adapter.path.read_bytes()).hexdigest() == before
    assert not [name for name in dir(adapter) if name.startswith(("set_", "write", "save"))]


def test_a_foreign_shop_code_is_not_guessed():
    links = SHARED["manufacturing"].get_links("manufacturing:INSTRUCTION-010")
    assert links[0].target_ref == "shop-code:DWG/BR-1"


# --- The story ---------------------------------------------------------------------------------------
@pytest.fixture
def engine():
    engine = ImpactEngine([first_transaction()])
    yield engine
    engine.store.close()


def status(engine, name):
    return explain(engine.decisions, name)["status"]


def apply(engine, number):
    return engine.update(transaction_of(changes()[number]), "E")


def test_two_assemblies_two_policies(engine):
    assert status(engine, "engineering:ASSEMBLY-A") == "STILL VALID"
    apply(engine, 0)
    assert status(engine, "engineering:ASSEMBLY-A") == "OUTDATED"
    assert status(engine, "engineering:ASSEMBLY-B") == "STILL VALID"
    result = apply(engine, 1)
    assert status(engine, "engineering:ASSEMBLY-B") == "OUTDATED"
    moved = [n for n in result.after if result.before[n].status != result.after[n].status]
    assert moved == ["engineering:ASSEMBLY-B"]


def test_one_path_crosses_all_three_sources(engine):
    apply(engine, 0)
    path = [step["record"] for step in explain(engine.decisions, "registry:RELEASE-200")["paths"][0]]
    assert path == ["engineering:BRACKET-001", "engineering:DRAWING-001",
                    "manufacturing:INSTRUCTION-010", "manufacturing:INSPECTION-020",
                    "registry:RELEASE-200"]


def test_special_cases_in_the_story(engine):
    apply(engine, 0)
    rules = {name: {reason.rule for reason in item.reasons}
             for name, item in engine.decisions.items()}
    assert not rules["manufacturing:BRACKET-001"]           # same name, another thing
    assert not rules["manufacturing:RACK-LAYOUT-005"]
    assert status(engine, "manufacturing:FINISH-CHECK-030") == "STILL VALID"
    assert "ID_CANDIDATE" in rules["manufacturing:GAUGE-REPORT-040"]
    assert "NO_BASIS" in rules["manufacturing:PACKING-050"]
    assert "CYCLE_UNSUPPORTED" in rules["manufacturing:SETUP-060"]
    assert "RESTRICTED_EVIDENCE" in rules["registry:QUOTE-300"]
    assert "registry:PRICE-900" not in engine.decisions


def test_layout_change_has_no_impact(engine):
    apply(engine, 0), apply(engine, 1)
    result = apply(engine, 2)
    assert all(result.before[n].status == result.after[n].status for n in result.after)


def test_fixtures_are_marked_synthetic():
    for adapter in SHARED.values():
        assert "Synthetic" in adapter.data["note"]
    assert demo.titles()["registry:PRICE-900"].startswith("Synthetic")


def test_no_path_starts_from_a_harmless_note():
    """A record that needs action must show the causes, not notes that changed nothing."""
    engine = ImpactEngine([first_transaction(), *map(transaction_of, changes())])
    checked = 0
    for name, decision in engine.decisions.items():
        harmless = {reason.rule for reason in decision.reasons if reason.severity == 0}
        if decision.status and harmless:
            for path in explain(engine.decisions, name)["paths"]:
                assert path[-1]["rule"] not in harmless
            checked += 1
    assert checked
    engine.store.close()
