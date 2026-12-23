"""A custom field whose name holds a hidden place must not reach players."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from world import player_vault, world_website


HIDDEN = "Sunken Door"


def test_a_hidden_place_named_in_a_field_key_stays_off_every_player_surface(tmp_path, monkeypatch):
    kept = player_vault.player_fields(
        {HIDDEN: "a tavern", "Harbour": "deep water", "Note": f"the {HIDDEN} is sealed"},
        {HIDDEN})
    assert HIDDEN not in kept
    assert kept.get("Harbour") == "deep water"
    assert kept.get("Note") == ""
    # A hidden place called like a part of the page's record takes nothing away.
    assert player_vault.player_value({"title": "The Salt Guild"}, {"Title"}) == {"title": "The Salt Guild"}

    world_dir = tmp_path / "world"
    world_dir.mkdir()
    (world_dir / "world.json").write_text(json.dumps({"id": "w1", "name": "Solaria"}), encoding="utf-8")
    (world_dir / "campaigns.json").write_text(json.dumps({"active_id": "c1", "campaigns": [{
        "id": "c1", "name": "Table", "player_title": "The Known Coast",
        "visible_lore_categories": ["story_pins"], "revealed_feature_ids": []}]}), encoding="utf-8")

    row = {
        "id": "lore:note:guild", "title": "The Salt Guild", "category_label": "Faction",
        "players": True, "text": "# The Salt Guild\n\nThe guild weighs every cart.\n",
        "fields": {HIDDEN: "ask below", "Harbour": "deep water"},
        "structured": {"kind": "note"},
        "scope": {"label": "the town"},
    }
    monkeypatch.setattr(player_vault, "shared_lore", lambda _w: [row])
    monkeypatch.setattr(player_vault, "build_lore_overlay", lambda _w, **_k: {"features": [
        {"id": "s1", "name": HIDDEN, "category": "story_pins", "lon": 5, "lat": 5}]})
    monkeypatch.setattr(player_vault, "build_gazetteer_index", lambda _w: {"entries": []})
    page = player_vault.shared_page(row, {}, {HIDDEN})
    assert HIDDEN not in page
    assert "deep water" not in page, "the vault shares a page's text, not its custom fields"

    built = player_vault.build(str(world_dir), "c1")
    archive = zipfile.ZipFile(io.BytesIO(built["zip"]))
    vault_text = "\n".join(archive.read(name).decode("utf-8")
                           for name in archive.namelist() if name.endswith(".md"))
    assert HIDDEN not in vault_text

    from world import offline_web_map
    monkeypatch.setattr(offline_web_map, "_places", lambda _w, _c, **_k: ([], 6371.0))
    monkeypatch.setattr("world.lore_scope.catalog", lambda _w, text=True: {"entries": [row]})
    monkeypatch.setattr(player_vault, "hidden_names", lambda _w, _c: {HIDDEN})
    pages = world_website._pages_and_places(str(world_dir), {
        "id": "c1", "visible_lore_categories": ["story_pins"], "revealed_feature_ids": []})[0]
    said = json.dumps(pages, ensure_ascii=False)
    assert HIDDEN not in said
    assert "Harbour" in said and "deep water" in said

    root = Path(__file__).resolve().parents[1]
    for name in ("player_atlas.py", "player_handout.py"):
        source = (root / "world" / name).read_text(encoding="utf-8")
        assert 'get("fields")' not in source and "['fields']" not in source
