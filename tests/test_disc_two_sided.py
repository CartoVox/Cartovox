"""Two-sided disc worlds (docs/design/disc-worlds.md §6, world/disc_faces.py):
the back laid flat behind the front and lined up through the disc, the light
on each face under a coin-flip and a sun circling the rim, the unaware flag
dividing the faces' peoples, and each face exported on its own."""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pytest

from world import disc_faces as df
from world import disc_shape as ds
from world import disc_worlds as dw
from world import region_maps as rm
from world.config import CONFIG

TWO = dataclasses.replace(CONFIG, world_shape="disc", disc_rim_deg=70.0, disc_faces=2)


# ---------------------------------------------------------------------------
# The faces' geometry
# ---------------------------------------------------------------------------

def test_a_two_sided_disc_s_back_is_its_south_cap_turned_to_line_up_through_the_disc():
    disc = dw.clean_disc({"size": "2000km", "faces": "two"})
    front = rm.region_shape(rm.clean_extent(dw.extent(disc)), disc["globe_radius_km"])
    back = rm.region_shape(rm.clean_extent(dw.extent(disc, "back")), disc["globe_radius_km"])
    assert (front.lat0, front.lon0) == (90.0, 0.0)
    assert (back.lat0, back.lon0) == (-90.0, 180.0)
    assert front.side_km == pytest.approx(back.side_km)
    # A place round the rim lies, on the back's own plane, at the point
    # behind its place on the front: the disc turned over about its
    # up-down line.
    rim_lat = 90.0 - disc["rim_deg"]
    for lon in (-150.0, -90.0, 0.0, 45.0, 90.0, 170.0):
        fx, fy = dw.plane_km(disc, rim_lat, lon)
        bx, by = dw.plane_km(disc, -rim_lat, lon)
        assert (float(bx), float(by)) == pytest.approx(tuple(map(float, df.behind(fx, fy))), abs=1e-6)
        assert math.hypot(float(fx), float(fy)) == pytest.approx(disc["rim_km"], rel=1e-6)
    # The hubs are behind each other.
    assert np.hypot(*dw.plane_km(disc, -90.0, 0.0)) == pytest.approx(0.0, abs=1e-6)
    assert dw.hub_of(disc, -60.0, 10.0)["face"] == "back"
    assert dw.hub_of(disc, 60.0, 10.0)["face"] == "front"


def test_a_one_sided_disc_and_its_region_are_as_they_were():
    disc = dw.clean_disc({"size": "2000km"})
    assert "faces" not in disc and "light" not in disc
    extent = rm.clean_extent(dw.extent(disc))
    assert "face" not in extent
    # A south cap a globe's author draws keeps the frame it always had.
    cap = rm.clean_extent({"kind": "rectangle", "west": -180, "east": -180, "south": -90,
                           "north": -60})
    assert "face" not in cap
    assert rm.region_shape(cap, 6371.0).lon0 == 0.0
    # Its globe's settings and where a place lies are a one-faced disc's.
    host = dw.host_overrides(disc)
    assert "disc_faces" not in host and "continent_contact" not in host
    assert "face" not in dw.hub_of(disc, 60.0, 10.0)
    one = dataclasses.replace(TWO, disc_faces=1)
    lat = np.linspace(-89.0, 89.0, 13)
    assert np.array_equal(ds.climate_lat_deg(lat, one), lat)
    assert ds.cap_share(TWO) == pytest.approx(2.0 * ds.cap_share(one))


def test_the_land_and_rim_sea_stand_round_both_poles():
    v = np.array([[0.0, 0.0, 1.0], [0.0, 0.0, -1.0], [1.0, 0.0, 0.0], [0.0, 1.0, -0.4]])
    squeezed = ds.squeeze(v, TWO)
    inner = math.cos(math.radians(70.0 * ds.NUCLEUS_SHARE))
    # Each half of the sphere goes to its own face's cap.
    assert squeezed[0, 2] == pytest.approx(1.0) and squeezed[1, 2] == pytest.approx(-1.0)
    assert np.all(np.abs(squeezed[:, 2]) >= inner - 1e-9)
    assert squeezed[3, 2] < 0.0
    lat = np.deg2rad(np.array([[80.0], [30.0], [0.0], [-30.0], [-80.0]]))
    cells = ds.disc_cells(lat, TWO)[:, 0]
    assert cells.tolist() == [True, True, False, True, True]
    held = ds.hold_rim_sea(np.full((5, 1), 500.0), 0.0, lat, TWO)[:, 0]
    # The Edge between the rims is sea, the hubs untouched.
    assert held[2] < 0.0 and held[0] == 500.0 and held[4] == 500.0


def test_the_hub_is_smoothed_round_the_south_pole_too():
    height, width = 36, 72
    values = np.random.default_rng(1).normal(size=(height, width))
    sigma = ds._ring_sigma(height, width, ds.POLE_SIGMA_ROWS)
    north = ds._round_rings(values, sigma)
    both = ds._round_rings(values, sigma, south=True)
    assert np.array_equal(north[height // 2:], values[height // 2:])
    assert np.array_equal(both[:height // 2], north[:height // 2])
    # The ring at the south pole is one value round, as the north's is.
    assert np.ptp(both[-1]) < 1e-6 and np.ptp(north[0]) < 1e-6


# ---------------------------------------------------------------------------
# The light on each face
# ---------------------------------------------------------------------------

def test_a_coin_flip_lights_one_face_while_the_other_has_night():
    hours = np.arange(0.0, 360.0, 1.0)
    front = df.flip_flux("front", 0.0, 0.0, hours)
    back = df.flip_flux("back", 0.0, 0.0, hours)
    # Lambert's cosine law, and no light through the disc.
    assert front[0] == pytest.approx(1.0) and back[0] == 0.0
    assert back[180] == pytest.approx(1.0) and front[180] == 0.0
    assert not np.any((front > 1e-12) & (back > 1e-12))
    assert df.lit("front", "flip", 40.0, 0.0) and not df.lit("back", "flip", 40.0, 0.0)
    assert df.lit("back", "flip", 40.0, 180.0) and not df.lit("front", "flip", 40.0, 180.0)
    # Each face's day is a globe's at the lean: the front's at +lean, the
    # back's at -lean, so in the front's summer the front has more light.
    lean = 40.0
    lat = math.radians(lean)
    decl = math.radians(20.0)
    globe = np.maximum(math.sin(lat) * math.sin(decl)
                       + math.cos(lat) * math.cos(decl) * np.cos(np.radians(hours)), 0.0)
    assert np.allclose(df.flip_flux("front", lean, 20.0, hours), globe)
    summer_front = df.flip_flux("front", lean, 20.0, hours).mean()
    summer_back = df.flip_flux("back", lean, 20.0, hours).mean()
    assert summer_front > summer_back
    assert df.flip_flux("back", lean, -20.0, hours).mean() == pytest.approx(summer_front)


def test_a_sun_circling_the_rim_lights_both_faces_in_turn_warmest_at_the_rim():
    turns = np.linspace(0.0, 2.0 * math.pi, 73)
    front = df.edge_flux("front", 0.5, 0.0, turns)
    back = df.edge_flux("back", 0.5, 0.0, turns)
    assert front.max() > 0.0 and back.max() > 0.0
    assert not np.any((front > 0.0) & (back > 0.0))
    assert df.lit("front", "edge", 0.0, 0.0) and not df.lit("back", "edge", 0.0, 0.0)
    assert df.lit("back", "edge", 0.0, 180.0)
    radii, flux = df.edge_profile()
    assert flux[-1] == pytest.approx(1.0)
    assert np.all(np.diff(flux) > 0.0)
    # Into the climate: cold hub, warm rim, each latitude a globe's with the
    # same share of the equator's year-mean sunlight.
    climate = df.edge_climate_lat_deg(np.array(radii))
    assert climate[0] > 45.0 and climate[-1] == pytest.approx(0.0, abs=0.5)
    assert np.all(np.diff(climate) <= 1e-9)
    lats, shares = df.globe_mean_insolation()
    assert shares[0] == pytest.approx(1.0) and 0.35 < shares[-1] < 0.5


def test_each_face_reads_its_own_climate_latitude_with_opposite_seasons():
    lat = np.array([85.0, 40.0, 25.0, 10.0, -10.0, -25.0, -40.0, -85.0])
    flip = ds.climate_lat_deg(lat, dataclasses.replace(TWO, disc_flip_lean_deg=40.0))
    # Even over each face; through 0 over the Edge between the rims.
    assert flip[:3].tolist() == [40.0, 40.0, 40.0] and flip[-3:].tolist() == [-40.0, -40.0, -40.0]
    assert 0.0 < flip[3] < 40.0 and flip[4] == pytest.approx(-flip[3])
    edge = ds.climate_lat_deg(lat, dataclasses.replace(TWO, disc_face_light="edge"))
    assert edge[0] > edge[1] > edge[2] > 0.0
    assert np.allclose(edge, -edge[::-1])
    assert ds.climate_lat_rad(np.deg2rad(lat), TWO) == pytest.approx(np.deg2rad(flip))


def test_a_two_sided_disc_is_asked_for_and_built_on_its_globe():
    disc = dw.clean_disc({"disc": {"size": "3000km", "faces": "two", "light": "edge",
                                   "unaware": True}})
    assert disc["faces"] == "two" and disc["light"] == "edge" and disc["unaware"] is True
    assert "lean" not in disc
    host = dw.host_overrides(disc)
    assert host["disc_faces"] == 2 and host["disc_face_light"] == "edge"
    assert host["continent_contact"] == "out_of_contact"
    flip = dw.clean_disc({"faces": "two", "lean": "cool"})
    assert flip["lean_deg"] == df.FLIP_LEANS["cool"]
    assert dw.host_overrides(flip)["disc_flip_lean_deg"] == df.FLIP_LEANS["cool"]
    assert "continent_contact" not in dw.host_overrides(flip)
    with pytest.raises(dw.DiscWorldError):
        dw.clean_disc({"faces": "three"})
    said, more = dw.climate_says(disc)
    assert "circling the rim" in said and "do not know" in more
    words = dw.read_words("Flat earth, but the orbit flips it like a coin, and the two sides "
                          "don't know each other")
    assert words["settings"] == {"light": "flip", "unaware": "yes"}


# ---------------------------------------------------------------------------
# The two faces' peoples
# ---------------------------------------------------------------------------

def _grid_with_two_shores():
    from world.sphere import Grid
    grid = Grid(72, 36, 900.0)
    land = np.zeros((36, 72), dtype=bool)
    # One island just north of the Edge, one just south: a narrow sea apart.
    land[15:17, 10:14] = True
    land[19:21, 10:14] = True
    places = [{"row": 15, "col": 11}, {"row": 20, "col": 11}]
    return grid, land, places


def test_the_unaware_flag_keeps_the_faces_peoples_apart():
    from types import SimpleNamespace
    from world.contact import Contact, build_contact
    grid, land, places = _grid_with_two_shores()
    civ = SimpleNamespace(cradles=places, secondary=[], towns=[])
    unaware = build_contact(grid, land, dataclasses.replace(TWO, continent_contact="out_of_contact"),
                            civ)
    assert unaware.faces and unaware.worlds == 2 and unaware.divided
    assert unaware.unreachable(places[0], places[1])
    # Aware, the Edge is crossed as any sea is.
    aware = build_contact(grid, land, TWO, civ)
    assert not aware.unreachable(places[0], places[1])
    # A globe (or a one-faced disc) never divides peoples a narrow sea apart.
    globe = Contact(grid, land, "out_of_contact", places)
    assert not globe.faces and globe.worlds == 1 and not globe.unreachable(places[0], places[1])


def test_the_far_face_is_a_myth_to_realms_that_do_not_know_it(monkeypatch):
    from types import SimpleNamespace
    from world.contact import build_contact
    from world.lore import LoreForge
    grid, land, places = _grid_with_two_shores()
    civ = SimpleNamespace(cradles=places, secondary=[], towns=[])
    contact = build_contact(grid, land, dataclasses.replace(TWO, continent_contact="out_of_contact"),
                            civ)
    lore = LoreForge.__new__(LoreForge)
    lore.civ = SimpleNamespace(contact=contact)
    realms = [{"id": "R1", "name": "Aster"}, {"id": "R2", "name": "Brume"}]
    apart = lore._contact_notes(realms, places)
    assert apart == {(0, 1), (1, 0)}
    assert realms[0]["out_of_contact_ids"] == ["R2"]
    assert "far face of the world" in realms[0]["known_world"]
    assert "myth" in realms[1]["known_world"]


# ---------------------------------------------------------------------------
# Each face exported on its own
# ---------------------------------------------------------------------------

#: Region ids of the two faces, in the form region ids take.
FRONT_RID, BACK_RID = "r0000000f00", "r0000000b00"


def _plane_world(monkeypatch, disc, back_region=BACK_RID):
    from types import SimpleNamespace
    from world import own_region_maps, region_peoples, region_views, region_worlds
    frame = SimpleNamespace(cell_km=10.0, w=220, h=220, x_min_km=-1100.0, y_max_km=1100.0)
    record = {"region": FRONT_RID, "level": "standard", "back_region": back_region}
    monkeypatch.setattr(dw, "disc_of", lambda world_dir: dict(disc, region=FRONT_RID,
                                                               back_region=back_region))
    monkeypatch.setattr(region_worlds, "home", lambda world_dir: dict(record))
    monkeypatch.setattr(region_views, "_plan", lambda world_dir, rid, level: (
        {"steps": [SimpleNamespace(frame=frame)]}, None))
    read = {}

    def peoples(world_dir, rid, level):
        read["rid"] = rid
        return {"name": "Coin", "divisions": [], "roads": [],
                "places": [{"id": f"{rid}-1", "name": f"Town of {rid}", "class": "town",
                            "at": [0.5, 0.25], "population": 900}]}

    monkeypatch.setattr(region_peoples, "read", peoples)
    monkeypatch.setattr(own_region_maps, "disc_features", lambda world_dir, rid, level: [])
    return read


def test_each_face_exports_its_own_geojson_tagged_with_the_face(monkeypatch, tmp_path):
    disc = dw.clean_disc({"size": "2000km", "faces": "two"})
    read = _plane_world(monkeypatch, disc)
    front = dw.geojson(str(tmp_path))
    assert read["rid"] == FRONT_RID
    back = dw.geojson(str(tmp_path), "back")
    assert read["rid"] == BACK_RID
    assert front["coordinate_system"]["face"] == "front"
    assert back["coordinate_system"]["face"] == "back"
    assert {f["properties"]["face"] for f in front["features"]} == {"front"}
    assert {f["properties"]["face"] for f in back["features"]} == {"back"}
    place = next(f for f in back["features"] if f["properties"]["kind"] == "place")
    assert place["properties"]["name"] == f"Town of {BACK_RID}"
    assert place["geometry"]["coordinates"] == [0.0, 550.0]


def test_a_one_faced_disc_exports_no_face_and_has_no_back(monkeypatch, tmp_path):
    disc = dw.clean_disc({"size": "2000km"})
    _plane_world(monkeypatch, disc, back_region=None)
    document = dw.geojson(str(tmp_path))
    assert "face" not in document["coordinate_system"]
    assert all("face" not in f["properties"] for f in document["features"])
    with pytest.raises(FileNotFoundError):
        dw.geojson(str(tmp_path), "back")
    with pytest.raises(FileNotFoundError):
        dw.faces_picture(str(tmp_path), "both")


def test_a_large_map_of_the_back_is_saved_under_the_face():
    from types import SimpleNamespace
    from world.large_maps import download_title
    subject = SimpleNamespace(name="Coin", disc={"face": "back"},
                              views=lambda: [{"id": "relief", "title": "Relief"}])
    title = download_title("/nonexistent/coin", subject, {"view": "relief", "long_px": 4096})
    assert "back - Relief" in title
    subject.disc = None
    assert " back" not in download_title("/nonexistent/coin", subject,
                                         {"view": "relief", "long_px": 4096})


def _face(disc, land, back=False, n=201):
    """One face's working ground for a ship: the disc's plane in ``n`` cells
    across, dry where ``land(x_km, y_km)`` says."""
    import cv2
    from types import SimpleNamespace
    side, rim = -1.0 if back else 1.0, disc["rim_km"]
    cell = 2.0 * rim / n
    at = (np.arange(n) + 0.5) * cell - rim
    x, y = np.meshgrid(at, -at)

    def latlon(r, c):
        share = math.hypot(x[r, c], y[r, c]) / rim
        return side * (90.0 - share * disc["rim_deg"]), math.degrees(math.atan2(y[r, c], x[r, c]))

    def cell_of(lat, lon):
        far = (90.0 - abs(lat)) / disc["rim_deg"] * rim
        c = math.floor((far * math.cos(math.radians(lon)) + rim) / cell)
        r = math.floor((rim - far * math.sin(math.radians(lon))) / cell)
        return min(n - 1, max(0, r)), min(n - 1, max(0, c))

    sea = ~land(x, y)
    g = SimpleNamespace(h=n, w=n, cell_km=cell, sea=sea, elevation=np.zeros((n, n)), latlon=latlon,
                        cell_of=cell_of, fraction=lambda r, c: [c / n, r / n])
    return {"g": g, "back_face": back, "record": {"places": []},
            "sea_parts": cv2.connectedComponents(sea.astype(np.uint8), connectivity=8)[1]}


def _port(side, lat, lon):
    return {"id": f"p{lat}{lon}", "lat": lat, "lon": lon, "port": True, "work_cell": side["g"].cell_of(lat, lon)}


def test_a_journey_over_the_edge_sails_round_the_land_to_the_rim_and_over_it():
    from world.region_travel import _harbour, _whole_way, edge_km, sail_over
    from world.weather_route import RouteWalk, _clean_route, _clean_stages
    disc = {**dw.clean_disc({"size": "2000km", "faces": "two"})}
    rim, back_rim = 90.0 - disc["rim_deg"], disc["rim_deg"] - 90.0
    # The Edge is the band between the rims: its globe's arc there.
    assert edge_km(disc) == pytest.approx(math.radians(40.0) * disc["globe_radius_km"])
    # On open water it is straight out and straight in, on the harbours' own line.
    open_sea = lambda x, y: np.zeros(x.shape, bool)  # noqa: E731
    front, back = _face(disc, open_sea), _face(disc, open_sea, back=True)
    a, b = _port(front, 55.0, 0.0), _port(back, -55.0, 0.0)
    way = sail_over(disc, (front, back), (a, b))
    assert way["lon"] == 0.0 and way["out_km"] == pytest.approx(500.0, abs=15) == way["in_km"]
    # A wall of land east of the front's harbour: the ship goes round it, on
    # the map as in the count, and the crossing moves to suit.
    wall = _face(disc, lambda x, y: (x > 550) & (x < 650) & (abs(y) < 500))
    way = sail_over(disc, (wall, back), (a, b))
    assert way["out_km"] > 550 and way["lon"] != 0.0
    points = way["coordinates"]
    cross = next(k for k, p in enumerate(points) if p[1] < 0)
    assert points[cross - 1] == [way["lon"], rim] and points[cross] == [way["lon"], back_rim]
    assert points[0] == [0.0, 55.0] and points[-1] == [0.0, -55.0]
    for p, q in zip(points[1:cross], points[2:cross - 1]):
        (r0, c0), (r1, c1) = wall["g"].cell_of(p[1], p[0]), wall["g"].cell_of(q[1], q[0])
        assert all(wall["g"].sea[round(r0 + (r1 - r0) * t), round(c0 + (c1 - c0) * t)]
                   for t in np.linspace(0.0, 1.0, 40))
    # From the back it is the same way about.
    home = sail_over(disc, (back, wall), (b, a))
    assert home["lon"] == way["lon"] and home["coordinates"][0] == [0.0, -55.0]
    assert home["in_km"] == way["out_km"]
    # A port on a sea shut in by land is no harbour for the Edge.
    shut = _face(disc, lambda x, y: (np.hypot(x, y) > 200) & (np.hypot(x, y) < 300))
    inner, outer = _port(shut, 85.0, 0.0), _port(shut, 50.0, 90.0)
    shut["record"]["places"] = [inner, outer]
    assert _harbour(shut, inner, disc) is outer and _harbour(shut, outer, disc) is outer
    # One a little way up an inlet narrower than the ground's cells still is.
    creek = _port(shut, 90.0 - 285.0 / disc["rim_km"] * disc["rim_deg"], 0.0)
    assert _harbour(shut, creek, disc) is creek

    # Door to door, each leg at its own pace: a journey from a port on the
    # front has no way on the front's ground, and its weather was refused.
    sea = way["coordinates"]
    walk = {"kind": "land", "travel_days": 3.0, "route": {"coordinates": [sea[-1], [1.0, -56.0]]}}
    sail = {"kind": "sea", "travel_days": 9.0, "route": None}
    from_port = _whole_way([sail], sea)
    assert from_port["coordinates"] == sea and from_port["stages"] == [
        {"last": len(sea) - 1, "share": 1.0, "sea": True}]
    whole = _whole_way([sail, walk], sea)
    route = _clean_route(whole["coordinates"])
    stages = _clean_stages(whole["stages"], len(route))
    walked = RouteWalk(route, disc["globe_radius_km"], stages)
    # Three days in four are at sea, though the walk is a sliver of the way.
    assert walked.at_sea(0.74) and not walked.at_sea(0.76)
    assert walked.position(0.75)[:2] == pytest.approx((-55.0, 0.0), abs=0.05)
    assert walked.position(1.0)[:2] == pytest.approx((-56.0, 1.0), abs=0.01)
    assert RouteWalk(route, disc["globe_radius_km"]).at_sea(0.5) is None
    for bad in ([{"last": 1, "share": 1.0, "sea": True}], [{"last": 99999, "share": 1.0, "sea": True}],
                [{"last": len(sea), "share": 0.2, "sea": True}], "stages"):
        with pytest.raises(ValueError):
            _clean_stages(bad, len(route))


def _travel_face(disc, land, back=False, n=81):
    """A face whose working ground a land journey can walk: dry land as
    ``land`` says, sea elsewhere, and the fields :func:`search` reads."""
    held = _face(disc, land, back=back, n=n)
    g = held["g"]
    g.dry = ~g.sea
    g.inside = np.ones((n, n), dtype=bool)
    g.river_width_m = np.zeros((n, n))
    g.fields = {"temp_annual": np.full((n, n), 15.0)}
    held.update(roads=np.zeros((n, n), dtype=np.uint8),
                terrain=np.ones((n, n)),
                river=np.zeros((n, n), dtype=bool),
                crossing=np.zeros((n, n), dtype=np.uint8),
                sky=(23.4, 24.0), always_day=False)
    return held


def _town(side, pid, name, lat, lon, port=False):
    cell = side["g"].cell_of(lat, lon)
    return {"id": pid, "name": name, "class": "town", "lat": lat, "lon": lon,
            "at": [0.5, 0.5], "port": port, "work_cell": cell}


def _plane_ll(disc, x, y, back=False):
    """Latitude and longitude of a point on a face's plane, km from the hub."""
    share = math.hypot(x, y) / disc["rim_km"]
    side = -1.0 if back else 1.0
    return side * (90.0 - share * disc["rim_deg"]), math.degrees(math.atan2(y, x))


def test_a_journey_over_the_edge_takes_the_nearest_harbour_reached_over_the_ground(monkeypatch):
    from world import region_travel as rt
    from world.disc_worlds import plane_km
    from world.region_travel import BACK_PREFIX, RegionRouteUnavailable, solve_across
    disc = {**dw.clean_disc({"size": "2000km", "faces": "two"}),
            "region": "back", "back_region": "back", "front": "front"}
    rim = disc["rim_km"]

    def front_land(x, y):
        mainland = (x < -200.0) & (np.hypot(x, y) < 0.85 * rim)
        island = np.hypot(x + 80.0, y) < 90.0
        return mainland | island

    def back_land(x, y):
        return np.hypot(x, y) < 0.70 * rim

    front = _travel_face(disc, front_land, n=201)
    back = _travel_face(disc, back_land, back=True, n=201)
    start = _town(front, "inland", "Inland", *_plane_ll(disc, -700.0, 0.0))
    island = _town(front, "isle", "Islehaven", *_plane_ll(disc, -160.0, 0.0), port=True)
    coast = _town(front, "coast", "Coastport", *_plane_ll(disc, -220.0, 520.0), port=True)
    far = _town(back, "far", "Farport", *_plane_ll(disc, 0.0, 690.0, back=True), port=True)
    front["record"]["places"] = [start, island, coast]
    back["record"]["places"] = [far]
    front["places"] = {p["id"]: p for p in front["record"]["places"]}
    back["places"] = {p["id"]: p for p in back["record"]["places"]}
    start_xy = plane_km(disc, start["lat"], start["lon"])
    island_km = math.hypot(*(np.subtract(plane_km(disc, island["lat"], island["lon"]), start_xy)))
    coast_km = math.hypot(*(np.subtract(plane_km(disc, coast["lat"], coast["lon"]), start_xy)))
    assert island_km < coast_km
    assert rt._harbour(front, start, disc) is island
    assert rt._quay(back, far, disc)

    held = {"front": front, "back": back}

    monkeypatch.setattr(rt, "_back_face", lambda _world_dir: disc)
    monkeypatch.setattr(rt, "home_region", lambda _world_dir: ("front", "standard"))
    monkeypatch.setattr(rt, "ground", lambda _world_dir, rid, _level: held[rid])
    way = solve_across("/nonexistent/disc", start["id"], BACK_PREFIX + far["id"])
    land = next(leg for leg in way["legs"] if leg.get("face") == "front")
    assert land["to"] == "Coastport"
    sea = next(leg for leg in way["legs"] if leg.get("face") == "edge")
    assert sea["from"] == "Coastport" and sea["to"] == "Farport"

    shut = _travel_face(disc, front_land, n=201)
    alone = _town(shut, "alone", "Alone", *_plane_ll(disc, -700.0, 0.0))
    shut_island = _town(shut, "isle", "Islehaven", *_plane_ll(disc, -160.0, 0.0), port=True)
    shut["record"]["places"] = [alone, shut_island]
    shut["places"] = {p["id"]: p for p in shut["record"]["places"]}
    held["front"] = shut
    with pytest.raises(RegionRouteUnavailable, match="No way over the ground"):
        solve_across("/nonexistent/disc", alone["id"], BACK_PREFIX + far["id"])


# ---------------------------------------------------------------------------
# A realm is one face's
# ---------------------------------------------------------------------------

def test_a_two_sided_disc_s_back_is_marked_on_its_globe_and_on_no_other_world():
    from types import SimpleNamespace
    from world.sphere import Grid
    grid = Grid(72, 36, 900.0)
    back = ds.back_cells(grid, TWO)
    assert back.shape == (36, 72)
    assert not back[:18].any() and back[18:].all()
    assert ds.back_cells(grid, dataclasses.replace(TWO, disc_faces=1)) is None
    assert ds.back_cells(grid, CONFIG) is None
    assert ds.back_cells(grid, SimpleNamespace(world_shape="disc", disc_faces=2)) is not None


def test_no_realm_grows_over_the_edge_by_land_or_by_sea():
    from world.settlement import realm_flood
    cc = np.ones((10, 10))
    faces = np.zeros((10, 10), dtype=bool)
    faces[5:] = True
    owner, _dist = realm_flood(cc, [(1, 1)], np.array([1.0]), faces=faces)
    assert (owner[:5] == 0).all() and (owner[5:] == -1).all()
    # Without the faces (a globe) the same flood takes it all.
    owner, _dist = realm_flood(cc, [(1, 1)], np.array([1.0]))
    assert (owner == 0).all()
    # A realm that sails far does not sail over the Edge either.
    sea = np.zeros((10, 10), dtype=bool)
    sea[4:6] = True
    owner, _dist = realm_flood(cc, [(1, 1), (8, 8)], np.array([1.0, 50.0]),
                               powers=[(10.0, 1.0), None], sea=sea, faces=faces)
    assert (owner[:5] == 0).all() and (owner[5:] == 1).all()


def test_an_island_joins_only_a_realm_of_its_own_face():
    from world.settlement import join_islands
    from world.sphere import Grid
    grid = Grid(144, 72, 900.0)
    land = np.zeros((72, 144), dtype=bool)
    land[28:35, 10:30] = True                      # a mainland just north of the Edge
    land[37:39, 14:18] = True                      # an islet just south of it
    realm = np.where(land & (np.arange(72)[:, None] < 36), 0, -1).astype(np.int16)
    joined, count = join_islands(grid, realm, land)
    assert count == 1 and (joined[37:39, 14:18] == 0).all()
    back = ds.back_cells(grid, TWO)
    kept, count = join_islands(grid, realm, land, back=back)
    assert count == 0 and (kept[37:39, 14:18] == -1).all()


def _two_faced_realms():
    from world.sphere import Grid
    grid = Grid(72, 36, 900.0)
    land = np.zeros((36, 72), dtype=bool)
    land[8:16, 10:30] = True                       # front
    land[20:28, 10:20] = True                      # back, west
    land[20:28, 40:50] = True                      # back, east
    realm = np.full((36, 72), -1, dtype=np.int16)
    realm[8:16, 10:30] = 0
    realm[20:28, 10:20] = 0                        # realm 0 reaching over the Edge
    realm[20:28, 40:50] = 1
    seats = [{"row": 10, "col": 12}, {"row": 24, "col": 45}]
    return grid, land, realm, seats, ds.back_cells(grid, TWO)


def test_a_realm_holding_both_faces_keeps_its_capital_s_and_gives_up_the_other():
    from world.settlement import keep_realms_on_their_face
    grid, land, realm, seats, back = _two_faced_realms()
    out, account = keep_realms_on_their_face(grid, realm, land, back, seats)
    assert account == {"realms": [0], "cells": 80}
    assert (out[8:16, 10:30] == 0).all()
    # The far face's ground goes to that face's nearest realm.
    assert (out[20:28, 10:20] == 1).all() and (out[20:28, 40:50] == 1).all()
    for value in np.unique(out[land & (out >= 0)]):
        on = land & (out == value)
        assert not ((on & back).any() and (on & ~back).any())
    # With no realm on the far face it is wilderness.
    alone = np.where(realm == 1, -1, realm).astype(np.int16)
    out, account = keep_realms_on_their_face(grid, alone, land, back, seats)
    assert account["realms"] == [0] and (out[20:28, 10:20] == -1).all()
    # A realm whose capital holds none of its ground keeps its larger face.
    out, _account = keep_realms_on_their_face(grid, realm, land, back, [{}, seats[1]])
    assert (out[8:16, 10:30] == 0).all() and (out[20:28, 10:20] == 1).all()
    # A realm already on one face is left exactly as it was.
    clean, account = keep_realms_on_their_face(grid, out, land, back, seats)
    assert account == {"realms": [], "cells": 0} and np.array_equal(clean, out)


def test_a_nation_stroke_over_the_edge_is_clipped_at_its_capital_s_face():
    from world.nations import apply_assignment
    from world.terrain_footprint import encode_mask
    grid, land, realm, seats, back = _two_faced_realms()
    realm = np.where((realm == 0) & back, -1, realm).astype(np.int16)
    realm[8:16, 25:30] = -1                        # unruled front ground the stroke takes
    painted = np.zeros(land.shape, dtype=bool)
    painted[12:24, 25:45] = True                   # front and back, over the Edge
    operation = {"fill": "footprint", "footprint": encode_mask(painted), "target": "",
                 "target_seat_lat": float(np.rad2deg(grid.lat[10])),
                 "target_seat_lon": float(np.rad2deg(grid.lon[12]))}
    globe = realm.copy()
    unclipped = apply_assignment(grid, land, globe, seats, operation)
    assert "other_face" not in unclipped and (globe[20:24, 40:45] == 0).any()
    disc = realm.copy()
    clipped = apply_assignment(grid, land, disc, seats, operation, back=back)
    assert clipped["status"] == "applied" and clipped["other_face"] > 0
    assert clipped["cells"] == unclipped["cells"] - clipped["other_face"]
    assert not ((disc == 0) & back).any()
    # Ground given back to the wilderness is the same on either face.
    wild = realm.copy()
    result = apply_assignment(grid, land, wild, seats, dict(operation, target="wilderness"),
                              back=back)
    assert "other_face" not in result
