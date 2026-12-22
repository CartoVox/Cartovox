"""The shared river course: smooth, physical, pinned to the routed cells."""
from __future__ import annotations

import numpy as np
import pytest

from world import river_course as rc


def _grid(width=40, height=20):
    land = np.ones((height, width), dtype=bool)
    land[:, :3] = False            # sea down the left edge
    water = np.zeros((height, width), dtype=bool)
    water[8:12, 20:24] = True      # a lake
    return land, water


def _cells(pairs, width):
    return [row * width + col for row, col in pairs]


def test_a_course_starts_and_ends_on_its_routed_cell_centres_and_bends_between():
    width, height = 40, 20
    land, water = _grid(width, height)
    path = _cells([(5, 30), (6, 29), (7, 28), (8, 28), (9, 27), (10, 26), (11, 26), (12, 25)], width)
    attributes = {"id": 3, "morphology": "meandering", "sinuosity_target": 1.5, "confinement": 0.1}
    course = rc.reach_course(path, width, height, attributes=attributes, land=land, water=water)
    assert course.shape[1] == 2 and len(course) > len(path)
    assert np.allclose(course[0], [30.5, 5.5]) and np.allclose(course[-1], [25.5, 12.5])
    # It is a curve, not a polyline of eighth-turns: many turns, none a
    # corner (a bend's apex turns it most, a few tens of degrees a sample).
    vectors = np.diff(course, axis=0)
    norms = np.linalg.norm(vectors, axis=1)
    cosines = np.einsum("ij,ij->i", vectors[:-1], vectors[1:]) / np.maximum(norms[:-1] * norms[1:], 1e-9)
    turns = np.degrees(np.arccos(np.clip(cosines, -1, 1)))
    assert turns.max() < 75.0 and (turns > 1.0).mean() > 0.5
    # It meanders: longer than the same reach drawn without bends (its
    # bends generalised to the cells, ``meander_form``, so a little).
    plain = rc.reach_course(path, width, height, attributes=dict(attributes, sinuosity_target=1.0),
                            land=land, water=water)
    assert norms.sum() > 1.03 * np.linalg.norm(np.diff(plain, axis=0), axis=1).sum()
    # Deterministic: the same river is the same river on every sheet.
    again = rc.reach_course(path, width, height, attributes=attributes, land=land, water=water)
    assert np.array_equal(course, again)


def test_meanders_are_as_long_as_the_river_is_wide_and_never_finer_than_a_sheet_shows():
    """About twelve channel widths a bend where the cells hold it; where
    they do not, a brook's bends tight and a great river's broad, none
    shorter than ``MEANDER_SHOWN_CELLS``."""
    def form(width_m, cell_km):
        return rc.meander_form({"sinuosity_target": 1.4, "bankfull_width_m": width_m}, cell_km=cell_km)

    brook, river, great = (form(w, 53.0)[1] for w in (20.0, 200.0, 1500.0))
    assert rc.MEANDER_SHOWN_CELLS <= brook < river < great <= rc.MEANDER_WIDEST_CELLS
    # A grid fine enough for the river's own bends draws them at their length.
    theta, fine = form(500.0, 0.5)
    assert abs(fine - rc.MEANDER_WIDTHS * 0.5 / 0.5) < 1e-9 and theta > 0.0
    # Bends vary in length, and the shortest is still one a sheet shows.
    for wavelength in (brook, great):
        distance = np.arange(0.0, 300.0, 0.01)
        offset = rc._meander(distance, 0.7, wavelength, 11)
        crossings = distance[np.flatnonzero(np.diff(np.sign(offset)) != 0)]
        halves = np.diff(crossings)
        assert halves.min() >= 0.45 * rc.MEANDER_SHOWN_CELLS
        assert halves.std() > 0.1 * halves.mean()


def test_wander_follows_the_physics_hydrology_measured():
    long = 12.0
    torrent = rc.wander_amplitude({"morphology": "confined", "sinuosity_target": 1.04, "confinement": 0.9}, length_cells=long)
    meander = rc.wander_amplitude({"morphology": "meandering", "sinuosity_target": 1.55, "confinement": 0.1}, length_cells=long)
    short = rc.wander_amplitude({"morphology": "meandering", "sinuosity_target": 1.55, "confinement": 0.1}, length_cells=1.5)
    assert 0.0 <= torrent < 0.1 < meander <= rc.MAX_SWING_CELLS
    assert short < meander, "a short reach has no room to swing"
    assert rc.wander_amplitude({"morphology": "meandering", "sinuosity_target": 1.55, "confinement": 0.1},
                               meander_scale=0.0, length_cells=long) == 0.0


def test_the_wander_never_leaves_the_land_or_enters_a_lake():
    width, height = 40, 20
    land, water = _grid(width, height)
    # Along the coast, one cell in from the sea, and past the lake's shore.
    coast = _cells([(2, 3), (4, 3), (6, 3), (8, 3), (10, 3), (12, 3), (14, 3), (16, 3)], width)
    shore = _cells([(6, 19), (8, 19), (10, 19), (12, 19), (14, 19), (16, 19)], width)
    wild = {"id": 9, "morphology": "meandering", "sinuosity_target": 1.6, "confinement": 0.0}
    for path in (coast, shore):
        course = rc.reach_course(path, width, height, attributes=wild, land=land, water=water)
        cols = np.mod(np.floor(course[:, 0]).astype(int), width)
        rows = np.clip(np.floor(course[:, 1]).astype(int), 0, height - 1)
        assert land[rows, cols].all() and not water[rows, cols].any()


def test_a_course_crosses_the_seam_without_a_line_across_the_map():
    width, height = 40, 20
    path = _cells([(10, 38), (10, 39), (10, 0), (11, 1), (11, 2)], width)
    course = rc.reach_course(path, width, height, attributes={"id": 1, "morphology": "wandering",
                                                              "sinuosity_target": 1.2, "confinement": 0.4})
    assert np.all((course[:, 0] >= 0) & (course[:, 0] < width))
    jumps = np.abs(np.diff(course[:, 0]))
    assert (jumps > width / 2).sum() == 1, "exactly one wrap, at the seam"


def test_confluences_are_tangential_and_every_reach_gets_a_course():
    width, height = 40, 20
    land, water = _grid(width, height)
    trunk = {"id": 0, "path": _cells([(10, 10), (10, 11), (10, 12), (10, 13), (10, 14), (10, 15)], width),
             "upstream_reaches": [1, 2], "downstream_reach": -1, "mean_discharge_m3s": 50.0,
             "morphology": "meandering", "sinuosity_target": 1.3, "confinement": 0.2}
    side = {"id": 1, "path": _cells([(4, 6), (5, 7), (6, 8), (7, 9), (8, 9), (9, 10), (10, 10)], width),
            "upstream_reaches": [], "downstream_reach": 0, "mean_discharge_m3s": 20.0,
            "morphology": "wandering", "sinuosity_target": 1.2, "confinement": 0.3}
    other = {"id": 2, "path": _cells([(16, 10), (15, 10), (14, 10), (13, 10), (12, 10), (11, 10), (10, 10)], width),
             "upstream_reaches": [], "downstream_reach": 0, "mean_discharge_m3s": 5.0,
             "morphology": "confined", "sinuosity_target": 1.04, "confinement": 0.8}
    reaches = [trunk, side, other]
    assert rc.courses_for_reaches(reaches, width, height, land=land, water=water) == 3
    for reach in reaches:
        assert reach["geometry_xy"].shape[1] == 2
    # The tributary's last third of a cell heads the way the trunk sets off
    # (east), not straight at it.
    def along(course, cells):
        steps = np.concatenate(([0.0], np.cumsum(np.linalg.norm(np.diff(course, axis=0), axis=1))))
        return int(np.searchsorted(steps, cells))
    tail = side["geometry_xy"][-1] - side["geometry_xy"][::-1][along(side["geometry_xy"][::-1], 0.35)]
    trunk_start = trunk["geometry_xy"][along(trunk["geometry_xy"], 0.35)] - trunk["geometry_xy"][0]
    cosine = float(np.dot(tail, trunk_start) / (np.linalg.norm(tail) * np.linalg.norm(trunk_start)))
    assert cosine > 0.5
    # A reach without cells is left alone, and the scale multiplies the sheet.
    plain = [{"id": 7, "geometry_xy": None}]
    assert rc.courses_for_reaches(plain, width, height) == 0
    scaled = [dict(trunk)]
    rc.courses_for_reaches(scaled, width, height, scale=3.0)
    assert np.allclose(scaled[0]["geometry_xy"][0], [31.5, 31.5])


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("slope", [0.0, 10.0])
def test_join_angle_uses_the_eased_start_of_the_outgoing_trunk(side, slope):
    width, height = 48, 40
    row, col = 20, 24
    trunk = {"id": 0, "path": _cells([(row, col + k) for k in range(4)], width),
             "upstream_reaches": [1, 2], "downstream_reach": -1, "mean_discharge_m3s": 100}
    dominant = {"id": 1, "path": _cells([(row + side * k, col - k) for k in (3, 2, 1, 0)], width),
                "downstream_reach": 0, "mean_discharge_m3s": 80}
    tributary = {"id": 2, "path": _cells([(row + side * k, col) for k in (3, 2, 1, 0)], width),
                 "downstream_reach": 0, "mean_discharge_m3s": 20}
    reaches = [trunk, dominant, tributary]
    elevation = np.broadcast_to(np.arange(width)[::-1] * slope, (height, width))
    land = np.ones((height, width), dtype=bool)
    paths = [reach["path"].copy() for reach in reaches]

    rc.courses_for_reaches(reaches, width, height, land=land, elevation=elevation, meander_scale=0)

    outgoing = trunk["geometry_xy"]
    incoming = tributary["geometry_xy"]
    main = dominant["geometry_xy"]
    assert np.array_equal(incoming[-1], outgoing[0])
    assert np.array_equal(main[-1], outgoing[0])
    outgoing_leg = rc._point_along(outgoing, 0.2) - outgoing[0]
    incoming_leg = incoming[-1] - rc._point_along(incoming[::-1], 0.2)
    cosine = np.dot(outgoing_leg, incoming_leg) / (np.linalg.norm(outgoing_leg) * np.linalg.norm(incoming_leg))
    assert 35 <= np.degrees(np.arccos(np.clip(cosine, -1, 1))) <= 45
    assert np.floor(incoming[-1]).tolist() == [col, row]
    assert not rc.course_climbs_terrain(incoming, elevation)
    assert [reach["path"] for reach in reaches] == paths


def test_ordinary_confluence_opens_against_the_drawn_trunk():
    width, height = 48, 40
    row, col = 20, 24

    def path(dy, dx, steps):
        return _cells([(row + dy * k, col + dx * k) for k in steps], width)

    trunk = {"id": 0, "path": path(1, -1, range(4)), "downstream_reach": -1,
             "upstream_reaches": [1, 2], "mean_discharge_m3s": 100}
    dominant = {"id": 1, "path": path(-1, -1, range(-3, 1)),
                "downstream_reach": 0, "mean_discharge_m3s": 80}
    tributary = {"id": 2, "path": path(-1, 0, range(-3, 1)),
                 "downstream_reach": 0, "mean_discharge_m3s": 20}
    land = np.ones((height, width), dtype=bool)
    elevation = np.zeros((height, width))
    rc.courses_for_reaches([trunk, dominant, tributary], width, height,
                           land=land, elevation=elevation, meander_scale=0)

    departing, arriving = trunk["geometry_xy"], tributary["geometry_xy"]
    np.testing.assert_array_equal(departing[0], arriving[-1])
    np.testing.assert_array_equal(departing[0], dominant["geometry_xy"][-1])
    away = rc._point_along(departing, 0.2) - departing[0]
    into = arriving[-1] - rc._point_along(arriving[::-1], 0.2)
    degrees = np.degrees(np.arccos(np.dot(away, into) /
                                   (np.linalg.norm(away) * np.linalg.norm(into))))
    assert 35 <= degrees <= 45
    assert not rc.course_climbs_terrain(arriving, elevation)
    assert len(arriving) == 1 + 3 * rc.SAMPLES_PER_CELL


@pytest.mark.parametrize("blocked", [False, True])
def test_acute_tributary_can_turn_inside_the_cell_it_already_entered(blocked):
    # Crop of the 25.75° N, 112.25° E seed-7 Sharpen junction. The preceding
    # cell transition is on the inherited coarse path; the final cell
    # contains enough room to open the join without moving that transition.
    points = np.array([
        [3.772, 1.134], [3.544, 1.267], [3.316, 1.401],
        [3.256, 1.598], [3.197, 1.794], [3.092, 1.970],
        [2.919, 2.045], [2.715, 2.061], [2.513, 2.098],
    ])
    trunk = np.array([[2.513, 2.098], [2.341, 2.100],
                      [2.169, 2.106], [2.001, 2.081]])
    elevation = np.zeros((4, 5))
    elevation[1, 3], elevation[1, 2], elevation[2, 2] = 109.66, 128.76, 161.45
    land = np.ones_like(elevation, dtype=bool)
    water = np.zeros_like(land)
    if blocked:
        water[2, 2] = True

    def accepts(tail):
        rr, cc = rc._cells_under(tail[1:-1], 5, 4)
        return not water[rr, cc].any() and not rc._course_climbs_prepared(
            tail, elevation, land, water)

    def join_angle(course):
        departing = rc._point_along(trunk, 0.2) - trunk[0]
        arriving = course[-1] - rc._point_along(course[::-1], 0.2)
        return np.degrees(np.arccos(np.dot(rc._unit(departing), rc._unit(arriving))))

    reach = {"geometry_xy": points, "downstream_reach": 0}
    receiver = {"geometry_xy": trunk}
    tangent = rc._unit(rc._point_along(trunk, 0.2) - trunk[0])
    long_curve = rc._ended_at(points, 2, points[-1], tangent, degrees=26.5)
    if not blocked:
        assert 20 <= join_angle(long_curve) <= 55
        assert not accepts(long_curve[2:])

    assert join_angle(points) < 15
    rc._open_shallow_joins([reach], {0: receiver}, lambda _: None, 1.0, 6,
                           attached=set(), accepts_join=accepts)
    fixed = reach["geometry_xy"]
    if blocked:
        np.testing.assert_array_equal(fixed, points)
    else:
        assert 20 <= join_angle(fixed) <= 55
        assert len(fixed) == len(points)
        np.testing.assert_array_equal(fixed[:-2], points[:-2])
        np.testing.assert_array_equal(fixed[-1], trunk[0])
        np.testing.assert_array_equal(np.floor(fixed[-3:]), np.floor(points[-3:]))
        assert accepts(fixed[-3:])


def test_the_saved_routing_walks_back_to_the_channel_and_gives_up_honestly():
    width = 10
    receiver = -np.ones(40, dtype=np.int64)
    alternate = -np.ones(40, dtype=np.int64)
    is_river = np.zeros(40, dtype=bool)
    drainage = np.zeros(40)
    # 11 -> 12 -> 22 -> 23, with a hillslope split at 12 whose other receiver is not a channel.
    receiver[11], receiver[12], receiver[22] = 12, 13, 23
    alternate[12] = 22
    is_river[[11, 12, 22, 23]] = True
    drainage[[11, 12, 22, 23]] = (1, 2, 3, 4)
    assert rc.walk_receivers(11, 23, receiver, 20, alternate=alternate, channel=is_river,
                             drainage=drainage) == [11, 12, 22, 23]
    assert rc.walk_receivers(11, 39, receiver, 20, alternate=alternate) == [11, 39]
    assert list(rc.taper_widths(1.0, 3.0, 3)) == [1.0, 2.0, 3.0]


def test_terrain_intersections_detect_narrow_crossings_and_diagonal_corner():
    z = np.array([[100., 900.], [900., 90.]])
    # The true diagonal visits neither high off-diagonal cell.
    assert not rc.course_climbs_terrain([[.5,.5],[1.5,1.5]], z)
    # A tiny near-corner detour still crosses a high cell interior; endpoint
    # sampling alone would miss it.
    assert rc.course_climbs_terrain([[.5,.5],[1.5,1.499]], z)
    wet = np.zeros((2,2), bool); wet[0,1] = True
    assert not rc.course_climbs_terrain([[.5,.5],[1.5,1.499]], z, water=wet)


def test_terrain_constraint_preserves_native_seam_and_cannot_hide_uphill_paths():
    z = np.full((3,5),100.); z[1]=[80.,70.,60.,110.,100.]
    path = np.array([9,5,6,7])
    course = rc.reach_course(path,5,3,elevation=z)
    assert not rc.course_climbs_terrain(course,z)
    assert np.array_equal(course[0],[4.5,1.5])
    assert np.array_equal(course[-1],[2.5,1.5])
    uphill = rc.reach_course([7,6],5,3,elevation=z)
    assert rc.course_climbs_terrain(uphill,z), 'Artwork must not conceal a native routing error'


def test_cone_artwork_descends_float32_saved_ground_and_keeps_all_native_paths(tmp_path):
    from dataclasses import replace
    from world.config import CONFIG
    from world.hydrology import Hydrology
    from world.hydrology_export import build_hydrology_graph
    from world.reference_worlds import cone
    from world.sphere import Grid
    cfg=replace(CONFIG,width=65,height=33,erosion_passes=0,
                river_threshold_km2=1.,river_convergence_min=0.,channel_meander_scale=.7)
    fields=cone(65,33).fields; z=fields['elevation']; land=fields['land']
    model=Hydrology(Grid(65,33,cfg.radius_km),cfg,z,land,np.full(z.shape,1000.),np.full(z.shape,15.)).run()
    graph=build_hydrology_graph(model)
    assert model.river_geometry_diagnostics['terrain_fallback_reaches'] > 0
    for live, portable in zip(model.river_reaches,graph['river_reaches']):
        assert np.array_equal(live['path'],portable['cells'])
        assert not rc.course_climbs_terrain(live['geometry_xy'],z,land=land,water=model.lake)
        # Every leg has the same samples: SAMPLES_PER_CELL, more where it meanders.
        legs=len(live['path'])-1
        assert (len(live['geometry_xy'])-1) % legs == 0
        assert rc.SAMPLES_PER_CELL <= (len(live['geometry_xy'])-1)//legs <= rc.MAX_SAMPLES_PER_CELL
    replay=[dict(row,path=np.asarray(row['cells'])) for row in graph['river_reaches']]
    rc.courses_for_reaches(replay,65,33,land=land,water=model.lake,elevation=z.astype(np.float32),
                          flow_angle=model.flow_angle_rad,dlon_km=model.g.dlon_km,dlat_km=model.g.dlat_km,
                          meander_scale=cfg.channel_meander_scale)
    for live,saved in zip(model.river_reaches,replay):
        assert np.array_equal(live['geometry_xy'],saved['geometry_xy'])
        assert not rc.course_climbs_terrain(saved['geometry_xy'],z.astype(np.float32),land=land,water=model.lake)
    import json
    from types import SimpleNamespace
    from world.upsample import saved_river_reaches
    from world.deferred_atlas import _recourse_reaches
    np.savez(tmp_path/'world_data.npz',**model.export_fields(),land=land,elevation=z.astype(np.float32))
    (tmp_path/'hydrology_graph.json').write_text(json.dumps(graph))
    (tmp_path/'world_config.json').write_text(json.dumps({'channel_meander_scale':.7}))
    vectors=saved_river_reaches(str(tmp_path),model.g)
    atlas=_recourse_reaches([dict(row,path=np.asarray(row['cells'])) for row in graph['river_reaches']],
        model.g,land,SimpleNamespace(elev=z.astype(np.float32),lake=model.lake,salt_pan=model.salt_pan,
        flow_angle_rad=model.flow_angle_rad.astype(np.float32),channel_meander_scale=.7))
    for live,vector,saved_atlas in zip(model.river_reaches,vectors,atlas):
        assert np.array_equal(live['geometry_xy'],vector['geometry_xy'])
        assert np.array_equal(live['geometry_xy'],saved_atlas['geometry_xy'])


def test_a_finished_build_hands_its_courses_to_the_first_map(tmp_path, monkeypatch):
    """Every course comes from the build's own drawing, and is what a later
    reader would have drawn from the saved files, to the bit."""
    import json
    from dataclasses import replace
    from world import upsample
    from world.config import CONFIG
    from world.hydrology import Hydrology
    from world.hydrology_export import build_hydrology_graph
    from world.reference_worlds import cone
    from world.sphere import Grid
    cfg=replace(CONFIG,width=65,height=33,erosion_passes=0,
                river_threshold_km2=1.,river_convergence_min=0.,channel_meander_scale=.7)
    fields=cone(65,33).fields; z=fields['elevation'].astype(np.float32); land=fields['land']
    model=Hydrology(Grid(65,33,cfg.radius_km),cfg,z,land,np.full(z.shape,1000.),np.full(z.shape,15.))
    model.course_memo=rc.CourseMemo()
    model.run()
    np.savez(tmp_path/'world_data.npz',**model.export_fields(),land=land,elevation=z)
    (tmp_path/'hydrology_graph.json').write_text(json.dumps(build_hydrology_graph(model)))
    (tmp_path/'world_config.json').write_text(json.dumps(
        {'channel_meander_scale':.7,'seed':int(cfg.seed)}))
    world=str(tmp_path)
    monkeypatch.setattr(upsample,'_COURSES',{})
    taken=upsample.keep_drawn_courses(world,model.g,model.course_memo)
    assert taken.changed is not None and not taken.changed.any()
    assert taken.recalled == len(model.river_reaches) > 0
    # The next session finds them on disk and draws nothing.
    upsample._COURSES.clear()
    with monkeypatch.context() as patch:
        patch.setattr(upsample,'_draw_saved_courses',lambda *_: pytest.fail('drawn again'))
        kept=upsample.saved_river_reaches(world,model.g,as_lists=False)
    upsample._COURSES.clear()
    monkeypatch.setattr(upsample,'_kept_courses',lambda *_: None)
    drawn=upsample.saved_river_reaches(world,model.g,as_lists=False)
    assert len(kept) == len(drawn)
    for one, other in zip(kept,drawn):
        assert one['geometry_xy'].tobytes() == other['geometry_xy'].tobytes()
        assert one['geometry_terrain_fallback_legs'] == other['geometry_terrain_fallback_legs']
    assert upsample.keep_drawn_courses(world,model.g,None) is None


def test_kept_courses_carry_their_side_channels_to_every_drawing(tmp_path, monkeypatch):
    """Courses read back from memory or disk had lost the side channels and
    cut-off loops the first drawing showed; the relief and biome sheets drew
    every river again rather than take the kept ones."""
    import json
    from types import SimpleNamespace
    from world import deferred_atlas, upsample
    from world.sphere import Grid
    width, height = 24, 12
    grid = Grid(width, height, 6371.0)
    path = _cells([(6, col) for col in range(4, 14)], width)
    z = np.full((height, width), 900.0)
    z.reshape(-1)[path] = np.linspace(500.0, 300.0, len(path))
    land = np.ones(z.shape, bool)
    np.savez(tmp_path/'world_data.npz', land=land, elevation=z)
    point = lambda cell: {"column": int(cell % width), "row": int(cell // width)}
    row = {"id": 0, "start": point(path[0]), "end": point(path[-1]), "cells": [int(v) for v in path],
           "upstream_reaches": [], "downstream_reach": -1, "stream_order": 3, "morphology": "braided",
           "bankfull_width_m": 400.0, "confinement": 0.1, "sinuosity_target": 1.1}
    (tmp_path/'hydrology_graph.json').write_text(json.dumps({"river_reaches": [row]}))
    (tmp_path/'world_config.json').write_text('{}')
    world = str(tmp_path)
    monkeypatch.setattr(upsample, '_COURSES', {})
    monkeypatch.setattr(rc, 'braid_threads', lambda course, *a, **k: [course[1:4] + .25, course[4:9] - .25])
    monkeypatch.setattr(rc, 'oxbow_arcs', lambda course, *a, **k: [course[2:6] + .5])

    def side(rows):
        return [[np.asarray(line).tolist() for line in rows[0][name]] for name in upsample.SIDE_CHANNELS]

    drawn = side(upsample.saved_river_reaches(world, grid, as_lists=False))
    assert [len(lines) for lines in drawn] == [2, 1]
    monkeypatch.setattr(rc, 'courses_for_reaches', lambda *a, **k: pytest.fail('drawn again'))
    assert side(upsample.saved_river_reaches(world, grid)) == drawn
    upsample._COURSES.clear()  # A new session.
    assert side(upsample.saved_river_reaches(world, grid)) == drawn
    double = upsample.saved_river_reaches(world, grid, scale=2)
    assert np.allclose(double[0]['braid_xy'][0], 2 * np.asarray(drawn[0][0]))

    # The atlas source's reaches take the same ones, as arrays of their own.
    reach = {**row, "path": path}
    water = SimpleNamespace(lake=np.zeros(z.shape, bool), salt_pan=np.zeros(z.shape, bool), elev=z)
    taken = deferred_atlas._recourse_reaches([dict(reach)], grid, land, water, world)
    assert side(taken) == drawn and taken[0]['geometry_xy'].flags.writeable
    # One the world's maps do not draw from the same numbers is drawn here.
    calls = []
    monkeypatch.setattr(rc, 'courses_for_reaches', lambda rows, *a, **k: calls.append(len(rows)))
    for change in ({"path": path[:-1]}, {"bankfull_width_m": 300.0}, {"downstream_reach": 4}):
        deferred_atlas._recourse_reaches([{**reach, **change}], grid, land, water, world)
    assert calls == [1, 1, 1]


def test_polar_transfer_keeps_projected_parts_without_a_horizontal_frame_river():
    from world.render import _split_wrapped_geometry
    from world.export import _reach_geojson_geometry
    from world.sphere import Grid
    z = np.full((4,8),900.); z[0,1]=100.; z[0,5]=90.
    course=rc.reach_course([1,5],8,4,elevation=z)
    assert not rc.course_climbs_terrain(course,z)
    parts=rc.projected_parts(course,8,4)
    assert len(parts)==2 and len(course)==7
    assert all(np.ptp(np.asarray(part)[:,0]) == 0 for part in parts)
    raster=_split_wrapped_geometry(course,8,excluded=np.zeros(z.shape,bool))
    assert raster == parts
    assert _split_wrapped_geometry(course,8) == parts
    south=course.copy();south[:,1]=4-course[:,1]
    assert len(_split_wrapped_geometry(south,8,height=4))==2
    geo=_reach_geojson_geometry(Grid(8,4,6371.),course)
    assert geo['type']=='MultiLineString' and len(geo['coordinates'])==2


def test_dry_salt_pan_is_a_visual_obstacle_but_not_a_wet_terrain_exception():
    z=np.full((4,8),900.);z[0,1]=100.;z[0,5]=90.
    # Same path is water/salt excluded visually. Only actual lake may exempt
    # dry-height validation; polar projection still preserves endpoints.
    course=rc.reach_course([1,5],8,4,elevation=z,water=np.ones(z.shape,bool),lake=np.zeros(z.shape,bool),samples_per_cell=2)
    assert np.array_equal(course[0],[1.5,.5]) and np.array_equal(course[-1],[5.5,.5])
    assert not rc.course_climbs_terrain(course,z)
    assert len(rc.projected_parts(course,8,4)) == 2
    narrow=np.array([[.5,.5],[1.5,1.5-1e-13]])
    assert rc.course_climbs_terrain(narrow,np.array([[100.,900.],[900.,90.]]))


def test_salt_pan_corner_interior_is_dry_and_actual_lake_contact_is_wet():
    z=np.array([[100.,900.],[900.,90.]])
    points=np.array([[.5,.5],[1.5,1.499]])
    pan=np.zeros(z.shape,bool);pan[0,1]=True
    lake=np.zeros(z.shape,bool)
    assert rc.course_climbs_terrain(points,z,water=pan,lake=lake)
    lake[0,1]=True
    assert not rc.course_climbs_terrain(points,z,water=pan,lake=lake)


def test_dynamic_and_vector_views_never_paint_the_polar_boundary_connector():
    from unittest.mock import patch
    from PIL import Image
    from types import SimpleNamespace
    from world.dynamic_map_paint import _draw_river_reaches
    from world import vector_map as vm
    z=np.full((4,8),900.);z[0,1]=100.;z[0,5]=90.
    course=rc.reach_course([1,5],8,4,elevation=z)
    with patch('world.upsample.saved_river_reaches',return_value=[dict(geometry_xy=course*5,stream_order=2)]):
        painted=_draw_river_reaches(Image.new('RGB',(40,20)), '/disposable',5)
    assert painted.getpixel((17,0)) == (0,0,0)
    assert painted.getpixel((7,2)) != (0,0,0)
    captured=[]
    builder=vm._Builder.__new__(vm._Builder)
    builder.shape=z.shape;builder.width=1000;builder._reaches=[dict(geometry_xy=course.tolist(),stream_order=2)]
    builder.ids=lambda name:name;builder.width_of=lambda value:value;builder.inks={'river':'blue'}
    builder.lens=SimpleNamespace(lines=lambda lines,**kw:captured.extend(lines) or [])
    builder.box=(0.,0.,1000.,500.);builder.source=SimpleNamespace(radius_km=6371.,elevation=z)
    builder.rivers()
    assert len(captured)==2
    assert all(np.ptp(part[:,0]) == 0 for part in captured)


def _turns_per_cell(course):
    """The course's heading change over each cell of its length, degrees."""
    steps = np.linalg.norm(np.diff(course, axis=0), axis=1)
    along = np.concatenate(([0.0], np.cumsum(steps)))
    at = np.arange(0.0, along[-1], 0.5)
    points = np.column_stack((np.interp(at, along, course[:, 0]), np.interp(at, along, course[:, 1])))
    heading = np.unwrap(np.arctan2(*np.diff(points, axis=0).T[::-1]))
    return np.degrees(heading[2:] - heading[:-2])


def test_a_course_stepping_between_two_directions_is_drawn_without_a_zigzag():
    # East, north-east, east, north-east: a heading between the two, routed
    # cell by cell down a valley whose sides stand higher.
    width, height = 40, 20
    pairs = [(10, 5), (10, 6), (9, 7), (9, 8), (8, 9), (8, 10), (7, 11), (7, 12), (6, 13)]
    path = _cells(pairs, width)
    z = np.full((height, width), 1000.0)
    for index, (row, col) in enumerate(pairs):
        z[row, col] = 500.0 - 10.0 * index
    still = {"morphology": "confined", "sinuosity_target": 1.0, "confinement": 1.0}
    course = rc.reach_course(path, width, height, attributes=still, elevation=z)
    # Ends on the routed centres, never over higher ground, never off its cells.
    assert np.allclose(course[0], [5.5, 10.5]) and np.allclose(course[-1], [13.5, 6.5])
    assert not rc.course_climbs_terrain(course, z)
    # (Each piece of the line by its middle: a diagonal step passes through
    # the corner its two cells share.)
    middles = 0.5 * (course[1:] + course[:-1])
    rows, cols = np.floor(middles[:, 1]).astype(int), np.floor(middles[:, 0]).astype(int)
    assert set(zip(rows.tolist(), cols.tolist())) <= set(pairs)
    # Through the cell centres it bent back and forth at every cell; eased,
    # it follows the heading the steps average to.
    centres = np.asarray([[col + 0.5, row + 0.5] for row, col in pairs])
    through_centres = rc._catmull_rom(centres, rc.SAMPLES_PER_CELL)
    assert np.abs(_turns_per_cell(through_centres)).max() > 30.0
    assert np.abs(_turns_per_cell(course)[2:-2]).max() < 20.0


def test_the_wander_bends_a_course_gently_at_every_length():
    distance = np.linspace(0.0, 30.0, 30 * 24 + 1)
    for confinement in (0.0, 0.5, 1.0):
        offset = rc._wander(distance, rc.MAX_SWING_CELLS, confinement, seed=7)
        curvature = np.gradient(np.gradient(offset, distance), distance)
        assert np.abs(curvature).max() <= rc.MAX_WANDER_TURN * 1.05
        assert np.abs(offset).max() > 0.05


def test_a_zigzag_through_a_junction_is_eased_and_every_reach_meets_there():
    # A river stepping east, north-east, east, north-east, split into reaches
    # of two or three cells at its junctions (where a tributary joins), as
    # a Quick world's rivers are: each junction was drawn on its cell's
    # centre, and the zigzag stayed at every one.
    width, height = 40, 20
    pairs = [(10, 5), (10, 6), (9, 7), (9, 8), (8, 9), (8, 10), (7, 11), (7, 12), (6, 13)]
    cells = _cells(pairs, width)
    still = {"morphology": "confined", "sinuosity_target": 1.0, "confinement": 1.0}
    upper = {"id": 0, "path": cells[:4], "upstream_reaches": [], "downstream_reach": 1,
             "mean_discharge_m3s": 40.0, **still}
    lower = {"id": 1, "path": cells[3:7], "upstream_reaches": [0, 3], "downstream_reach": 2,
             "mean_discharge_m3s": 45.0, **still}
    last = {"id": 2, "path": cells[6:], "upstream_reaches": [1], "downstream_reach": -1,
            "mean_discharge_m3s": 46.0, **still}
    side = {"id": 3, "path": _cells([(14, 6), (13, 7), (12, 8), (11, 8), (10, 8), (9, 8)], width),
            "upstream_reaches": [], "downstream_reach": 1, "mean_discharge_m3s": 5.0, **still}
    reaches = [upper, lower, last, side]
    rc.courses_for_reaches(reaches, width, height)
    junction = np.array([8.5, 9.5])  # (9, 8): where the side reach joins
    meet = lower["geometry_xy"][0]
    # Every reach meeting there is drawn through one point, eased off the
    # cell's centre along the river and still inside its cell.
    assert np.allclose(upper["geometry_xy"][-1], meet)
    assert np.allclose(side["geometry_xy"][-1], meet)
    assert np.linalg.norm(meet - junction) > 0.05
    assert np.all(np.abs(meet - junction) <= rc.ANCHOR_SHIFT_CELLS + 1e-9)
    assert np.allclose(lower["geometry_xy"][-1], last["geometry_xy"][0])
    # The river's own head and its last cell stay on their centres.
    assert np.allclose(upper["geometry_xy"][0], [5.5, 10.5])
    assert np.allclose(last["geometry_xy"][-1], [13.5, 6.5])
    # Chained, the river no longer bends back and forth at its junctions.
    river = np.vstack((upper["geometry_xy"], lower["geometry_xy"][1:], last["geometry_xy"][1:]))
    assert np.abs(_turns_per_cell(river)[2:-2]).max() < 25.0


def test_a_tributary_beside_the_river_it_joins_joins_where_it_comes_beside_it():
    # The world routed a tributary in the cell beside its trunk for several
    # cells before it stepped in; drawn, the two ran side by side and met
    # at a sharp point. It now ends where it first comes within
    # BESIDE_CELLS of the trunk, on the trunk's course.
    trunk = np.column_stack([np.linspace(0.0, 10.0, 61), np.full(61, 5.0)])
    beside = np.column_stack([np.r_[np.full(13, 2.0), np.linspace(2.0, 10.0, 49)],
                              np.r_[np.linspace(0.0, 4.6, 13), np.full(48, 4.6), 5.0]])
    down = np.column_stack([np.linspace(10.0, 14.0, 25), np.full(25, 5.0)])
    rows = [{"id": 0, "geometry_xy": trunk, "downstream_reach": 2, "upstream_reaches": [],
             "mean_discharge_m3s": 80.0},
            {"id": 1, "geometry_xy": beside, "downstream_reach": 2, "upstream_reaches": [],
             "mean_discharge_m3s": 20.0},
            {"id": 2, "geometry_xy": down, "downstream_reach": -1, "upstream_reaches": [0, 1],
             "mean_discharge_m3s": 100.0}]
    by_id = {row["id"]: row for row in rows}
    rc._joined_beside(rows, by_id, 1.0)
    joined = rows[1]["geometry_xy"]
    # As many points as it had (each routed cell keeps its samples), the
    # last on the trunk where it came beside it.
    assert len(joined) == len(beside) and joined[-1][1] == 5.0 and joined[-1][0] < 3.5
    away = joined[np.hypot(joined[:, 0] - joined[-1, 0], joined[:, 1] - joined[-1, 1]) > 0.45]
    near = np.hypot(away[:, None, 0] - trunk[None, :, 0],
                    away[:, None, 1] - trunk[None, :, 1]).min(axis=1)
    assert (near >= rc.BESIDE_CELLS - 1e-9).all()
    # The trunk and the reach below are as they were.
    assert rows[0]["geometry_xy"] is trunk and rows[2]["geometry_xy"] is down


def test_four_rivers_meeting_at_one_point_join_one_after_another():
    # The world routes every river of a cell into one cell; drawn, they met
    # at one point, a star. The main feeder and the largest tributary keep
    # it; the others join further down, largest first.
    meeting = np.array([10.0, 10.0])
    down = np.column_stack([np.linspace(10.0, 16.0, 37), np.full(37, 10.0)])
    rows = [{"id": 9, "geometry_xy": down, "downstream_reach": -1,
             "upstream_reaches": [0, 1, 2, 3]}]
    for k, (dx, dy) in enumerate(((-1, 0), (0, -1), (0, 1), (-1, -1))):
        t = np.linspace(4.0, 0.0, 25)[:, None]
        rows.append({"id": k, "downstream_reach": 9, "upstream_reaches": [],
                     "mean_discharge_m3s": 100.0 - 10.0 * k,
                     "geometry_xy": meeting + t * np.array([dx, dy], dtype=float)})
    by_id = {row["id"]: row for row in rows}
    rc._staggered_joins(rows, by_id, 1.0)
    ends = [tuple(np.round(by_id[k]["geometry_xy"][-1], 6)) for k in range(4)]
    assert ends[0] == ends[1] == (10.0, 10.0)
    assert ends[2] == (round(10.0 + rc.STAR_SPACING_CELLS, 6), 10.0)
    assert ends[3] == (round(10.0 + 2 * rc.STAR_SPACING_CELLS, 6), 10.0)
    # Cut back as far as they join down the trunk, no stretch along it, and
    # as many points as they had.
    for k in (2, 3):
        course = by_id[k]["geometry_xy"]
        assert len(course) == 25
        assert (np.abs(course[:-1, 1] - 10.0) > 1e-6).all()


def _lake_world():
    """Land 20 by 10 with a lake on rows 4-5, columns 12-14, and each cell's
    channel receiver: east along row 4 into the lake, south-east along a
    diagonal into it, and from its east shore out along row 5."""
    width, height = 20, 10
    land = np.ones((height, width), dtype=bool)
    lake = np.zeros((height, width), dtype=bool)
    lake[4:6, 12:15] = True
    receiver = np.full(width * height, -1, dtype=np.int64)

    def flows(path):
        for here, there in zip(path[:-1], path[1:]):
            receiver[here] = there

    east = _cells([(4, c) for c in range(5, 12)], width)
    diagonal = _cells([(0, 8), (1, 9), (2, 10), (3, 11)], width)
    outflow = _cells([(5, c) for c in range(16, 20)], width)
    flows(east + _cells([(4, 12)], width))
    flows(diagonal + _cells([(4, 12)], width))
    flows(_cells([(5, 14), (5, 15)], width) + outflow)
    reaches = [
        {"id": 0, "path": np.asarray(east), "upstream_reaches": [], "downstream_reach": -1},
        {"id": 1, "path": np.asarray(diagonal), "upstream_reaches": [], "downstream_reach": -1},
        {"id": 2, "path": np.asarray(outflow), "upstream_reaches": [], "downstream_reach": -1},
    ]
    return width, height, land, lake, receiver, reaches


def _beside_lake(point, lake):
    """How far a point is from the nearest lake cell, in cells."""
    rows, cols = np.nonzero(lake)
    dx = np.maximum.reduce([cols - point[0], np.zeros(cols.size), point[0] - (cols + 1)])
    dy = np.maximum.reduce([rows - point[1], np.zeros(rows.size), point[1] - (rows + 1)])
    return float(np.hypot(dx, dy).min())


def test_rivers_run_to_the_shore_of_the_lake_they_drain_into_and_from_the_one_they_leave():
    # They stopped on the centre of the dry cell beside the lake (Reddit,
    # 1.1.1: "rivers don't connect to lakes"), half a cell and more short.
    width, height, land, lake, receiver, reaches = _lake_world()
    before = [dict(row) for row in reaches]
    rc.courses_for_reaches(before, width, height, land=land)
    rc.courses_for_reaches(reaches, width, height, land=land, water=lake, receiver=receiver)
    east, diagonal, outflow = (row["geometry_xy"] for row in reaches)
    assert before[0]["geometry_xy"][-1] == pytest.approx((11.5, 4.5))
    for end in (east[-1], diagonal[-1], outflow[0]):
        assert _beside_lake(end, lake) < 0.01
        # On the dry side, so a sheet that cuts rivers at the lake's cells keeps it.
        assert not lake[int(end[1]), int(end[0])]
    assert east[-1] == pytest.approx((12.0, 4.5), abs=0.01)
    # Across a corner: the middle of the lake cell's edge, where a smoothed
    # or contoured lake edge passes too, not the corner it may cut.
    assert any(np.allclose(diagonal[-1], middle, atol=0.01) for middle in ((12.5, 4.0), (12.0, 4.5)))
    # The outflow runs a dry cell too small to be channel before it gathers one.
    assert outflow[0] == pytest.approx((15.0, 5.5), abs=0.01)
    # Every course keeps its samples a routed cell, which the maps read by place.
    for row, old in zip(reaches, before):
        assert len(row["geometry_xy"]) == len(old["geometry_xy"])


def test_without_receivers_a_river_ending_beside_a_lake_still_meets_it():
    width, height, land, lake, _receiver, reaches = _lake_world()
    rc.courses_for_reaches(reaches, width, height, land=land, water=lake)
    assert reaches[0]["geometry_xy"][-1] == pytest.approx((12.0, 4.5), abs=0.01)
    # Where the outflow starts is not known without the routing.
    assert reaches[2]["geometry_xy"][0] == pytest.approx((16.5, 5.5))


def test_a_river_that_joins_another_or_ends_dry_is_not_drawn_to_a_lake():
    width, height, land, lake, receiver, reaches = _lake_world()
    receiver[reaches[0]["path"][-1]] = -1           # a sink beside the lake
    reaches[1]["downstream_reach"] = 0              # a tributary of it
    rc.courses_for_reaches(reaches, width, height, land=land, water=lake, receiver=receiver)
    assert reaches[0]["geometry_xy"][-1] == pytest.approx((11.5, 4.5))
    assert _beside_lake(reaches[1]["geometry_xy"][-1], lake) > 0.4


def test_a_lake_draining_into_a_junction_is_drawn_on_to_it_and_nothing_else_moves():
    # Its outflow ran straight into a junction two rivers feed, and every
    # map drew no line from the lake (Quick seed 4242: 31 such lakes).
    width, height = 20, 10
    land = np.ones((height, width), dtype=bool)
    lake = np.zeros((height, width), dtype=bool)
    lake[1:3, 7:9] = True
    receiver = np.full(width * height, -1, dtype=np.int64)

    def flows(path):
        for here, there in zip(path[:-1], path[1:]):
            receiver[here] = there

    west = _cells([(4, c) for c in range(2, 9)], width)
    south = _cells([(r, 9) for r in range(8, 3, -1)], width)
    trunk = _cells([(4, c) for c in range(9, 18)], width)
    flows(west + trunk[:1])
    flows(south)
    flows(trunk)
    reaches = [
        {"id": 0, "path": np.asarray(west + trunk[:1]), "upstream_reaches": [],
         "downstream_reach": 2, "mean_discharge_m3s": 40.0},
        {"id": 1, "path": np.asarray(south), "upstream_reaches": [],
         "downstream_reach": 2, "mean_discharge_m3s": 30.0},
        {"id": 2, "path": np.asarray(trunk), "upstream_reaches": [0, 1],
         "downstream_reach": -1, "mean_discharge_m3s": 80.0},
    ]
    closed = [dict(row) for row in reaches]
    rc.courses_for_reaches(closed, width, height, land=land, water=lake, receiver=receiver)
    # The lake's water leaves by (3, 8) into the junction at (4, 9).
    flows(_cells([(2, 8), (3, 8), (4, 9)], width))
    rc.courses_for_reaches(reaches, width, height, land=land, water=lake, receiver=receiver)
    feeders = [row["geometry_xy"] for row in reaches[:2]]
    for row, old in zip(reaches[:2], closed[:2]):
        assert np.array_equal(row["geometry_xy"], old["geometry_xy"])
    course, before = reaches[2]["geometry_xy"], closed[2]["geometry_xy"]
    assert len(course) == len(before)
    assert _beside_lake(course[0], lake) < 0.01
    assert not lake[int(course[0][1]), int(course[0][0])]
    # The junction both feeders end at is still a point of the reach, and
    # the reach is unchanged below the stretch the outflow shares.
    junction = feeders[0][-1]
    assert np.array_equal(feeders[1][-1], junction)
    assert any(np.array_equal(point, junction) for point in course[1:-1])
    assert np.array_equal(course[-rc.SAMPLES_PER_CELL * 5:], before[-rc.SAMPLES_PER_CELL * 5:])


def _part_way_world():
    """A river east along row 4 from (4, 2) to (4, 17), fed by nothing, and
    a lake on rows 1-2, columns 8-9 whose water leaves by (3, 9) into the
    river's cell (4, 9), part-way along its one reach."""
    width, height = 20, 10
    land = np.ones((height, width), dtype=bool)
    lake = np.zeros((height, width), dtype=bool)
    lake[1:3, 8:10] = True
    receiver = np.full(width * height, -1, dtype=np.int64)
    river = _cells([(4, c) for c in range(2, 18)], width)
    for here, there in zip(river[:-1], river[1:]):
        receiver[here] = there
    reaches = [{"id": 0, "path": np.asarray(river), "upstream_reaches": [],
                "downstream_reach": -1, "stream_order": 2, "mean_discharge_m3s": 80.0,
                "length_km": 150.0, "morphology": "meandering",
                "path_drainage_km2": np.linspace(100.0, 400.0, len(river))}]
    drainage = np.zeros((height, width))
    drainage[lake] = 60.0
    drainage.reshape(-1)[river] = np.linspace(100.0, 400.0, len(river))
    return width, height, land, lake, receiver, reaches, drainage


def test_a_lake_draining_into_a_river_part_way_along_has_a_short_reach_of_its_own():
    # Its outflow met the river part-way along a reach, not at a junction:
    # no reach owned it and no map drew a line from the lake (Quick seed
    # 4242: 55 such lakes).
    width, height, land, lake, receiver, reaches, drainage = _part_way_world()
    rc.courses_for_reaches(reaches, width, height, land=land, water=lake, receiver=receiver)
    assert rc.lake_outflow_reaches(reaches, width, height, lake, receiver, land=land) == []
    river = np.array(reaches[0]["geometry_xy"])
    receiver[2 * width + 9] = 3 * width + 9
    receiver[3 * width + 9] = 4 * width + 9
    rc.courses_for_reaches(reaches, width, height, land=land, water=lake, receiver=receiver)
    # The river's own line does not move.
    assert np.array_equal(reaches[0]["geometry_xy"], river)
    made = rc.lake_outflow_reaches(reaches, width, height, lake, receiver, land=land,
                                   drainage=drainage)
    assert len(made) == 1
    stub = made[0]
    assert stub["id"] == 1 and stub["lake_outflow_into"] == 0
    assert stub["downstream_reach"] == -1 and stub["upstream_reaches"] == []
    assert stub["stream_order"] == 1 and stub["ends_in_sea"] is False
    assert stub["path"].tolist() == [2 * width + 9, 3 * width + 9, 4 * width + 9]
    line = stub["geometry_xy"]
    assert len(line) == 2 * rc.SAMPLES_PER_CELL + 1
    # From the lake's shore, outside it, on to the river's own point at
    # (4, 9), the eighth cell of its reach.
    assert _beside_lake(line[0], lake) < 0.01
    assert not lake[int(line[0][1]), int(line[0][0])]
    assert np.array_equal(line[-1], river[7 * rc.SAMPLES_PER_CELL])
    # As wide as the lake's share of the river's water there, and drawn
    # wherever the river is drawn at the join.
    share = 60.0 / drainage[4, 9]
    assert stub["mean_discharge_m3s"] == pytest.approx(80.0 * share)
    assert stub["path_drainage_km2"].tolist() == [drainage[4, 9]] * 3
    assert stub["morphology"] == "meandering"
    assert stub["length_km"] == pytest.approx(150.0 * 2 / 15)


def test_a_lake_draining_into_a_reach_start_or_off_the_map_has_no_outflow_reach():
    width, height, land, lake, receiver, reaches, drainage = _part_way_world()
    # Into the reach's first cell: that reach is drawn from the lake itself.
    receiver[2 * width + 9] = 3 * width + 9
    receiver[3 * width + 9] = 4 * width + 2
    rc.courses_for_reaches(reaches, width, height, land=land, water=lake, receiver=receiver)
    assert rc.lake_outflow_reaches(reaches, width, height, lake, receiver, land=land) == []
    # Further than an outflow is drawn from a lake: nothing joins.
    receiver[3 * width + 9] = 3 * width + 10
    assert rc.lake_outflow_reaches(reaches, width, height, lake, receiver, land=land) == []


def test_a_lake_outflow_meets_the_river_at_its_mouth_and_on_a_larger_sheet():
    width, height, land, lake, receiver, reaches, drainage = _part_way_world()
    land[:, 17:] = False
    receiver[2 * width + 9] = 3 * width + 9
    receiver[3 * width + 9] = 4 * width + 9
    rc.courses_for_reaches(reaches, width, height, land=land, water=lake, receiver=receiver,
                           scale=4.0)
    made = rc.lake_outflow_reaches(reaches, width, height, lake, receiver, land=land, scale=4.0)
    assert len(made) == 1
    line = made[0]["geometry_xy"]
    assert np.array_equal(line[-1], reaches[0]["geometry_xy"][7 * rc.SAMPLES_PER_CELL])
    assert _beside_lake(line[0] / 4.0, lake) < 0.01
    # One whose water reaches the river only on the sea cell it ends on.
    receiver[2 * width + 9] = -1
    lake[2, 16] = True
    receiver[2 * width + 16] = 3 * width + 16
    receiver[3 * width + 16] = 4 * width + 17
    made = rc.lake_outflow_reaches(reaches, width, height, lake, receiver, land=land, scale=4.0)
    assert len(made) == 1 and made[0]["ends_in_sea"] is True


def test_a_build_draws_its_lake_outflows_and_a_saved_world_keeps_its_own():
    from types import SimpleNamespace
    width, height, land, lake, receiver, reaches, drainage = _part_way_world()
    receiver[2 * width + 9] = 3 * width + 9
    receiver[3 * width + 9] = 4 * width + 9
    rc.courses_for_reaches(reaches, width, height, land=land, water=lake, receiver=receiver)
    hydro = SimpleNamespace(river_reaches=reaches, lake=lake, salt_pan=np.zeros_like(lake),
                            channel_downstream=receiver, land=land, drainage_km2=drainage)
    drawn = rc.with_lake_outflows(hydro)
    assert [row["id"] for row in drawn] == [0, 1]
    assert drawn[0] is reaches[0] and len(hydro.river_reaches) == 1
    # Reaches that already carry them (a saved world's) are drawn as they are.
    hydro.river_reaches = drawn
    assert rc.with_lake_outflows(hydro) == drawn


def test_a_lake_outflow_is_left_out_with_a_lake_the_drawing_hides():
    from world.river_display import through_hidden_lakes
    width, height, land, lake, receiver, reaches, drainage = _part_way_world()
    receiver[2 * width + 9] = 3 * width + 9
    receiver[3 * width + 9] = 4 * width + 9
    rc.courses_for_reaches(reaches, width, height, land=land, water=lake, receiver=receiver)
    rows = reaches + rc.lake_outflow_reaches(reaches, width, height, lake, receiver, land=land)

    def painted(mask):
        return lambda points: mask[np.clip(points[:, 1].astype(int), 0, height - 1),
                                   np.clip(points[:, 0].astype(int), 0, width - 1)]

    shown = through_hidden_lakes(rows, cell=1.0, shown_water=painted(lake), width=width)
    assert [row["id"] for row in shown] == [0, 1]
    hidden = through_hidden_lakes(rows, cell=1.0, shown_water=painted(np.zeros_like(lake)),
                                  width=width)
    assert [row["id"] for row in hidden] == [0]


def test_python_meander_room_stops_at_the_first_gap_across_batches(monkeypatch):
    # The normal can re-enter the plain. A later dry cell cannot make
    # the channel jump over the gap. Check the final short batch too.
    monkeypatch.setattr(rc.river_kernel, "room_within", lambda *args: None)
    points = np.tile([[0.5, 0.5], [1.5, 0.5], [2.5, 0.5]], (343, 1))
    normal = np.tile([1., 0.], (len(points), 1))
    room = rc._room_within(points, normal, np.ones(len(points)), [0, 2, 3],
                           4, 1, reach=2., step=.25)
    np.testing.assert_array_equal(room, np.tile([.25, 0., 2.], 343))


def test_cold_course_workers_keep_every_shared_cell_link_and_lake(monkeypatch):
    from world import upsample

    land, lake = _grid()
    terrain = np.random.default_rng(28).random(land.shape)
    rows = []
    for i in range(10):
        first = 40 * (i + 1) + 11
        rows.append(dict(id=i, path=np.arange(first, first + 4), upstream_reaches=[],
                         downstream_reach=-1))
    rows[0]["downstream_reach"] = 1
    rows[1]["upstream_reaches"] = [0]
    rows[1]["lake_outlet_reach"] = 2
    rows[3]["path"][0] = rows[2]["path"][-1]
    rows[8]["path"] += 5
    rows[9]["path"] += 14
    receiver = np.full(land.shape, -1)
    receiver[9, 19] = 9 * 40 + 20
    receiver[10, 23:25] = [10 * 40 + 24, 10 * 40 + 25]
    settings = dict(land=land, water=lake, lake=lake, elevation=terrain, receiver=receiver)
    expected = [row.copy() for row in rows]
    rc.courses_for_reaches(expected, 40, 20, **settings)
    batches = upsample._course_batches(rows, 2)
    assert len(batches) == 2
    assert any([r["id"] for r in batch][:4] == [0, 1, 2, 3] for batch in batches)
    monkeypatch.setattr(upsample, "_course_workers", lambda *_: 2)
    upsample._draw_saved_courses(rows, 40, 20, settings)
    for serial, parallel in zip(expected, rows):
        assert serial.keys() == parallel.keys()
        for key, value in serial.items():
            if isinstance(value, np.ndarray):
                assert value.tobytes() == parallel[key].tobytes()
            else:
                assert value == parallel[key]
