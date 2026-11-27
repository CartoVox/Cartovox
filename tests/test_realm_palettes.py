"""Saved realm palettes paint realms on the political map, vector map, atlas
plates and Render Studio, while per-nation author colours always win (B23)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

from studio_routes.world_map_reads import get_presentation
from studio_routes.world_mutations import patch_presentation
from world import atlas_plate_edits as plate_edits
from world import atlas_stages, cartography, colour_ramps, presentation, render_studio, styles, vector_map


def _make_world(tmp_path):
    """Tiny saved world with 2 realms, land, elevation and minimal metadata."""
    h, w = 24, 48
    elev = np.full((h, w), -500.0, dtype=np.float32)
    land = np.zeros((h, w), dtype=bool)
    elev[4:20, 4:44] = 300.0
    land[4:20, 4:44] = True
    realm = np.full((h, w), -1, dtype=np.int32)
    realm[4:20, 4:24] = 0
    realm[4:20, 24:44] = 1
    np.savez_compressed(
        tmp_path / "world_data.npz",
        elevation=elev,
        land=land,
        realm=realm,
        biome_id=np.where(land, 4, 0).astype(np.int32),
        temp_annual=np.full((h, w), 14.0, dtype=np.float32),
        precip_annual=np.full((h, w), 900.0, dtype=np.float32),
        is_river=np.zeros((h, w), dtype=bool),
        is_lake=np.zeros((h, w), dtype=bool),
        flow_acc=np.ones((h, w), dtype=np.float32),
        canopy=np.zeros((h, w), dtype=np.float32),
        sea_ice=np.zeros((h, w), dtype=bool),
        ice_fraction=np.zeros((h, w), dtype=np.float32),
        settlement_suitability=np.where(land, 0.5, 0.0).astype(np.float32),
        fantasy_id=np.zeros((h, w), dtype=np.int32),
        fantasy_intensity=np.zeros((h, w), dtype=np.float32),
    )
    summary = {
        "names": {"realms": {"C1": "Aurelia", "C2": "Borealis"}},
        "config": {"width": w, "height": h},
    }
    (tmp_path / "world_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    (tmp_path / "world_config.json").write_text(json.dumps({"width": w, "height": h}), encoding="utf-8")
    lore = {
        "realms": [
            {"id": "realm_1", "name": "Aurelia", "capital": "Solis", "provenance": {"key": "C1"}},
            {"id": "realm_2", "name": "Borealis", "capital": "Frosthold", "provenance": {"key": "C2"}},
        ]
    }
    (tmp_path / "world_lore.json").write_text(json.dumps(lore), encoding="utf-8")
    colour_ramps.save(str(tmp_path), [{
        "id": "imperial",
        "name": "Imperial",
        "kind": "realms",
        "colours": ["#11aa22", "#2233ee"],
    }])
    return str(tmp_path)


def test_realm_colour_precedence_author_beats_palette_beats_default():
    pal = [(17, 170, 34), (34, 51, 238)]
    assert styles.realm_colour(0, author=None, palette=pal) == (17, 170, 34)
    assert styles.realm_colour(1, author=None, palette=pal) == (34, 51, 238)
    # Author per-nation colour wins for realm 0 while realm 1 takes the palette.
    assert styles.realm_colour(0, author={0: "#ff00aa"}, palette=pal) == (255, 0, 170)
    assert styles.realm_colour(1, author={0: "#ff00aa"}, palette=pal) == (34, 51, 238)
    # Without a palette, built-in REALM_PALETTE applies.
    assert styles.realm_colour(0) == styles.REALM_PALETTE[0]


def test_presentation_route_saves_validates_and_lists_realm_palettes(tmp_path):
    world_dir = _make_world(tmp_path)
    initial = get_presentation("w", world_dir, {}, {}).body
    assert [row["id"] for row in initial["realm_palette_options"]] == ["imperial"]
    assert "realm_palette" not in initial

    bad = patch_presentation("w", world_dir, {"realm_palette": "missing-id"}, {})
    assert bad.status == 400

    saved = patch_presentation("w", world_dir, {"realm_palette": "imperial"}, {})
    assert saved.status == 200 and saved.body["realm_palette"] == "imperial"
    assert presentation.load_presentation(world_dir)["realm_palette"] == "imperial"
    assert colour_ramps.realm_palette_colours(world_dir, None) == [(17, 170, 34), (34, 51, 238)]

    cleared = patch_presentation("w", world_dir, {"realm_palette": ""}, {})
    assert cleared.status == 200 and "realm_palette" not in cleared.body


def test_political_map_dynamic_controls_and_vector_map_honour_palette_and_author_override(tmp_path):
    from world import dynamic_map_controls as dmc, nations

    world_dir = _make_world(tmp_path)
    presentation.save_presentation(world_dir, {"realm_palette": "imperial"})
    nations.set_colour(world_dir, 0, "#ee1144")

    # Dynamic political ("realms") categories: realm 0 keeps author colour, realm 1 gets palette colour.
    with np.load(tmp_path / "world_data.npz") as data:
        cats = {row["key"]: row["color"] for row in dmc._view_categories(world_dir, "realms", data)}
    assert cats["realm_0"] == "#ee1144"
    assert cats["realm_1"] == "#2233ee"

    # Style source signature tracks active realm palette for cache invalidation.
    sig = styles._style_source(world_dir, "realms")
    assert sig["realm_palette"] == [[17, 170, 34], [34, 51, 238]]
    assert sig["realm_colours"]["0"] == "#ee1144"

    # Vector map builder uses selected realm_palette while author override wins.
    opts_world = vector_map.clean_options()
    builder = vector_map._Builder(world_dir, opts_world)
    assert builder.realm_colour({"key": "C1"}) == "#ee1144"
    assert builder.realm_colour({"key": "C2"}) == "#2233ee"

    opts_builtin = vector_map.clean_options(realm_palette="default")
    builder_default = vector_map._Builder(world_dir, opts_builtin)
    assert builder_default.realm_colour({"key": "C1"}) == "#ee1144"
    assert builder_default.realm_colour({"key": "C2"}) == styles.realm_colour_hex(1)


def test_atlas_plate_edits_and_stage_realms_honour_palette_and_author_override(tmp_path):
    doc, _ = plate_edits.apply_change({}, {"plate": "01-world", "realm_palette": "imperial"})
    assert plate_edits.PlateLook(doc, "01-world").realm_palette == "imperial"
    doc, _ = plate_edits.apply_change(doc, {"plate": "01-world", "realm_palette": None})
    assert plate_edits.PlateLook(doc, "01-world").realm_palette == ""
    with pytest.raises(ValueError):
        plate_edits.apply_change(doc, {"plate": "01-world", "realm_palette": "bad palette!"})

    # stage_realms paints realm 0 with author colour and realm 1 with realm_palette colour.
    h, w = 24, 48
    realm = np.full((h, w), -1, dtype=np.int32)
    realm[:, :24] = 0
    realm[:, 24:] = 1
    base = np.full((h, w, 3), 220.0, dtype=np.float32)

    def _run_stage(author_map, pal):
        rgb = base.copy()
        canvas = atlas_stages.Canvas(rgb)
        canvas.sd = np.full((h, w), 10.0, dtype=np.float32)
        canvas.drift = np.zeros((h, w), dtype=np.float32)
        fields = SimpleNamespace(Lp=np.ones((h, w), dtype=bool), REALM=realm)
        geom = SimpleNamespace(Wp=w, Hp=h, px_per_cell=1.0, unit_px=1.0)
        resampler = SimpleNamespace(up=lambda arr, _m=None: np.asarray(arr, dtype=np.float32))
        atlas_stages.stage_realms(
            canvas, fields, geom, resampler, SimpleNamespace(road_coarsen=1),
            settle=SimpleNamespace(realm=realm), rng=np.random.default_rng(7),
            wash=True, borders=False, realm_colours=author_map, realm_palette=pal)
        return canvas.rgb

    painted = _run_stage({0: "#ff0000"}, [(0, 255, 0), (0, 0, 255)])
    # Realm 0 got red (R > G, R > B); Realm 1 got blue from palette (B > R, B > G).
    r0 = painted[12, 8]
    r1 = painted[12, 36]
    assert r0[0] > r0[1] + 5 and r0[0] > r0[2] + 5
    assert r1[2] > r1[0] + 5 and r1[2] > r1[1] + 5


def test_render_studio_realms_and_tinted_borders_honour_palette_and_author_override(tmp_path):
    from world import nations

    world_dir = _make_world(tmp_path)
    nations.set_colour(world_dir, 0, "#ee1144")
    source = render_studio.Source(world_dir)
    plan = render_studio.plan(
        world_dir, resolution=256, layers=["realms"],
        appearance={"map_style": "natural", "realm_palette": "imperial"},
    )
    tile = render_studio.tile_grid(256, 256, height=plan["resolution"]["height"])[0]
    pixels = render_studio.render_tile(source, plan, "realms", tile)
    # Sample inside realm 0 (west half) vs realm 1 (east half).
    mid_y = pixels.shape[0] // 2
    left = pixels[mid_y, pixels.shape[1] // 4, :3].astype(int)
    right = pixels[mid_y, 3 * pixels.shape[1] // 4, :3].astype(int)
    # Realm 0 is author red (#ee1144 -> R dominant); Realm 1 is palette blue (#2233ee -> B dominant).
    assert left[0] > left[1] + 40 and left[0] > left[2] + 20
    assert right[2] > right[0] + 40 and right[2] > right[1] + 40
    # Tinted border helper obeys the exact same precedence.
    assert render_studio._realm_tint(0, author={0: "#ee1144"}, palette=[(17, 170, 34), (34, 51, 238)]) == (238, 17, 68)
    assert render_studio._realm_tint(1, author={0: "#ee1144"}, palette=[(17, 170, 34), (34, 51, 238)]) == (34, 51, 238)
