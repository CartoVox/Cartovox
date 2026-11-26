"""The war animator: routed legs, late arrivals, morphing frontlines, the
strength ticker against battle results, and the export's frame hand-off
(world/campaign_war.py, web/war-timeline.js, world/animation_exports.py)."""
import threading
from io import BytesIO
from pathlib import Path

from PIL import Image

from tests.node_helpers import run_commonjs
from world import animation_exports, campaign_war

ROOT = Path(__file__).resolve().parents[1]
TIMELINE = ROOT / "web" / "war-timeline.js"


class FixedRouter:
    """Legs of a fixed length and pace, every one routed."""

    def __init__(self, days):
        self.days = days

    def leg(self, a, b, mode):
        return ({"path": [[a["lon"], a["lat"]], [(a["lon"] + b["lon"]) / 2, a["lat"]], [b["lon"], b["lat"]]],
                 "km": self.days * 18.0, "days": self.days}, True)


def place(name, lon, lat, place_id=""):
    return {"place_id": place_id, "name": name, "lat": lat, "lon": lon}


def war(**extra):
    row = {"title": "The Reed War",
           "sides": [{"id": "north", "name": "North"}, {"id": "south", "name": "South"}],
           "units": [{"id": "u1", "name": "Guard", "side_id": "north", "kind": "army", "source_id": "reg_1",
                      "units": {"infantry": 900, "cavalry": 100},
                      "keyframes": [{"day": 0, **place("Ash", 0.0, 0.0, "C1")},
                                    {"day": 10, **place("Bell", 4.0, 0.0, "t2")}]},
                     {"id": "u2", "name": "Fleet", "side_id": "south", "kind": "fleet",
                      "units": {"warships": 4, "crew": 400, "marines": 200}, "keyframes": []}]}
    row.update(extra)
    return campaign_war.clean_war(row)


def label(day):
    return f"Day {day + 1}"


def test_a_leg_sets_out_on_its_day_and_arrives_after_the_route_s_travel_days():
    legs, warnings = campaign_war.unit_legs(war()["units"][0], FixedRouter(6.0), label)
    assert [(leg["depart_day"], leg["arrive_day"], leg["late"]) for leg in legs] == [(0.0, 6.0, False)]
    assert legs[0]["arrival_label"] == "Day 7"
    assert warnings == []
    # On the page the unit is the share of the way gone that the share of
    # the leg's days gone says, and waits where it arrived.
    plan = {"units": [{"keyframes": war()["units"][0]["keyframes"], "legs": legs}]}
    where = run_commonjs(TIMELINE, f"""
      const unit = {__import__('json').dumps(plan['units'][0])};
      return [api.unitAt(unit, -1), api.unitAt(unit, 3), api.unitAt(unit, 8)];
    """)
    assert where[0] is None
    assert where[1]["moving"] and abs(where[1]["lon"] - 2.0) < 1e-6 and where[1]["fraction"] == 0.5
    assert not where[2]["moving"] and where[2]["lon"] == 4.0


def test_a_dated_place_too_far_to_reach_is_warned_with_the_day_it_arrives_instead():
    legs, warnings = campaign_war.unit_legs(war()["units"][0], FixedRouter(14.2), label)
    assert legs[0]["late"] and legs[0]["arrive_day"] == 14.2
    assert len(warnings) == 1 and warnings[0]["kind"] == "late"
    text = warnings[0]["text"]
    assert text == "Guard cannot reach Bell by Day 11: the way takes 14.2 days, so it arrives on Day 16."
    assert warnings[0]["i18n"]["text"]["key"].startswith("{unit} cannot reach {place}")
    # The next leg sets out from the late arrival, not the dated day.
    unit = war()["units"][0]
    unit["keyframes"].append({"day": 12, **place("Cairn", 8.0, 0.0)})
    legs, warnings = campaign_war.unit_legs(unit, FixedRouter(14.2), label)
    assert legs[1]["depart_day"] == 14.2 and len(warnings) == 2


def test_a_frontline_morphs_from_one_dated_line_to_the_next():
    shape = campaign_war.clean_war({"shapes": [{"kind": "frontline", "versions": [
        {"day": 20, "points": [[0, 10], [10, 10], [5, 5]]},
        {"day": 0, "points": [[0, 0], [10, 0]]}]}]})["shapes"][0]
    assert [version["day"] for version in shape["versions"]] == [0, 20]
    lines = run_commonjs(TIMELINE, f"""
      const shape = {__import__('json').dumps(shape)};
      return [api.frontlineAt(shape, -1), api.frontlineAt(shape, 0), api.frontlineAt(shape, 10),
              api.frontlineAt(shape, 30)];
    """)
    assert lines[0] is None
    # Day 0 is the first line resampled; day 30 the last line as drawn.
    assert lines[1][0] == [0, 0] and lines[1][-1] == [10, 0]
    assert lines[3] == [[0, 10], [10, 10], [5, 5]]
    # Halfway, each point is halfway between the lines at the same share of their length.
    first, middle = lines[2][0], lines[2][len(lines[2]) // 2]
    assert first == [0, 5]
    assert all(0 <= point[1] <= 10 for point in lines[2])
    assert abs(middle[1] - 5.0) < 1.0


def battle_record(lost_north=230, lost_south=410):
    return {"id": "battle_1", "title": "Battle by Bell", "day": 8,
            "place": {"lat": 0.0, "lon": 4.0},
            "setup": {"sides": [
                {"id": "side_1", "name": "Northern host", "contingents": [{"id": "k1", "source": "saved", "source_id": "reg_1"}]},
                {"id": "side_2", "name": "South", "contingents": [{"id": "k2", "source": "custom"}]}]},
            "result": {"outcome": "victory", "winner": "side_1", "sides": [
                {"side": "side_1", "name": "Northern host", "start_people": 1000, "lost_people": lost_north,
                 "contingents": [{"id": "k1", "lost": {"infantry": lost_north}}]},
                {"side": "side_2", "name": "South", "start_people": 800, "lost_people": lost_south,
                 "contingents": [{"id": "k2", "lost": {"infantry": lost_south}}]}]}}


def test_the_ticker_drops_each_side_by_its_battle_losses_on_the_battle_s_day():
    row = war(battles=[{"battle_id": "battle_1"}, {"battle_id": "battle_gone"}])
    campaign = {"battles": [battle_record()]}
    battles, warnings = campaign_war.battles_of(row, campaign)
    assert [w["kind"] for w in warnings] == ["battle"]
    # The northern side is found by its saved regiment, the southern by its name.
    assert {side["battle_side"]: side["war_side"] for side in battles[0]["sides"]} == {"side_1": "north", "side_2": "south"}
    assert battles[0]["winner_side"] == "north" and battles[0]["losses"] == {"u1": 230}
    ticker = campaign_war.ticker(row, battles)
    assert ticker == [{"side_id": "north", "start": 1000, "steps": [{"day": 8, "strength": 770, "battle_id": "battle_1"}]},
                      {"side_id": "south", "start": 600, "steps": [{"day": 8, "strength": 190, "battle_id": "battle_1"}]}]
    assert campaign_war.strength_on(ticker, "north", 7.9) == 1000
    assert campaign_war.strength_on(ticker, "north", 8) == 770
    # The page reads the same numbers, and the unit's own strength drops too.
    plan = {"ticker": ticker, "battles": battles}
    read = run_commonjs(TIMELINE, f"""
      const plan = {__import__('json').dumps(plan)};
      return [api.sideStrength(plan, 'north', 5), api.sideStrength(plan, 'north', 9), api.sideStrength(plan, 'south', 9),
              api.unitStrength(plan, {{id: 'u1', strength: 1000}}, 9)];
    """)
    assert read == [1000, 770, 190, 770]
    # A side the game master names in the war wins over the match by name.
    row = war(battles=[{"battle_id": "battle_1", "sides": {"side_2": "north"}}])
    battles, _ = campaign_war.battles_of(row, campaign)
    assert campaign_war.ticker(row, battles)[0]["steps"][0]["strength"] == 1000 - 230 - 410


def test_wars_are_kept_in_the_campaign_and_survive_a_reread(tmp_path):
    from world.campaign import load_campaigns, update_campaigns
    update_campaigns(str(tmp_path), {"action": "create", "name": "Table"})
    data = update_campaigns(str(tmp_path), {"action": "save_war", "war": {"title": "The Reed War",
                                                                          "units": war()["units"]}})
    war_id = data["war_id"]
    kept = load_campaigns(str(tmp_path))["campaigns"][0]["wars"]
    assert [row["id"] for row in kept] == [war_id] and kept[0]["units"][0]["keyframes"][1]["name"] == "Bell"
    # An ordinary campaign update never overwrites the wars.
    update_campaigns(str(tmp_path), {"action": "update", "updates": {"wars": []}})
    assert load_campaigns(str(tmp_path))["campaigns"][0]["wars"][0]["id"] == war_id
    update_campaigns(str(tmp_path), {"action": "delete_war", "war_id": war_id})
    assert load_campaigns(str(tmp_path))["campaigns"][0]["wars"] == []


def test_a_rebuild_moves_a_war_s_marks_with_the_places_they_stand_on():
    from world.rebuild_follow import _Tally, _follow_war

    class Anchors:
        def follow(self, lat, lon):
            if (lat, lon) == (0.0, 4.0):
                return "move", (0.5, 4.5), "Bell"
            return "none", (lat, lon), None

    row = war(shapes=[{"kind": "siege", "place": place("Bell", 4.0, 0.0, "t2"), "from_day": 3}])
    tally = _Tally()
    _follow_war(row, Anchors(), tally)
    assert row["units"][0]["keyframes"][1]["lat"] == 0.5 and row["shapes"][0]["place"]["lon"] == 4.5


def test_war_frames_stream_to_the_encoder_at_1080p_video_and_720p_gif(tmp_path):
    source = tmp_path / "world"
    source.mkdir()
    video = animation_exports.prepare(str(source), str(tmp_path / "out"), "animation_" + "a" * 32,
                                      {"kind": "war", "format": "mp4", "fps": 24, "seconds": 3})
    assert (video.width, video.options["height"], video.frames) == (1920, 1080, 72)
    spec = animation_exports.prepare(str(source), str(tmp_path / "out"), "animation_" + "b" * 32,
                                     {"kind": "war", "format": "gif", "fps": 10, "seconds": 3, "title": "The Reed War"})
    assert (spec.width, spec.options["height"], spec.frames, spec.fps) == (1280, 720, 30, 10)
    try:
        animation_exports.prepare(str(source), str(tmp_path / "out"), "animation_" + "c" * 32,
                                  {"kind": "war", "format": "gif", "fps": 30})
        raise AssertionError("a GIF at 30 frames a second was taken")
    except ValueError as error:
        assert "10 / 12 / 15" in str(error)
    animation_exports.open_frames(spec)
    result = {}
    worker = threading.Thread(target=lambda: result.update(animation_exports.export_animation(spec)))
    worker.start()
    for index in range(spec.frames):
        frame = Image.new("RGB", (1280, 720), (20 + index * 6, 40, 60))
        data = BytesIO()
        frame.save(data, "JPEG", quality=85)
        import base64
        animation_exports.offer_frame(spec.animation_id, index, base64.b64encode(data.getvalue()).decode())
    worker.join(60)
    animation_exports.close_frames(spec.animation_id)
    assert result["frames"] == 30 and result["animation"].endswith("animation.gif")
    with Image.open(tmp_path / "out" / spec.animation_id / "animation.gif") as saved:
        assert saved.n_frames == 30 and saved.size == (1280, 720)


def test_an_export_holds_the_title_card_then_plays_the_war_first_day_to_last():
    plan = {"start_day": 10, "end_day": 40}
    days = run_commonjs(TIMELINE, f"""
      const plan = {__import__('json').dumps(plan)};
      const frames = 100, fps = 10, title = api.titleFrameCount(frames, fps, true);
      return [title, api.frameDay(plan, 0, frames, title), api.frameDay(plan, title, frames, title),
              api.frameDay(plan, frames - 1, frames, title), api.titleWeight(0, title, fps), api.titleWeight(title, title, fps),
              api.titleFrameCount(frames, fps, false)];
    """)
    assert days == [20, 10, 10, 40, 1, 0, 0]
