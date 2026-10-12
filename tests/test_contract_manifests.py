"""The contract-manifest generator handles the churn it exists for.

scripts/update_contracts.py writes tests/contracts/*.json from the source
and tests/contracts/decisions.py. These tests drive its builders over edited
copies of the real inputs -- the same four changes that used to need a hand
edit in a contract table -- and check that each is one regeneration away
from green, except the two that must still need a written reason:

* a control added inside an existing panel: placed by inference, no edit;
* a route added: pinned with its owner, no edit;
* a control removed, or an id-less control's visible label renamed: listed
  under `needs_decision` until RETIRED or RENAMED records why;
* a control added where no panel is declared: listed, never guessed.
"""

from __future__ import annotations

import json
import types

import pytest

from scripts import update_contracts as contracts


@pytest.fixture(scope="module")
def decisions():
    return contracts.load_decisions()


def _with(decisions, **departures):
    """The real decisions, plus extra RETIRED / RENAMED records."""
    return types.SimpleNamespace(
        WORLD=decisions.WORLD, CREATE=decisions.CREATE,
        RETIRED={**decisions.RETIRED, **departures.get("retired", {})},
        RENAMED={**decisions.RENAMED, **departures.get("renamed", {})})


@pytest.fixture(scope="module")
def index():
    return contracts._index()


def _edited_index(monkeypatch, index, old, new):
    assert old in index, old
    monkeypatch.setattr(contracts, "_index", lambda: index.replace(old, new, 1))


def _inserted_into(monkeypatch, index, opening, markup):
    """`markup` as the first child of the element carrying `opening`."""
    start = index.index(opening)
    end = index.index(">", start) + 1
    edited = index[:end] + markup + index[end:]
    monkeypatch.setattr(contracts, "_index", lambda: edited)


# ---------------------------------------------------------------------------
# The four churn cases
# ---------------------------------------------------------------------------

def _a_panel(table, index, kind):
    """A declared `#id` panel present in the markup whose home starts with
    `kind`, and that home -- chosen from the live decisions, so these tests
    do not break when any one panel is redesigned."""
    for selector, home in table["panels"].items():
        if (selector.startswith("#") and " " not in selector
                and home.startswith(kind)
                and f'id="{selector[1:]}"' in index):
            return selector[1:], (f"NESTED:{selector[1:]}" if home == "NESTED"
                                  else home)
    raise AssertionError(f"no {kind} panel declared")


def _a_placed_control(committed, index):
    """A World control with exactly one `id=` in the markup, placed by a
    NESTED panel rather than a per-control decision."""
    for control, home in committed["controls"].items():
        if (home.startswith("NESTED:") and index.count(f'id="{control}"') == 1
                and control not in contracts.load_decisions().WORLD["controls"]):
            return control, home
    raise AssertionError("no NESTED World control to remove")


PROBE = "contract-manifest-probe"


def test_a_control_added_inside_an_existing_panel_is_placed_by_inference(
        monkeypatch, index, decisions):
    committed = contracts.committed_manifest("world")
    panel, home = _a_panel(decisions.WORLD, index, "NESTED:")
    _inserted_into(monkeypatch, index, f'id="{panel}"',
                   f'<button id="btn-{PROBE}">New</button>')
    fresh = contracts.build_world(committed, decisions)
    assert fresh[contracts.NEEDS] == {}
    assert fresh["controls"][f"btn-{PROBE}"] == home
    # The only change is the new control: one line in the diff.
    assert contracts.changes("world", committed, fresh) == [
        f"world/controls: + btn-{PROBE}: {home}"]


def test_a_create_control_added_inside_a_constraint_panel_is_nested_under_it(
        monkeypatch, index, decisions):
    committed = contracts.committed_manifest("create")
    panel, home = _a_panel(decisions.CREATE, index, "NESTED")
    _inserted_into(monkeypatch, index, f'id="{panel}"',
                   f'<select id="{PROBE}"></select>')
    fresh = contracts.build_create(committed, decisions)
    assert fresh[contracts.NEEDS] == {}
    [tab] = [name for name, table in fresh["tabs"].items() if PROBE in table]
    assert fresh["tabs"][tab][PROBE] == home
    assert contracts.changes("create", committed, fresh) == [
        f"create/tabs/{tab}: + {PROBE}: {home}"]


def test_a_control_with_no_declared_panel_is_left_for_a_decision(
        monkeypatch, index, decisions):
    committed = contracts.committed_manifest("world")
    _inserted_into(monkeypatch, index, 'id="tab-studio"',
                   f'<button id="btn-{PROBE}">Stray</button>')
    fresh = contracts.build_world(committed, decisions)
    assert f"btn-{PROBE}" not in fresh["controls"]
    message = fresh[contracts.NEEDS][f"controls/btn-{PROBE}"]
    assert "no declared panel encloses it" in message
    assert "WORLD['controls']" in message and "decisions.py" in message


def test_a_removed_control_needs_a_recorded_retirement(
        monkeypatch, index, decisions):
    committed = contracts.committed_manifest("world")
    control, home = _a_placed_control(committed, index)
    renamed_id = f"{control}-{PROBE}"
    _edited_index(monkeypatch, index, f'id="{control}"', f'id="{renamed_id}"')
    fresh = contracts.build_world(committed, decisions)
    assert "gone from the World markup" in \
        fresh[contracts.NEEDS][f"controls/{control}"]
    # The rename is recorded, with its reason: one regeneration and done.
    renamed = contracts.build_world(committed, _with(decisions, renamed={
        control: (renamed_id, "says what it does")}))
    assert renamed[contracts.NEEDS] == {}
    assert renamed["controls"][renamed_id] == home
    # Or the retirement is, under the public surface's spelling of the id:
    # one record covers both manifests.
    retired = contracts.build_world(committed, _with(decisions, retired={
        f"id:{control}": "the job is done elsewhere"}))
    assert retired[contracts.NEEDS] == {}
    # A rename to something that does not exist excuses nothing.
    dangling = contracts.build_world(committed, _with(decisions, renamed={
        control: ("nowhere", "a typo")}))
    assert f"controls/{control}" in dangling[contracts.NEEDS]


def test_a_pending_departure_stays_pending_across_regenerations(
        monkeypatch, index, decisions):
    committed = contracts.committed_manifest("world")
    control, _home = _a_placed_control(committed, index)
    _edited_index(monkeypatch, index, f'id="{control}"',
                  f'id="{control}-{PROBE}"')
    first = contracts.build_world(committed, decisions)
    # Running the generator again must not launder the removal.
    second = contracts.build_world(first, decisions)
    assert f"controls/{control}" in second[contracts.NEEDS]


def test_renaming_an_id_less_controls_visible_label_needs_a_reason(
        monkeypatch, decisions):
    from scripts import build_feature_surface as surface_module
    real = surface_module.build_feature_surface()
    committed = contracts.committed_manifest("surface")
    old = next(row["identity"] for row in real["html"]["controls"]
               if row["identity"].startswith("label:summary:"))
    new = old + f" ({PROBE})"
    edited = json.loads(json.dumps(real))
    for row in edited["html"]["controls"]:
        if row["identity"] == old:
            row["identity"] = new
    monkeypatch.setattr(surface_module, "build_feature_surface", lambda: edited)
    fresh = contracts.build_surface(committed, decisions)
    assert f"controls/{old}" in fresh[contracts.NEEDS]
    recorded = contracts.build_surface(committed, _with(decisions, renamed={
        old: (new, "the panel's job changed")}))
    assert recorded[contracts.NEEDS] == {}
    assert new in recorded["controls"]


def test_an_added_route_is_pinned_with_its_owner_and_a_removed_one_is_not_lost(
        monkeypatch, decisions):
    from world import endpoint_contract
    committed = contracts.committed_manifest("endpoints")
    rows = endpoint_contract.endpoint_contracts()
    route = f"GET /api/{PROBE}"
    added = dict(rows[0], id=route,
                 owner={"handler": "x", "service": "world.probe"},
                 side_effect="read-only")
    monkeypatch.setattr(endpoint_contract, "endpoint_contracts",
                        lambda: rows + [added])
    fresh = contracts.build_endpoints(committed, decisions)
    assert fresh[contracts.NEEDS] == {}
    assert fresh["routes"][route] == {
        "service": "world.probe", "side_effect": "read-only"}
    assert contracts.changes("endpoints", committed, fresh) == [
        f"endpoints/routes: + {route}: "
        '{"service": "world.probe", "side_effect": "read-only"}']

    monkeypatch.setattr(endpoint_contract, "endpoint_contracts",
                        lambda: rows[1:])
    gone = contracts.build_endpoints(committed, decisions)
    assert f"routes/{rows[0]['id']}" in gone[contracts.NEEDS]


# ---------------------------------------------------------------------------
# Inference rules
# ---------------------------------------------------------------------------

def test_editor_owned_transport_preserves_literal_endpoint_actions(tmp_path):
    from world.endpoint_contract import extract_frontend_actions
    (tmp_path / 'editor.js').write_text('''class MapEditor {
  async request(url, options = {}) {
    return await fetch(url, { ...options, signal: this.signal });
  }
  async select() {
    await this.request(`/api/worlds/${encodeURIComponent(worldId)}/cell?lat=1`);
    await this.request('/api/edit-plan', {method: 'POST', body: '{}'});
    other.request('/api/not-an-editor-transport');
    request('/api/not-an-editor-method');
  }
}''')
    (tmp_path / 'unrelated.js').write_text("this.request('/api/not-a-fetch');")
    actions = extract_frontend_actions(tmp_path)
    assert [row['id'] for row in actions] == [
        'GET /api/worlds/{world_id}/cell', 'POST /api/edit-plan']
    assert all(row['transports'] == ['fetch'] for row in actions)
    assert all(row['sources'][0].startswith('web/editor.js:') for row in actions)


def test_editor_request_without_fetch_delegation_is_not_a_transport(tmp_path):
    from world.endpoint_contract import extract_frontend_actions
    (tmp_path / 'editor.js').write_text('''class MapEditor {
  async request(url, options = {}) {
    return this.localQueue.enqueue(url, options);
  }
  async select() {
    await this.request('/api/not-a-fetch');
  }
}''')
    assert extract_frontend_actions(tmp_path) == []


def test_editor_lifecycle_transport_keeps_all_committed_endpoint_calls(decisions):
    committed = contracts.committed_manifest('endpoints')
    fresh = contracts.build_endpoints(committed, decisions)
    assert fresh['frontend_actions'] == committed['frontend_actions']
    assert not any(key.startswith('frontend_actions/') for key in fresh[contracts.NEEDS])

RULES = {"panels": {"#tool-panel": "NESTED:btn-tool", ".workbench": "MODE:w",
                    "#drawer": "NESTED", "#bench > summary": "NESTED:btn-open"},
         "controls": {"btn-special": "PERSISTENT"}}


def test_the_nearest_declared_panel_wins():
    ancestors = (("section", {"class": "workbench"}),
                 ("div", {"id": "tool-panel"}))
    assert contracts.infer_home("x", ancestors, RULES)[0] == "NESTED:btn-tool"
    assert contracts.infer_home("x", ancestors[:1], RULES)[0] == "MODE:w"


def test_a_bare_nested_panel_means_nested_under_itself():
    ancestors = (("details", {"id": "drawer"}),)
    assert contracts.infer_home("x", ancestors, RULES)[0] == "NESTED:drawer"


def test_a_summary_is_named_by_its_disclosure():
    ancestors = (("details", {"id": "bench"}), ("summary", {}))
    assert contracts.infer_home("x", ancestors, RULES)[0] == "NESTED:btn-open"


def test_a_per_control_decision_beats_its_panel():
    ancestors = (("div", {"id": "tool-panel"}),)
    assert contracts.infer_home("btn-special", ancestors, RULES)[0] == \
        "PERSISTENT"


def test_no_panel_means_no_guess():
    home, where = contracts.infer_home(
        "x", (("div", {"id": "elsewhere"}),), RULES)
    assert home is None and "#elsewhere" in where


# ---------------------------------------------------------------------------
# The files themselves
# ---------------------------------------------------------------------------

def test_the_layout_is_one_entry_per_line_and_round_trips():
    manifest = {contracts.NEEDS: {},
                "controls": {"b": "MODE:x", "a": "PERSISTENT"},
                "routes": {"GET /x": {"service": "s", "side_effect": "r"}},
                "ids": ["one", "two"]}
    text = contracts.dumps(manifest)
    assert json.loads(text) == {"about": contracts.HEADER, **manifest}
    assert '    "a": "PERSISTENT",\n    "b": "MODE:x"\n' in text
    assert '"GET /x": {"service": "s", "side_effect": "r"}' in text


def test_every_committed_manifest_has_a_line_per_entry():
    """Two branches adding different controls must touch different lines,
    or every concurrent merge conflicts -- a table written on one line, or
    a count both branches bump, would."""
    for name, path in contracts.MANIFESTS.items():
        manifest = contracts.committed_manifest(name)
        lines = path.read_text(encoding="utf-8").splitlines()
        assert len(lines) >= contracts.size(manifest), name
        assert max(len(line) for line in lines[2:]) < 400, (
            f"{name}: a line holds more than one entry")


def test_a_conflicted_manifest_reads_as_the_union_of_both_sides(tmp_path):
    """Two branches each added a control and each regenerated; the merge
    conflicts. Reading it must lose neither side, or a regeneration after
    the merge would mistake one side's addition for nothing at all."""
    ours = {contracts.NEEDS: {},
            "controls": {"a": "PERSISTENT", "ours": "MODE:x"}}
    theirs = {contracts.NEEDS: {},
              "controls": {"a": "PERSISTENT", "theirs": "MODE:y"}}
    left = contracts.dumps(ours).splitlines(keepends=True)
    right = contracts.dumps(theirs).splitlines(keepends=True)
    head = [line for line in left if line in right][:5]
    body_left = [line for line in left if line not in head]
    body_right = [line for line in right if line not in head]
    conflicted = ("".join(head) + "<<<<<<< ours\n" + "".join(body_left)
                  + "=======\n" + "".join(body_right) + ">>>>>>> theirs\n")
    path = tmp_path / "world_controls.json"
    path.write_text(conflicted, encoding="utf-8")
    merged = contracts.read_manifest(path)
    assert set(merged["controls"]) == {"a", "ours", "theirs"}


def test_the_committed_manifests_are_current():
    for name in contracts.MANIFESTS:
        contracts.check_manifest(name)


def test_the_check_mode_writes_nothing(capsys):
    before = {name: path.read_text(encoding="utf-8")
              for name, path in contracts.MANIFESTS.items()}
    assert contracts.main(["--check"]) == 0
    assert "up to date" in capsys.readouterr().out
    assert before == {name: path.read_text(encoding="utf-8")
                      for name, path in contracts.MANIFESTS.items()}
