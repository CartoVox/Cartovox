"""Benchmark whole watercourses and their outlets on the exported receiver graph."""
import numpy as np

from tools import measure_observed_earth as measure


def test_river_requires_one_connected_course_reaching_the_real_mouth(monkeypatch):
    shape = (20, 40)
    row, columns = 8, np.arange(4, 35)
    lon = -180 + (columns + .5) * 360 / shape[1]
    lat = 90 - (row + .5) * 180 / shape[0]
    points = np.column_stack((lon, np.full_like(lon, lat)))
    parts = [("Survey river", points, measure.distances(points))]
    monkeypatch.setattr(measure, "named_rivers", lambda raw: [(parts, [points[-1]])])
    water = np.zeros(shape, bool)
    water[row, columns] = True
    down = np.full(shape, -1, dtype=np.int32)
    down[row, columns[:-1]] = row * shape[1] + columns[1:]
    saved = {"land": np.ones(shape, bool), "lake": np.zeros(shape, bool),
             "is_river": water, "channel_receiver": down}
    assert measure.river_scores(None, saved)[0][2] > 99
    # All the same river pixels are visible, but the upstream reach now
    # discharges to a sink well short of the recorded mouth.
    down[row, 24] = -1
    assert measure.river_scores(None, saved)[0][2] < 40


def test_reference_closes_at_the_surveyed_outlet(tmp_path):
    path = tmp_path / "tiny.npz"
    outlets = np.array([(72, 98.)], dtype=[("reach", "i4"), ("discharge", "f8")])
    np.savez(path, outlets=outlets, vertices=[[1., 3.], [2., 2.], [2., 2.], [4., 1.]],
             offsets=[0, 2, 4], reach=[71, 72], basin=[72, 72])
    ((parts, mouth),) = list(measure.atlas_rivers(path))
    assert len(parts) == 2
    np.testing.assert_array_equal(mouth, [[4., 1.]])

def test_climate_reference_interpolates_source_corners_and_excludes_incomplete_years(monkeypatch):
    from tools import measure_earth_normals as normals
    rows, cols = np.array([40, 41]), np.array([1, 2])
    rr = np.floor((81.5165277777 - (90 - (rows + .5) * .25)) / .2).astype(int)
    cc = np.floor((-180 + (cols + .5) * .25 + 179.9834722222) / .2).astype(int)
    plane = np.full((12, rr.max() + 2, cc.max() + 2), 10000, dtype=np.int32)
    def annual(raw, variable, year):
        out = plane.copy()
        if year == 2001:
            out[3, rr[0], cc[0]] = -32768
        return out
    monkeypatch.setattr(normals.cutter, "annual_samples", annual)
    checked = normals.source_normals(None, "tmin", rows, cols)
    assert np.isnan(checked[3, 0])
    assert checked[3, 1] == 1
    np.testing.assert_allclose(checked[[0, 11]], 1)


def test_lake_area_measure_counts_dry_shores_and_excludes_islands():
    from tools.measure_earth_lakes import polygon_coverage
    lake = np.ones((18, 36), bool)
    land_island = np.array([[-20., -20.], [20, -20], [20, 20], [-20, 20], [-20, -20]])
    shoreline = land_island * 2
    lake[7:11, 16:20] = False
    without_island = polygon_coverage(lake, [shoreline])
    with_island = polygon_coverage(lake, [shoreline, land_island])
    assert .65 < without_island < .8
    assert .95 < with_island <= 1.


def test_a_main_stem_passing_the_reference_mouth_cannot_discharge_elsewhere(monkeypatch):
    shape = (20, 40)
    row, cols = 10, np.arange(2, 33)
    coords = np.column_stack((-180 + (cols + .5) * 360 / shape[1],
                              np.full(cols.shape, 90 - (row + .5) * 180 / shape[0])))
    parts = [("Trunk", coords[:22], measure.distances(coords[:22]))]
    monkeypatch.setattr(measure, "atlas_rivers", lambda path: [(parts, [coords[21]])])
    wet = np.zeros(shape, bool)
    wet[row, cols] = True
    down = np.full(shape, -1, dtype=np.int32)
    down[row, cols[:-1]] = row * shape[1] + cols[1:]
    saved = {"land": np.ones(shape, bool), "lake": np.zeros(shape, bool),
             "is_river": wet, "channel_receiver": down}
    assert measure.river_scores(None, saved, "atlas")[0][2] == 0


def test_two_tributaries_at_one_outlet_cannot_be_combined_into_a_main_stem(monkeypatch):
    shape = (30, 70)
    wet = np.zeros(shape, bool)
    down = np.full(shape, -1, np.int32)
    # The western tributary turns away halfway. The eastern one only
    # begins there. They rejoin at their common mouth in the east.
    west = [(10, c) for c in range(8, 29)] + [(r, 28) for r in range(11, 17)]
    west += [(16, c) for c in range(29, 52)] + [(r, 51) for r in range(15, 9, -1)]
    east = [(10, c) for c in range(29, 52)]
    for chain in (west, east):
        for a, b in zip(chain, chain[1:]):
            wet[a] = True
            down[a] = np.ravel_multi_index(b, shape)
        wet[chain[-1]] = True
    cols = np.arange(8, 52)
    points = np.column_stack((-180 + (cols + .5) * 360 / shape[1],
                              np.full(cols.shape, 90 - 10.5 * 180 / shape[0])))
    parts = [("River", points, measure.distances(points))]
    monkeypatch.setattr(measure, "atlas_rivers", lambda path: [(parts, [points[-1]])])
    saved = {"land": np.ones(shape, bool), "lake": np.zeros(shape, bool),
             "is_river": wet, "channel_receiver": down}
    assert 40 < measure.river_scores(None, saved, "atlas")[0][2] < 70


def test_lake_match_counts_excess_water_outside_the_reference_shoreline():
    from tools.measure_earth_lakes import lake_areas, overlap
    ids = np.full((18, 36), -1, dtype=int)
    ids[7:11, 15:23] = 5
    shoreline = np.array([[-30., -20.], [10., -20.], [10., 20.], [-30., 20.], [-30., -20.]])
    coverage, iou = overlap(ids >= 0, ids, lake_areas(ids), [shoreline])
    assert coverage == 1.
    assert .49 < iou < .51


def test_raw_class_reference_splits_the_source_pixels_crossing_a_model_cell_edge():
    from tools.measure_earth_cover import majority_at
    source = np.array([[1, 2, 3, 3, 2, 1]], np.uint8)
    # A target cell is 1.5 source pixels wide. Its central source pixel
    # outweighs its half neighbour on each of the two outer cells.
    got = majority_at(source, (1, 4), np.zeros(4, int), np.arange(4))
    assert got.tolist() == [1, 3, 3, 1]


def test_fork_cannot_combine_coverage_from_two_disjoint_arms():
    wet = np.ones((10,22),bool)
    down = np.full(wet.size,-1,int)
    def index(y,x):
        return 22*y+x
    branch=index(5,2)
    for y in (2,8):
        steps=[index(i,2) for i in (range(5,1,-1) if y==2 else range(5,9))]
        steps += [index(y,x) for x in range(3,19)]
        steps += [index(i,18) for i in (range(3,6) if y==2 else range(7,4,-1))]
        down[steps[:-1]]=steps[1:]
    weights=np.zeros(wet.shape)
    weights[[2,8],5:16]=1
    mouth=np.zeros_like(wet)
    mouth[5,18]=True
    assert measure.longest_course(weights.ravel(),wet,mouth,down,{branch:(index(4,2),)})==11


def test_failed_river_diagnosis_reports_distance_to_its_actual_outlet(monkeypatch):
    shape=(10,20)
    wet=np.zeros(shape,bool)
    wet[4,2:16]=True
    down=np.full(shape,-1,int)
    down[4,2:15]=4*20+np.arange(3,16)
    points=np.array([[-180+(c+.5)*18,9.] for c in range(2,11)])
    parts=[('Reference',points,measure.distances(points))]
    monkeypatch.setattr(measure,'atlas_rivers',lambda _:[(parts,[points[-1]])])
    notes={}
    got=measure.river_scores(None,dict(land=np.ones(shape,bool),lake=wet&False,is_river=wet,
                                      channel_receiver=down),'atlas',diagnostics=notes)
    assert got[0][2]==0
    assert notes['Reference']['nearest_qualifying_outlet_cells']==5
    assert notes['Reference']['unconstrained_percent']>99


def test_equal_water_areas_on_opposite_banks_have_zero_spatial_overlap():
    from tools.measure_earth_lakes import subcell_areas, subcell_overlap
    ids=np.zeros((18,36),int)
    ids[8,18]=1
    bits=np.zeros((4,18,36),np.uint64)
    western_half=sum(0xff << (16*i) for i in range(4))
    bits[:,8,18]=western_half
    shore=np.array([[5.5,.2],[9.8,.2],[9.8,9.8],[5.5,9.8],[5.5,.2]])
    assert subcell_overlap(ids,bits,subcell_areas(ids,bits),[shore])==0
    bits[:,8,18]=np.uint64(western_half)<<np.uint64(8)
    assert subcell_overlap(ids,bits,subcell_areas(ids,bits),[shore])>.8


def test_repeatable_build_uses_observed_studio_settings_and_preserves_existing_world(tmp_path, monkeypatch):
    import json
    import generate
    import pytest
    from tools.build_observed_earth import build

    monkeypatch.setattr(generate, "build_world", lambda config: config)
    out = tmp_path / "independent"
    cfg = build(out, "full", 314)
    assert (cfg.width, cfg.height, cfg.seed, cfg.real_earth) == (1440, 720, 314, "observed")
    assert not cfg.fantasy_enabled and cfg.lake_display_profile == "scientific"
    recipe = json.loads((out / "terrain_import_recipe.json").read_text())
    assert recipe["real_earth"] == "observed" and (out / cfg.terrain_heightmap_path).is_file()
    with pytest.raises(FileExistsError):
        build(out, "quick", 42)
