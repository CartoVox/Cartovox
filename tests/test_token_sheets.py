"""Printable tokens for the table, keeping the campaign's player rules."""

from __future__ import annotations

import json

import pytest

from world import player_atlas, token_sheets

pypdf = pytest.importorskip("pypdf")

OVERLAY = {"planet": {"radius_km": 6371.0}, "features": [
    {"id": "C1", "name": "Anchor", "category": "capitals", "lat": 10.0, "lon": 20.0},
    {"id": "C2", "name": "Hollowmere", "category": "capitals", "lat": -30.0, "lon": 120.0},
    {"id": "t1", "name": "Brinewick", "category": "settlements", "lat": 12.0, "lon": 22.0},
    {"id": "pin_1", "name": "Hidden Door", "category": "story_pins", "lat": 1.0, "lon": 1.0},
    {"id": "P1", "name": "The Sunken Crown", "category": "wonders", "lat": 0.0, "lon": 0.0},
]}
HIDDEN = ("Hollowmere", "Brinewick", "Hidden Door", "The Sunken Crown", "Black Host", "Mira Vell")
ARMS = {"shape": "heater", "field": {"division": "plain", "tinctures": ["gules"]},
        "charge": {"kind": "mullet", "arrangement": "one", "tincture": "or"}}


@pytest.fixture()
def world(tmp_path, monkeypatch):
    fog = {"enabled": True, "steps": [{"op": "reveal", "kind": "circle", "points": [[20.0, 10.0]], "radius_km": 800}]}
    (tmp_path / "campaigns.json").write_text(json.dumps({"active_id": "c1", "campaigns": [{
        "id": "c1", "name": "Table", "player_title": "The Known Coast",
        "visible_lore_categories": ["capitals", "wonders", "story_pins"],
        # Tamsin is revealed in the campaign; Brannoc stands on the table.
        "revealed_feature_ids": ["characters:Tamsin Reed"],
        "fog": fog,
        "tokens": [{"id": "a", "name": "The Grey Company", "kind": "party", "colour": "#3a7bd5",
                    "lat": 10, "lon": 20, "player_visible": True},
                   {"id": "c", "name": "Old Brannoc", "kind": "unit", "colour": "#6d5a45",
                    "lat": 10, "lon": 21, "player_visible": True},
                   {"id": "b", "name": "Black Host", "kind": "army", "colour": "#b3352b",
                    "lat": 0, "lon": 0, "player_visible": False}]}]}))
    monkeypatch.setattr(player_atlas, "build_lore_overlay", lambda _w: OVERLAY)
    from world import heraldry
    from world.heraldry import clean_spec
    spec = clean_spec(ARMS)
    monkeypatch.setattr(heraldry, "realm_arms", lambda _w: [{"name": "Coastreach", "spec": spec}])
    folder = tmp_path / "codex" / "characters"
    folder.mkdir(parents=True)
    # Mira is the secret villain: no reveal, no token players can see.
    (folder / "Mira Vell.md").write_text("---\nname: Mira Vell\n---\n# Mira Vell\n\nSecretly the heir.\n")
    (folder / "Tamsin Reed.md").write_text("---\nname: Tamsin Reed\n---\n# Tamsin Reed\n\nA ferrywoman.\n")
    (folder / "Brannoc.md").write_text("---\nname: Brannoc\naliases: Old Brannoc\n---\n# Brannoc\n")
    return tmp_path


def test_the_sheet_holds_what_players_may_see(world):
    built = token_sheets.build(str(world), "c1")
    assert built["counts"] == {"parties": 2, "characters": 2, "realms": 1, "settlements": 1}
    words = "\n".join(built["labels"])
    assert [name for name in HIDDEN if name in words] == []
    for name in ("The Grey Company", "Tamsin Reed", "Brannoc", "Coastreach", "Anchor"):
        assert name in built["labels"]
    # A character is named, never described.
    assert "ferrywoman" not in words
    reader = pypdf.PdfReader(__import__("io").BytesIO(built["pdf"]))
    assert len(reader.pages) == built["pages"] == 1
    assert reader.pages[0].mediabox.width == pytest.approx(210 / 25.4 * 72, rel=0.01)
    assert [name for name in HIDDEN if name.encode() in built["pdf"]] == []
    assert "The Known Coast" in str(reader.metadata.title)


def test_tokens_are_an_inch_across(world):
    assert round(token_sheets.DISC_MM * token_sheets.MM) == 300
    assert token_sheets.initials("The Grey Company") == "GC"
    assert token_sheets.initials("Mira") == "M"


def test_a_long_list_runs_onto_more_pages_and_a_bad_page_is_refused(world, monkeypatch):
    from world import heraldry
    from world.heraldry import clean_spec
    monkeypatch.setattr(heraldry, "realm_arms",
                        lambda _w: [{"name": f"Realm {i}", "spec": clean_spec(ARMS)} for i in range(40)])
    assert token_sheets.build(str(world), "c1", page="letter")["pages"] >= 2
    with pytest.raises(ValueError):
        token_sheets.build(str(world), "c1", page="a0")


def test_the_route_sends_a_pdf(world, monkeypatch):
    from studio_routes.world_exports import get_token_sheet
    response = get_token_sheet("w1", str(world), {"campaign": ["c1"]}, {})
    assert response.status == 200 and str(response.path).endswith("token-sheet-c1-a4.pdf")
    missing = get_token_sheet("w1", str(world), {"campaign": ["nobody"]}, {})
    assert missing.status == 404


def test_every_character_only_when_asked_and_the_same_rule_as_the_vault(world, monkeypatch):
    from world import player_vault
    every = token_sheets.build(str(world), "c1", every_character=True)
    assert "Mira Vell" in every["labels"] and every["counts"]["characters"] == 3
    assert "heir" not in "\n".join(every["labels"])
    # The vault names the same characters the default sheet does.
    campaign = json.loads((world / "campaigns.json").read_text())["campaigns"][0]
    met, strangers = player_vault.known_characters(str(world), campaign)
    sheet = token_sheets.build(str(world), "c1")
    on_sheet = {row for row in sheet["labels"] if row in {"Mira Vell", "Tamsin Reed", "Brannoc"}}
    assert {row["name"] for row in met} == on_sheet == {"Tamsin Reed", "Brannoc"}
    assert [row["name"] for row in strangers] == ["Mira Vell"]


def test_the_route_asks_for_every_character_by_name(world):
    from studio_routes.world_exports import get_token_sheet
    table = get_token_sheet("w1", str(world), {"campaign": ["c1"]}, {})
    master = get_token_sheet("w1", str(world), {"campaign": ["c1"], "characters": ["all"]}, {})
    assert str(table.path).endswith("token-sheet-c1-a4.pdf")
    assert str(master.path).endswith("token-sheet-c1-a4-every-character.pdf")
    # Named for the world (world_ids.export_stem): nameless, so its folder.
    assert master.download_name == f"{world.name}_tokens_a4_every_character.pdf"


def test_revealing_a_character_puts_them_on_the_sheet_and_in_the_vault(world, monkeypatch):
    import io
    import zipfile
    from world import player_vault
    from world.campaign import load_campaigns, update_campaigns
    listed = {row["id"]: row["name"] for row in load_campaigns(str(world))["characters"]}
    assert listed["characters:Mira Vell"] == "Mira Vell"
    monkeypatch.setattr(player_vault, "build_lore_overlay", lambda _w: OVERLAY)
    monkeypatch.setattr(player_vault, "build_gazetteer_index", lambda _w: {"entries": [
        {"id": "characters:Mira Vell", "kind": "characters", "kind_label": "Character", "name": "Mira Vell"}]})

    def vault_files():
        archive = zipfile.ZipFile(io.BytesIO(player_vault.build(str(world), "c1")["zip"]))
        return {name.split("/", 1)[1] for name in archive.namelist()}
    assert "Mira Vell" not in token_sheets.build(str(world), "c1")["labels"]
    assert "Characters/Mira Vell.md" not in vault_files()
    # The campaign page's Reveal to players sends exactly this.
    update_campaigns(str(world), {"action": "reveal_feature", "campaign_id": "c1",
                                  "feature_id": "characters:Mira Vell", "revealed": True})
    assert "Mira Vell" in token_sheets.build(str(world), "c1")["labels"]
    assert "Characters/Mira Vell.md" in vault_files()
    # Hide from players takes her back off both.
    update_campaigns(str(world), {"action": "reveal_feature", "campaign_id": "c1",
                                  "feature_id": "characters:Mira Vell", "revealed": False})
    assert "Mira Vell" not in token_sheets.build(str(world), "c1")["labels"]
    assert "Characters/Mira Vell.md" not in vault_files()


def test_a_character_of_a_house_bears_its_arms_on_the_disc(world, monkeypatch):
    from world import heraldry
    from world.heraldry import clean_spec
    from world.manuscript.characters import create_character
    monkeypatch.setattr(heraldry, "realm_arms",
                        lambda *_args, **_kwargs: [{"id": "realm_1", "key": "C1", "name": "Coastreach",
                                                    "spec": clean_spec(ARMS)}])
    create_character(str(world), "Edric Thorne", {"house": "Thorne"})
    found = token_sheets.pieces(str(world), {"tokens": [], "revealed_feature_ids": []}, every_character=True)
    people = {row["name"]: row for row in found["characters"]}
    assert people["Edric Thorne"]["arms"]["field"]
    assert "arms" not in people["Tamsin Reed"]
    built = token_sheets.build(str(world), "c1", every_character=True)
    # The arms stand where the initials would; the name is still printed.
    assert "Edric Thorne" in built["labels"] and "ET" not in built["labels"]
    assert "TR" in built["labels"]


def test_the_players_sheet_names_a_house_member_without_their_arms(world, monkeypatch):
    from world import heraldry
    from world.heraldry import clean_spec
    from world.manuscript.characters import create_character
    monkeypatch.setattr(heraldry, "realm_arms",
                        lambda *_args, **_kwargs: [{"id": "realm_1", "key": "C1", "name": "Coastreach",
                                                    "spec": clean_spec(ARMS)}])
    create_character(str(world), "Edric Thorne", {"house": "Thorne"})
    campaign = {"tokens": [], "revealed_feature_ids": ["characters:Edric Thorne"]}
    people = {row["name"]: row for row in token_sheets.pieces(str(world), campaign)["characters"]}
    # Met, so named; the house's arms stay on the game master's sheet.
    assert "Edric Thorne" in people and "arms" not in people["Edric Thorne"]
    every = token_sheets.pieces(str(world), campaign, every_character=True)
    assert "arms" in {row["name"]: row for row in every["characters"]}["Edric Thorne"]
