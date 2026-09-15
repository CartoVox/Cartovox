"""Height on a scene that has no terrain under it.

Every other depth tool in CartoVox answers "what does the world know". A local
scene has no world: the author drew the wall, so the only question worth
testing is whether the drawing believes the author *consistently*. These hold
the three ways it could stop doing that:

* the numbers have to mean something -- twice as tall is twice as long a
  shadow, in the same direction as every other shadow on the page;
* the geometry has to be the geometry that was drawn, not a bounding box and
  not the area an outline happens to enclose; and
* a scene that has not asked for any of this must come back byte for byte the
  drawing it already was.
"""

from __future__ import annotations

import hashlib
import math
import tempfile

import numpy as np
import pytest

from world import cartography as cart, render_studio as rs, scene_height as sh
from world.map_objects import DEFAULT as OBJECT_DEFAULT, NUMERIC_LIMITS


SCENE = {"canvas": "square", "grid": "square", "columns": 30, "cell_size": 5,
         "unit": "ft", "space": "local", "background": "#ddd3bd",
         "color": "#6f6657", "opacity": 0.3}


def _obj(identifier, **options):
    return {**OBJECT_DEFAULT, "id": identifier, **options}


def _sun(**options):
    return sh.clean({"enabled": True, **options})


def _tower(height=40.0, x=50.0, y=50.0, size=10.0):
    return _obj("tower", kind="ellipse", x=x, y=y, size=size,
                fill="#7a6f5c", stroke="#4e463a", height=height)


def _shade(objects, sun=None, scene=None):
    return sh.shade_field(scene or SCENE, objects, sun=sun or _sun())


# --- the numbers mean something ---------------------------------------------

def test_nothing_with_a_height_casts_nothing():
    flat = [_obj("a", kind="rectangle", x=40, y=40, size=20),
            _tower(height=0)]
    assert sh.raised(flat) == []
    got = _shade(flat)
    assert np.allclose(got["shade"], 1.0)


def test_a_hidden_shape_casts_no_shadow():
    assert sh.raised([_tower(height=20.0) | {"visible": False}]) == []


def test_twice_as_tall_throws_twice_the_shadow():
    """The one promise the whole feature rests on."""
    def reach(height):
        got = _shade([_tower(height=height)],
                     sun=_sun(azimuth=270.0, altitude=45.0))
        shade = got["shade"]
        row = shade[shade.shape[0] // 2]
        # East of the tower, away from a western sun.
        dark = np.flatnonzero(row[row.size // 2:] < 0.98)
        return (dark.max() - dark.min()) * got["metres_per_pixel"] if dark.size else 0.0

    short, tall = reach(10.0), reach(20.0)
    assert short > 0
    assert tall == pytest.approx(short * 2, rel=0.15), f"{short:.2f} m vs {tall:.2f} m"


def test_the_shadow_is_as_long_as_the_geometry_says():
    """At forty-five degrees a shadow is exactly as long as the thing is tall.
    Not approximately: it is the definition of the angle."""
    got = _shade([_tower(height=20.0)], sun=_sun(azimuth=270.0, altitude=45.0))
    assert got["shadow_reach_m"] == pytest.approx(20.0 * sh.UNIT_METRES["ft"],
                                                  rel=1e-6)


def test_every_shadow_falls_the_same_way():
    """Twelve drop shadows an author set by hand disagree about where the light
    is, and a page whose shadows disagree reads flat. One sun is the point."""
    scattered = [_tower(height=15.0, x=x, y=y) | {"id": f"t{i}"}
                 for i, (x, y) in enumerate([(25, 25), (70, 30), (40, 72)])]
    got = _shade(scattered, sun=_sun(azimuth=270.0, altitude=40.0))
    shade = got["shade"]

    for item in scattered:
        row = int(item["y"] / 100 * shade.shape[0])
        column = int(item["x"] / 100 * shade.shape[1])
        band = shade[row, column:column + 40]
        west = shade[row, max(0, column - 40):column]
        assert band.min() < west.min(), f"{item['id']} shadowed the wrong side"


def test_the_sun_can_be_turned_around():
    east = _shade([_tower(height=20.0)], sun=_sun(azimuth=90.0, altitude=40.0))
    west = _shade([_tower(height=20.0)], sun=_sun(azimuth=270.0, altitude=40.0))
    middle = east["shade"].shape[0] // 2
    half = east["shade"].shape[1] // 2
    assert east["shade"][middle, :half].min() < east["shade"][middle, half:].min()
    assert west["shade"][middle, half:].min() < west["shade"][middle, :half].min()


def test_a_lower_sun_throws_a_longer_shadow():
    low = sh.plan_field(SCENE, [_tower(height=20.0)], altitude_deg=20.0,
                        quality="full")
    high = sh.plan_field(SCENE, [_tower(height=20.0)], altitude_deg=60.0,
                         quality="full")
    assert low["shadow_reach_m"] > high["shadow_reach_m"] * 2


def test_strength_scales_the_whole_thing_toward_nothing():
    full = _shade([_tower()], sun=_sun(strength=1.0))
    half = _shade([_tower()], sun=_sun(strength=0.5))
    none = _shade([_tower()], sun=_sun(strength=0.0))
    assert full["shade"].min() < half["shade"].min() < 1.0
    assert np.allclose(none["shade"], 1.0)


# --- heights are life size, and say so --------------------------------------

def test_the_height_is_not_exaggerated_the_way_a_world_map_is():
    """A world map raises its relief five times, because real relief is nearly
    flat at map scale. A scene has nothing that needs helping: the author said
    three metres and the shadow is what three metres throws."""
    metres = {"canvas": "square", "grid": "square", "columns": 30,
              "cell_size": 1, "unit": "m", "space": "local",
              "background": "#ddd3bd", "color": "#6f6657", "opacity": 0.3}
    plan = sh.plan_field(metres, [_tower(height=3.0)], altitude_deg=45.0,
                         quality="full")
    assert plan["tallest_m"] == pytest.approx(3.0)
    assert plan["shadow_reach_m"] == pytest.approx(3.0, rel=1e-6)


@pytest.mark.parametrize("unit,expected", [("m", 1.0), ("ft", 0.3048),
                                           ("squares", 1.524)])
def test_every_scene_unit_is_a_real_length(unit, expected):
    assert sh.UNIT_METRES[unit] == pytest.approx(expected)


def test_a_game_square_is_the_same_length_the_tabletop_export_uses():
    """A scene and the map it exports have to agree about how big a thing is."""
    from world.vtt_export import GRID_PRESETS_METRES
    assert sh.UNIT_METRES["squares"] == pytest.approx(GRID_PRESETS_METRES["5ft"])


# --- the geometry is the geometry that was drawn ----------------------------

def test_an_unfilled_outline_stands_as_walls_not_as_a_solid_block():
    """The bug this pins: reading the enclosed area of every outline as solid
    put the whole courtyard on top of its own wall, and nothing inside a walled
    yard was ever in shadow."""
    walls = _obj("walls", kind="rectangle", x=50, y=50, size=70, aspect=1,
                 fill="none", stroke="#6d6250", width=14, height=12)
    field = sh.height_field(SCENE, [walls], 320)
    rows, columns = field.shape
    middle = field[rows // 2, int(columns * 0.3):int(columns * 0.7)]
    assert middle.max() == 0.0, "the courtyard is standing on its own wall"
    # The west wall runs down 15% of the way across, where the rectangle starts.
    west = field[rows // 2, int(columns * 0.12):int(columns * 0.18)]
    assert west.max() == pytest.approx(12.0 * sh.UNIT_METRES["ft"], rel=1e-3)


def test_a_filled_shape_stands_as_a_solid_block():
    hall = _obj("hall", kind="rectangle", x=50, y=50, size=40, aspect=1,
                fill="#8b8069", stroke="#5d5545", height=16)
    field = sh.height_field(SCENE, [hall], 320)
    rows, columns = field.shape
    assert field[rows // 2, columns // 2] == pytest.approx(
        16.0 * sh.UNIT_METRES["ft"], rel=1e-3)


def test_where_shapes_overlap_the_taller_one_wins():
    low = _obj("low", kind="rectangle", x=50, y=50, size=40, aspect=1,
               fill="#8b8069", height=4)
    high = _obj("high", kind="rectangle", x=50, y=50, size=20, aspect=1,
                fill="#8b8069", height=30)
    field = sh.height_field(SCENE, [low, high], 320)
    rows, columns = field.shape
    assert field[rows // 2, columns // 2] == pytest.approx(
        30.0 * sh.UNIT_METRES["ft"], rel=1e-3)


def test_a_dashed_wall_casts_a_continuous_shadow():
    """A dashed line is a drawing convention for what kind of wall it is. A
    shadow arriving in dashes is not."""
    solid = sh.height_field(
        SCENE, [_obj("w", kind="line", x=50, y=50, size=60, height=10)], 320)
    dashed = sh.height_field(
        SCENE, [_obj("w", kind="line", x=50, y=50, size=60, height=10,
                     dash="dashed")], 320)
    assert (dashed > 0).sum() == pytest.approx((solid > 0).sum(), rel=0.05)


def test_a_wall_shadows_the_rubble_beside_it_and_not_only_the_floor():
    """The reason this marches rays rather than offsetting a sprite: a shadow
    falls on whatever is actually in the way."""
    wall = _obj("wall", kind="rectangle", x=30, y=50, size=6, aspect=6,
                fill="#6d6250", height=20)
    rubble = _obj("rubble", kind="rectangle", x=55, y=50, size=20, aspect=1,
                  fill="#8b8069", height=2)
    got = _shade([wall, rubble], sun=_sun(azimuth=270.0, altitude=35.0))
    shade = got["shade"]
    row = shade.shape[0] // 2
    on_rubble = shade[row, int(shade.shape[1] * 0.5):int(shade.shape[1] * 0.6)]
    assert on_rubble.min() < 0.95, "the wall's shadow stopped at the floor"


# --- resolution and budget, both derived ------------------------------------

def test_the_ray_budget_covers_the_longest_shadow_a_scene_actually_has():
    for height in (2.0, 12.0, 40.0):
        plan = sh.plan_field(SCENE, [_tower(height=height)],
                             altitude_deg=40.0, quality="full")
        assert plan["complete"], f"{height} ft ran out of steps"
        assert plan["followed_m"] >= plan["shadow_reach_m"]


def test_a_shadow_longer_than_the_sheet_is_followed_only_to_the_edge():
    """There is nothing past the paper to be in shadow, so the budget is bound
    by the sheet rather than by the shape."""
    plan = sh.plan_field(SCENE, [_tower(height=60.0)], altitude_deg=40.0,
                         quality="full")
    assert plan["followed_m"] <= plan["across_m"] + plan["metres_per_pixel"]


def test_an_impossible_shape_says_its_shadow_was_cut_short():
    """A five-hundred-foot spire in a hundred-and-fifty-foot courtyard is a
    typo, and the sheet says so rather than drawing a shadow that stops dead in
    the middle of the floor and leaving it to be found."""
    plan = sh.plan_field(SCENE, [_tower(height=500.0)], altitude_deg=40.0,
                         quality="full")
    assert plan["complete"] is False
    said = sh.statement(SCENE, _sun(), plan)
    assert "longer than the sheet" in said
    assert "and then stops" in said


def test_the_field_is_fine_enough_to_carry_a_wall():
    plan = sh.plan_field(SCENE, [_tower()], altitude_deg=40.0, quality="full")
    per_cell = plan["width"] / SCENE["columns"]
    assert per_cell >= 8, f"{per_cell:.1f} px a grid square is too coarse"


def test_a_bigger_grid_does_not_grow_the_field_without_limit():
    wide = {**SCENE, "columns": 100}
    plan = sh.plan_field(wide, [_tower()], altitude_deg=40.0, quality="full")
    assert plan["width"] <= sh.MAX_FIELD_WIDTH


# --- what it says about itself ----------------------------------------------

def test_the_statement_refuses_to_claim_the_heights_were_measured():
    plan = sh.plan_field(SCENE, [_tower(height=40.0)], altitude_deg=40.0,
                         quality="full")
    said = sh.statement(SCENE, _sun(), plan)
    assert "not measured or simulated" in said
    assert "40 ft" in said
    assert "Nothing is tilted" in said


def test_a_scene_with_no_heights_says_that_rather_than_a_number():
    plan = sh.plan_field(SCENE, [_tower(height=0)], altitude_deg=40.0,
                         quality="full")
    assert "No shape" in sh.statement(SCENE, _sun(), plan)


# --- refusals ---------------------------------------------------------------

def test_the_sun_is_validated_rather_than_taken_on_trust():
    for bad in ({"azimuth": 400}, {"altitude": 0}, {"altitude": 95},
                {"strength": 2}, {"shade": "red"}, {"enabled": "yes"},
                {"quality": "cinematic"}, {"unknown": 1}):
        with pytest.raises(ValueError):
            sh.clean(bad)


def test_off_is_said_once_rather_than_twice():
    """`enabled` already turns it off. A quality of "off" as well would be a
    control an author can set and then wonder why nothing happened."""
    assert "off" not in sh.MAX_SHADOW_STEPS
    with pytest.raises(ValueError, match="quality"):
        sh.clean({"quality": "off"})


def test_the_object_limit_and_the_module_agree_on_how_tall_is_too_tall():
    limit = next(row for row in NUMERIC_LIMITS if row[0] == "height")
    assert limit[1:] == (0, sh.MAX_HEIGHT)


# --- how it reaches a sheet -------------------------------------------------

LAYERS = ["scene", "objects", "scene_relief"]


def _render(appearance, layers=LAYERS, resolution=512, **options):
    out = tempfile.mkdtemp()
    manifest = rs.render("", out, resolution=resolution, layers=layers,
                         appearance=appearance, **options)
    return manifest, np.asarray(rs.flatten(manifest, out))


def test_the_layer_is_off_for_every_scene_that_has_not_asked():
    assert cart.DEFAULTS["scene_sun"]["enabled"] is False
    cleaned = cart.clean_appearance({}, rs.LAYER_IDS)
    assert cleaned["scene_sun"]["enabled"] is False
    assert OBJECT_DEFAULT["height"] == 0


def test_a_height_on_its_own_does_not_touch_the_drawing():
    """The decisive neutrality check. Heights are read by one layer and by
    nothing else, so a scene saved last week comes back identical whatever is
    typed into the new field."""
    objects = [_tower(height=0), _obj("hall", kind="rectangle", x=70, y=40,
                                      size=25, fill="#8b8069", height=0)]
    scene = {"scene": SCENE, "objects": objects}
    _plan, flat = _render(scene, layers=["scene", "objects"])

    tall = [{**item, "height": 18.0} for item in objects]
    _plan, raised = _render({**scene, "objects": tall},
                            layers=["scene", "objects"])
    assert hashlib.sha256(flat.tobytes()).digest() == \
        hashlib.sha256(raised.tobytes()).digest()


def test_turning_it_on_changes_the_drawing_and_only_ever_darkens_it():
    objects = [_tower(height=40.0)]
    off = {"scene": SCENE, "objects": objects, "scene_sun": {"enabled": False}}
    on = {**off, "scene_sun": {"enabled": True}}
    _plan, pale = _render(off)
    _plan, deep = _render(on)
    assert pale.shape == deep.shape
    assert not np.array_equal(pale, deep), "height and shadow changed nothing"
    assert deep.astype(int).sum() < pale.astype(int).sum()


def test_a_shadow_crosses_a_tile_boundary():
    """Built once for the whole sheet, never per tile: a ray that stopped at
    the seam would draw the seam."""
    objects = [_tower(height=40.0), _obj(
        "walls", kind="rectangle", x=50, y=50, size=70, aspect=1, fill="none",
        stroke="#6d6250", width=14, height=12)]
    appearance = {"scene": SCENE, "objects": objects,
                  "scene_sun": {"enabled": True}}
    _plan, whole = _render(appearance, resolution=512, tile=2048)
    _plan, tiled = _render(appearance, resolution=512, tile=128)
    assert np.array_equal(whole, tiled)


def test_the_sheet_records_the_sun_it_was_drawn_with():
    manifest, _pixels = _render(
        {"scene": SCENE, "objects": [_tower()],
         "scene_sun": {"enabled": True, "azimuth": 120.0, "altitude": 30.0}})
    sun = manifest["appearance"]["scene_sun"]
    assert sun["enabled"] is True
    assert sun["azimuth"] == pytest.approx(120.0)
    assert sun["altitude"] == pytest.approx(30.0)


def test_a_scene_may_carry_the_layer_and_a_world_map_is_unaffected():
    assert "scene_relief" in rs.LOCAL_SCENE_LAYERS
    entry = next(row for row in rs.LAYERS if row["id"] == "scene_relief")
    assert entry["blend"] == "multiply"
    # And it is nowhere near any base, so no existing render gains it.
    assert all("scene_relief" not in base["layers"] for base in rs.BASES)


def test_the_plan_says_whether_the_layer_has_anything_to_draw():
    def availability(objects, enabled):
        data = rs.plan("", resolution=256, layers=LAYERS, appearance={
            "scene": SCENE, "objects": objects, "scene_sun": {"enabled": enabled}})
        return next(row for row in data["layers"] if row["id"] == "scene_relief")

    empty = availability([_tower(height=0)], True)
    assert empty["available"] is False and "height" in empty["reason"]
    off = availability([_tower(height=20.0)], False)
    assert off["available"] is False and "turn on" in off["reason"]
    ready = availability([_tower(height=20.0)], True)
    assert ready["available"] is True and ready["reason"] == ""


# --- the way in -------------------------------------------------------------

def test_the_controls_reach_the_settings_they_name():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    markup = (root / "web" / "index.html").read_text(encoding="utf-8")
    script = (root / "web" / "render-objects.js").read_text(encoding="utf-8")
    for key in ("enabled", "azimuth", "altitude", "strength", "quality", "shade"):
        assert f'id="render-scene-sun-{key}"' in markup
        assert f"render-scene-sun-${{key}}" in script or key in script
    assert 'id="render-object-height"' in markup
    assert "'height', 0, 500" in script
    assert "scene_sun_defaults" in script
    assert "ensureSceneReliefLayer" in script


def test_the_catalog_carries_what_the_controls_need():
    catalog = rs.catalog()
    assert catalog["scene_sun_defaults"]["enabled"] is False
    assert catalog["scene_sun_qualities"] == ["full", "subtle"]
    assert catalog["object_defaults"]["height"] == 0


def test_the_declared_default_is_already_the_shape_the_server_cleans_to():
    """The browser serialises `appearance` straight into its saved composition.

    A default that is not already the cleaned shape makes every sheet read as
    unsaved the moment Render Studio opens it: the snapshot says `scene_sun:
    {}` and the saved document says the expanded dict, so they never agree, the
    document saves a fresh revision on open, and the unsaved-work guard fires
    on the next reload. That is how `"scene_sun": {}` shipped and broke
    tests/e2e/test_world_flow.py.

    `scene` is the one standing exception, and it is safe for a reason that
    does not generalise: the browser builds it from the catalog's own
    `scene_defaults` rather than from these, so the empty default is never the
    thing serialised.
    """
    cleaned = cart.clean_appearance({}, rs.LAYER_IDS)
    drifted = sorted(key for key, value in cart.DEFAULTS.items()
                     if key in cleaned and cleaned[key] != value)
    assert drifted == ["scene"], (
        "an appearance default is not the shape clean_appearance produces, so "
        "a composition carrying it will never compare equal to its own saved "
        f"copy: {drifted}")
    assert cart.DEFAULTS["scene_sun"] == sh.DEFAULT
