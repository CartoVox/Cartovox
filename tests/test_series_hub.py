"""Tests for B15 Series hub: storage, transit diagrams, cross-world links, and calendar anchors."""

from __future__ import annotations

import json
import os
import pytest

from studio_routes.series import get_series, get_series_diagram, post_series
from studio_routes.world_read import dispatch_world_read_route
from world import series_hub, sky_dates
from world.manuscript import books as ms_books
from world.manuscript import check_report


def _seed_two_worlds(tmp_path):
    data_dir = tmp_path / "data"
    worlds_dir = data_dir / "worlds"
    w1 = worlds_dir / "world_a"
    w2 = worlds_dir / "world_b"
    w1.mkdir(parents=True)
    w2.mkdir(parents=True)

    (w1 / "world.json").write_text(json.dumps({"id": "world_a", "name": "Aethel"}), encoding="utf-8")
    (w1 / "world_config.json").write_text(json.dumps({"name": "Aethel", "year_length_days": 360, "day_length_hours": 24}), encoding="utf-8")
    (w1 / "world_summary.json").write_text(json.dumps({}), encoding="utf-8")
    (w1 / "world_lore.json").write_text(json.dumps({"settlements": [{"id": "s1", "name": "Sunhaven", "summary": "Capital port."}]}), encoding="utf-8")

    (w2 / "world.json").write_text(json.dumps({"id": "world_b", "name": "Vespera"}), encoding="utf-8")
    (w2 / "world_config.json").write_text(json.dumps({"name": "Vespera", "year_length_days": 400, "day_length_hours": 24}), encoding="utf-8")
    (w2 / "world_lore.json").write_text(json.dumps({"settlements": [{"id": "s2", "name": "Starfall", "summary": "Orbital citadel."}]}), encoding="utf-8")
    (w2 / "codex" / "characters").mkdir(parents=True)
    (w2 / "codex" / "characters" / "Lyra.md").write_text("# Lyra\nNavigator of the Vespera reach.", encoding="utf-8")
    return str(data_dir), str(worlds_dir), str(w1), str(w2)


def test_series_crud_multi_membership_and_diagrams(tmp_path):
    data_dir, worlds_dir, _w1, _w2 = _seed_two_worlds(tmp_path)

    # Create two series; world_a belongs to both.
    res1 = series_hub.create_series("Shattered Sector", style="star_sector", worlds=["world_a", "world_b"],
                                    base=data_dir, worlds_dir=worlds_dir)
    sid1 = res1["active_id"]
    res2 = series_hub.create_series("Planar Echo", style="planar_transit", worlds=["world_a"],
                                    base=data_dir, worlds_dir=worlds_dir)
    sid2 = res2["active_id"]

    assert len(series_hub.series_for_world("world_a", base=data_dir)) == 2
    assert os.path.isfile(os.path.join(data_dir, "series", "series.json"))

    # Rename, add/remove routes, export SVG and PDF across styles.
    series_hub.rename_series(sid1, "Shattered Reach", base=data_dir, worlds_dir=worlds_dir)
    series_hub.save_diagram(sid1, style="sea_routes", routes=[
        {"from_world": "world_a", "to_world": "world_b", "name": "Salt Crossing", "travel_time": "14 days"},
    ], base=data_dir, worlds_dir=worlds_dir)

    svg = series_hub.diagram_svg(sid1, base=data_dir, worlds_dir=worlds_dir)
    assert "<svg" in svg
    assert "Shattered Reach" in svg
    assert "Salt Crossing (14 days)" in svg
    assert "Aethel" in svg and "Vespera" in svg

    pdf = series_hub.diagram_pdf(sid1, base=data_dir, worlds_dir=worlds_dir)
    assert pdf.startswith(b"%PDF-") and len(pdf) > 1000

    # Delete second series cleanly.
    after_del = series_hub.delete_series(sid2, base=data_dir, worlds_dir=worlds_dir)
    assert [s["id"] for s in after_del["series"]] == [sid1]


def test_cross_world_links_and_manuscript_continuity(tmp_path, monkeypatch):
    data_dir, worlds_dir, w1, _w2 = _seed_two_worlds(tmp_path)
    monkeypatch.setenv("CARTOVOX_DATA_DIR", data_dir)

    created = series_hub.create_series("Twin Worlds", worlds=["world_a", "world_b"], base=data_dir, worlds_dir=worlds_dir)
    assert created["active_id"]

    # Valid cross-world links to a character Markdown page and a settlement in Vespera.
    ok_char = series_hub.resolve_cross_link(w1, "Vespera::Lyra", base=data_dir, worlds_dir=worlds_dir)
    assert ok_char and ok_char["resolved"] is True
    assert ok_char["world_name"] == "Vespera"
    assert "Navigator" in ok_char["markdown"]

    ok_place = series_hub.resolve_cross_link(w1, "Vespera::Starfall", base=data_dir, worlds_dir=worlds_dir)
    assert ok_place and ok_place["resolved"] is True
    assert ok_place["title"] == "Starfall"

    # Broken cross-world link is flagged.
    broken = series_hub.resolve_cross_link(w1, "Vespera::NonexistentCity", base=data_dir, worlds_dir=worlds_dir)
    assert broken and broken["resolved"] is False

    # Manuscript continuity report honours valid [[Vespera::Lyra]] and flags broken [[Vespera::Ghost]].
    book = ms_books.create_book(w1, "Void Charter")
    bid = book["id"]
    book = ms_books.create_chapter(w1, bid, "One")
    ch = book["chapters"][-1]["file"]
    ms_books.save_chapter(w1, bid, ch, "She wrote to [[Vespera::Lyra]] and warned of [[Vespera::Ghost]].")

    # Point manager.worlds_dir to our temp worlds_dir for check_report.
    monkeypatch.setattr("world.series_hub._worlds_root", lambda base=None, wd=None: tmp_path / "data" / "worlds")
    monkeypatch.setattr("world.series_hub._root", lambda base=None: tmp_path / "data" / "series")
    report = check_report.continuity_report(w1, bid)
    unresolved = report["chapters"][0]["unresolved_links"]
    targets = [u["target"] for u in unresolved]
    assert "Vespera::Lyra" not in targets
    assert "Vespera::Ghost" in targets

    # The route, called as the server calls it: a parsed query, through the registry.
    def follow(**query):
        return dispatch_world_read_route("/api/worlds/world_a/series/resolve",
                                         query=query, worlds_root=worlds_dir)

    r_ok = follow(target=["Vespera::Lyra"])
    assert r_ok.status == 200 and r_ok.body["resolved"] is True
    assert follow(target=["Vespera::Ghost"]).status == 404
    for refused in (follow(), follow(target=["No separator"])):
        assert refused.status == 400 and "World" in refused.body["error"]


def test_shared_calendar_anchors_and_sky_dates_conversion(tmp_path, monkeypatch):
    data_dir, worlds_dir, w1, _w2 = _seed_two_worlds(tmp_path)
    monkeypatch.setattr("world.series_hub._worlds_root", lambda base=None, wd=None: tmp_path / "data" / "worlds")
    monkeypatch.setattr("world.series_hub._root", lambda base=None: tmp_path / "data" / "series")

    created = series_hub.create_series("Twin Worlds", worlds=["world_a", "world_b"])
    sid = created["active_id"]
    # Anchor: Aethel Year 10, Day 5 == Vespera Year 42, Day 100
    series_hub.save_anchor(sid, {
        "world_a": "world_a", "year_a": 10, "day_a": 5,
        "world_b": "world_b", "year_b": 42, "day_b": 100,
        "label": "Gate Opening",
    })

    # 10 days later in Aethel (Year 10, Day 15) -> Vespera Year 42, Day 110
    abs_day = (10 - 1) * 360 + (15 - 1)
    peer_dates = series_hub.convert_series_moment(w1, abs_day)
    assert len(peer_dates) == 1
    assert peer_dates[0]["world_name"] == "Vespera"
    assert peer_dates[0]["year"] == 42
    assert peer_dates[0]["day"] == 110

    # Top-level HTTP routes work cleanly.
    r_list = get_series({})
    assert r_list.status == 200 and len(r_list.body["series"]) == 1
    r_svg = get_series_diagram({"id": [sid], "format": ["svg"]})
    assert r_svg.status == 200 and b"<svg" in r_svg.body
    r_post = post_series({"action": "rename", "id": sid, "name": "Renamed Reach"})
    assert r_post.status == 200 and r_post.body["series"][0]["name"] == "Renamed Reach"
