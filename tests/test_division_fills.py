"""Filled interiors and per-division styling on the divisions layer.

The layer drew boundaries only. An area needs an interior of its own, and one
saved region or division needs to be styleable on its own — the same thing
`landmark_styles` already does for a point marker.

Nothing here may move a sheet that styles nothing: the fill is asked for, never
assumed. That equality is the first case below and the reason the rest can
exist.
"""
import hashlib
import json
from types import SimpleNamespace

import numpy as np
import pytest

from test_render_studio import world
from world import cartography as c, map_documents as docs, render_studio as rs

#: A whole-world window, shaped the way `rs.resolve_window` builds one: cells
#: is always the full cell box, never absent.
WHOLE = [0.0, 0.0, 360.0, 180.0]
WIDTH = 400


def _source(tmp_path, briefs=(), routes=()):
    (tmp_path / 'overrides.json').write_text(json.dumps({'region_briefs': list(briefs)}))
    return SimpleNamespace(columns=360, rows=180, world_dir=tmp_path, radius_km=6371,
                           cartography_lore={'features': [], 'routes': list(routes)})


def _render(source, appearance, cells=WHOLE, width=WIDTH):
    plan = {'resolution': {'width': width, 'height': width},
            'window': {'cells': cells, 'whole_world': cells == WHOLE},
            'appearance': appearance}
    window = SimpleNamespace(source=source, plan=plan, origin=(0, 0), size=(width, width))
    return c.routes(window, {}, 'divisions')


def _digest(pixels):
    return hashlib.sha256(np.ascontiguousarray(pixels).tobytes()).hexdigest()


CIRCLE = [{'id': 'ring', 'lat': 0, 'lon': 0, 'radius_km': 1500, 'shape': 'circle'}]


# ---------------------------------------------------------------------------
# Nothing moves unless a fill is asked for
# ---------------------------------------------------------------------------

#: The divisions layer exactly as the renderer drew it before fills existed.
#: Recorded from the parent revision of the change that added them, by rendering
#: these same three windows with the pre-fill `world/cartography.py`. A
#: deliberate change to the unstyled sheet must update these on purpose.
#: 690e55ff did: traced lines sit on the fills' lattice and PNG ink loses PIL's
#: half-pixel, so the whole-world and regional sheets' borders moved with them.
PRE_FILL_DIGESTS = {
    'whole-world': 'a63176ef71066035ce26d12be6d606b606e0a64ff7d116a072a4d6c13e1b67d7',
    'regional': '02bb7f8c9e6f061986080fa3d150619c96ac079366349e399b622022b5e06c82',
    'polar band': '3d00ed86b663cd1b8ac82b105257cd109412f92dca442048532439f920a7f645',
}


@pytest.mark.parametrize('label,cells,whole', [
    ('whole-world', WHOLE, True),
    ('regional', [180.0, 60.0, 200.0, 80.0], False),
    ('polar band', [0.0, 0.0, 360.0, 30.0], True),
])
def test_an_unstyled_sheet_draws_exactly_what_it_drew_before(tmp_path, label, cells, whole):
    """The fill is additive: no style, no change, byte for byte.

    Compared against a digest recorded from the renderer *before* fills
    existed, not against a second render of the same code: hashing a function
    against itself passes however the sheet changes, which is exactly the
    regression this is meant to catch.
    """
    routes = [{'category': 'divisions_1', 'segments': [[[0, 10], [10, 0]]]},
              {'category': 'provinces', 'segments': [[[-100, 10], [-90, 0]]]}]
    source = _source(tmp_path, CIRCLE, routes)
    # Nothing is even composited when no division is styled.
    assert c.division_fills(
        SimpleNamespace(source=source, size=(WIDTH, WIDTH), origin=(0, 0),
                        plan={'resolution': {'width': WIDTH, 'height': WIDTH},
                              'window': {'cells': cells, 'whole_world': whole},
                              'appearance': {}}), {}) is None
    assert _digest(_render(source, {}, cells)) == PRE_FILL_DIGESTS[label]


def test_a_style_free_world_never_enters_the_fill_path(tmp_path):
    """`division_fills` returns None, so nothing is composited at all."""
    source = _source(tmp_path, CIRCLE)
    plan = {'resolution': {'width': WIDTH, 'height': WIDTH},
            'window': {'cells': WHOLE, 'whole_world': True}, 'appearance': {}}
    window = SimpleNamespace(source=source, plan=plan, origin=(0, 0), size=(WIDTH, WIDTH))
    assert c.division_fills(window, {}) is None
    # A style that names no fill either: the boundary keeps its own ink.
    plan['appearance'] = {'division_styles': {'ring': {'width': 2}}}
    assert c.division_fills(window, {}) is None


# ---------------------------------------------------------------------------
# A filled interior
# ---------------------------------------------------------------------------

def test_a_filled_region_covers_its_interior_and_nothing_outside_it(tmp_path):
    source = _source(tmp_path, CIRCLE)
    plain = _render(source, {})
    filled = _render(source, {'division_styles': {'ring': {'fill': '#ff0000', 'opacity': 1.0}}})
    assert not np.array_equal(plain, filled)
    # The circle is centred on lon 0, lat 0: the middle of a whole-world sheet.
    middle = WIDTH // 2
    assert tuple(int(v) for v in filled[middle, middle])[:3] == (255, 0, 0)
    assert tuple(int(v) for v in filled[middle, middle])[3] == 255
    # Far outside it nothing was touched, and the boundary still drew.
    assert tuple(int(v) for v in filled[5, 5]) == (0, 0, 0, 0)
    assert filled[:, :, 3].sum() > plain[:, :, 3].sum()


def test_opacity_and_a_visibility_switch_are_honoured(tmp_path):
    source = _source(tmp_path, CIRCLE)
    plain = _render(source, {})
    half = _render(source, {'division_styles': {'ring': {'fill': '#ff0000', 'opacity': .5}}})
    full = _render(source, {'division_styles': {'ring': {'fill': '#ff0000', 'opacity': 1.0}}})
    middle = WIDTH // 2
    assert int(full[middle, middle, 3]) == 255
    assert int(half[middle, middle, 3]) == 128
    # Hidden is hidden: neither its fill nor its boundary is drawn.
    hidden = _render(source, {'division_styles': {'ring': {'visible': False, 'fill': '#ff0000'}}})
    assert plain[:, :, 3].any()
    (tmp_path / 'none').mkdir()
    assert np.array_equal(hidden, _render(_source(tmp_path / 'none'), {}))


def test_a_boundary_colour_and_width_restyle_the_boundary_alone(tmp_path):
    """`color` and `width` are the boundary's; `fill` is the interior's."""
    source = _source(tmp_path, CIRCLE)
    plain = _render(source, {})
    by_colour = _render(source, {'division_styles': {'ring': {'color': '#00ff00'}}})
    middle = WIDTH // 2
    assert tuple(int(v) for v in by_colour[middle, middle]) == (0, 0, 0, 0), "a boundary colour filled the interior"
    inked = by_colour[:, :, 3] > 0
    assert np.array_equal(inked, plain[:, :, 3] > 0), "the boundary moved"
    assert (by_colour[inked][:, :3] == (0, 255, 0)).all(), "some of the boundary kept the layer ink"
    wide = _render(source, {'division_styles': {'ring': {'width': 4}}})
    assert (wide[:, :, 3] > 0).sum() > 2 * inked.sum(), "the boundary width did nothing"
    both = _render(source, {'division_styles': {'ring': {'color': '#00ff00', 'fill': '#0000ff', 'opacity': 1.0}}})
    assert tuple(int(v) for v in both[middle, middle])[:3] == (0, 0, 255)


@pytest.mark.parametrize('label,brief', [
    ('polar', {'id': 'p', 'lat': 85, 'lon': 0, 'shape': 'rect', 'lat_span_deg': 8, 'lon_span_deg': 20}),
    ('wide', {'id': 'w', 'lat': 0, 'lon': 0, 'shape': 'rect', 'lat_span_deg': 20, 'lon_span_deg': 270}),
    ('seam', {'id': 's', 'lat': 0, 'lon': 179, 'shape': 'rect', 'lat_span_deg': 10, 'lon_span_deg': 8}),
    ('polygon', {'id': 'g', 'lat': 20, 'lon': 20, 'shape': 'polygon',
                 'points': [{'lon': 10, 'lat': 10}, {'lon': 30, 'lat': 12}, {'lon': 25, 'lat': 30}]}),
])
def test_polar_wide_seam_and_polygon_interiors_fill(tmp_path, label, brief):
    """The spans the existing mask test pins, now with an interior."""
    source = _source(tmp_path, [brief])
    filled = _render(source, {'division_styles': {brief['id']: {'fill': '#00ff00', 'opacity': 1.0}}})
    assert np.isfinite(filled).all()
    assert int((filled[:, :, 3] > 0).sum()) > 0
    assert not np.array_equal(filled, _render(source, {}))


def _red(pixels):
    return (pixels[:, :, 0] == 255) & (pixels[:, :, 1] == 0) & (pixels[:, :, 3] == 255)


def _filled_red(tmp_path, brief):
    source = _source(tmp_path, [brief])
    return _red(_render(source, {'division_styles': {brief['id']: {'fill': '#ff0000', 'opacity': 1.0}}}))


def test_a_region_across_the_date_line_fills_only_itself(tmp_path):
    """A circle at 178°E fills as much as one at 0°, on both edges only.

    Its ring jumps from 179° to -179°; drawn as it stood, the polygon ran back
    across the whole sheet and tinted a strip through every column.
    """
    centre = _filled_red(tmp_path, {'id': 'r', 'lat': 0, 'lon': 0, 'radius_km': 1000, 'shape': 'circle'})
    seam = _filled_red(tmp_path, {'id': 'r', 'lat': 0, 'lon': 178, 'radius_km': 1000, 'shape': 'circle'})
    assert abs(int(seam.sum()) - int(centre.sum())) <= centre.sum() * 0.05
    assert not seam[:, 40:WIDTH - 40].any(), "the fill crossed the sheet"
    assert seam[:, -5:].any() and seam[:, :5].any(), "one side of the date line was left unfilled"
    # A polygon drawn across the date line fills its inside, not the outside.
    square = [{'lon': lon, 'lat': lat} for lon, lat in ((175, -5), (-175, -5), (-175, 5), (175, 5))]
    across = _filled_red(tmp_path, {'id': 'r', 'lat': 0, 'lon': 180, 'shape': 'polygon', 'points': square})
    assert 0 < int(across.sum()) < WIDTH * WIDTH * 0.01
    assert not across[:, 40:WIDTH - 40].any()


def test_a_region_around_a_pole_fills_the_pole(tmp_path):
    """A circle that takes in the north pole is closed through it."""
    polar = _filled_red(tmp_path, {'id': 'r', 'lat': 85, 'lon': 0, 'radius_km': 1500, 'shape': 'circle'})
    assert polar[0].all(), "the pole itself was left unfilled"
    assert not polar[WIDTH // 2:].any(), "the fill reached the southern half"
    south = _filled_red(tmp_path, {'id': 'r', 'lat': -85, 'lon': 30, 'radius_km': 1500, 'shape': 'circle'})
    assert south[-1].all() and not south[:WIDTH // 2].any()


def test_a_full_longitude_band_has_no_interior_and_is_left_alone(tmp_path):
    """A band with no meridian sides encloses nothing, so it is not tinted."""
    band = [{'id': 'b', 'lat': 0, 'lon': 0, 'shape': 'rect', 'lat_span_deg': 20, 'lon_span_deg': 360}]
    source = _source(tmp_path, band)
    assert np.array_equal(
        _render(source, {'division_styles': {'b': {'fill': '#00ff00', 'opacity': 1.0}}}),
        _render(source, {}))


def test_a_disabled_or_unusable_brief_fills_nothing(tmp_path):
    """A brief that cannot be filled is skipped, not drawn badly.

    A brief naming no shape is a circle by default, exactly as the outline
    path reads it, so it fills; a disabled one and an unusable entry do not.
    """
    source = _source(tmp_path, [
        {'id': 'off', 'lat': 0, 'lon': 0, 'radius_km': 900, 'enabled': False},
        {'id': 'bad', 'lat': 0, 'lon': 0, 'shape': 'polygon', 'points': [None, None, None]},
        {'id': 'flat', 'lat': 0, 'lon': 0, 'shape': 'rect',
         'lat_span_deg': 'Infinity', 'lon_span_deg': 1},
        None])
    assert list(c._authored_fill_records(source)) == []


def test_a_brief_naming_no_shape_is_a_circle_and_still_fills(tmp_path):
    source = _source(tmp_path, [{'id': 'default', 'lat': 0, 'lon': 0, 'radius_km': 900}])
    assert [row['id'] for row in c._authored_fill_records(source)] == ['default']


# ---------------------------------------------------------------------------
# Styling is validated, and travels with the document
# ---------------------------------------------------------------------------

def test_division_styles_default_and_round_trip_through_the_sanitiser():
    assert c.clean_appearance({}, rs.LAYER_IDS)['division_styles'] == {}
    spec = {'ring': {'fill': '#AABBCC', 'color': '#112233', 'opacity': .4,
                     'width': 2, 'visible': False}}
    clean = c.clean_appearance({'division_styles': spec}, rs.LAYER_IDS)
    assert clean['division_styles']['ring'] == {
        'fill': '#aabbcc', 'color': '#112233', 'opacity': .4, 'width': 2.0, 'visible': False}


@pytest.mark.parametrize('spec', [
    {'fill': 'red'}, {'color': '#12345'}, {'opacity': 2}, {'opacity': -1},
    {'width': 0}, {'width': 99}, {'visible': 1}, {'visible': 'yes'}, {'size': 2},
])
def test_an_invalid_division_style_is_refused(spec):
    with pytest.raises(ValueError):
        c.clean_appearance({'division_styles': {'ring': spec}}, rs.LAYER_IDS)


@pytest.mark.parametrize('ident', ['__proto__', 'constructor', 'prototype', '', 'x' * 201])
def test_a_reserved_or_oversized_division_id_is_refused(ident):
    with pytest.raises(ValueError):
        c.clean_appearance({'division_styles': {ident: {'opacity': .5}}}, rs.LAYER_IDS)


def test_an_unknown_appearance_key_is_still_refused():
    """The new key must not open the door to arbitrary ones."""
    with pytest.raises(ValueError):
        c.clean_appearance({'division_style': {}}, rs.LAYER_IDS)


def test_division_styles_survive_a_saved_map_document(world):
    settings = {
        'base': 'full', 'layers': ['divisions'], 'resolution': '4k',
        'appearance': {'division_styles': {'ring': {'fill': '#AABBCC', 'opacity': .4,
                                                    'width': 2, 'visible': True}}},
    }
    docs.save_document(str(world), {'id': 'styled', 'revision': 0,
                                    'name': 'Styled divisions', 'settings': settings})
    read = docs.read_document(str(world), 'styled')
    saved = read['settings']['appearance']['division_styles']
    assert saved['ring'] == {'fill': '#aabbcc', 'opacity': .4, 'width': 2.0, 'visible': True}


def test_an_older_document_without_division_styles_still_loads(world):
    """Backward compatibility: the key is absent, not required."""
    settings = {'base': 'full', 'layers': ['divisions'], 'resolution': '4k',
                'appearance': {'landmark_styles': {'pin': {'size': 2}}}}
    docs.save_document(str(world), {'id': 'older', 'revision': 0,
                                    'name': 'Older map', 'settings': settings})
    read = docs.read_document(str(world), 'older')
    assert read['settings']['appearance']['division_styles'] == {}
    assert read['settings']['appearance']['landmark_styles'] == {'pin': {'size': 2.0}}


def test_the_browser_validator_accepts_division_styles(tmp_path):
    """A recipe carrying them must survive the browser's own validation.

    The composition snapshot validates appearance against the catalog's
    defaults and refuses an unknown option, so a server-only key would make
    every styled recipe unsaveable in the app.
    """
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which('node')
    if not node:
        pytest.skip('node is required')
    catalog = tmp_path / 'catalog.json'
    catalog.write_text(json.dumps(rs.catalog()))
    script = """
      const api = require(process.argv[1]);
      const catalog = JSON.parse(require('fs').readFileSync(process.argv[2], 'utf8'));
      const base = catalog.recipes[0];
      const settings = (division_styles) => ({...base,
        appearance: {...base.appearance, division_styles}});
      const good = api.validate({format: api.FORMAT, version: 1, name: 'x',
        settings: settings({ring: {fill: '#AABBCC', opacity: 0.4, width: 2, visible: true}})}, catalog);
      const kept = good.settings.appearance.division_styles.ring;
      if (kept.fill !== '#AABBCC' || kept.opacity !== 0.4 || kept.width !== 2 || kept.visible !== true) {
        throw Error('division style was not preserved');
      }
      for (const bad of [{fill: 'red'}, {opacity: 5}, {width: 99}, {visible: 1}, {size: 2}]) {
        let rejected = false;
        try { api.validate({format: api.FORMAT, version: 1, name: 'x',
          settings: settings({ring: bad})}, catalog); } catch (_) { rejected = true; }
        if (!rejected) throw Error('accepted ' + JSON.stringify(bad));
      }
      for (const id of ['__proto__', 'constructor', 'prototype']) {
        const styles = Object.create(null); styles[id] = {opacity: 0.5};
        let rejected = false;
        try { api.validate({format: api.FORMAT, version: 1, name: 'x',
          settings: settings(styles)}, catalog); } catch (_) { rejected = true; }
        if (!rejected) throw Error('accepted reserved ID ' + id);
      }
      process.stdout.write('ok');
    """
    result = subprocess.run(
        [node, '-e', script, str(Path(__file__).resolve().parents[1] / 'web' / 'render-recipes.js'),
         str(catalog)],
        capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == 'ok'


# ---------------------------------------------------------------------------
# Political divisions fill through their saved ownership rings
# ---------------------------------------------------------------------------

def _political_source(tmp_path):
    """A real saved world divided into provinces and counties."""
    from test_divisions import _saved_world
    from world import political_maps
    from world.lore_override import save_lore_overrides

    path = _saved_world(tmp_path)
    save_lore_overrides(str(path), {"provinces": {
        "depth": 2, "level_names": {"0": "Country", "1": "State", "2": "County"}}})
    political_maps.ensure_saved(str(path))
    return SimpleNamespace(columns=48, rows=24, world_dir=path, radius_km=6100.0,
                           cartography_lore={"features": [], "routes": []})


def test_a_styled_political_division_fills_its_own_interior(tmp_path):
    """Provinces fill from `provinces.json`/`divisions.json`, not from briefs.

    The authored-region path is covered end to end above; this is the other
    half -- the saved ownership rings a political map is drawn from.
    """
    from world import provinces

    source = _political_source(tmp_path)
    rows = (provinces.read(str(source.world_dir)) or {}).get("provinces") or []
    assert rows, "the fixture world was not divided"
    ident = str(rows[0]["id"])

    plain = _digest(_render(source, {}))
    filled = _digest(_render(source, {"division_styles": {
        ident: {"fill": "#123456", "opacity": 0.8}}}))
    assert filled != plain, "a styled political division drew nothing new"

    # A style for an id this world does not have must change nothing.
    absent = _digest(_render(source, {"division_styles": {
        "province_nonexistent": {"fill": "#123456", "opacity": 0.8}}}))
    assert absent == plain, "a style for an unknown division altered the sheet"


def test_only_the_named_political_division_is_filled(tmp_path):
    """One styled division must not tint its neighbours."""
    from world import provinces

    source = _political_source(tmp_path)
    rows = (provinces.read(str(source.world_dir)) or {}).get("provinces") or []
    if len(rows) < 2:
        pytest.skip("this fixture world divides into one province")
    first, second = str(rows[0]["id"]), str(rows[1]["id"])

    one = _digest(_render(source, {"division_styles": {first: {"fill": "#ff0000"}}}))
    two = _digest(_render(source, {"division_styles": {second: {"fill": "#ff0000"}}}))
    none = _digest(_render(source, {}))
    assert one != two, "filling different divisions produced the same sheet"
    assert one != none and two != none


# ---------------------------------------------------------------------------
# A political division's own boundary
# ---------------------------------------------------------------------------

def test_a_political_boundary_takes_its_own_colour_width_and_visibility(tmp_path):
    """The lines a province shares with its neighbours are its boundary."""
    from world import provinces

    source = _political_source(tmp_path)
    del source.cartography_lore    # the real overlay, as a render reads it
    ident = str(provinces.read(str(source.world_dir))["provinces"][0]["id"])
    plain = _render(source, {})
    inked = plain[:, :, 3] > 0
    assert inked.any(), "the fixture drew no political lines"
    red = _render(source, {"division_styles": {ident: {"color": "#ff0000"}}})
    is_red = (red[:, :, 0] == 255) & (red[:, :, 1] == 0) & (red[:, :, 3] > 0)
    assert np.array_equal(red[:, :, 3] > 0, inked), "a recoloured boundary moved"
    assert 0 < is_red.sum() < inked.sum(), "the province's own lines were not recoloured alone"
    wide = _render(source, {"division_styles": {ident: {"width": 4}}})
    assert (wide[:, :, 3] > 0).sum() > inked.sum()
    hidden = _render(source, {"division_styles": {ident: {"visible": False}}})
    assert 0 < (hidden[:, :, 3] > 0).sum() < inked.sum(), "hiding a province left its boundary"
    # A style for a division this world does not have changes nothing.
    absent = _render(source, {"division_styles": {"province_nonexistent": {"color": "#ff0000", "visible": False}}})
    assert np.array_equal(absent, plain)


def test_a_layer_colour_does_not_flatten_a_division_s_own_colours(tmp_path):
    source = _source(tmp_path, CIRCLE)
    appearance = {"layer_styles": {"divisions": {"color": "#123456"}},
                  "division_styles": {"ring": {"fill": "#ff0000", "opacity": 1.0}}}
    plan = {"resolution": {"width": WIDTH, "height": WIDTH},
            "window": {"cells": WHOLE, "whole_world": True}, "appearance": appearance}
    window = SimpleNamespace(source=source, plan=plan, origin=(0, 0), size=(WIDTH, WIDTH))
    finished = c.finish_layer(c.routes(window, {}, "divisions"), plan, "divisions")
    assert tuple(int(v) for v in finished[WIDTH // 2, WIDTH // 2]) == (255, 0, 0, 255)
    # The boundary's outer half lies on bare ground, in the layer colour.
    outside = finished[finished[:, :, 3] == 190]
    assert len(outside) and (outside[:, :3] == (0x12, 0x34, 0x56)).all()


def test_an_unstyled_sheet_reads_no_division_geometry(tmp_path, monkeypatch):
    """The layer that styles nothing draws its lines and nothing else."""
    from world import divisions, provinces

    def refuse(*_args, **_kwargs):
        raise AssertionError("an unstyled sheet read division geometry")

    for module, name in ((provinces, "read"), (divisions, "current"), (divisions, "outlines"),
                         (c, "_fill_regions"), (c, "_division_lines")):
        monkeypatch.setattr(module, name, refuse)
    source = _source(tmp_path, CIRCLE, [{'category': 'provinces', 'segments': [[[-100, 10], [-90, 0]]]}])
    assert _render(source, {})[:, :, 3].any()


def test_a_styled_sheet_traces_its_divisions_once_per_render(tmp_path, monkeypatch):
    """Every tile of one render shares one reading of the world's divisions."""
    from world import divisions, provinces

    source = _political_source(tmp_path)
    ids = [str(row["id"]) for row in provinces.read(str(source.world_dir))["provinces"]]
    ids += [str(row["id"]) for row in divisions.named_rows(str(source.world_dir))]
    calls = []
    real = divisions.outlines
    monkeypatch.setattr(divisions, "outlines", lambda *a, **k: calls.append(1) or real(*a, **k))
    monkeypatch.setattr(divisions, "region_outline", lambda *a, **k: pytest.fail("traced one by one"))
    plan = {"resolution": {"width": WIDTH, "height": WIDTH},
            "window": {"cells": WHOLE, "whole_world": True},
            "appearance": {"division_styles": {ident: {"fill": "#ff0000", "color": "#00ff00"} for ident in ids}}}
    cache = {}
    half = WIDTH // 2
    for x in (0, half):
        for y in (0, half):
            c.routes(SimpleNamespace(source=source, plan=plan, origin=(x, y), size=(half, half)), cache, "divisions")
    assert calls == [1]


def test_outlines_trace_what_region_outline_traces(tmp_path):
    """Several divisions at once, ring for ring as one at a time."""
    from world import divisions, provinces

    world = str(_political_source(tmp_path).world_dir)
    ids = [str(row["id"]) for row in provinces.read(world)["provinces"]]
    ids += [str(row["id"]) for row in divisions.named_rows(world)]
    found = divisions.outlines(world, ids)
    assert list(found) == ids
    for ident in ids:
        assert found[ident] == divisions.region_outline(world, f"division:{ident}")["rings"]
