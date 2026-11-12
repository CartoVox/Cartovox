"""Authored government choices agree across preview, saved readers and exports."""
import json
from types import SimpleNamespace

from studio_routes.registry import dispatch_exact_route
from world.government import apply_design, design, normalise
from world.government_reading import reading_rows
from world.lore_status import ensure_lore_field_status

CHOICES = {"origin": "exile_clans", "origin_story": "The exiles refuse the old hunger.",
           "values": ["collective", "openness"], "pillars": ["fishing_guilds", "clergy"],
           "authority": "council"}


def test_preview_is_the_saved_design_and_rejects_unreadable_choices():
    from world.endpoint_contract import endpoint_contracts
    original = json.loads(json.dumps(CHOICES))
    response = dispatch_exact_route("POST", "/api/government/preview", body={"government": CHOICES})
    realm = {"ruler": {"name": "Queen Ana", "title": "Queen"}}
    apply_design(realm, CHOICES)
    assert response.status == 200
    # The preview also sends the composed name's message beside it, for the
    # reader's language; the design itself is the saved one.
    previewed = dict(response.body["government"])
    said = previewed.pop("i18n")
    assert said["government_type"] == design(CHOICES)["government_type"].message()
    assert previewed == realm["government_design"] == design(CHOICES)
    assert CHOICES == original
    assert dispatch_exact_route("GET", "/api/government/catalog").body["government"]["origins"]
    for invalid in (None, [], {"values": ["made_up"]}, {"origin_story": "x" * 801}):
        assert dispatch_exact_route("POST", "/api/government/preview", body={"government": invalid}).status == 400
    routes = {row["id"]: row for row in endpoint_contracts()}
    assert routes["POST /api/government/preview"]["side_effect"] == "read-only-computation"


def test_authored_design_reaches_compendium_handbook_and_dossier_without_writing_on_read(tmp_path):
    from test_lore_status import _legacy_lore, _stats
    from world.codex import build_codex_vault
    from world.handbook import build_handbooks
    from world.gazetteer import _people_section

    lore = ensure_lore_field_status(_legacy_lore(), generated=True)
    realm = lore["realms"][0]
    apply_design(realm, CHOICES)
    rows = reading_rows(realm)
    build_codex_vault(str(tmp_path), lore, _stats())
    build_handbooks(str(tmp_path), lore, _stats())
    portable = (tmp_path / "codex/_generated/realms/Northwatch.md").read_text()
    handbook = (tmp_path / "handbooks/Northwatch.md").read_text()
    world = SimpleNamespace(names={"realms": {"C1": realm["name"]}},
                            lore_realm_by_fid={"C1": realm}, culture_by_id={})
    before = json.dumps(realm, sort_keys=True)
    section, _, _ = _people_section(world, "C1")
    facts = {row["label"]: row for row in section["facts"]}
    for label, value in rows:
        assert value in portable and value in handbook
        assert facts[label]["value"] == value and facts[label]["status"] == "authored"
    assert json.dumps(realm, sort_keys=True) == before
    assert reading_rows({}) == []
    assert "unreadable" in reading_rows({"government": {"values": ["unknown"]}})[0][1]


def test_structured_design_is_an_atomic_rebuild_canon_field():
    from world.rebuild_canon import SCHEMAS, _extract
    normalized = normalise(CHOICES)
    fields = _extract({"government": CHOICES, "government_design": {"outdated": True}}, SCHEMAS["realms"])
    assert fields == {"government": normalized}
    assert _extract({"government": {"origin": "invalid"}}, SCHEMAS["realms"]) == {}
