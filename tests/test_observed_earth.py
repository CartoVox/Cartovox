"""Read the geographic source through the same asset interface as a frozen desktop."""
import hashlib
import io
import json

import numpy as np
import pytest

from world import observed_earth as observed


def test_reader_refuses_changed_bytes_before_unpacking():
    out = io.BytesIO()
    np.savez(out, schema_version=[1], rivers=[[1, 0]])
    raw = out.getvalue()
    manifest = {"schema_version": 1, "bundle": {"name": observed.BUNDLE,
                "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}}
    files = {observed.MANIFEST: json.dumps(manifest).encode(), observed.BUNDLE: raw}
    with observed.open_bundle(files.__getitem__) as archive:
        assert archive["rivers"].tolist() == [[1, 0]]
    files[observed.BUNDLE] = raw[:-1] + bytes([raw[-1] ^ 1])
    with pytest.raises(ValueError, match="SHA-256"):
        observed.open_bundle(files.__getitem__)


def test_beck_source_codes_share_their_geographic_meaning():
    from world.koppen import KOPPEN_CLASSES
    codes = observed.koppen_classes(np.array([0, 1, 3, 4, 15, 29, 30]))
    assert codes[0] == -1
    assert [KOPPEN_CLASSES[i][0] for i in codes[1:]] == ["Af", "Aw", "BWh", "Cfb", "ET", "EF"]


def test_coastal_month_averages_only_valid_readings():
    packed = np.array([[750, 770], [-32768, -32768]], dtype=np.int16)
    sampled = observed.month_field(packed, (1, 1), -32768, .1, -73.)
    assert sampled.item() == pytest.approx(3.)
    assert np.isnan(observed.month_field(packed[1:], (1, 1), -32768, .1, -73.)).all()


def test_burn_cuts_a_channel_through_a_sill_and_holds_the_lake_level():
    from types import SimpleNamespace
    from world.sphere import Grid
    grid = Grid(20, 10, 6371.)
    ground = np.full((10, 20), 180., dtype=float)
    land = np.ones(ground.shape, bool)
    rivers = np.zeros_like(land)
    rivers[5, 3:11] = True
    ground[5, 3:11] = [82, 75, 66, 115, 43, 30, 15, 5]
    lakes = np.zeros(ground.shape, dtype=np.uint16)
    lakes[2:4, 13:16] = 1
    lakes[2:4, 16:18] = 2
    down = np.full(ground.shape, -1, dtype=int)
    down[5, 3:10] = 5 * grid.w + np.arange(4, 11)
    vertices = np.array([[grid.lon_deg[c], grid.lat_deg[5]] for c in (3, 10)]) * 1000
    data = SimpleNamespace(vertices=vertices, offsets=[0, 2], line_names=[1], lakes=lakes, levels={"1": 150, "2": 125})
    bed, _, fills = observed.burn_water(grid, ground, land, data, 12.)
    assert (np.diff(bed[5, 3:11]) < 0).all()
    assert bed[5, 6] < ground[5, 6]
    assert (bed[lakes == 1] <= 138.).all()
    assert sorted(fill["level_m"] for fill in fills) == [125., 150.]
    assert not np.shares_memory(bed, ground)


def test_reversed_vector_routes_to_the_coast_across_the_date_line():
    pts = np.array([[150, 4], [178, 4], [-178, 4], [-151, 4]]) * 1000
    land = np.ones((18, 36), bool)
    land[8, 2] = False
    down, ids = observed.directed_channels(pts[::-1], [0, 4], [2], land.shape, land.astype(float), land)
    row = 8
    assert ids[row, 35] == ids[row, 0] == 2
    assert down[row, 35] == row * 36
    assert down[row, 0] == row * 36 + 1


def test_seasons_close_to_observed_annual_rain_and_report_unknown_origin():
    from types import SimpleNamespace
    t = np.arange(12, dtype=np.float32).reshape(12, 1, 1) * 2
    rain = (t + .3).astype(np.float32)
    z = np.zeros((1, 1))
    model = SimpleNamespace(land=np.ones(z.shape, bool), seasons={
        s: dict(temperature=z.copy(), precip_mm=z.copy(), precip_raw=z.copy())
        for s in observed.SEASON_MONTHS}, season_weights=np.array([.24, .25, .26, .25]),
        temp_annual=z, temp_warmest=z, temp_coldest=z, precip_annual=z, precip_scale=2.,
        precip_ocean_source_mm=z.copy(), precip_recycled_source_mm=z.copy(),
        precip_unresolved_source_mm=z.copy(), moisture_unresolved_fraction=z.copy(),
        moisture_provenance={}, _area_total=np.sum,
        cfg=SimpleNamespace(atmospheric_greenhouse_c=0.0))
    data = observed.Observations(t, rain, z, z, z, z, z, z, None, z, {})
    data.apply_climate(model)
    assert model.seasons["midsummer"]["temperature"].item() > model.seasons["midwinter"]["temperature"].item()
    annual = sum(season["precip_mm"] * weight for season, weight in zip(
        model.seasons.values(), model.season_weights))
    np.testing.assert_allclose(annual, model.precip_annual, atol=1e-12, rtol=0)
    np.testing.assert_equal(model.precip_unresolved_source_mm, model.precip_annual)

def test_land_ice_follows_the_surveyed_snow_and_ice():
    # The simulated summers left a coastal ring of a polar cap bare; the
    # survey's permanent snow and ice (IGBP 15) covers it, as the biome map
    # draws it, so the sheet and its height reach the coast.
    from types import SimpleNamespace
    from world.config import CONFIG
    from world.ice_sheets import ice_sheet_thickness
    from world.sphere import Grid
    grid = Grid(360, 180, 6371.0)
    shape = (grid.h, grid.w)
    land = np.zeros(shape, bool)
    land[:12] = True
    elevation = np.where(land, 300.0, -3000.0)
    simulated = np.zeros(shape)
    simulated[:6] = 1.0
    z = np.zeros(shape)
    model = SimpleNamespace(
        g=grid, cfg=CONFIG, land=land, elev=elevation,
        elev_km=np.maximum(elevation, 0.) / 1000., ice_fraction=simulated.copy(),
        seasons={s: dict(temperature=z.copy(), precip_mm=z.copy(), precip_raw=z.copy())
                 for s in observed.SEASON_MONTHS}, season_weights=np.array([.25] * 4),
        temp_annual=z, temp_warmest=z, temp_coldest=z, precip_annual=z, precip_scale=1.,
        precip_ocean_source_mm=z.copy(), precip_recycled_source_mm=z.copy(),
        precip_unresolved_source_mm=z.copy(), moisture_unresolved_fraction=z.copy(),
        moisture_provenance={}, _area_total=np.sum)
    model.ice_thickness_m = ice_sheet_thickness(grid, CONFIG, elevation, simulated, land)
    cover = np.where(land, observed.IGBP_SNOW_AND_ICE, 0).astype(np.uint8)
    months = np.full((12,) + shape, -20., np.float32)
    data = observed.Observations(months, np.ones_like(months), z, cover, z, z, z, z, None, z, {})
    data.apply_climate(model)
    assert np.array_equal(model.ice_fraction, land.astype(float))
    ring = (slice(6, 12), slice(None))
    assert not ice_sheet_thickness(grid, CONFIG, elevation, simulated, land)[ring].any()
    assert (model.ice_thickness_m[8] > 0).all()
    assert np.allclose(model.surface_km - model.elev_km, model.ice_thickness_m / 1000.)


def test_original_raster_bundle_routes_a_one_cell_channel_on_quick_grid():
    source = np.zeros((8, 16), dtype=np.uint16)
    source[2, 3:14] = 7
    land = np.ones((4, 8), bool)
    land[1, 7] = False
    bed = np.broadcast_to(np.arange(8)[::-1], land.shape)
    down, names = observed.raster_channels(source, bed, land)
    assert (names[1, 1:7] == 7).all()
    assert down[1, 1:6].tolist() == list(range(10, 15))

def test_weather_year_uses_the_monthly_monsoon_on_source_covered_land():
    from types import SimpleNamespace
    from world.weather_year import blended_field
    fields = {"precip_raw": np.full((1, 2), 2., np.float32)}
    months = np.zeros((12, 1, 2), np.float32)
    months[6] = 50
    year = SimpleNamespace(seasons=["midwinter", "spring", "midsummer", "autumn"],
                           frames=dict.fromkeys(observed.SEASON_MONTHS, fields),
                           observed_months={"precip_raw": months}, land=np.array([[True, False]]),
                           orbit={"orbital_eccentricity": 0., "periapsis_phase_deg": 0.},
                           rain_mm_day=2.)
    # Under a circular orbit the spring equinox is March 20. Sample mid-July.
    july = ((observed.DAYS[:6].sum() + observed.DAYS[6] / 2 - observed.DAYS[:2].sum() - 19)
            / observed.DAYS.sum() + .25)
    np.testing.assert_allclose(blended_field(year, "precip_raw", july), [[25, 2]], atol=1e-5)
    from world.weather_route import _blend_at
    assert _blend_at(year, "precip_raw", july, 0, 0) == pytest.approx(25.)
    assert _blend_at(year, "precip_raw", july, 0, 1) == 2.

def test_observed_build_times_are_distinct_from_simulated_earth():
    from types import SimpleNamespace
    from world.build_history import workload
    assert workload(SimpleNamespace(real_earth="observed"))["source_kind"] == "observed_earth"
    assert workload(SimpleNamespace(real_earth="named"))["source_kind"] == "real_earth"


def test_quick_classes_use_the_whole_cell_and_weight_equal_pixel_counts_by_latitude():
    source = np.array([[1, 1, 5, 5],
                       [1, 4, 2, 2],
                       [3, 3, 8, 8],
                       [3, 4, 1, 1]], np.uint8)
    # At equal longitude width the pixels nearer the equator have more area.
    assert observed.area_classes(source, (2, 2), 0).tolist() == [[1, 2], [3, 8]]
    np.testing.assert_array_equal(observed.area_classes(source, source.shape, 0), source)


def test_installed_pack_opens_verified_earth_without_a_loose_asset(tmp_path):
    from desktop.build.web_pack import build_pack, packed_names
    from world.web_assets import WebAssets
    from pathlib import Path
    import shutil
    web = Path(__file__).resolve().parents[1]/"web"
    names = packed_names(web)
    for filename in (observed.BUNDLE, observed.MANIFEST):
        relative = 'assets/reference/'+filename
        assert relative in names
        target = tmp_path/'source'/relative
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(web/relative,target)
    pack = tmp_path/'web.pack'
    build_pack(tmp_path/'source',pack)
    shipped = WebAssets(str(tmp_path/'no-loose-assets'),str(pack))
    with observed.open_bundle(lambda name: shipped.read('assets/reference/'+name)[0]) as data:
        assert data['sword_flow'].shape == (720,1440)
        assert data['quick_sword_flow'].shape == (360,720)
        assert .05 < (data['sword_flow']>=0).sum()/data['sword_flow'].size < .4
        assert np.all(data['lake_sixteenths'] <= 16)


def test_surveyed_channel_crosses_a_lake_and_resists_neighbour_capture():
    from world.sphere import Grid
    from world.observed_water import receivers
    from world.surface_flow import forest_layers, forest_accumulate
    g = Grid(16,8,6371.)
    land = np.ones((8,16),bool)
    land[:,12:] = False
    ground = np.where(land,80.,-1.)
    ground[3,4:12] = [81,74,35,30,30,30,70,8]
    ground[4,4:12] = 1.
    lakes = np.zeros(land.shape,int)
    lakes[2:4,7:10] = 1
    down = np.full(land.shape,-1,int)
    line = np.zeros_like(land)
    line[3,4:12] = True
    down[3,4:12] = np.arange(3*16+5,3*16+13)
    route = receivers(g,ground,land,down,line,lakes)
    path=[3*16+4]
    while route[path[-1]]>=0:
        path.append(route[path[-1]])
    assert path == list(range(3*16+4,3*16+13))
    assert len(np.concatenate(forest_layers(route))) == land.size
    sources = np.zeros(land.size)
    sources[path[0]]=120
    np.testing.assert_equal(forest_accumulate(route,sources)[path],120)



def test_flux_audit_detects_changed_discharge_on_a_surveyed_world():
    from world.observed_water_validation import check
    from world.sphere import Grid
    g = Grid(8,4,6371.)
    shape = (4,8)
    fields = {'channel_receiver':np.full(shape,-1,int), 'hydrology_runoff_source':np.ones(shape,bool),
              'lake_id':np.full(shape,-1,int), 'runoff_annual_mm':np.ones(shape)}
    fields['discharge_annual_m3s'] = g.cell_area_km2*1000.
    model = {'seconds_per_year':1.,'season_weights':[1.],'solved_basins':0}
    graph = {'season_names':['annual'],'lakes':[]}
    assert check(fields,graph,model,6371.).status == 'pass'
    fields['discharge_annual_m3s'][0,1] *= 2
    assert check(fields,graph,model,6371.).status == 'error'


def test_mapped_distributary_rejects_upstream_recapture_and_divides_by_width():
    from world.observed_distributaries import select
    down=np.array([[1,2,3,-1,5,-1]])
    land=np.ones_like(down,bool)
    mapped=land.copy()
    edges=np.array([[1,2,50,90],[1,4,20,30],[2,1,80,100]])
    s,t,f=select(down,mapped,land,~land,edges)
    np.testing.assert_array_equal(s,[1])
    np.testing.assert_array_equal(t,[4])
    np.testing.assert_allclose(f,[.25])


def test_tidal_boundary_skips_an_isolated_bank_crossing():
    from world.observed_distributaries import marine_crossings
    # Four downstream samples span one degree on the shipping Full grid.
    h,w=720,10
    d=np.full((h,w),-1)
    d[0,:8]=np.arange(1,9)
    sea=np.zeros_like(d,bool)
    sea[0,[2,5,6,7,8]]=True
    estuary=marine_crossings(sea,d)
    assert not estuary[0,2]
    assert estuary[0,5:9].all()


def test_label_uses_the_component_when_its_centroid_falls_offshore():
    from world.observed_names import polygon_names
    m=np.array([[1,1,0],[0,0,0],[0,2,2]],np.uint16)
    cells=np.array([[0,0],[0,1],[2,1],[2,2]])
    assert polygon_names(m,['','Alpha','Beta'],cells,np.array([[1],[1],[2]]))=='Beta'
    assert polygon_names(m,['','Alpha','Beta'],cells,np.array([[1],[1],[2]]),True)=='Beta / Alpha'


def test_outlet_name_survives_a_neighbouring_tributary_in_the_same_cell():
    from world.observed_names import outlet_name
    path=np.arange(9)
    ne=np.array([1,1,1,1,2,2,3,3,0])
    survey=np.array([1,1,1,1,2,2,2,2,2])
    assert outlet_name(path,ne,['','Xingu','Amazon','Jari'],survey,['','Rio Xingu','Amazon river'])=='Amazon'


def test_inspector_distinguishes_two_points_in_a_single_lakeshore_cell():
    from world.cell_inspector import _cell
    from types import SimpleNamespace
    class Archive(dict):
        @property
        def files(self):
            return list(self)
    a=Archive(bits=np.zeros((4,2,4),np.uint64))
    a['bits'][3,1,2]=np.uint64(1)<<np.uint64(63)
    assert _cell(a,'bits',1,2,(2,4),subcell=(15,15))
    assert not _cell(a,'bits',1,2,(2,4),subcell=(15,14))


def test_marine_atlas_keeps_both_real_names_and_places_each_on_its_water(monkeypatch):
    from world import observed_names
    from world.sphere import Grid
    grid = Grid(20, 10, 6371.)
    waters = np.zeros((10, 20), np.uint16)
    waters[2:4, :4] = 1
    waters[2:4, -2:] = 1
    waters[4:6, 5:7] = 2
    land = np.zeros_like(waters, bool)
    land[:, 1] = True
    monkeypatch.setattr(observed_names, "_cell_catalogue", lambda shape: (
        {"waters": ["", "Example Strait", "Example Bay"]}, {"waters": waters}))
    sites = observed_names.marine_sites(grid, land)
    assert [(s["source_name"], s["kind"]) for s in sites] == [
        ("Example Strait", "strait"), ("Example Bay", "bay")]
    for i, s in enumerate(sites, 1):
        assert waters[s["row"], s["col"]] == i and not land[s["row"], s["col"]]
        assert s["area_km2"] > 0 and s["length_km"] > 0


def test_two_surveyed_distributaries_rejoin_without_inventing_a_cross_channel():
    from types import SimpleNamespace
    from world.hydrology import Hydrology
    reaches = [dict(id=i, start=p[0], end=p[-1], path=np.array(p), upstream_reaches=[],
                    downstream_reach=-1) for i,p in enumerate(([10,20], [12,22], [11,21]))]
    arms = [dict(cells=[source,11], share=.5, delta=i) for i,source in enumerate((10,12))]
    Hydrology._mark_distributaries(SimpleNamespace(observations=True, delta_routing={"arms":arms}), reaches)
    assert [list(r["path"]) for r in reaches] == [[10,20],[12,22],[11,21],[10,11],[12,11]]
    assert reaches[2]["upstream_reaches"] == [3,4]
    assert [r["downstream_reach"] for r in reaches[3:]] == [2,2]


def test_vector_reach_names_use_the_tributary_at_its_surveyed_path(monkeypatch):
    from world import observed_names
    names = {"rivers": ["", "Trunk", "Creek"]}
    natural = np.array([[1,1,1,2,2,2,0,0,0]])
    monkeypatch.setattr(observed_names, "_cell_catalogue", lambda shape: (names, {}, None, [], {}))
    name = observed_names.reach_labeler(natural)
    assert name([3,4,5]) == "Creek"
    assert name([0,1]) == "Trunk"
    assert name([5,6,7]) == ""


def test_zoomed_lake_shore_uses_surveyed_subcell_positions_across_the_map_seam():
    bits = np.zeros((4,1,2),np.uint64)
    bits[2,0,0] = np.uint64(1 << 15)
    x = np.array([-.5 + 15.5/16, -.5 + 14.5/16, 1.5 + 15.5/16])
    y = np.full(x.shape, -.5 + 8.5/16)
    assert observed.sample_shoreline(bits,x,y).tolist() == [True,False,True]


def test_real_earth_has_no_real_cities():
    # ZM1c: urban cover (IGBP 13) was saved as Built ground, an author's
    # paving; it takes the natural cover round it, from the edge inward.
    import numpy as np
    from world.observed_earth import IGBP_URBAN, natural_cover
    cover = np.full((7, 9), 5, dtype=np.uint8)          # mixed forest
    cover[:, 6:] = 10                                    # grassland east
    cover[2:5, 2:5] = IGBP_URBAN                         # a 3 x 3 city
    cover[3, 6] = IGBP_URBAN                             # a town on the line
    cover[0, 0] = 255                                    # sea or no data
    ground = (cover > 0) & (cover < 17)
    out = natural_cover(cover, ground)
    assert not np.any(out == IGBP_URBAN)
    assert np.all(out[2:5, 2:5] == 5)                    # the forest round it
    assert out[3, 6] == 10                               # five grass, three forest
    assert out[0, 0] == 255
    unchanged = cover != IGBP_URBAN
    assert np.array_equal(out[unchanged], cover[unchanged])
    np.testing.assert_array_equal(out, natural_cover(cover, ground))
    # A city with no natural ground beside it is open grassland.
    alone = np.full((3, 3), 255, dtype=np.uint8)
    alone[1, 1] = IGBP_URBAN
    assert natural_cover(alone, alone == IGBP_URBAN)[1, 1] == 10


def test_the_bundled_cover_holds_no_city():
    from world.observed_earth import IGBP_URBAN, Observations
    for shape in ((360, 720), (720, 1440)):
        assert not (Observations.load(shape).cover == IGBP_URBAN).any()


@pytest.mark.parametrize("width", [720, 1440], ids=["quick", "full"])
def test_observed_water_preserves_seas_lakes_and_dry_depressions(tmp_path, width):
    from dataclasses import replace
    from world.config import CONFIG
    from world.import_outcomes import config_fields
    from world.map_catalog import relief_scale_for
    from world.real_earth import foundation
    from world.sphere import Grid
    from world.terrain_import import import_heightfield

    source = foundation(True, "observed")
    (tmp_path / source["filename"]).write_bytes(source["bytes"])
    cfg = replace(CONFIG, width=width, height=width // 2, real_earth="observed",
                  out_dir=str(tmp_path), terrain_heightmap_path=source["filename"],
                  **config_fields(source["preparation"]["report"]))
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    imported = import_heightfield(cfg, grid)
    survey = observed.Observations.load(imported.land.shape)
    ground, land, _ = observed.burn_water(grid, imported.elevation, imported.land, survey,
                                           cfg.lake_min_depth_m + 5)

    def at(lat, lon):
        return int((90 - lat) * width / 360), int((lon + 180) * width / 360)

    seas = [at(43, 34), at(34, 18)]  # Black Sea and Mediterranean
    for sea in seas:
        assert not land[sea] and ground[sea] < -1000
    caspian = at(42, 51)
    assert land[caspian] and survey.lakes[caspian] != 0
    assert ground[caspian] < survey.water_surface(ground, land)[caspian] < 0
    dry = [at(29.6, 27.4)]  # Qattara
    if width == 1440:  # The finer grid resolves the dry shore north of the Dead Sea.
        dry.append(at(31.875, 35.625))
    for cell in dry:
        assert land[cell] and ground[cell] < 0 and survey.lakes[cell] == 0

    # The erosion routes on this ground: low land open to the sea would stop
    # the build (every Quick Observed Earth did, 22 Dec 2026).
    from world.surface_water_boundary import surface_heads
    surface_heads(grid, survey.water_surface(ground, land), land)

    def key(cells):
        index = tuple(zip(*cells))
        scale = relief_scale_for(ground[index], land[index], "natural")
        return [entry["label"] for entry in scale.get("swatches", [])]

    assert "Land below sea level" not in key(seas)
    assert "Land below sea level" in key(seas + dry)
