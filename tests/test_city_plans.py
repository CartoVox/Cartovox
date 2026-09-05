"""City plans: one drawn sheet per capital and seat, read from the ground."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

from studio_routes.world_read import dispatch_world_read_route
from tests.professionalization_world import build_professionalization_world
from world import city_plans

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def _fields(*, coast: bool, river: bool):
    """A small world: land in the middle, sea to the east, a river south-north."""
    height, width = 24, 48
    land = np.zeros((height, width), dtype=bool)
    land[4:20, 8:30] = True
    elevation = np.where(land, 300.0, -1200.0)
    elevation[4:20, 8:18] += 900.0          # hills to the west, up to the inland site
    is_river = np.zeros_like(land)
    flow = np.zeros((height, width), dtype=float)
    if river:
        is_river[6:19, 18] = True
        flow[6:19, 18] = math.pi * 1.5        # flowing north, through the site
    lake = np.zeros_like(land)
    canopy = np.where(land, 0.6, 0.0)
    realm = np.where(land, 0, -1).astype(np.int32)
    site_col = 29 if coast else 18
    return {
        "land": land, "elevation": elevation, "is_river": is_river,
        "lake": lake, "flow_angle": flow, "canopy": canopy, "realm": realm,
    }, {"row": 12, "col": site_col}


def _site(role="capital", **extra):
    base = {"key": "C1", "role": role, "name": "Harbourhold", "row": 12, "col": 29,
            "lat": 0.0, "lon": 0.0, "port": True, "harbour": 0.8, "kind": "port",
            "biome": "Temperate broadleaf forest", "elevation_m": 300.0,
            "suitability": 0.9, "coast_distance_km": 3.0, "realm": "Westmark",
            "government": "Merchant League", "culture": "The Westfolk"}
    base.update(extra)
    return base


def test_the_ground_decides_shore_river_and_the_high_side():
    fields, at = _fields(coast=True, river=False)
    context = city_plans.terrain_context(_site(**at), fields)
    assert context["coast"] is not None and abs(context["coast"]) < 0.4, "sea lies east"
    assert context["river"] is False and context["river_angle"] is None
    assert context["forest"] > 0.3 and context["arid"] is False
    fields, at = _fields(coast=False, river=True)
    context = city_plans.terrain_context(_site(port=False, **at), fields)
    assert context["coast"] is None
    assert context["river"] is True
    assert context["uphill"] is not None


def test_a_plan_keeps_its_walls_on_land_and_its_quays_on_the_water():
    fields, at = _fields(coast=True, river=False)
    site = _site(**at)
    plan = city_plans.plan_city(site, city_plans.terrain_context(site, fields), seed=7)
    assert plan["port"] is True and plan["shore_kind"] == "sea"
    assert plan["style"] == "grid", "a Merchant League lays its streets out"
    assert len(plan["walls"]) == 18 and len(plan["gates"]) >= 3
    for x, y in plan["walls"]:
        assert 0.0 < x < 1.0 and 0.0 < y < 1.0
        assert not city_plans._side_of_shore(x, y, plan), "walls never stand in the sea"
    kinds = {mark["kind"] for mark in plan["landmarks"]}
    assert {"keep", "temple", "market", "docks"} <= kinds
    # Every gate faces the land, away from the shore.
    for angle in plan["gate_angles"]:
        assert math.cos(angle - plan["shore_angle"]) <= 0.35


def test_a_crown_city_grows_in_rings_and_bridges_its_river():
    fields, at = _fields(coast=False, river=True)
    site = _site(port=False, government="High Kingdom", **at)
    plan = city_plans.plan_city(site, city_plans.terrain_context(site, fields), seed=7)
    assert plan["style"] == "rings" and len(plan["rings"]) == 2
    assert plan["shore_kind"] is None and plan["port"] is False
    assert plan["river"] and len(plan["river"]) > 10
    assert any(mark["kind"] == "riverside" for mark in plan["landmarks"])
    assert any(city_plans._crossing(avenue, plan["river"]) for avenue in plan["avenues"])


def test_the_same_world_draws_the_same_city(tmp_path):
    fields, at = _fields(coast=True, river=True)
    site = _site(**at)
    context = city_plans.terrain_context(site, fields)
    first = city_plans.plan_city(site, context, seed=11)
    second = city_plans.plan_city(site, context, seed=11)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    other = city_plans.plan_city(site, context, seed=12)
    assert other["walls"] != first["walls"]
    a = tmp_path / "a.png"
    b = tmp_path / "b.png"
    city_plans.render_city_plan(first, str(a), width_px=420, seed=11)
    city_plans.render_city_plan(second, str(b), width_px=420, seed=11)
    assert hashlib.sha256(a.read_bytes()).hexdigest() == hashlib.sha256(b.read_bytes()).hexdigest()
    image = Image.open(a)
    assert image.size == (420, int(420 * 0.78))


def test_sites_take_every_capital_then_the_best_seats_within_the_cap():
    names = {"cities": {"C1": "Anchor", "C2": "Hold", "s1": "Ford", "s2": "Mill"},
             "realms": {"C1": "Westmark", "C2": "Eastreach"},
             "cultures": {"C1": "The West", "C2": "The East"}}
    realms = [{"name": "Westmark", "capital": "Anchor", "government_type": "Empire",
               "culture_name": "The West"},
              {"name": "Eastreach", "capital": "Hold", "government_type": "Kingdom",
               "culture_name": "The East"}]
    cradles = [{"row": 1, "col": 1, "suitability": 0.5}, {"row": 2, "col": 2, "suitability": 0.4}]
    secondary = [{"row": 3, "col": 3, "suitability": 0.2}, {"row": 4, "col": 4, "suitability": 0.9}]
    realm_grid = np.zeros((6, 6), dtype=np.int32)
    realm_grid[4, 4] = 1
    sites = city_plans.city_sites(names, cradles, secondary, realms, realm_grid, max_plans=3)
    assert [row["key"] for row in sites] == ["C1", "C2", "s2"]
    assert sites[0]["government"] == "Empire" and sites[0]["realm"] == "Westmark"
    assert sites[2]["name"] == "Mill" and sites[2]["realm"] == "Eastreach"
    assert sites[2]["culture"] == "The East"


def test_saved_worlds_draw_their_plans_and_record_them(tmp_path):
    world = build_professionalization_world(tmp_path)
    result = city_plans.render_saved_city_plans(str(world), width_px=360)
    assert result["count"] >= 1
    records = result["city_plans"]
    for row in records:
        assert (world / row["path"]).is_file()
        assert row["role"] in ("capital", "seat") and row["quarters"]
    summary = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))
    assert summary["city_plans"] == records
    saved = json.loads((world / "city_plans" / "city_plans.json").read_text(encoding="utf-8"))
    assert saved["plans"] == records
    # The plates listing carries them as a city group with a stable url.
    response = dispatch_world_read_route(
        "/api/worlds/world_professionalization/plates", query={},
        worlds_root=str(tmp_path))
    assert response.status == 200
    cities = [row for row in response.body["plates"] if row["kind"] == "city"]
    assert len(cities) == len(records)
    assert cities[0]["title"].endswith("— city plan")
    assert cities[0]["url"].startswith(
        "/api/worlds/world_professionalization/file/city_plans/")
    assert response.body["city_plans"] == {"count": len(records), "available": True}


def test_generation_and_resimulation_draw_the_plans_before_the_codex():
    for relative in ("generate.py", "world/override.py"):
        source = (ROOT / relative).read_text(encoding="utf-8")
        assert "build_city_plans(" in source, relative
        assert source.index("build_city_plans(") < source.rindex("build_codex_vault("), relative
    codex = (ROOT / "world" / "codex.py").read_text(encoding="utf-8")
    assert "**City plan**" in codex
    browser = (WEB / "atlas-browser.js").read_text(encoding="utf-8")
    assert "city: 'City plans'" in browser
    assert "btn-render-city-plans" in browser
    assert "plate.kind !== 'city'" in browser


def test_a_rename_redraws_the_plans_that_carry_the_old_name(tmp_path):
    from world.lore_override import get_lore_overrides, reapply_to_world, save_lore_overrides

    world = build_professionalization_world(tmp_path)
    city_plans.render_saved_city_plans(str(world), width_px=360)
    summary = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))
    first = summary["city_plans"][0]
    before = (world / first["path"]).read_bytes()
    lore = json.loads((world / "world_lore.json").read_text(encoding="utf-8"))
    realm = lore["realms"][0]["name"]
    overrides = get_lore_overrides(str(world))
    overrides["renames"]["realms"] = {realm: "The Amber March"}
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))
    summary = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))
    redrawn = next(row for row in summary["city_plans"] if row["key"] == first["key"])
    assert redrawn["realm"] == "The Amber March"
    assert (world / redrawn["path"]).read_bytes() != before


def test_a_long_city_name_is_fitted_to_its_column_not_cut():
    from PIL import ImageDraw
    canvas = Image.new("RGB", (400, 100), "white")
    d = ImageDraw.Draw(canvas)
    short_font, short_lines = city_plans._fit_title("ZHARG", 40, 300, d)
    assert short_lines == ["ZHARG"] and short_font.size == 40
    font, lines = city_plans._fit_title("ZHARGUNDBAR OF THE EASTERN MARCHES", 40, 300, d)
    assert font.size < 40
    assert 1 <= len(lines) <= 2
    for line in lines:
        assert d.textlength(line, font=font) <= 300


def test_regional_water_cannot_be_pulled_into_a_city_sheet():
    fields, at = _fields(coast=True, river=False)
    for distance in (None, 20.0, 116.779):
        site = _site(**at, coast_distance_km=distance)
        plan = city_plans.plan_city(site, city_plans.terrain_context(site, fields), seed=7)
        assert plan["shore"] is None
        assert plan["port"] is False
        assert not any(mark["kind"] == "docks" for mark in plan["landmarks"])
    fields, at = _fields(coast=False, river=False)
    fields["lake"][at["row"], at["col"] + 1] = True
    fields["is_river"][at["row"], at["col"] + 1] = True
    site = _site(**at, port=False)
    context = city_plans.terrain_context(site, fields)
    assert context["lake_distance_km"] > 100
    plan = city_plans.plan_city(site, context, seed=7)
    assert plan["shore"] is None and plan["river"] is None


def test_visible_shore_uses_measured_distance_and_planet_size():
    fields, at = _fields(coast=True, river=False)
    site = _site(**at, coast_distance_km=4.5)
    plan = city_plans.plan_city(site, city_plans.terrain_context(site, fields), seed=7)
    assert plan["shore_distance_km"] == 4.5
    # Both endpoints are on the measured shore normal; no random displacement there.
    for x, y in (plan["shore"][0], plan["shore"][-1]):
        distance = (x - .5) * math.cos(plan["shore_angle"]) + (y - .5) * math.sin(plan["shore_angle"])
        assert abs(distance * plan["radius_km"] / plan["radius"] - 4.5) < 1e-9
    fields["radius_km"] = 1000.0
    small = city_plans.terrain_context(site, fields)
    fields["radius_km"] = 2000.0
    large = city_plans.terrain_context(site, fields)
    assert large["cell_ns_km"] == small["cell_ns_km"] * 2


def test_city_foundation_does_not_paint_over_its_river(tmp_path):
    fields, at = _fields(coast=False, river=True)
    site = _site(port=False, **at)
    plan = city_plans.plan_city(site, city_plans.terrain_context(site, fields), seed=7)
    plan['river'] = [(0.38, 0.1), (0.38, 0.9)]
    for key in ('avenues','roads','rings','lanes','grid_lines','landmarks','gates'):
        plan[key] = []
    image = city_plans.render_city_plan(plan, str(tmp_path/'river.png'), width_px=600)
    x = int(image.height * (.03 + .94 * .38))
    y = int(image.height * (.03 + .94 * .45))
    red, green, blue = image.getpixel((x,y))
    assert blue > red + 20 and green > red + 15, 'water remains visible inside the walls'
