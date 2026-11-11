"""Where a saved world's rivers, shores and roads run around a town, in the town's metres.

Tester finding (Delta V6): the studio reported a river at 0 km and drew one through the
town's middle while the world's river ran 3.4 km east, and the town's roads met the
regional road network nowhere (a 54 km gap): a generated road's saved line ends at the
centre of the coarse route-grid block the town stands in, not at the town.
"""
import math

from world import settlement_surroundings as s


def project_for(lat=10.0, lon=20.0, radius=6371.0):
    return s.projector(lat, lon, radius)


def lonlat(x, y, lat=10.0, lon=20.0, radius=6371.0):
    """The inverse of the projector: town metres back to (lon, lat)."""
    k = math.pi * radius * 1000 / 180
    return [lon + x / (k * math.cos(math.radians(lat))), lat - y / k]


def reach(number, points, q=100.0, down=-1, up=()):
    return {'type': 'Feature', 'geometry': {'type': 'LineString', 'coordinates': [lonlat(*p) for p in points]},
            'properties': {'id': f'river_reach_{number}', 'type': 'River Reach', 'mean_discharge_m3s': q,
                           'downstream_reach': down, 'upstream_reaches': list(up)}}


def test_the_town_frame_is_metres_east_and_south_of_the_recorded_centre():
    project = project_for()
    x, y = project(lonlat(3400, -1200))
    assert abs(x - 3400) < .01 and abs(y + 1200) < .01
    assert s.bearing(1, 0) == 90 and s.bearing(0, -1) == 0 and s.bearing(0, 1) == 180
    assert s.direction(91) == 'east' and s.direction(350) == 'north' and s.direction(225) == 'south-west'


def test_the_river_course_is_the_worlds_own_line_with_its_true_distance():
    # A river running south, 3.4 km east of the town.
    features = [reach(1, [(3400, -20000), (3400, 20000)], q=250)]
    river = s.river_course(features, project_for(), search_m=30000, clip_m=3000)
    assert abs(river['distance_m'] - 3400) < 1 and river['bearing_deg'] == 90
    assert river['flow_bearing_deg'] == 180, 'downstream is south'
    # The course is the world's line in the town's metres, clipped near the town but
    # running on past the window so the drawn river leaves the sheet.
    assert all(abs(p[0] - 3400) < 1 for p in river['course'])
    assert min(p[1] for p in river['course']) <= -3000 and max(p[1] for p in river['course']) >= 3000


def test_a_course_runs_on_through_the_confluence_a_town_stands_at():
    # Reach 1 ends at the town, where reach 2 begins: the course is both, not reach 1
    # carried on straight.
    features = [reach(1, [(-8000, -8000), (0, 0)], q=50, down=2),
                reach(2, [(0, 0), (8000, -8000)], q=60, up=(1,))]
    river = s.river_course(features, project_for(), search_m=30000, clip_m=3000)
    assert river['distance_m'] == 0
    xs = [p[0] for p in river['course']]
    assert min(xs) <= -3000 and max(xs) >= 3000
    assert all(abs(abs(x) + y) < 1 for x, y in river['course']), 'the line turns at the town'


def test_the_course_point_nearest_the_town_inside_its_cell():
    # A meander whose nearest bend to the town lies 1.3 km east; the cell is 20 km across.
    bend = [(2500 - 1200 * math.cos(2 * math.pi * y / 8000), y) for y in range(-30000, 30001, 100)]
    river = s.river_course([reach(1, bend)], project_for(), search_m=30000, clip_m=3000, cell=(10000, 10000))
    x, y = river['in_cell']
    assert abs(math.hypot(x, y) - river['distance_m']) < 1 and abs(x - 1300) < 5
    # The nearest point inside a smaller cell is on its edge, and a line that misses the
    # cell has none.
    assert s.nearest_in_box([(1000, -500), (1000, 500)], 800, 800) is None
    assert s.nearest_in_box([(-2000, 600), (2000, 600)], 800, 800) == (0.0, 600.0)
    assert s.nearest_in_box([(500, -2000), (500, 2000)], 800, 300) == (500.0, 0.0)
    corner = s.nearest_in_box([(700, 900), (900, 700)], 800, 800)
    assert abs(corner[0] - 800) < 1e-9 and abs(corner[1] - 800) < 1e-9
    # Back from town metres to the globe, as the projector has it.
    lat, lon = s.unproject(10.0, 20.0, 6371.0, (3400, -1200))
    x, y = project_for()((lon, lat))
    assert abs(x - 3400) < .01 and abs(y + 1200) < .01


def test_no_river_within_the_search_is_none():
    assert s.river_course([reach(1, [(50000, -1000), (50000, 1000)])], project_for(), search_m=30000, clip_m=3000) is None


def test_shores_are_traced_between_cell_centres():
    # Elevation 10 m at the town, -30 m one cell west: the coast crosses sea level a quarter
    # of the way, 1 km west for 4 km cells.
    values = [[-30.0, 10.0, 10.0] for _ in range(3)]
    shore = s.shore(values, 0.0, east_m=4000, north_m=4000, centre=(1, 1))
    assert abs(shore['distance_m'] - 1000) < 1 and shore['bearing_deg'] == 270 and not shore['inside']
    # A town recorded in the water stands on its shore, the water away from the land.
    wet = s.shore([[1.0, 1.0, 0.0] for _ in range(3)], .5, east_m=4000, north_m=4000, centre=(1, 1), water_below=False)
    assert wet['inside'] and wet['distance_m'] == 0 and wet['bearing_deg'] == 270
    assert s.shore([[1.0] * 3 for _ in range(3)], .5, east_m=1, north_m=1, centre=(1, 1)) is None


def test_named_fractional_coast_has_its_analytical_submetre_shore():
    from world.reference_worlds import fractional_coast
    reference=fractional_coast(9,5)
    shore=s.shore(reference.fields['elevation'].tolist(),0.,east_m=4000,north_m=3000,centre=(2,4))
    assert shore['distance_m']==1000 and shore['bearing_deg']==270


def road(points, ends=(), name='North road', number=1, kind='Road'):
    return {'type': 'Feature', 'geometry': {'type': 'LineString', 'coordinates': [lonlat(*p) for p in points]},
            'properties': {'id': f'road_{number}', 'type': kind, 'name': name, 'endpoints': list(ends)}}


def test_a_road_ending_at_the_town_is_joined_to_it_and_leaves_where_it_goes_next():
    # The saved end is the coarse block's centre, 53 km north-west of the town; the road
    # then runs due west. Every capital's roads leave through that one point otherwise.
    features = [road([(-37500, -37500), (-137500, -37500)], ends=('C1', 's5'))]
    approaches, report = s.world_roads(features, project_for(), settlement_id='C1', reach_m=1500, near_m=25000)
    assert len(approaches) == 1
    out = approaches[0]
    assert out['path'][0] == [0.0, 0.0], 'the road starts at the town'
    assert out['path'][1] == [-137500.0, -37500.0], 'and runs toward where it really goes next'
    assert abs(out['bearing_deg'] - s.bearing(-137500, -37500)) < .2
    assert report[0]['arrives'] == 'ends here' and abs(report[0]['joined_gap_km'] - 53.0) < .1


def test_a_road_through_the_sheet_gives_an_approach_each_way_and_one_nearby_a_spur():
    through = road([(-20000, 400), (20000, 400)], number=2, name='Coast road')
    approaches, report = s.world_roads([through], project_for(), settlement_id='t1', reach_m=1500, near_m=25000)
    assert sorted(round(a['bearing_deg']) for a in approaches) == [106, 254], "it leaves the sheet south of east and south of west"
    assert all(abs(a['path'][0][1] - 400) < 1 for a in approaches), 'from the point nearest the town'
    assert report[0]['arrives'] == 'passes through'
    near = road([(-20000, -9000), (20000, -9000)], number=3)
    approaches, report = s.world_roads([near], project_for(), settlement_id='t1', reach_m=1500, near_m=25000)
    assert approaches == [{'bearing_deg': 0.0, 'kind': 'main', 'route_id': 'road_3', 'path': [[0.0, -9000.0]],
                           'route_type': 'road', 'name': 'North road', 'endpoints': [],
                           'distance_km': 9.0, 'basis': 'spur to world road'}]
    assert report[0]['arrives'] == 'passes nearby' and report[0]['distance_km'] == 9.0
    far = road([(-20000, -40000), (20000, -40000)], number=4)
    assert s.world_roads([far], project_for(), settlement_id='t1', reach_m=1500, near_m=25000) == ([], [])
    sea = road([(-20000, 0), (20000, 0)], number=5, kind='Sea Lane')
    assert s.world_roads([sea], project_for(), settlement_id='t1', reach_m=1500, near_m=25000) == ([], [])


def test_the_sheet_reach_is_the_planners_sheet_at_its_median_calibration():
    # web/cartovox-settlement-site.js firstRadius: max(70, sqrt(lots) * 10 or 9); the sheet
    # is the calibrated radius * 2.25 + 20 m, the radius 1.2 times the first in the median.
    assert abs(s.sheet_reach_m(250) - (max(70, math.sqrt(63) * 10) * 1.2 * 2.25 + 20)) < 1e-9
    assert abs(s.sheet_reach_m(12000) - (math.sqrt(1500) * 9 * 1.2 * 2.25 + 20)) < 1e-9


def test_railway_payload_is_clipped_to_the_towns_window():
    features = [road([(-100000, 0), (100000, 0)], kind='Railway')]
    approaches, report = s.world_roads(features, project_for(), settlement_id='C1', reach_m=1500, near_m=25000)
    assert report[0]['arrives'] == 'passes through'
    assert len(approaches) == 1
    assert all(abs(x) <= 1500 and abs(y) <= 1500 for x, y in approaches[0]['path'])
