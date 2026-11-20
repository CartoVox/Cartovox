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
from world import city_fabric, city_plans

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
            "suitability": 0.9, "coast_distance_km": 0.42, "realm": "Westmark",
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
    assert plan["archetype"] == "grid"
    # The circuit is a closed run of straight lengths, not a fixed polygon:
    # every town used to be an eighteen-gon, which is a circle, which is why
    # a realm's plans all read as the same town drawn again.
    assert 8 <= len(plan["walls"]) <= 24 and len(plan["gates"]) >= 3
    for x, y in plan["walls"]:
        assert 0.0 < x < 1.0 and 0.0 < y < 1.0
        assert not city_plans._side_of_shore(x, y, plan), "walls never stand in the sea"
    kinds = {mark["kind"] for mark in plan["landmarks"]}
    assert {"keep", "temple", "market", "docks"} <= kinds
    # Every gate faces the land, away from the shore.
    for angle in plan["gate_angles"]:
        assert math.cos(angle - plan["shore_angle"]) <= 0.35


def test_a_river_capital_plans_quarters_on_both_banks():
    fields, at = _fields(coast=False, river=True)
    site = _site(port=False, government="High Kingdom", **at)
    plan = city_plans.plan_city(site, city_plans.terrain_context(site, fields), seed=7)
    assert plan["archetype"] == "banks"
    assert [d["pattern"] for d in plan["districts"]] == ["organic", "grid"]
    assert city_plans._crossing([d["centre"] for d in plan["districts"]], plan["river"])
    assert plan["shore_kind"] is None and plan["port"] is False
    assert plan["river"] and len(plan["river"]) > 10
    assert any(mark["kind"] == "riverside" for mark in plan["landmarks"])
    assert any(city_plans._crossing(avenue, plan["river"]) for avenue in plan["avenues"])
    assert len(plan["blocks"]) > 20 and len(plan["buildings"]) > 200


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


def _polygon_area(poly):
    total = 0.0
    for index in range(len(poly)):
        x0, y0 = poly[index]
        x1, y1 = poly[(index + 1) % len(poly)]
        total += x0 * y1 - x1 * y0
    return abs(total) * 0.5


def test_no_building_stands_on_another_and_no_two_towns_are_the_same():
    """The tester's report: every city looked alike and the houses overlapped.

    Both were true and both were measured. On the old drawer, house rectangles
    were scattered along street curves with no test against the houses already
    there, and between 56% and 66% of all built area on a sheet was drawn over
    another building. Every town was also a disc of the same size at the exact
    middle of its sheet: across one world's seven capitals the radius ran from
    0.288 to 0.300 and the centre was (0.5, 0.5) every time.

    Buildings now sit in lots that partition their block, so overlap is not
    rejected -- it cannot be constructed. The rest of this asks that a realm's
    towns still differ from each other once that is true.
    """
    fields, at = _fields(coast=False, river=True)
    plans = []
    for index in range(12):
        site = _site(key=f"s{index}", role="seat" if index % 3 else "capital",
                     government="High Kingdom" if index % 2 else "Merchant League",
                     suitability=0.35 + 0.05 * index, port=False, **at)
        plans.append(city_plans.plan_city(
            site, city_plans.terrain_context(site, fields), seed=100 + index))

    for plan in plans:
        assert plan["buildings"], "a town is drawn as buildings, not as ink"
        # Exact pairwise overlap. Both footprints are convex, so clipping one
        # to the other is their intersection and its area is the answer --
        # bounding boxes would not do, because two lots meeting at a corner
        # have boxes that overlap and ground that does not.
        shapes = []
        for building in plan["buildings"]:
            poly = building["polygon"]
            xs = [p[0] for p in poly]
            ys = [p[1] for p in poly]
            shapes.append((min(xs), max(xs), min(ys), max(ys), poly))
        shapes.sort()
        worst = 0.0
        for i, a in enumerate(shapes):
            for b in shapes[i + 1:]:
                if b[0] >= a[1]:
                    break                   # sorted by x: nothing further can touch
                if b[2] >= a[3] or a[2] >= b[3]:
                    continue
                shared = city_fabric.clip_to_convex(a[4], b[4])
                if len(shared) >= 3:
                    worst = max(worst, _polygon_area(shared)
                                / min(_polygon_area(a[4]), _polygon_area(b[4])))
        assert worst < 0.02, f"buildings must not pile up (worst {worst:.3f})"

    radii = sorted(plan["radius"] for plan in plans)
    assert radii[-1] / radii[0] > 1.5, "towns are not all the same size"
    offsets = [math.hypot(plan["centre"][0] - 0.5, plan["centre"][1] - 0.5)
               for plan in plans]
    assert min(offsets) > 0.0 and max(offsets) > 0.03, "towns are not all centred"
    assert len({plan["archetype"] for plan in plans}) >= 3, "towns are laid out differently"
    assert len({plan["walled"] for plan in plans}) == 2, "not every town has a wall"


def test_a_grid_town_and_a_ring_town_are_built_of_different_blocks():
    """The cartouche has to describe the plan the reader is holding."""
    fields, at = _fields(coast=False, river=False)
    # On level ground the government can lay out either street family.
    fields["elevation"][fields["land"]] = 300
    grid = city_plans.plan_city(
        _site(port=False, government="Merchant League", **at),
        city_plans.terrain_context(_site(port=False, **at), fields), seed=5)
    rings = city_plans.plan_city(
        _site(port=False, government="High Kingdom", key="C2", **at),
        city_plans.terrain_context(_site(port=False, **at), fields), seed=5)
    assert grid["archetype"] == "grid" and rings["archetype"] == "rings"
    # A grid's streets are straight runs and a ring town's close on themselves
    # around the square. Blocks at the wall are cut by it and may be any shape,
    # so it is the streets that carry the difference.
    assert max(len(line) for line in rings["streets"]) > 4, "ring streets are arcs"
    assert grid["districts"][0]["pattern"] == "grid"
    assert max(len(line) for line in grid["districts"][0]["streets"]) == 2, "the chartered quarter has straight streets"
    assert len({quarter["pattern"] for quarter in grid["districts"]}) == 3
    assert city_plans.STREET_DESCRIPTIONS["grid"] != city_plans.STREET_DESCRIPTIONS["rings"]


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


def test_a_realm_seated_in_a_regional_centre_has_a_capital_plan():
    """Most realms sit in a regional centre, not a founding hearth; their
    capitals were planned and titled as ordinary seats."""
    names = {"cities": {"C1": "Anchor", "s1": "Ford", "s2": "Mill"}}
    realms = [{"name": "Westmark", "capital": "Anchor"}, {"name": "Eastreach", "capital": "Mill"}]
    secondary = [{"row": 3, "col": 3, "suitability": 0.9}, {"row": 4, "col": 4, "suitability": 0.2}]
    realm_grid = np.zeros((6, 6), dtype=np.int32)
    realm_grid[4, 4] = 1
    sites = city_plans.city_sites(names, [{"row": 1, "col": 1, "suitability": 0.5}], secondary, realms,
                                  realm_grid, max_plans=2)
    # Every capital first, the regional-centre capital among them.
    assert [(row["key"], row["role"]) for row in sites] == [("C1", "capital"), ("s2", "capital")]
    assert sites[1]["realm"] == "Eastreach"
    assert city_plans.city_sites(names, [], secondary, realms, realm_grid)[1]["role"] == "seat"


def test_saved_worlds_draw_their_plans_and_record_them(tmp_path):
    world = build_professionalization_world(tmp_path)
    result = city_plans.render_saved_city_plans(str(world), width_px=360)
    assert result["count"] >= 1
    records = result["city_plans"]
    for row in records:
        assert (world / row["path"]).is_file()
        assert row["role"] in ("capital", "seat") and row["quarters"]
    summary = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))
    # A plan's port flag is the town's own, as every other output gives it;
    # whether the harbour falls on the sheet is recorded separately.
    places = {f"{prefix}{index}": row for prefix, key in (("C", "cradles"), ("s", "secondary_centres"))
              for index, row in enumerate(summary.get(key) or [], 1)}
    for row in records:
        assert row["port"] == bool(places[row["key"]].get("port"))
        assert row["harbour_on_sheet"] in (True, False)
        assert not (row["harbour_on_sheet"] and not row["port"])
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
    # One pipeline builds and rebuilds a world (world.override).
    source = (ROOT / "world" / "override.py").read_text(encoding="utf-8")
    # Drawn on a worker beside the data maps, and taken before the codex.
    assert "city_plans = maps.cities(" in source
    assert (source.index("city_plans = maps.cities(")
            < source.index('stats["city_plans"] = city_plans()')
            < source.rindex("build_codex_vault("))
    # And the maps the codex embeds are drawn before it, too: written first,
    # a rebuilt world's codex showed the maps of the world it replaced.
    publish = source[source.index("sheet('map_worker.relief_sheets'"):].splitlines()
    vault_calls = [i for i, line in enumerate(publish)
                   if line.strip().startswith("build_codex_vault(")]
    assert len(vault_calls) == 2
    assert all(publish[i - 1].strip() == "sheets_on_disk()"
               for i in vault_calls)
    wait = source.split("def sheets_on_disk():", 1)[1].split("sheets_on_disk.done = True", 1)[0]
    assert "maps.wait()" in wait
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


def test_a_town_too_cold_to_farm_keeps_yards_not_gardens(tmp_path):
    from world.civilization import COLD_MARGIN
    fields, at = _fields(coast=False, river=False)
    plans = {}
    for kind in ("rain-fed agrarian heartland", COLD_MARGIN):
        site = _site(port=False, government="High Kingdom", kind=kind, **at)
        plans[kind] = city_plans.plan_city(site, city_plans.terrain_context(site, fields), seed=7)
    farm, cold = plans["rain-fed agrarian heartland"], plans[COLD_MARGIN]
    assert any(mark["kind"] == "garden" for mark in farm["landmarks"]) and farm["fields"]
    assert "Garden Ward" in farm["wards"] and not farm["too_cold_to_farm"]
    # No garden quarter, no fields on the roads, and the outer ward is the
    # herders' yards; the town itself is the same town.
    assert not any(mark["kind"] == "garden" for mark in cold["landmarks"])
    assert cold["fields"] == [] and cold["too_cold_to_farm"]
    assert cold["wards"] == [city_plans.COLD_OUTER_WARD if label == "Garden Ward" else label
                             for label in farm["wards"]]
    assert cold["buildings"] == farm["buildings"] and cold["walls"] == farm["walls"]
    city_plans.render_city_plan(cold, str(tmp_path / "cold.png"), width_px=420, seed=7)
    assert (tmp_path / "cold.png").stat().st_size > 0


def test_the_cold_line_on_a_sheet_follows_the_ground():
    """Tundra harbours, uplands and herding plains read "Cold country: the
    woods press close": their kind was not the cold margin, so the sheet
    fell through to a line about woods that tundra does not have."""
    fields, at = _fields(coast=False, river=False)
    fields["canopy"] = np.where(fields["land"], 0.02, 0.0)

    def plan(**site):
        record = _site(**dict({"port": False, "government": "High Kingdom"}, **at, **site))
        return city_plans.plan_city(record, city_plans.terrain_context(record, fields), seed=7)

    tundra = plan(kind="maritime / archipelagic", biome="Tundra", temp_warmest_c=8.0, port=True)
    smoothed = plan(kind="highland basin", biome="Tundra", temp_warmest_c=10.6)
    alpine = plan(kind="highland basin", biome="Alpine zone", temp_warmest_c=12.0)
    boreal = plan(kind="rain-fed agrarian heartland", biome="Boreal forest", temp_warmest_c=15.0)
    for cold in (tundra, smoothed):
        assert cold["too_cold_to_farm"] and cold["fields"] == []
        assert not any(mark["kind"] == "garden" for mark in cold["landmarks"])
        assert cold["woods"] == [], "no copses drawn on treeless ground"
    assert "Too cold to farm: the sea, the herds and the hunt feed it" in city_plans.sheet_facts(tundra)
    assert "Too cold to farm: herds and the hunt feed it" in city_plans.sheet_facts(smoothed)
    assert not alpine["too_cold_to_farm"] and alpine["woods"] == []
    assert "Cold country above the tree line: turf, stone and open pasture" in city_plans.sheet_facts(alpine)
    assert "Cold country: the woods press close" in city_plans.sheet_facts(boreal)
    for sheet in (tundra, smoothed, alpine):
        assert not any("woods press close" in line for line in city_plans.sheet_facts(sheet))


def test_a_plan_reads_the_farming_verdict_its_town_was_given():
    """Dim Star t406 and t412, herding towns past the warmest-month line
    whose only wet seasons are under 10 °C, are too cold to farm by the
    Agricultural calendar: the verdict their kind was chosen on travels with
    the site to its plan, which draws no gardens and no fields."""
    fields, at = _fields(coast=False, river=False)
    summary_row = {"row": at["row"], "col": at["col"], "kind": "steppe margin / pastoral",
                   "biome": "Temperate grassland", "temp_warmest_c": 11.1, "too_cold_to_farm": True}
    record = city_plans._site_record("t412", "town", summary_row, name="Harrowmere",
                                     realm="Westmark", government="High Kingdom", culture=None)
    assert record["too_cold_to_farm"] is True
    plan = city_plans.plan_city(record, city_plans.terrain_context(record, fields), seed=7)
    assert plan["too_cold_to_farm"] and plan["fields"] == []
    assert not any(mark["kind"] == "garden" for mark in plan["landmarks"])
    warm = city_plans._site_record("t412", "town", {**summary_row, "too_cold_to_farm": False},
                                   name="Harrowmere", realm="Westmark", government="High Kingdom",
                                   culture=None)
    assert not city_plans.plan_city(warm, city_plans.terrain_context(warm, fields), seed=7)["too_cold_to_farm"]


def test_a_plan_draws_no_fields_where_its_town_is_too_dry_to_farm():
    """A dry town with no growing window and no river or lake within reach
    to water fields keeps its herds in the yards at its edge, as its market
    and its kind say; the plan says why."""
    fields, at = _fields(coast=False, river=False)
    summary_row = {"row": at["row"], "col": at["col"], "kind": "steppe margin / pastoral",
                   "biome": "Subtropical desert", "temp_warmest_c": 31.0,
                   "too_cold_to_farm": False, "too_dry_to_farm": True}
    record = city_plans._site_record("t9", "town", summary_row, name="Sandmere",
                                     realm="Westmark", government="High Kingdom", culture=None)
    assert record["too_dry_to_farm"] is True
    plan = city_plans.plan_city(record, city_plans.terrain_context(record, fields), seed=7)
    assert plan["too_dry_to_farm"] and not plan["too_cold_to_farm"] and plan["fields"] == []
    assert not any(mark["kind"] == "garden" for mark in plan["landmarks"])
    assert "Garden Ward" not in plan["wards"]
    assert any(line.startswith("Too dry to farm") for line in city_plans.sheet_facts(plan))
    watered = city_plans._site_record("t9", "town", {**summary_row, "too_dry_to_farm": False},
                                      name="Sandmere", realm="Westmark", government="High Kingdom",
                                      culture=None)
    plan = city_plans.plan_city(watered, city_plans.terrain_context(watered, fields), seed=7)
    assert not plan["too_dry_to_farm"] and plan["fields"]
    assert city_plans.COLD_OUTER_WARD not in plan["wards"]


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
    site = _site(**at, coast_distance_km=0.45)
    plan = city_plans.plan_city(site, city_plans.terrain_context(site, fields), seed=7)
    assert plan["shore_distance_km"] == 0.45
    # Both endpoints are on the measured shore normal; no random displacement
    # there. Measured from the town's own centre, which is no longer the
    # middle of the sheet -- a port is pushed back from its water so the plan
    # shows the harbour and the sea it opens onto.
    cx, cy = plan["centre"]
    for x, y in (plan["shore"][0], plan["shore"][-1]):
        distance = (x - cx) * math.cos(plan["shore_angle"]) + (y - cy) * math.sin(plan["shore_angle"])
        assert abs(distance * plan["radius_km"] / plan["radius"] - 0.45) < 1e-9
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
    for key in ('avenues', 'roads', 'landmarks', 'gates', 'buildings'):
        plan[key] = []
    image = city_plans.render_city_plan(plan, str(tmp_path/'river.png'), width_px=600)
    x = int(image.height * (.03 + .94 * .38))
    y = int(image.height * (.03 + .94 * .45))
    red, green, blue = image.getpixel((x,y))
    assert blue > red + 20 and green > red + 15, 'water remains visible inside the walls'


# ---------------------------------------------------------------------------
# The world's river, and the true size
# ---------------------------------------------------------------------------

def _drawn_course(fields, site, offset_km):
    """A river the maps draw, running north to south ``offset_km`` east of
    the site, as one routed reach (sheet cell units), with the site's
    lat/lon set to its cell centre."""
    height, width = fields["land"].shape
    lat = 90.0 - (site["row"] + 0.5) * 180.0 / height
    lon = -180.0 + (site["col"] + 0.5) * 360.0 / width
    radius = fields.get("radius_km", 6371.0)
    cell_ew_km = 2 * math.pi * radius / width * math.cos(math.radians(lat))
    x = site["col"] + 0.5 + offset_km / cell_ew_km
    points = [[x, site["row"] + 0.5 + dy] for dy in (-3.0, -1.0, -0.2, 0.3, 1.0, 3.0)]
    reach = {"id": 0, "start": 0, "end": 1, "stream_order": 3, "mean_discharge_m3s": 400.0,
             "downstream_reach": -1, "upstream_reaches": [], "geometry_xy": points}
    fields["river_reaches"] = city_plans.drawn_river_rows(
        [reach], city_plans.drawn_reach_ids([reach], width))
    return {**site, "lat": lat, "lon": lon}


def _metres_from_course(plan, point, offset_km):
    """How far a plan point lies from the drawn course, in metres."""
    cx, _cy = plan["centre"]
    east_km = (point[0] - cx) * plan["radius_km"] / plan["radius"]
    return abs(east_km - offset_km) * 1000.0


def test_a_plans_river_is_the_river_the_maps_draw_and_meets_it_at_the_town_edge():
    """Zoomed in on the World map a town plan drew a river of its own beside
    the map's: a random line across the town from the river cell's flow,
    kilometres off the line the map draws. The plan's river now is the map's
    course through the sheet; it bends about it inside the walls and lies on
    it exactly from the walls outward."""
    fields, at = _fields(coast=False, river=False)
    site = _drawn_course(fields, _site(port=False, government="High Kingdom", **at), 0.12)
    context = city_plans.terrain_context(site, fields)
    assert context["river"] is True and context["river_course_km"]
    plan = city_plans.plan_city(site, context, seed=7)
    assert plan["river"], "the town is on the map's river"
    cx, cy = plan["centre"]
    outside = [point for point in plan["river"]
               if math.hypot(point[0] - cx, point[1] - cy) >= plan["radius"]]
    inside = [point for point in plan["river"]
              if math.hypot(point[0] - cx, point[1] - cy) < plan["radius"] * 0.6]
    assert outside and inside
    assert max(_metres_from_course(plan, point, 0.12) for point in outside) < 0.01
    # It is still a river through a town, not a ruled line.
    assert max(_metres_from_course(plan, point, 0.12) for point in inside) > 5.0
    # The sheet's river runs edge to edge, as the map's does.
    ys = [point[1] for point in plan["river"]]
    assert min(ys) < 0.06 and max(ys) > 0.94
    assert any(city_plans._crossing(avenue, plan["river"]) for avenue in plan["avenues"])


def test_a_river_cell_the_maps_draw_no_river_through_has_no_river_on_its_plan():
    """The flagged river cell is tens of kilometres wide; a town in it whose
    map shows the river far away, or none, has no river of its own."""
    fields, at = _fields(coast=False, river=True)
    site = _drawn_course(fields, _site(port=False, **at), 25.0)
    context = city_plans.terrain_context(site, fields)
    assert context["river"] is False and context["river_course_km"] is None
    plan = city_plans.plan_city(site, context, seed=7)
    assert plan["river"] is None
    # Ground without drawn rivers at all (a refined child map) still reads
    # its river cells, as it always did.
    del fields["river_reaches"]
    assert city_plans.terrain_context(site, fields)["river"] is True


def test_a_plan_is_drawn_at_true_size_with_houses_the_size_of_houses():
    """The sheets were drawn at 14 km a unit: a capital 6 to 9 km across and
    every house 50 to 150 m long. A capital is now about a kilometre across,
    its houses five to twenty metres, as Settlement Studio's are."""
    fields, at = _fields(coast=False, river=False)
    sizes = []
    for role, seed in (("capital", 7), ("capital", 11), ("seat", 7)):
        site = _site(port=False, role=role, **at)
        plan = city_plans.plan_city(site, city_plans.terrain_context(site, fields), seed=seed)
        metres = plan["radius_km"] / plan["radius"] * 1000.0
        assert metres == city_plans.KM_PER_PLAN_UNIT * 1000.0
        xs = [point[0] for point in plan["walls"]]
        ys = [point[1] for point in plan["walls"]]
        across = max(max(xs) - min(xs), max(ys) - min(ys)) * metres
        assert 450.0 < across < 1600.0, (role, across)
        for building in plan["buildings"]:
            polygon = building["polygon"]
            sizes.append(max(math.hypot(polygon[i][0] - polygon[i - 1][0],
                                        polygon[i][1] - polygon[i - 1][1])
                             for i in range(len(polygon))) * metres)
    median = float(np.median(sizes))
    assert 8.0 < median < 18.0, median
    assert float(np.percentile(sizes, 95)) < 35.0


def test_hillside_quarters_have_level_streets_and_staggered_cross_lanes():
    fields, at = _fields(coast=False, river=False)
    site = _site(port=False, **at)
    context = city_plans.terrain_context(site, fields)
    plan = city_plans.plan_city(site, context, seed=5)
    assert plan['archetype'] == 'terraces'
    axis = plan['orient']
    assert abs(math.cos(axis - context['uphill'])) < 0.35
    lengths = []
    stairs = []
    for a, b in plan['streets']:
        dx, dy = b[0]-a[0], b[1]-a[1]
        if abs(dx*math.sin(axis) - dy*math.cos(axis)) < 1e-8:
            lengths.append(math.hypot(dx, dy))
        else:
            stairs.append(math.hypot(dx, dy))
    assert len(lengths) >= 4 and len(stairs) >= len(lengths)
    assert max(lengths) > 3 * max(stairs)
