"""Unit tests for B9 World website static HTML export."""

from __future__ import annotations

import json
from pathlib import Path
from zipfile import ZipFile

from PIL import Image

from studio_routes.world_exports import get_world_website
from world import lore_override, lore_structured, offline_web_map, world_website


def _setup_world(tmp_path: Path, monkeypatch):
    tile = tmp_path / "tile.png"
    Image.new("RGB", (516, 516), (120, 160, 90)).save(tile)
    monkeypatch.setattr(offline_web_map.map_tiles, "capability", lambda *_: {"revision": "rev1"})
    monkeypatch.setattr(offline_web_map.map_tiles, "render_place",
                        lambda _world, layers, *_place, before=None: [tile for _layer in layers])

    world_dir = tmp_path / "world"
    world_dir.mkdir()
    (world_dir / "world.json").write_text(json.dumps({"id": "w1", "name": "Solaria"}), encoding="utf-8")
    (world_dir / "world_summary.json").write_text(json.dumps({
        "planet": {"seed": 7, "radius_km": 6371.0},
        "names": {"realms": {"C1": "Valoria"}, "cultures": {"C1": "Tideborn"}},
    }), encoding="utf-8")
    (world_dir / "world_lore.json").write_text(json.dumps({
        "world_name": "Solaria",
        "realms": [{"id": "C1", "name": "Valoria", "capital": "Sunhaven"}],
        "cultures": [{"id": "C1", "name": "Tideborn"}],
        "timeline": [{"era": "First Age", "events": [{"event": "The Great Flood", "year": "120"}]}],
    }), encoding="utf-8")
    (world_dir / "historical_map.json").write_text(json.dumps({
        "eras": [{"title": "Age of Sail", "events": [{"title": "Founding of Sunhaven", "year": "410", "description": "Harbour built."}]}],
    }), encoding="utf-8")

    # Add a shared pantheon (with a GM secret) and a GM-only faction org chart.
    pantheon = lore_structured.clean_structured({
        "kind": "pantheon",
        "deities": [
            {"id": "d1", "name": "Thalassa", "domains": ["Sea"], "parent": ""},
            {"id": "d2", "name": "Kaelen", "domains": ["Trade"], "parent": "d1"},
        ],
        "relationships": [{"source": "d1", "target": "d2", "relation": "created"}],
    })
    faction = lore_structured.clean_structured({
        "kind": "faction_chart",
        "offices": [
            {"id": "o1", "rank": "Tier 1", "office": "Shadow Master", "holder": "Vesper", "reports_to": ""},
        ],
    })
    overrides = lore_override.get_lore_overrides(str(world_dir))
    overrides["notes"]["twelve-tides"] = (
        lore_structured.render_markdown("The Twelve Tides", pantheon)
        + "\n> [!secret]\n> Thalassa is asleep beneath the trench.\n"
    )
    overrides["note_meta"]["twelve-tides"] = {"category": "faith", "players": True, "structured": pantheon}
    overrides["notes"]["shadow-guild"] = lore_structured.render_markdown("Shadow Guild", faction)
    overrides["note_meta"]["shadow-guild"] = {"category": "faction", "structured": faction}
    lore_override.save_lore_overrides(str(world_dir), overrides)
    return world_dir


def test_world_website_author_export_has_deep_zoom_wiki_timeline_graphs_and_progress(tmp_path, monkeypatch):
    world_dir = _setup_world(tmp_path, monkeypatch)
    assert offline_web_map.MAX_LEVEL >= 4

    est = world_website.estimate(str(world_dir), max_level=1)
    assert est["max_level"] == 1
    assert est["tiles"] > 0
    assert est["pages"] >= 4
    assert est["graphs"] >= 2

    ticks = []
    out = Path(world_website.build(
        str(world_dir), theme="atlas-dark", max_level=1,
        progress=lambda done, total, phase: ticks.append((done, total, phase)),
    ))
    try:
        assert ticks and ticks[-1][0] == ticks[-1][1]
        with ZipFile(out) as zf:
            names = set(zf.namelist())
            assert {"index.html", "map.html", "compendium.html", "timeline.html", "graphs.html",
                    "site.css", "site.js", "map-viewer.js", "site-data.js", ".nojekyll"} <= names
            assert 'data-site-theme="atlas-dark"' in zf.read("index.html").decode()
            graphs_html = zf.read("graphs.html").decode()
            assert "Thalassa" in graphs_html and "Kaelen" in graphs_html
            assert "Shadow Master" in graphs_html
            site_data = zf.read("site-data.js").decode()
            assert "Founding of Sunhaven" in site_data
            assert "The Great Flood" in site_data
            assert any(n.startswith("tiles/") and "/1/" in n for n in names)
            assert any(n.startswith("wiki/") and n.endswith(".html") for n in names)
    finally:
        out.unlink()


def test_world_website_player_safe_strips_gm_entries_secrets_and_spoilers(tmp_path, monkeypatch):
    world_dir = _setup_world(tmp_path, monkeypatch)
    campaign = {
        "id": "camp1", "player_title": "Known Reach",
        "visible_map_views": ["relief", "realms"],
        "visible_lore_categories": ["capitals"],
        "revealed_feature_ids": [],
        "fog": {"enabled": True, "steps": [{"kind": "circle", "op": "reveal", "radius_km": 900, "points": [[-1, 0]]}]},
    }
    overlay = {"features": [
        {"id": "p1", "name": "Known Port", "category": "capitals", "lon": -1, "lat": 0},
        {"id": "p2", "name": "Hidden Citadel", "category": "capitals", "lon": 60, "lat": 50},
    ]}
    from world import lore_map
    monkeypatch.setattr(offline_web_map, "_campaign", lambda _w, _c: campaign)
    monkeypatch.setattr(lore_map, "build_lore_overlay", lambda _w, **_kw: overlay)

    est_resp = get_world_website("w1", str(world_dir), {"estimate": ["1"], "players": ["1"], "max_level": ["1"]}, {})
    assert est_resp.status == 200
    assert est_resp.body["campaign"] == "camp1"
    assert "Known Port" in est_resp.body["page_sample"]
    assert "Hidden Citadel" not in est_resp.body["page_sample"]

    resp = get_world_website("w1", str(world_dir), {"players": ["1"], "max_level": ["1"], "theme": ["midnight"]}, {})
    assert resp.download_name == "player-world-website.zip"
    try:
        with ZipFile(resp.path) as zf:
            all_text = "\n".join(
                zf.read(name).decode("utf-8", errors="ignore")
                for name in zf.namelist() if name.endswith((".html", ".js"))
            )
            assert "Known Reach" in all_text
            assert "Known Port" in all_text
            assert "Thalassa" in all_text  # explicitly shared with players
            # GM-only & secrets must never appear
            assert "Hidden Citadel" not in all_text
            assert "Shadow Guild" not in all_text
            assert "Shadow Master" not in all_text
            assert "asleep beneath the trench" not in all_text
            assert "Founding of Sunhaven" not in all_text
            # Only player-safe layer tiles
            assert all(n.startswith("tiles/relief/") for n in zf.namelist() if n.startswith("tiles/"))
    finally:
        Path(resp.path).unlink()


def test_a_shared_page_does_not_name_a_place_the_players_have_not_found(tmp_path, monkeypatch):
    """The player vault leaves such a paragraph out; the players' website
    printed it, and the structured page beside it."""
    from world import player_vault
    world_dir = _setup_world(tmp_path, monkeypatch)
    overrides = lore_override.get_lore_overrides(str(world_dir))
    overrides["notes"]["gossip"] = ("# Gossip\n\nThe beer is thin.\n\nThe cellar leads to the Sunken Door.\n\n"
                                    "Ask for [[Sunken Door|the back room]].\n\nBeds are two coppers.\n")
    overrides["note_meta"]["gossip"] = {"category": "place", "players": True, "tags": ["Sunken-Door", "taverns"]}
    tides = overrides["note_meta"]["twelve-tides"]["structured"]
    tides["deities"].append({"id": "d3", "name": "She of the Sunken Door", "domains": [], "parent": ""})
    lore_override.save_lore_overrides(str(world_dir), overrides)
    monkeypatch.setattr(player_vault, "build_lore_overlay", lambda _w, **_kw: {"features": [
        {"id": "s1", "name": "Sunken Door", "category": "story_pins", "lon": 5, "lat": 5}]})
    monkeypatch.setattr(offline_web_map, "_places", lambda _w, _c, **_k: ([], 6371.0))
    campaign = {"id": "c", "visible_lore_categories": ["story_pins"], "revealed_feature_ids": []}
    said = json.dumps(world_website._pages_and_places(str(world_dir), campaign)[0], ensure_ascii=False)
    assert "Sunken Door" not in said and "back room" not in said
    assert "sunken-door" not in said.lower() and "taverns" in said
    assert "The beer is thin." in said and "Beds are two coppers." in said and "Thalassa" in said
    # The author's own site keeps every word.
    assert "Sunken Door" in json.dumps(world_website._pages_and_places(str(world_dir), None)[0])
    # Once the party has found it, the page says it.
    campaign["revealed_feature_ids"] = ["s1"]
    assert "back room" in json.dumps(world_website._pages_and_places(str(world_dir), campaign)[0])


def test_a_long_article_is_whole_on_the_site_and_an_opening_in_the_map(tmp_path, monkeypatch):
    from world import gazetteer
    world_dir = _setup_world(tmp_path, monkeypatch)
    folder = world_dir / "codex" / "_generated" / "realms"
    folder.mkdir(parents=True)
    (folder / "Ash.md").write_text("# Ash\n\n" + "Rain falls on the hills. " * 200 + "\n\nThe last word is saffron.\n")
    monkeypatch.setattr(gazetteer, "build_gazetteer_index", lambda _w, **_k: {"entries": [
        {"id": "realms:C1", "name": "Ash", "kind": "realms", "kind_label": "Realm",
         "page": "codex/_generated/realms/Ash.md"}]})
    pages, places, _radius = world_website._pages_and_places(str(world_dir), None)
    ash = next(page for page in pages if page["name"] == "Ash")
    assert ash["body"].endswith("The last word is saffron.") and "saffron" in places[0]["search"]
    assert len(offline_web_map._places(str(world_dir), None)[0][0]["description"]) == 2400


def test_the_search_knows_every_word_of_a_long_page():
    body = " ".join(["The harbour is old."] * 60 + ["Lanterns hang over the quay."])
    assert "lanterns" in world_website._words(body) and world_website._words(body).count("harbour") == 1


def test_a_page_reads_as_prose_not_as_the_vaults_markdown():
    """The published pages printed the vault's own marks: the property block,
    "---", tables as pipes, asterisks, and a picture's Markdown."""
    from world.world_website import _markdown_to_html
    page = """---
type: "settlement"
tags:
  - "cartovox/settlement"
---
# Ash

**Role**: Capital of [[Kingdom of Alesund]], *old* and \\[sic\\], `12.5°S`
![City plan](../assets/city_plans/C1-ash.webp)

| Realm | Pressure |
|---|---:|
| [[Kingdom of Alesund\\|Alesund]] | 4 \\* 2 |

## Geography
### Nothing yet

## History

> *Unwritten — this page is yours.*

## Notes

> She said **no**.
> Then left.

3. third
4. fourth

---
"""
    made = _markdown_to_html(page, {"kingdom of alesund": "alesund"})
    assert made == """<p><strong>Role</strong>: Capital of <a class="wikilink" href="alesund.html">Kingdom of Alesund</a>, <em>old</em> and [sic], <code>12.5°S</code></p>
<div class="table-scroll"><table><thead><tr><th>Realm</th><th>Pressure</th></tr></thead><tbody><tr><td><a class="wikilink" href="alesund.html">Alesund</a></td><td>4 * 2</td></tr></tbody></table></div>
<h2>Notes</h2>
<blockquote><p>She said <strong>no</strong>.</p><p>Then left.</p></blockquote>
<ol start="3">
<li>third</li>
<li>fourth</li>
</ol>"""


# ---------------------------------------------------------------------------
# The pictures of its articles
# ---------------------------------------------------------------------------

def _picture_world(tmp_path, monkeypatch):
    """A shared tavern whose page holds a picture in the open and one of every
    kind the players may not see, each of its own colour."""
    from world import lore_attachments, player_vault
    world_dir = _setup_world(tmp_path, monkeypatch)
    colours = {}

    def attach(slug, name, size=(40, 30), mode="RGB"):
        folder = world_dir / lore_attachments.FOLDER / slug
        folder.mkdir(parents=True, exist_ok=True)
        colour = tuple((37 * (len(colours) + 2) * step) % 200 + 20 for step in (1, 3, 7))
        colours[name] = colour
        Image.new(mode, size, colour if mode == "RGB" else (*colour, 90)).save(folder / name)

    overrides = lore_override.get_lore_overrides(str(world_dir))
    overrides["notes"]["tavern"] = (
        "# The Tavern\n\nA low room.\n\n![The bar at dusk](bar.png)\n\n![[sign.png|The sign]] hangs outside.\n\n"
        "The cellar leads to the Sunken Door. ![[cellar.png]]\n\n## The Sunken Door\n\n![[behind.png]]\n\n"
        "## Beds\n\n![[beds.png]]\n\n![[sunken-door.png]]\n\n![Elsewhere](https://example.org/far.png)\n\n"
        "![Out](../../../world.json)\n\n> [!secret]\n> ![[secret-map.png]]\n> The map is false. ![](bar2.png)\n\n"
        "![[bar2.png]]\n")
    overrides["note_meta"]["tavern"] = {"category": "place", "players": True}
    for name in ("bar.png", "sign.png", "cellar.png", "behind.png", "beds.png", "sunken-door.png", "secret-map.png",
                 "bar2.png", "loose.png"):
        attach("tavern", name, size={"bar.png": (3000, 900), "behind.png": (600, 1200)}.get(name, (40, 30)),
               mode="RGBA" if name == "sign.png" else "RGB")
    # A page with nothing secret on it: what is attached to it is its gallery.
    overrides["notes"]["bridge"] = "# The Bridge\n\nThree arches.\n"
    overrides["note_meta"]["bridge"] = {"category": "place", "players": True}
    attach("bridge", "arches.png")
    attach("bridge", "to the Sunken Door.png")
    # A page the players do not have, and one about a place they have not found.
    overrides["notes"]["plot"] = "# The plot\n\n![[plot.png]]\n"
    overrides["note_meta"]["plot"] = {"category": "note"}
    attach("plot", "plot.png")
    overrides["notes"]["rumour"] = "# A rumour\n\n![[view.png]]\n"
    overrides["note_meta"]["rumour"] = {"category": "note", "players": True,
                                        "scope": {"entries": [{"id": "powers:P1", "name": "Sunken Door"}]}}
    attach("rumour", "view.png")
    lore_override.save_lore_overrides(str(world_dir), overrides)
    monkeypatch.setattr(player_vault, "build_lore_overlay", lambda _w, **_kw: {"features": [
        {"id": "s1", "name": "Sunken Door", "category": "story_pins", "lon": 5, "lat": 5}]})
    monkeypatch.setattr(offline_web_map, "_places", lambda _w, _c, **_k: ([], 6371.0))
    return world_dir, colours


def _pictures(filename, colours):
    """The attached pictures a site holds, told by their colour, and its pages."""
    import io
    with ZipFile(filename) as zf:
        found = {}
        for name in zf.namelist():
            if name.startswith("pictures/"):
                with Image.open(io.BytesIO(zf.read(name))) as image:
                    pixel = image.convert("RGB").getpixel((5, 5))
                    size = image.size
                near = min(colours, key=lambda key: sum(abs(a - b) for a, b in zip(colours[key], pixel)))
                found[near] = (name, size)
        pages = {name: zf.read(name).decode("utf-8") for name in zf.namelist() if name.endswith((".html", ".js"))}
    Path(filename).unlink()
    return found, pages


def test_the_players_site_never_holds_a_picture_they_may_not_see(tmp_path, monkeypatch):
    world_dir, colours = _picture_world(tmp_path, monkeypatch)
    campaign = {"id": "c", "player_title": "Known Reach", "visible_map_views": ["relief"], "visible_lore_categories": ["story_pins"],
                "revealed_feature_ids": [], "fog": {"enabled": False}}
    monkeypatch.setattr(offline_web_map, "_campaign", lambda _w, _c: campaign)
    found, pages = _pictures(world_website.build(str(world_dir), players=True, max_level=0), colours)
    # In a secret (even where the page shows it again), in or under words that
    # name a place not found, named after it, on a page not shared or about
    # that place, and one attached to a page that has secrets and shown
    # nowhere on it.
    assert set(found) == {"bar.png", "sign.png", "beds.png", "arches.png"}
    text = "\n".join(pages.values())
    assert not [name for name in colours if name in text], "a file's own name is told nowhere"
    assert "world.json" not in text and "example.org" not in text


def test_an_article_shows_its_pictures_at_a_readers_size(tmp_path, monkeypatch):
    world_dir, colours = _picture_world(tmp_path, monkeypatch)
    found, pages = _pictures(world_website.build(str(world_dir), max_level=0), colours)
    assert set(found) == set(colours), "the author's own site has every picture"
    name, size = found["bar.png"]
    assert size == (1280, 384) and name.endswith(".jpg")
    assert found["sign.png"][0].endswith(".png"), "one with clear parts stays clear"
    page = pages["wiki/the-tavern.html"]
    assert f'<figure><img src="../{name}" width="1280" height="384" alt="The bar at dusk" loading="lazy">' in page
    assert "<figcaption>The bar at dusk</figcaption>" in page
    assert f'<img src="../{found["sign.png"][0]}" width="40" height="30" alt="The sign" loading="lazy"> hangs outside.' in page
    assert f'<img src="../{found["behind.png"][0]}" width="360" height="720" alt="" loading="lazy">' in page
    # Attached and shown nowhere in the text: after it.
    assert page.index(found["loose.png"][0]) > page.index(found["bar2.png"][0])


def test_a_pages_picture_in_the_world_vault_is_on_its_page(tmp_path, monkeypatch):
    world_dir = _setup_world(tmp_path, monkeypatch)
    codex = world_dir / "codex" / "_generated"
    (codex / "assets" / "city_plans").mkdir(parents=True)
    (codex / "assets" / "arms").mkdir()
    (codex / "cities").mkdir()
    Image.new("RGB", (2000, 2000), (10, 200, 30)).save(codex / "assets" / "city_plans" / "C1-ash.webp")
    (codex / "assets" / "arms" / "C1.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    Image.new("RGB", (20, 20), (1, 2, 3)).save(world_dir / "outside.png")
    monkeypatch.setattr(offline_web_map, "_places", lambda _w, _c, **_k: ([{
        "id": "cities:C1", "name": "Ash", "kind_label": "Town", "subtitle": "", "lat": 1.0, "lon": 2.0,
        "folder": "codex/_generated/cities",
        "description": "# Ash\n\n![City plan](../assets/city_plans/C1-ash.webp)\n\n![Arms](../assets/arms/C1.svg)\n\n"
                       "![No](../../../outside.png)\n"}], 6371.0))
    filename = world_website.build(str(world_dir), max_level=0)
    with ZipFile(filename) as zf:
        pictures = sorted(name for name in zf.namelist() if name.startswith("pictures/"))
        assert sorted(name.rsplit(".", 1)[1] for name in pictures) == ["jpg", "svg"]
        page = zf.read("wiki/ash.html").decode()
        assert all(f"../{name}" in page for name in pictures) and "outside" not in page
    Path(filename).unlink()
