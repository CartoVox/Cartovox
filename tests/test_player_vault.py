"""A campaign's Codex for its players, with nothing they have not been shown."""

from __future__ import annotations

import io
import json
import re
import zipfile

import pytest

from world import player_vault

OVERLAY = {"features": [
    {"id": "C1", "name": "Anchor", "category": "capitals", "lat": 10.0, "lon": 20.0},
    {"id": "t1", "name": "Brine", "category": "settlements", "lat": 12.0, "lon": 22.0},
    {"id": "P1", "name": "The Sunken Crown", "category": "wonders", "lat": 0.0, "lon": 0.0},
    {"id": "P2", "name": "The Glass Wood", "category": "wonders", "lat": 5.0, "lon": 5.0},
    {"id": "pin_1", "name": "Hidden Door", "category": "story_pins", "lat": 1.0, "lon": 1.0},
]}
ENTRIES = [
    {"id": "realms:R1", "kind": "realms", "kind_label": "Realm", "name": "Coastreach"},
    {"id": "lands:L1", "kind": "lands", "kind_label": "Land", "name": "Salt Flats"},
    {"id": "cities:C1", "kind": "cities", "kind_label": "Settlement", "name": "Anchor"},
    {"id": "cities:t1", "kind": "cities", "kind_label": "Settlement", "name": "Brine"},
    {"id": "powers:P1", "kind": "powers", "kind_label": "Place of power", "name": "The Sunken Crown"},
    {"id": "powers:P2", "kind": "powers", "kind_label": "Place of power", "name": "The Glass Wood"},
]


def _dossier(entry_id):
    entry = next(row for row in ENTRIES if row["id"] == entry_id)
    return {
        "id": entry_id, "name": entry["name"], "kind": entry["kind"], "kind_label": entry["kind_label"],
        "location": {"lat": 10.0, "lon": 20.0},
        "pronunciation": {"say": "AN-kor", "gloss": "the held line"},
        "sections": [
            {"id": "place", "title": "The place", "facts": [
                {"label": "Where", "value": "10.0°N 20.0°E"},
                {"label": "Nearest wonder", "value": "The Sunken Crown, 900 km south"},
                {"label": "Harbour", "value": "deep water"}]},
            {"id": "story", "title": "Story material", "facts": [
                {"label": "Hook", "value": "GM ONLY: the harbourmaster is a spy"}]},
        ],
        "related": [{"id": "realms:R1", "relation": "held by"},
                    {"id": "powers:P1", "relation": "guards"},
                    {"id": "cities:t1", "relation": "trades with"}],
        "neighbours": [{"id": "cities:t1", "distance_km": 120, "bearing": "E"},
                       {"id": "lands:L1", "distance_km": 40, "bearing": "N"}],
    }


@pytest.fixture()
def vault(tmp_path, monkeypatch):
    (tmp_path / "campaigns.json").write_text(json.dumps({"active_id": "c1", "campaigns": [{
        "id": "c1", "name": "Table", "player_title": "The Known Coast",
        "player_summary": "What the party has seen from the ship.",
        "visible_lore_categories": ["capitals", "wonders", "story_pins"],
        "revealed_feature_ids": ["P2"]}]}), encoding="utf-8")
    monkeypatch.setattr(player_vault, "build_lore_overlay", lambda _w: OVERLAY)
    monkeypatch.setattr(player_vault, "build_gazetteer_index", lambda _w: {"entries": ENTRIES})
    monkeypatch.setattr(player_vault, "build_gazetteer_entry",
                        lambda _w, entry_id, world=None: _dossier(entry_id))
    built = player_vault.build(str(tmp_path), "c1")
    archive = zipfile.ZipFile(io.BytesIO(built["zip"]))
    files = {name.split("/", 1)[1]: archive.read(name).decode("utf-8") for name in archive.namelist() if name.endswith(".md")}
    return built, files


def test_the_party_gets_public_geography_and_only_the_places_it_was_shown(vault):
    built, files = vault
    assert sorted(files) == sorted([
        "Index.md", "Realms/Coastreach.md", "Lands/Salt Flats.md",
        "Settlements/Anchor.md", "Places of power/The Glass Wood.md"])
    # Brine's category is not shown; the Sunken Crown is not revealed.
    assert built["pages"] == 4 and built["root"] == "The Known Coast — player vault"


def test_nothing_hidden_is_named_anywhere(vault):
    _built, files = vault
    everything = "\n".join(files.values())
    for secret in ("The Sunken Crown", "Hidden Door", "Brine", "GM ONLY", "Story material"):
        assert secret not in everything, secret
    anchor = files["Settlements/Anchor.md"]
    assert "- **Harbour:** deep water" in anchor and "Nearest wonder" not in anchor
    assert anchor.startswith('---\nkind: "Settlement"\nlocation: [10.0, 20.0]\n---')


def test_links_only_join_pages_the_party_has(vault):
    _built, files = vault
    pages = {path.rsplit("/", 1)[-1][:-3] for path in files if path != "Index.md"}
    for path, text in files.items():
        for target in re.findall(r"\[\[([^\]]+)\]\]", text):
            assert target in pages, (path, target)
    anchor = files["Settlements/Anchor.md"]
    assert "- held by: [[Coastreach]]" in anchor and "- [[Salt Flats]] — 40 km, N" in anchor
    index = files["Index.md"]
    assert index.startswith("# The Known Coast\n\nWhat the party has seen from the ship.")
    assert "## Places of power\n\n- [[The Glass Wood]]" in index


def test_an_unknown_campaign_is_refused(tmp_path, monkeypatch):
    (tmp_path / "campaigns.json").write_text(json.dumps({"campaigns": []}), encoding="utf-8")
    monkeypatch.setattr(player_vault, "build_lore_overlay", lambda _w: OVERLAY)
    with pytest.raises(KeyError):
        player_vault.build(str(tmp_path), "nope")


def test_the_route_and_the_campaign_button_are_wired():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    routes = (root / "studio_routes" / "world_exports.py").read_text(encoding="utf-8")
    assert '"export/player-vault"' in routes and 'content_type="application/zip"' in routes
    campaign = (root / "web" / "campaign.js").read_text(encoding="utf-8")
    assert "export/player-vault?campaign=" in campaign
    assert "listen(el.vault, 'click', downloadPlayerVault);" in campaign


def test_characters_the_party_has_met_are_named_and_no_one_else(tmp_path, monkeypatch):
    folder = tmp_path / "codex" / "characters"
    folder.mkdir(parents=True)
    (folder / "Mira Vell.md").write_text("---\nname: Mira Vell\n---\n# Mira Vell\n\nSecretly the heir.\n")
    (folder / "Tamsin Reed.md").write_text("---\nname: Tamsin Reed\n---\n# Tamsin Reed\n\nA ferrywoman.\n")
    (tmp_path / "campaigns.json").write_text(json.dumps({"active_id": "c1", "campaigns": [{
        "id": "c1", "player_title": "The Known Coast", "visible_lore_categories": ["capitals"],
        "revealed_feature_ids": ["characters:Tamsin Reed"], "tokens": []}]}))
    entries = ENTRIES + [
        {"id": "characters:Mira Vell", "kind": "characters", "kind_label": "Character", "name": "Mira Vell"},
        {"id": "characters:Tamsin Reed", "kind": "characters", "kind_label": "Character", "name": "Tamsin Reed"}]
    monkeypatch.setattr(player_vault, "build_lore_overlay", lambda _w: OVERLAY)
    monkeypatch.setattr(player_vault, "build_gazetteer_index", lambda _w: {"entries": entries})

    def dossier(_w, entry_id, world=None):
        page = _dossier(entry_id)
        page["sections"][0]["facts"].append({"label": "Ruled by", "value": "Mira Vell, in secret"})
        return page
    monkeypatch.setattr(player_vault, "build_gazetteer_entry", dossier)
    built = player_vault.build(str(tmp_path), "c1")
    archive = zipfile.ZipFile(io.BytesIO(built["zip"]))
    files = {name.split("/", 1)[1]: archive.read(name).decode("utf-8") for name in archive.namelist() if name.endswith(".md")}
    assert "Characters/Tamsin Reed.md" in files and "ferrywoman" not in files["Characters/Tamsin Reed.md"]
    # Mira is not in the vault, and no line naming her is either.
    assert not any("Mira Vell" in text or "Mira Vell" in name for name, text in files.items())
