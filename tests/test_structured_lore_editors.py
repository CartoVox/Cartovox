"""Unit tests for B8 structured worldbuilding editors (magic, pantheon, faction chart)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from zipfile import ZipFile

from PIL import Image
from pypdf import PdfReader
import pytest

from world import (
    gazetteer,
    lore_override,
    lore_scope,
    lore_structured,
    search_index,
    world_bible,
)


def _make_world(tmp_path: Path) -> str:
    world_dir = tmp_path / "world"
    world_dir.mkdir()
    (world_dir / "world.json").write_text(json.dumps({
        "id": "test-world",
        "name": "Aethelgard",
        "world_shape": "globe",
    }), encoding="utf-8")
    (world_dir / "world_summary.json").write_text(json.dumps({
        "planet": {"seed": 42, "radius_km": 6371.0},
        "names": {
            "realms": {"C1": "Valoria", "C2": "Ironmarch"},
            "cultures": {"C1": "Tideborn"},
            "cities": {"C1": "Sunhaven"},
        },
    }), encoding="utf-8")
    (world_dir / "world_lore.json").write_text(json.dumps({
        "world_name": "Aethelgard",
        "realms": [
            {"id": "C1", "name": "Valoria", "capital": "Sunhaven", "summary": "A coastal realm."},
            {"id": "C2", "name": "Ironmarch", "capital": "Duskhold", "summary": "A northern march."},
        ],
        "cultures": [{"id": "C1", "name": "Tideborn", "philosophy": "Follow the tide."}],
        "religions": [],
        "settlements": [{"name": "Sunhaven"}],
    }), encoding="utf-8")
    return str(world_dir)


def _save_structured(world_dir: str, slug: str, title: str, payload: dict, *, scope=None):
    clean = lore_structured.clean_structured(payload)
    assert clean is not None
    markdown = lore_structured.render_markdown(title, clean, scope=scope)
    fields = lore_structured.infobox_fields(clean)
    category = lore_structured.KIND_CATEGORY[clean["kind"]]
    overrides = lore_override.get_lore_overrides(world_dir)
    overrides.setdefault("notes", {})[slug] = markdown
    meta = {"category": category, "fields": fields, "structured": clean}
    if scope:
        meta["scope"] = scope
    overrides.setdefault("note_meta", {})[slug] = meta
    lore_override.save_lore_overrides(world_dir, overrides)
    return clean, markdown


@pytest.mark.parametrize("shape,extra", [
    ("globe", {}), ("globe", {"real_earth": "named"}), ("globe", {"home_region": "r1"}),
    ("disc", {}), ("flat", {"flat_edge": "sea"}), ("flat", {"flat_edge": "torus"}),
    ("flat", {"flat_edge": "ring"}),
], ids=["planet", "earth", "region", "disc", "flat", "torus", "single-ring"])
def test_the_saved_chart_and_token_open_on_each_world_kind(tmp_path, shape, extra):
    """Exercise the public dispatch with saved records and each project's on-disk markers."""
    from studio_routes.registry import dispatch_world_action_route, dispatch_world_read_route
    from world.token_composer import save_token

    world = Path(_make_world(tmp_path))
    config = {"seed": 42, "world_shape": shape, **extra}
    manifest = json.loads((world / "world.json").read_text())
    manifest["world_shape"] = shape
    region = config.pop("home_region", None)
    if region:
        manifest["region_world"] = {"region": region, "level": "standard"}
    (world / "world.json").write_text(json.dumps(manifest))
    (world / "world_config.json").write_text(json.dumps(config))
    if shape == "flat":
        (world / "flat_world.json").write_text(json.dumps({"edge": config["flat_edge"]}))
    _save_structured(str(world), "old-court", "Old Court", {"kind": "pantheon", "deities": []})
    save_token(str(world), {"name": "Seal", "subject_kind": "realm", "subject_key": "C1"})
    before = {p: p.read_bytes() for p in world.glob("*.json")}
    root = str(tmp_path)
    catalog = dispatch_world_action_route("/api/worlds/world/lore-import", body={"action": "catalog"}, worlds_root=root)
    assert catalog.status == 200
    assert [(r["slug"], r["structured"]["kind"]) for r in catalog.body["entries"]] == [("old-court", "pantheon")]
    tokens = dispatch_world_read_route("/api/worlds/world/tokens", query={}, worlds_root=root)
    assert [(r["name"], r["subject_key"]) for r in tokens.body["tokens"]] == [("Seal", "C1")]
    assert all(p.read_bytes() == contents for p, contents in before.items())


def test_magic_system_roundtrip_search_links_and_world_bible(tmp_path, monkeypatch):
    world_dir = _make_world(tmp_path)
    scope = {"entries": [{"id": "realms:C1", "name": "Valoria"}, {"id": "cultures:C1", "name": "Tideborn"}]}
    payload = {
        "kind": "magic_system",
        "summary": "Drawing salt-resonance from tidal currents bordering [[Ironmarch]].",
        "sources": [{"name": "Lunar Tides", "detail": "Strongest at spring tide"}],
        "rules": ["Cannot be cast inland beyond a day's march from salt water."],
        "costs": ["Drains body warmth and leaves frost-rime on fingers."],
        "practitioners": [{"name": "Brinewrights", "role": "Navigators and storm-wardens"}],
        "links": [{"id": "realms:C1", "name": "Valoria", "kind_label": "Realm"}],
    }
    clean, md = _save_structured(world_dir, "tideweaving", "Tideweaving", payload, scope=scope)

    # Uses existing lore_overrides.json storage only — no new sidecar files.
    assert sorted(p.name for p in Path(world_dir).iterdir()) == [
        "lore_overrides.json", "world.json", "world_lore.json", "world_summary.json",
    ]
    assert "[[Valoria]]" in md
    assert "[[Tideborn]]" in md
    assert "[[Ironmarch]]" in md

    # Catalog & dossier carry structured data and resolved [[ ]] links.
    cat = lore_scope.catalog(world_dir)
    entry = next(row for row in cat["entries"] if row["id"] == "lore:note:tideweaving")
    assert entry["category"] == "magic"
    assert entry["structured"] == clean

    dossier = lore_scope.dossier(world_dir, "lore:note:tideweaving")
    assert dossier["structured"]["kind"] == "magic_system"
    assert dossier["structured"]["sources"][0]["name"] == "Lunar Tides"
    assert dossier["edit"] == {"lore": "lore:note:tideweaving", "structured": "magic_system"}
    related_names = {r["name"] for r in dossier["related"]}
    assert {"Valoria", "Tideborn", "Ironmarch"} <= related_names

    # Gazetteer search finds it by title, source, practitioner, and rule terms.
    g_index = lore_scope.with_lore(gazetteer.build_gazetteer_index(world_dir, write_cache=False), world_dir)
    lore_row = next(r for r in g_index["entries"] if r["id"] == "lore:note:tideweaving")
    assert "brinewrights" in lore_row["search"]
    assert "lunar tides" in lore_row["search"]

    # Library search finds it too.
    idx = search_index.build_index(str(tmp_path), world_ids=["world"])
    hits = search_index.search(idx, "Brinewrights")["results"]
    assert any(hit["title"] == "Tideweaving" and hit["reference"] == "lore:note:tideweaving" for hit in hits)

    # World Bible (PDF & EPUB) includes the magic system cleanly without raw [[ ]].
    raw_img = io.BytesIO()
    Image.new("RGB", (64, 32), "tan").save(raw_img, "JPEG")
    monkeypatch.setattr(world_bible, "_atlas", lambda *_: [("Physical relief", raw_img.getvalue())])
    for fmt in ("pdf", "epub"):
        out_path = Path(world_bible.build(world_dir, format=fmt))
        try:
            if fmt == "pdf":
                text = "\n".join(page.extract_text() for page in PdfReader(out_path).pages)
            else:
                with ZipFile(out_path) as book:
                    text = "\n".join(book.read(n).decode() for n in book.namelist() if n.endswith(".xhtml"))
            assert "Tideweaving" in text
            assert "Lunar Tides" in text
            assert "Brinewrights" in text
            assert "[[" not in text
        finally:
            out_path.unlink()


def test_pantheon_hierarchy_cycle_safety_tree_and_search(tmp_path):
    world_dir = _make_world(tmp_path)
    payload = {
        "kind": "pantheon",
        "summary": "The sea-gods revered across [[Valoria]].",
        "deities": [
            {"id": "d1", "name": "Thalassa", "domains": ["Sea", "Storms"], "epithet": "Mother of Tides", "parent": ""},
            {"id": "d2", "name": "Kaelen", "domains": "Harbours, Trade", "epithet": "Keeper of Beacons", "parent": "d1"},
            {"id": "d3", "name": "Vespera", "domains": ["Abyss"], "epithet": "The Deep", "parent": "d1"},
        ],
        "relationships": [
            {"source": "d2", "target": "d3", "relation": "rival of", "note": "Calm harbour vs deep trench"},
        ],
    }
    _save_structured(world_dir, "twelve-tides", "The Twelve Tides", payload)

    dossier = lore_scope.dossier(world_dir, "lore:note:twelve-tides")
    tree = dossier["structured"]["tree"]
    assert len(tree) == 1
    assert tree[0]["name"] == "Thalassa"
    assert [child["name"] for child in tree[0]["children"]] == ["Kaelen", "Vespera"]
    assert dossier["structured"]["relationships"][0]["source_name"] == "Kaelen"
    assert dossier["structured"]["relationships"][0]["target_name"] == "Vespera"

    # Search finds pantheon by deity name and domain.
    idx = search_index.build_index(str(tmp_path), world_ids=["world"])
    assert any(h["title"] == "The Twelve Tides" for h in search_index.search(idx, "Thalassa")["results"])
    assert any(h["title"] == "The Twelve Tides" for h in search_index.search(idx, "Harbours")["results"])

    # Cycle-breaking keeps tree construction deterministic and acyclic.
    cyclic = lore_structured.clean_structured({
        "kind": "pantheon",
        "deities": [
            {"id": "a", "name": "Alpha", "parent": "b"},
            {"id": "b", "name": "Beta", "parent": "a"},
        ],
    })
    assert cyclic is not None
    assert any(d["parent"] == "" for d in cyclic["deities"])
    assert len(lore_structured.build_tree(cyclic["deities"], "parent")) >= 1


def test_faction_org_chart_tree_links_and_search(tmp_path):
    world_dir = _make_world(tmp_path)
    payload = {
        "kind": "faction_chart",
        "summary": "Naval command headquartered in [[Sunhaven]].",
        "offices": [
            {"id": "o1", "rank": "Tier 1", "office": "First Sea Lord", "holder": "Admiral Veyra", "reports_to": ""},
            {"id": "o2", "rank": "Tier 2", "office": "Harbour Master", "holder": "Captain Orin", "reports_to": "o1"},
            {"id": "o3", "rank": "Tier 2", "office": "Signal Warden", "holder": "Mistress Sola", "reports_to": "o1"},
        ],
    }
    _save_structured(world_dir, "iron-admiralty", "The Iron Admiralty", payload)

    dossier = lore_scope.dossier(world_dir, "lore:note:iron-admiralty")
    assert dossier["structured"]["kind"] == "faction_chart"
    tree = dossier["structured"]["tree"]
    assert len(tree) == 1
    assert tree[0]["office"] == "First Sea Lord"
    assert tree[0]["holder"] == "Admiral Veyra"
    assert [c["office"] for c in tree[0]["children"]] == ["Harbour Master", "Signal Warden"]

    # Gazetteer and Library search find it by office and holder.
    g_index = lore_scope.with_lore(gazetteer.build_gazetteer_index(world_dir, write_cache=False), world_dir)
    row = next(r for r in g_index["entries"] if r["id"] == "lore:note:iron-admiralty")
    assert "first sea lord" in row["search"]
    assert "admiral veyra" in row["search"]

    idx = search_index.build_index(str(tmp_path), world_ids=["world"])
    assert any(h["title"] == "The Iron Admiralty" for h in search_index.search(idx, "Veyra")["results"])
