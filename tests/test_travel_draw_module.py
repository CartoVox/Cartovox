"""The way drawn by hand on the journey map (web/travel-draw.js).

The gestures run on a flat screen a hundred pixels to ten degrees: clicks,
a freehand drag, a point moved, undo, finish and clear, and the line between
the points as it is shown across a map's seam.
"""
from pathlib import Path

from node_helpers import run_commonjs

DRAW = Path(__file__).resolve().parents[1] / "web" / "travel-draw.js"

HARNESS = """
const told = [];
const draw = Draw.create({
  toScreen: ([lon, lat]) => [500 + lon * 10, 500 - lat * 10],
  fromScreen: (x, y) => (x < 0 || x > 1000 ? null : [(x - 500) / 10, (500 - y) / 10]),
  changed: what => told.push(what),
});
const at = (x, y, more = {}) => ({ button: 0, clientX: x, clientY: y, ...more });
const click = (x, y) => { draw.down(at(x, y)); draw.up(at(x, y)); };
const drag = (points, end = {}) => {
  draw.down(at(...points[0]));
  points.slice(1).forEach(point => draw.move(at(...point)));
  draw.up({ ...at(...points.at(-1)), ...end });
};
"""


def _run(body):
    return run_commonjs(DRAW, HARNESS + body, binding="Draw")


def test_clicks_set_points_exactly_where_they_fall_and_undo_takes_back_the_last():
    seen = _run("""
    draw.begin(); click(500, 500); click(600, 400); click(733, 377);
    const three = draw.points(); draw.undo(); const two = draw.points();
    return ({three, two, finished: draw.finish(), drawing: draw.drawing(), told: told.at(-1)});
    """)
    assert seen["three"] == [[0, 0], [10, 10], [23.3, 12.3]]
    assert seen["two"] == [[0, 0], [10, 10]]
    assert seen["finished"] is True and seen["drawing"] is False and seen["told"] == "line"


def test_a_drag_draws_freehand_thinned_to_its_shape_and_one_undo_takes_it_back():
    seen = _run("""
    draw.begin(); click(100, 500);
    const wave = Array.from({length: 300}, (_, i) => [100 + i * 2, 500 + Math.sin(i / 20) * 60]);
    drag(wave); const line = draw.points(); draw.undo();
    return ({count: line.length, first: line[0], last: line.at(-1), after: draw.points().length,
         worst: Math.max(...wave.map(([x, y]) => Math.min(...line.slice(1).map(([lon, lat], i) => {
           const [a, b] = [line[i], [lon, lat]].map(p => [500 + p[0] * 10, 500 - p[1] * 10]);
           const dx = b[0] - a[0], dy = b[1] - a[1], n = dx * dx + dy * dy || 1;
           const k = Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / n));
           return Math.hypot(x - a[0] - k * dx, y - a[1] - k * dy); }))))});
    """)
    # Begun on the line's own end, the stroke carries it on from there.
    assert seen["first"] == [-40, 0]
    assert abs(seen["last"][0] - 19.8) < 1e-9
    assert 8 < seen["count"] < 80
    # Never further than two pixels from the hand.
    assert seen["worst"] < 2
    assert seen["after"] == 1


def test_a_point_is_moved_by_dragging_it_and_a_cancelled_drag_changes_nothing():
    seen = _run("""
    draw.begin(); click(500, 500); click(600, 400); click(700, 500); draw.finish();
    drag([[601, 401], [620, 380], [640, 360]]); const moved = draw.points();
    drag([[640, 360], [100, 100]], {type: 'pointercancel'}); const held = draw.points();
    const empty = draw.down(at(300, 300));
    draw.undo(); return ({moved, held, empty, undone: draw.points(), drawing: draw.drawing()});
    """)
    assert seen["moved"] == seen["held"] == [[0, 0], [14, 14], [20, 0]]
    assert seen["undone"] == [[0, 0], [10, 10], [20, 0]]
    # A finished line leaves a press on open map to the map's own pan.
    assert seen["empty"] is False and seen["drawing"] is False


def test_shift_and_other_buttons_are_the_maps_and_a_second_press_on_the_end_finishes():
    seen = _run("""
    draw.begin();
    const shift = draw.down(at(500, 500, {shiftKey: true})), right = draw.down(at(500, 500, {button: 2}));
    click(500, 500); click(600, 400); click(600, 400);
    return ({shift, right, points: draw.points().length, drawing: draw.drawing()});
    """)
    assert seen == {"shift": False, "right": False, "points": 2, "drawing": False}


def test_clear_can_be_undone_and_a_line_holds_no_more_points_than_the_server_reads():
    from world.travel_drawn import MAX_POINTS
    seen = _run("""
    draw.begin(); for (let i = 0; i < 420; i += 1) click(20 + (i % 40) * 24, 20 + Math.floor(i / 40) * 40);
    const full = draw.full(), count = draw.points().length; draw.clear(); const none = draw.points().length;
    draw.undo(); return ({full, count, none, back: draw.points().length, most: Draw.MAX_POINTS});
    """)
    assert seen == {"full": True, "count": MAX_POINTS, "none": 0, "back": MAX_POINTS, "most": MAX_POINTS}


def test_the_line_shown_goes_the_short_way_over_the_seam_and_straight_where_there_is_none():
    seen = _run("""
    return ({globe: Draw.linePoints([[170, 0], [-170, 10]]),
         walled: Draw.linePoints([[170, 0], [-170, 10]], {wraps: false}),
         torus: Draw.linePoints([[0, 80], [0, -80]], {wraps: true, wrapsY: true})});
    """)
    globe = seen["globe"]
    i = next(k for k, point in enumerate(globe) if point[0] == 180)
    assert globe[i + 1][0] == -180 and globe[i][1] == globe[i + 1][1] == 5
    assert all(abs(lon) >= 170 for lon, _ in globe)
    assert max(abs(b[0] - a[0]) for a, b in zip(globe, globe[1:]) if abs(b[0] - a[0]) < 300) <= 1.5
    assert all(abs(b[0] - a[0]) < 2 for a, b in zip(seen["walled"], seen["walled"][1:]))
    torus = seen["torus"]
    j = next(k for k, point in enumerate(torus) if point[1] == 90)
    assert torus[j + 1][1] == -90 and all(abs(lat) >= 80 for _, lat in torus)


def test_a_finished_line_cleared_by_mistake_comes_back_finished():
    seen = _run("""
    draw.begin(); click(500, 500); click(600, 400); draw.finish(); draw.clear(); draw.undo();
    const back = [draw.points().length, draw.drawing(), told.at(-1)];
    draw.begin(); click(700, 300); draw.clear(); draw.undo();
    return ({back, unfinished: [draw.points().length, draw.drawing()]});
    """)
    assert seen["back"] == [2, False, "line"]
    assert seen["unfinished"] == [3, True]
