"""Fog of war on a campaign's world map (F-1): the last step reaching a place decides."""
import json
import os

import pytest

from world import campaign as campaigns
from world import campaign_fog as fog


def on(*steps):
    return {"enabled": True, "steps": [fog.clean_step(step) for step in steps]}


def test_the_last_step_that_reaches_a_place_decides():
    assert fog.visible({"enabled": False, "steps": []}, 10, 10)          # fog off: everything
    assert not fog.visible(on(), 10, 10)                                  # fog on: nothing yet
    seen = on({"op": "reveal", "kind": "circle", "points": [[10, 10]], "radius_km": 300})
    assert fog.visible(seen, 11, 10) and not fog.visible(seen, 20, 10)
    covered = on({"op": "reveal", "kind": "circle", "points": [[10, 10]], "radius_km": 300},
                 {"op": "cover", "kind": "area", "points": [[10.5, 9], [12, 9], [12, 11], [10.5, 11]]})
    assert fog.visible(covered, 9.5, 10) and not fog.visible(covered, 11, 10)


def test_pixel_fog_matches_scalar_visibility_across_seams_circles_paths_and_covers():
    import numpy as np
    mixed = on(
        {'op': 'reveal', 'kind': 'area', 'points': [[170, -55], [-145, -55], [-145, 60], [170, 60]]},
        {'op': 'reveal', 'kind': 'circle', 'points': [[-20, 50]], 'radius_km': 1900},
        {'op': 'reveal', 'kind': 'path', 'points': [[179, 25], [-170, 35], [40, 70]], 'radius_km': 600},
        {'op': 'cover', 'kind': 'area', 'points': [[-178, 10], [-170, 12], [-167, 50], [-180, 45]]})
    width, height = 89, 53
    actual = fog.raster_visibility(mixed, width, height, 6100)
    expected = np.array([[fog.visible(mixed, -180 + (x + .5) * 360 / width,
        90 - (y + .5) * 180 / height, 6100) for x in range(width)] for y in range(height)])
    assert np.array_equal(actual, expected)


def test_short_dateline_corridor_never_reveals_greenwich_in_scalar_raster_or_browser():
    import json
    import shutil
    import subprocess
    from pathlib import Path
    march = on({'op': 'reveal', 'kind': 'path', 'radius_km': 100,
                'points': [[179, 0], [-179, 0]]})
    for radius in (3000., 6371., 10000.):
        assert not fog.visible(march, 0, 0, radius)
        assert not fog.raster_visibility(march, 1, 1, radius)[0, 0]
        assert fog.visible(march, 180, 0, radius) and fog.visible(march, -180, 0, radius)
    node = shutil.which('node')
    if not node:
        pytest.skip('Node required for browser mirror parity')
    script = f"const f=require({json.dumps(str(Path(__file__).resolve().parents[1] / 'web/campaign-fog.js'))});" + \
        f"const fog={json.dumps(march)};console.log(JSON.stringify([3000,6371,10000].map(r=>[f.visible(fog,0,0,r),f.visible(fog,180,0,r)])));"
    answer = subprocess.run([node, '-e', script], capture_output=True, text=True, check=True)
    assert json.loads(answer.stdout) == [[False, True]] * 3


def test_the_whole_world_is_one_area_walked_in_quarter_turns():
    world = on({"op": "reveal", "kind": "area", "points": [[-180, 90], [-90, 90], [0, 90], [90, 90], [180, 90],
                                                           [180, -90], [90, -90], [0, -90], [-90, -90], [-180, -90]]})
    assert all(fog.visible(world, lon, lat) for lon in (-179, -45, 0, 90, 179.5) for lat in (-80, 0, 80))


def test_areas_cross_the_date_line_and_paths_clear_a_corridor():
    seam = on({"op": "reveal", "kind": "area", "points": [[170, -5], [-170, -5], [-170, 5], [170, 5]]})
    assert fog.visible(seam, 179, 0) and fog.visible(seam, -179, 0) and not fog.visible(seam, 0, 0)
    march = on({"op": "reveal", "kind": "path", "radius_km": 100, "points": [[0, 0], [20, 0]]})
    # Halfway along the march, 80 km off it: seen. 200 km off it: not.
    assert fog.visible(march, 10, 0.72) and not fog.visible(march, 10, 1.8)
    assert not fog.visible(march, 25, 0)


def test_bad_shapes_are_refused_one_step_at_a_time():
    for bad in ({"op": "reveal", "kind": "area", "points": [[0, 0], [1, 1]]},
                {"op": "hide", "kind": "circle", "points": [[0, 0]], "radius_km": 10},
                {"op": "reveal", "kind": "circle", "points": [[0, 0]]}):
        with pytest.raises(ValueError):
            fog.clean_step(bad)
    kept = fog.clean({"enabled": True, "steps": [{"op": "reveal", "kind": "circle", "points": [[0, 0]],
                                                   "radius_km": 50}, {"op": "nonsense"}]})
    assert len(kept["steps"]) == 1


@pytest.fixture
def world(tmp_path):
    campaigns.update_campaigns(str(tmp_path), {"action": "create"})
    return str(tmp_path)


def act(world, **command):
    data = campaigns.update_campaigns(world, command)
    return next(row for row in data["campaigns"] if row["id"] == data["active_id"])


def test_a_seeing_token_clears_the_fog_where_it_stands_and_where_it_goes(world):
    act(world, action="set_fog", enabled=True)
    token = act(world, action="save_token", token={"name": "Scouts", "lat": 0, "lon": 0,
                                                   "reveal_km": 150})["tokens"][0]
    campaign = act(world, action="move_token", token_id=token["id"], lat=0, lon=5)
    campaign = act(world, action="move_token", token_id=token["id"], lat=2, lon=8)
    steps = campaign["fog"]["steps"]
    # One circle where it was placed, and one march that grew by a point a move.
    assert [(row["kind"], len(row["points"])) for row in steps] == [("circle", 1), ("path", 3)]
    assert fog.visible(campaign["fog"], 2.5, 0) and not fog.visible(campaign["fog"], 30, 30)
    # Something else revealed in between: the next move starts a new march.
    act(world, action="fog_step", step={"op": "reveal", "kind": "circle", "points": [[40, 40]], "radius_km": 50})
    campaign = act(world, action="move_token", token_id=token["id"], lat=3, lon=9)
    assert [row["kind"] for row in campaign["fog"]["steps"]] == ["circle", "path", "circle", "path"]
    # A token that does not see, or fog that is off, clears nothing.
    blind = act(world, action="save_token", token={"name": "Cart", "lat": 50, "lon": 50})["tokens"][-1]
    before = len(act(world, action="move_token", token_id=blind["id"], lat=51, lon=51)["fog"]["steps"])
    assert before == 4


def test_undoing_a_move_covers_the_way_it_went_again(world):
    act(world, action="set_fog", enabled=True)
    token = act(world, action="save_token", token={"name": "Scouts", "lat": 0, "lon": 0,
                                                   "reveal_km": 150})["tokens"][0]
    act(world, action="move_token", token_id=token["id"], lat=0, lon=5)
    act(world, action="advance_clock", days=1)
    campaign = act(world, action="move_token", token_id=token["id"], lat=0, lon=40)   # dragged too far
    assert fog.visible(campaign["fog"], 30, 0)
    data = campaigns.update_campaigns(world, {"action": "undo_token_move", "token_id": token["id"]})
    assert data["undo_move"] == {"token_id": token["id"], "fog": True, "fog_left": False}
    campaign = next(row for row in data["campaigns"] if row["id"] == data["active_id"])
    # Back where it stood, and the corridor past it is fog again; the first
    # day's march is kept.
    assert (campaign["tokens"][0]["lon"], campaign["tokens"][0]["lat"]) == (5, 0)
    assert not fog.visible(campaign["fog"], 30, 0) and fog.visible(campaign["fog"], 2.5, 0)
    # Undo the first move too: the march that move began goes with it.
    campaign = act(world, action="undo_token_move", token_id=token["id"])
    assert [row["kind"] for row in campaign["fog"]["steps"]] == ["circle"]
    assert not fog.visible(campaign["fog"], 4, 0)


def test_a_move_undone_after_another_reveal_leaves_that_reveal_and_says_so(world):
    act(world, action="set_fog", enabled=True)
    token = act(world, action="save_token", token={"name": "Scouts", "lat": 0, "lon": 0,
                                                   "reveal_km": 150})["tokens"][0]
    act(world, action="move_token", token_id=token["id"], lat=0, lon=5)
    act(world, action="fog_step", step={"op": "reveal", "kind": "circle", "points": [[40, 40]], "radius_km": 50})
    data = campaigns.update_campaigns(world, {"action": "undo_token_move", "token_id": token["id"]})
    assert data["undo_move"]["fog"] is False and data["undo_move"]["fog_left"] is True
    campaign = next(row for row in data["campaigns"] if row["id"] == data["active_id"])
    assert [row["kind"] for row in campaign["fog"]["steps"]] == ["circle", "path", "circle"]


def test_a_token_with_no_trail_can_undo_its_first_move(world):
    # A starter's or a template's party arrives with no trail.
    stored = campaigns.load_campaigns(world)
    stored["campaigns"][0]["tokens"] = [{"id": "token_party", "name": "The party", "lat": 1, "lon": 2, "trail": []}]
    campaigns.save_campaigns(world, stored)
    campaign = act(world, action="move_token", token_id="token_party", lat=3, lon=4)
    assert [(row["lat"], row["lon"]) for row in campaign["tokens"][0]["trail"]] == [(1, 2), (3, 4)]
    campaign = act(world, action="undo_token_move", token_id="token_party")
    assert (campaign["tokens"][0]["lat"], campaign["tokens"][0]["lon"]) == (1, 2)


def test_undo_reset_and_snapshots_put_the_fog_back(world):
    act(world, action="set_fog", enabled=True)
    act(world, action="fog_step", step={"op": "reveal", "kind": "circle", "points": [[0, 0]], "radius_km": 100})
    snapshot = act(world, action="capture_snapshot", label="Session 1")["snapshots"][-1]
    act(world, action="replace_fog", steps=[])
    campaign = act(world, action="restore_snapshot", snapshot_id=snapshot["id"])
    assert len(campaign["fog"]["steps"]) == 1
    # The snapshot keeps the fog through a save and a load.
    stored = json.load(open(os.path.join(world, campaigns.CAMPAIGN_FILE)))
    assert stored["campaigns"][0]["snapshots"][-1]["state"]["fog"]["steps"][0]["kind"] == "circle"
    with pytest.raises(ValueError):
        act(world, action="fog_step", step={"op": "reveal", "kind": "area", "points": [[0, 0]]})


def test_the_handout_is_fogged_and_leaves_out_places_under_the_fog(tmp_path, monkeypatch):
    from test_player_handout import _data, _world
    from world import player_handout
    world = _world(tmp_path, monkeypatch, fog={"enabled": True, "steps": [
        {"op": "reveal", "kind": "circle", "points": [[20, 10]], "radius_km": 300}]})
    page = player_handout.build(str(world))["html"]
    names = [row["name"] for row in _data(page)["places"]]
    # Anchor (20E 10N) is inside the reveal; the Glass Wood (5E 5N) is still fogged.
    assert names == ["Anchor"]
    assert 'mask="url(#campaign-fog-mask)"' in page and "<ellipse" in page


def test_the_browser_reads_the_fog_exactly_as_the_server_does():
    import random
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    rng = random.Random(4)
    steps = [{"op": "reveal", "kind": "area", "points": [[170, -20], [-160, -20], [-160, 25], [170, 25]]}]
    for _ in range(14):
        lon, lat = rng.uniform(-180, 180), rng.uniform(-70, 70)
        kind = rng.choice(["circle", "path", "area"])
        op = rng.choice(["reveal", "reveal", "cover"])
        if kind == "circle":
            steps.append({"op": op, "kind": kind, "points": [[lon, lat]], "radius_km": rng.uniform(100, 3000)})
        elif kind == "path":
            steps.append({"op": op, "kind": kind, "radius_km": rng.uniform(50, 800),
                          "points": [[lon + i * rng.uniform(-8, 8), lat + i * rng.uniform(-4, 4)] for i in range(4)]})
        else:
            size = rng.uniform(5, 40)
            steps.append({"op": op, "kind": kind, "points": [[lon, lat], [lon + size, lat],
                                                               [lon + size, lat + size / 2], [lon, lat + size / 2]]})
    value = on(*steps)
    points = [[rng.uniform(-180, 180), rng.uniform(-85, 85)] for _ in range(600)]
    module = Path(__file__).resolve().parents[1] / "web" / "campaign-fog.js"
    script = (f"const fog=require({json.dumps(str(module))});const data={json.dumps({'fog': value, 'points': points})};"
              "process.stdout.write(JSON.stringify(data.points.map(p=>fog.visible(data.fog,p[0],p[1]))));")
    browser = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    server = [fog.visible(value, lon, lat) for lon, lat in points]
    assert browser == server and 50 < sum(server) < 550


def test_a_move_is_timed_at_the_tokens_pace(world):
    party = act(world, action="save_token", token={"name": "The party", "lat": 0, "lon": 0})["tokens"][0]
    assert party["pace"] == "foot"                        # a party walks unless told otherwise
    data = campaigns.update_campaigns(world, {"action": "move_token", "token_id": party["id"], "lat": 0, "lon": 2})
    move = data["move"]
    # Two degrees of the equator on an Earth-sized world, 27 km a day on foot.
    assert move["token_id"] == party["id"] and move["pace"] == "foot"
    # QA116S round 7: the clock takes the trip rounded up, so the party arrives (8.2 days is 9).
    assert 222 < move["km"] < 223 and move["days"] == 8.2 and move["clock_days"] == 9
    mounted = act(world, action="save_token", token={**party, "pace": "horse"})["tokens"][0]
    assert mounted["pace"] == "horse"
    data = campaigns.update_campaigns(world, {"action": "move_token", "token_id": party["id"], "lat": 0, "lon": 2.1})
    assert data["move"]["pace"] == "horse" and data["move"]["clock_days"] == 0   # an afternoon's ride
    # Kinds travel as they would; a marker and a token told so take no time.
    fleet = act(world, action="save_token", token={"name": "Fleet", "kind": "fleet", "lat": 0, "lon": 0})["tokens"][-1]
    marker = act(world, action="save_token", token={"name": "Here", "kind": "marker", "lat": 0, "lon": 0})["tokens"][-1]
    still = act(world, action="save_token", token={"name": "Camp", "pace": "", "lat": 0, "lon": 0})["tokens"][-1]
    assert (fleet["pace"], marker["pace"], still["pace"]) == ("ship", "", "")
    for token in (marker, still):
        assert "move" not in campaigns.update_campaigns(world, {"action": "move_token", "token_id": token["id"], "lat": 1, "lon": 1})
    # An unknown pace is the kind's own.
    assert act(world, action="save_token", token={"name": "Odd", "pace": "teleport", "lat": 0, "lon": 0})["tokens"][-1]["pace"] == "foot"
