"""A campaign's atlas for its players, with nothing they have not been shown.

The proof is the output: every plate is drawn for real, the book is bound
for real, and no hidden name or id appears in any label offered to the
plates, in the book's text, in its metadata or in the files kept beside it.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from world import atlas, atlas_legend, deferred_atlas, player_atlas
from world.config import CONFIG
from world.labels import LabelPlacer
from world.sphere import Grid

pypdf = pytest.importorskip("pypdf")

HEIGHT, WIDTH = 36, 72


def _lat(row):
    return 90.0 - (row + 0.5) * 180.0 / HEIGHT


def _lon(col):
    return -180.0 + (col + 0.5) * 360.0 / WIDTH


def _place(row, col, **extra):
    return {"row": row, "col": col, "lat": _lat(row), "lon": _lon(col), **extra}


# Anchor is a shown capital; Hollowmere a capital under the fog; Gloomhaven
# and Brinewick are of a category players are not shown. The Glass Wood is a
# revealed place of power, the Sunken Crown an unrevealed one.
HIDDEN = ("Hollowmere", "Gloomhaven", "Brinewick", "The Sunken Crown", "Hidden Door")
HIDDEN_IDS = ("C2", "s1", "t1", "P1", "pin_1")
CAPITALS = [_place(12, 20), _place(24, 52)]
SEAT = _place(20, 30)
TOWN = _place(16, 40, suitability=0.9)
POWERS = [{"kind": "fungal", "fantasy_id": 3, "name": "Fungal forest", "lat": _lat(26), "lon": _lon(30),
           "area_km2": 9e6, "radius_km": 900.0, "theme": "fungal"},
          {"kind": "feywood", "fantasy_id": 4, "name": "Silverwood", "lat": _lat(12), "lon": _lon(26),
           "area_km2": 9e6, "radius_km": 900.0, "theme": "fey"}]


def _inputs():
    grid = Grid(WIDTH, HEIGHT, 6371.0)
    land = np.zeros((HEIGHT, WIDTH), dtype=bool)
    land[6:31, 8:65] = True
    elevation = np.where(land, 520.0, -2400.0)
    realm = np.full(land.shape, -1, dtype=np.int16)
    realm[land & (np.arange(WIDTH) < 36)] = 0
    realm[land & (np.arange(WIDTH) >= 36)] = 1
    fid = np.zeros(land.shape, dtype=np.int16)
    fid[22:30, 26:35] = 3          # the Sunken Crown's fungal ground
    fid[9:15, 22:30] = 4           # the Glass Wood's silver ground
    names = {
        "world": "Variant World",
        "continents": {"L1": "Testland"},
        "realms": {"C1": "Coastreach", "C2": "Duskmark"},
        "cities": {"C1": "Anchor", "C2": "Hollowmere", "s1": "Gloomhaven", "t1": "Brinewick"},
        "powers": {"P1": "The Sunken Crown", "P2": "The Glass Wood"},
        "ocean_sites": [], "water_sites": [], "lake_sites": [], "ranges": {}, "rivers": {},
    }
    summary = {"names": names, "atlas_plates": [
        {"kind": "world", "file": "00-world", "title": "Variant World", "mode": "world",
         "region": [-90, 90, -180, 180], "width_px": 420, "variant": "named"},
        {"kind": "region", "file": "12-hollowmere-reach", "title": "Hollowmere Reach", "mode": "region",
         "region": [-60, 40, -110, 20], "width_px": 420, "variant": "named"}]}
    return {
        "summary": summary,
        "cfg": replace(CONFIG, atlas_supersample=1, atlas_memory_guard=False, atlas_margin=True,
                       draw_leylines=True),
        "grid": grid, "elevation": elevation, "land": land,
        "biome_id": np.zeros_like(realm), "canopy": np.zeros_like(elevation),
        "hydrology": SimpleNamespace(is_river=np.zeros_like(land), drainage_km2=np.zeros_like(elevation),
                                     lake=np.zeros_like(land), salt_pan=np.zeros_like(land),
                                     rivers=[], river_reaches=[], deltas=[]),
        "civilization": SimpleNamespace(cradles=[dict(row) for row in CAPITALS],
                                        secondary=[dict(SEAT)], towns=[dict(TOWN)]),
        "settlement": SimpleNamespace(realm=realm, roads=[], road_class=[], road_ends=[], sea_lanes=[],
                                      sea_lane_ends=[], sea_lane_roles=[], forts=[]),
        "fantasy": SimpleNamespace(id_map=fid, intensity=(fid > 0).astype(np.float32),
                                   regions=[dict(row) for row in POWERS],
                                   leylines=[[[POWERS[0]["lat"], POWERS[0]["lon"]],
                                              [POWERS[1]["lat"], POWERS[1]["lon"]]]]),
        "tectonics": SimpleNamespace(btype=np.zeros_like(realm), hotspot_mask=None, ridge_skeleton_mask=None),
        "names": names,
    }


OVERLAY = {"planet": {"radius_km": 6371.0}, "features": [
    {"id": "C1", "name": "Anchor", "category": "capitals", "lat": _lat(12), "lon": _lon(20)},
    {"id": "C2", "name": "Hollowmere", "category": "capitals", "lat": _lat(24), "lon": _lon(52)},
    {"id": "s1", "name": "Gloomhaven", "category": "settlements", "lat": _lat(20), "lon": _lon(30)},
    {"id": "t7", "name": "Brinewick", "category": "settlements", "lat": _lat(16), "lon": _lon(40)},
    {"id": "P1", "name": "The Sunken Crown", "category": "wonders", "lat": _lat(26), "lon": _lon(30)},
    {"id": "P2", "name": "The Glass Wood", "category": "wonders", "lat": _lat(12), "lon": _lon(26)},
    {"id": "pin_1", "name": "Hidden Door", "category": "story_pins", "lat": _lat(13), "lon": _lon(21)},
]}


def _campaign(fog=True):
    reveal = [{"op": "reveal", "kind": "circle", "points": [[_lon(22), _lat(12)]], "radius_km": 2500}]
    return {"id": "c1", "name": "Table", "player_title": "The Known Coast",
            "player_summary": "What the party has seen from the ship.",
            "visible_lore_categories": ["capitals", "wonders", "story_pins"],
            "revealed_feature_ids": ["P2"],
            "fog": {"enabled": fog, "steps": reveal}}


@pytest.fixture()
def world(tmp_path, monkeypatch):
    (tmp_path / "exports").mkdir()
    (tmp_path / "world.json").write_text(json.dumps({"name": "Variant World", "seed": 17, "active_revision": "r1"}))
    (tmp_path / "world_brief.json").write_text(json.dumps({"thesis": "The Sunken Crown wakes."}))
    (tmp_path / "world_config.json").write_text(json.dumps({"width": WIDTH, "height": HEIGHT, "seed": 17}))
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": {"world": "Variant World"}}))
    monkeypatch.setattr(deferred_atlas, "_saved_atlas_inputs", lambda _w, _q="": _inputs())
    monkeypatch.setattr(atlas_legend, "legend_inputs", lambda _w: _inputs())
    monkeypatch.setattr(player_atlas, "build_lore_overlay", lambda _w: OVERLAY)
    offered = []
    for method in ("point", "area", "curve"):
        original = getattr(LabelPlacer, method)

        def record(self, first, text, *args, _original=original, **kwargs):
            offered.append(str(text))
            return _original(self, first, text, *args, **kwargs)
        monkeypatch.setattr(LabelPlacer, method, record)
    return tmp_path, offered


def _write(tmp_path, campaign):
    (tmp_path / "campaigns.json").write_text(json.dumps({"active_id": "c1", "campaigns": [campaign]}))


def _leaks(text):
    found = [name for name in HIDDEN if name in text]
    found += [ident for ident in HIDDEN_IDS if re.search(rf"\b{re.escape(ident)}\b", text)]
    return found


def test_the_party_sees_only_what_it_was_shown(world):
    tmp_path, _offered = world
    campaign = _campaign()
    shown = [row for row in OVERLAY["features"] if row["id"] in ("C1", "P2")]
    filtered, hidden = player_atlas.player_inputs(_inputs(), campaign, shown)
    assert hidden == {"Hollowmere", "Gloomhaven", "Brinewick", "The Sunken Crown"}
    # Realms are keyed by their capital's number, so only names are checked here.
    assert [name for name in HIDDEN if name in json.dumps(filtered["names"])] == []
    civ = filtered["civilization"]
    # Anchor keeps its place; the rest are off every sheet, and the realms
    # keep their numbers, so Duskmark is still Duskmark.
    assert civ.cradles[0]["row"] == 12 and civ.cradles[1]["row"] == player_atlas.OFF_THE_MAP
    assert civ.secondary[0]["row"] == civ.towns[0]["row"] == player_atlas.OFF_THE_MAP
    assert filtered["names"]["realms"] == {"C1": "Coastreach", "C2": "Duskmark"}
    fantasy = filtered["fantasy"]
    assert not (fantasy.id_map == 3).any() and (fantasy.id_map == 4).sum() == 48
    assert fantasy.regions[0]["fantasy_id"] == 0 and fantasy.regions[0]["name"] == ""
    assert fantasy.leylines == []      # it ran to the Sunken Crown


def test_the_bound_book_names_nothing_hidden(world):
    tmp_path, offered = world
    _write(tmp_path, _campaign())
    drawn = player_atlas.render_plates(str(tmp_path), "c1")
    assert drawn["state"] == "complete" and drawn["hidden_count"] == 4
    result = player_atlas.export(str(tmp_path), "c1")
    assert result["plates"] == 2 and result["fogged"] and result["state"] == "complete"
    # Every label the plates were offered: none hidden, the known ones there.
    assert offered and _leaks("\n".join(offered)) == []
    assert "Anchor" in offered and "The Glass Wood" in offered
    reader = pypdf.PdfReader(result["path"])
    text = "\n".join(page.extract_text() for page in reader.pages)
    metadata = json.dumps({str(key): str(value) for key, value in (reader.metadata or {}).items()})
    assert _leaks(text) == [] and _leaks(metadata) == []
    assert "The Known Coast" in text and "What the party has seen from the ship." in text
    # The plate named for a hidden town is renamed; the author's thesis is not printed.
    assert "Region" in text and "wakes" not in text
    kept = tmp_path / "exports" / "player-atlas" / "c1"
    files = "\n".join(path.name for path in kept.rglob("*"))
    assert _leaks(files) == [] and _leaks((kept / "plates.json").read_text()) == []
    # The author's own plates were not touched, nor their audits kept.
    assert not (tmp_path / "plates").exists()
    assert not any("player-atlas" in key for key in atlas.PLATE_AUDITS)


def test_a_second_download_reuses_the_plates_until_the_rules_change(world):
    tmp_path, _offered = world
    _write(tmp_path, _campaign())
    # Binding never draws: before the job has run there is nothing to bind.
    with pytest.raises(player_atlas.NotDrawn):
        player_atlas.export(str(tmp_path), "c1")
    assert not player_atlas.render_plates(str(tmp_path), "c1")["reused"]
    assert player_atlas.render_plates(str(tmp_path), "c1")["reused"]
    assert player_atlas.export(str(tmp_path), "c1", page="a3")["state"] == "complete"
    campaign = _campaign()
    campaign["revealed_feature_ids"] = ["P1", "P2"]
    _write(tmp_path, campaign)
    # New rules: the old plates would say too little, so they are not bound.
    with pytest.raises(player_atlas.NotDrawn):
        player_atlas.export(str(tmp_path), "c1")
    assert not player_atlas.render_plates(str(tmp_path), "c1")["reused"]


def test_an_unrevealed_place_leaves_no_colour_and_the_fog_veils_the_rest(world):
    tmp_path, _offered = world
    _write(tmp_path, _campaign(fog=False))
    player_atlas.render_plates(str(tmp_path), "c1")
    plate = np.asarray(Image.open(next((tmp_path / "exports" / "player-atlas" / "c1" / "plates").glob("00-*.png"))))
    inputs = _inputs()
    author = tmp_path / "author.png"
    atlas.render_atlas(inputs["grid"], inputs["cfg"], inputs["elevation"], inputs["land"], inputs["hydrology"],
                       inputs["biome_id"], inputs["canopy"], str(author), civ=inputs["civilization"],
                       fantasy=inputs["fantasy"], settle=inputs["settlement"], tec=inputs["tectonics"],
                       names=inputs["names"], region=(-90, 90, -180, 180), width_px=420,
                       title="Variant World", mode="world", seed=inputs["cfg"].seed)
    drawn = np.asarray(Image.open(author))
    scale = drawn.shape[1] / WIDTH

    def patch(image, rows, cols):
        return image[int(rows[0] * scale):int(rows[1] * scale), int(cols[0] * scale):int(cols[1] * scale)].astype(float)

    fungal = (np.array((140, 92, 148)))
    crown = (24, 28), (28, 33)
    # The author's plate is tinted fungal there; the players' is not.
    author_gap = np.abs(patch(drawn, *crown) - fungal).mean()
    player_gap = np.abs(patch(plate, *crown) - fungal).mean()
    assert player_gap > author_gap + 10
    # With the fog on, what lies beyond the party's reach is paper.
    _write(tmp_path, _campaign(fog=True))
    player_atlas.render_plates(str(tmp_path), "c1")
    fogged = np.asarray(Image.open(next((tmp_path / "exports" / "player-atlas" / "c1" / "plates").glob("00-*.png"))))
    far = patch(fogged, (26, 30), (56, 62))
    assert np.abs(far - player_atlas.VEIL).mean() < 25
    near = patch(fogged, (11, 14), (19, 23))
    assert np.abs(near - player_atlas.VEIL).mean() > 25


def test_a_world_without_plates_is_refused(world, monkeypatch):
    tmp_path, _offered = world
    _write(tmp_path, _campaign())
    inputs = _inputs()
    inputs["summary"] = {**inputs["summary"], "atlas_plates": []}
    monkeypatch.setattr(deferred_atlas, "_saved_atlas_inputs", lambda _w, _q="": inputs)
    with pytest.raises(FileNotFoundError):
        player_atlas.render_plates(str(tmp_path), "c1")
    with pytest.raises(KeyError):
        player_atlas.render_plates(str(tmp_path), "nobody")


def test_a_plate_that_runs_out_of_memory_is_deferred_and_tried_again_smaller(world, monkeypatch):
    tmp_path, _offered = world
    _write(tmp_path, _campaign())
    real = atlas.render_atlas
    calls = []

    def short_of_memory(*args, **kwargs):
        plate_name = os.path.basename(args[7])
        calls.append((plate_name, kwargs.get("budget_bytes")))
        if "region" in plate_name and len(calls) < 3:
            raise MemoryError("1.9 GiB needed")
        return real(*args, **kwargs)
    monkeypatch.setattr(atlas, "render_atlas", short_of_memory)
    monkeypatch.setattr("world.performance.plate_budget", lambda cfg: 3 * 1024 ** 3)
    first = player_atlas.render_plates(str(tmp_path), "c1")
    assert first["state"] == "partial" and [row["title"] for row in first["deferred"]] == ["Region 1"]
    # Every plate was planned against the memory allowance.
    assert {budget for _name, budget in calls} == {3 * 1024 ** 3}
    with pytest.raises(player_atlas.NotDrawn):
        player_atlas.export(str(tmp_path), "c1")
    assert player_atlas.export(str(tmp_path), "c1", allow_partial=True)["plates"] == 1
    qualities = []
    monkeypatch.setattr(deferred_atlas, "_saved_atlas_inputs",
                        lambda _w, quality="": qualities.append(quality) or _inputs())
    second = player_atlas.render_plates(str(tmp_path), "c1")
    # Only the deferred plate is drawn again, at Draft size.
    assert second["state"] == "complete" and qualities == ["draft"]
    assert [name for name, _b in calls[2:]] == ["12-region-1.png"]


def test_when_every_plate_is_set_aside_for_memory_the_book_says_why(world, monkeypatch):
    from world.atlas_job_runners import PlayerAtlasSpec, run_player_atlas
    from studio_routes.world_exports import get_player_atlas
    tmp_path, _offered = world
    _write(tmp_path, _campaign())

    def short_of_memory(*_args, **_kwargs):
        raise MemoryError("1.9 GiB needed")
    monkeypatch.setattr(atlas, "render_atlas", short_of_memory)
    drawn = player_atlas.render_plates(str(tmp_path), "c1")
    assert drawn["state"] == "partial" and not drawn["plates"] and len(drawn["deferred"]) == 2
    for partial in (False, True):
        with pytest.raises(player_atlas.NotDrawn) as caught:
            player_atlas.export(str(tmp_path), "c1", allow_partial=partial)
        message = str(caught.value)
        assert "memory" in message and "1.9 GiB needed" in message and "Draft" in message
        assert "not drawn for this campaign yet" not in message
    served = get_player_atlas("w1", str(tmp_path), {"campaign": ["c1"], "partial": ["1"]}, {})
    assert served.status == 409 and "fitted in memory" in served.body["error"]
    handle = _Handle()
    run_player_atlas(handle, PlayerAtlasSpec(str(tmp_path), "c1"))
    status, step, _outputs = handle.result
    assert status == "failed" and "fitted in memory" in step


def test_stop_keeps_the_plates_drawn_and_the_next_run_carries_on(world):
    tmp_path, _offered = world
    _write(tmp_path, _campaign())
    asked = []
    stopped = player_atlas.render_plates(str(tmp_path), "c1", stop=lambda: asked.append(1) or len(asked) > 1)
    assert stopped["state"] == "stopped" and stopped["stopped"] and len(stopped["plates"]) == 1
    with pytest.raises(player_atlas.NotDrawn):
        player_atlas.export(str(tmp_path), "c1")
    carried = player_atlas.render_plates(str(tmp_path), "c1")
    assert carried["state"] == "complete" and len(carried["plates"]) == 2


class _Handle:
    def __init__(self, stop_after=None):
        self.steps, self.lines, self.result = [], [], None
        self.stop_after = stop_after

    def progress(self, fraction, label):
        self.steps.append((round(fraction, 3), label))

    def log(self, line):
        self.lines.append(line)

    def stop_requested(self):
        return self.stop_after is not None and len(self.lines) >= self.stop_after

    def complete(self, step, *, outputs=None, **_):
        self.result = ("completed", step, outputs)

    def cancelled(self, error, step, **_):
        self.result = ("cancelled", step, None)

    def fail(self, error, step=None, **_):
        self.result = ("failed", step, None)


def test_the_job_reports_each_plate_then_binds_and_the_route_serves_it(world):
    from world.atlas_job_runners import PlayerAtlasSpec, run_player_atlas
    from studio_routes.world_exports import get_player_atlas
    tmp_path, _offered = world
    _write(tmp_path, _campaign())
    before = get_player_atlas("w1", str(tmp_path), {"campaign": ["c1"]}, {})
    assert before.status == 409 and before.body["reason"] == "player_atlas_not_drawn"
    handle = _Handle()
    run_player_atlas(handle, PlayerAtlasSpec(str(tmp_path), "c1"))
    status, step, outputs = handle.result
    assert status == "completed" and step == "Player atlas ready"
    assert outputs["player_atlas"]["state"] == "complete" and outputs["player_atlas"]["plates"] == 2
    labels = [label for _f, label in handle.steps]
    assert any(label.startswith("Drawing the players' plate 1 of 2") for label in labels)
    assert any(label.startswith("Drawing the players' plate 2 of 2") for label in labels)
    served = get_player_atlas("w1", str(tmp_path), {"campaign": ["c1"]}, {})
    assert served.status == 200 and str(served.path).endswith("player-atlas-c1-a4.pdf")
    # A second job finds the plates current and draws nothing.
    again = _Handle()
    run_player_atlas(again, PlayerAtlasSpec(str(tmp_path), "c1"))
    assert again.result[2]["player_atlas"]["reused"] and not any("drawn" in line for line in again.lines)


def test_a_stopped_job_keeps_its_plates(world):
    from world.atlas_job_runners import PlayerAtlasSpec, run_player_atlas
    tmp_path, _offered = world
    _write(tmp_path, _campaign())
    handle = _Handle(stop_after=1)
    run_player_atlas(handle, PlayerAtlasSpec(str(tmp_path), "c1"))
    status, step, outputs = handle.result
    assert status == "completed" and outputs["player_atlas"]["state"] == "stopped"
    assert "kept" in step and outputs["player_atlas"]["plates"] == 1


def test_cancelling_the_job_is_not_a_failure(world, monkeypatch):
    from inspect import signature
    from world import atlas_job_runners
    from world.jobs import GenerationCancelled, JobHandle
    tmp_path, _offered = world
    _write(tmp_path, _campaign())

    class Cancelled(_Handle):
        def progress(self, *_args):
            raise GenerationCancelled("Cancelled by the author")

        def cancelled(self, *args, **kwargs):
            signature(JobHandle.cancelled).bind(self, *args, **kwargs)
            super().cancelled(*args[:2])

    handle = Cancelled()
    atlas_job_runners.run_player_atlas(handle, atlas_job_runners.PlayerAtlasSpec(str(tmp_path), "c1"))
    assert handle.result[0] == "cancelled" and "kept" in handle.result[1]


def _summary_with_places():
    """The saved summary the gazetteer reads: the same places the plates are
    drawn from, two lakes (one in the party's sight, one under the fog) and
    the author's plate windows."""
    inputs = _inputs()
    names = {**inputs["names"], "lake_sites": [
        {"name": "Mirrorwater", "row": 13, "col": 23, "area_km2": 900},
        {"name": "Farmere", "row": 28, "col": 60, "area_km2": 900}]}

    def where(row):
        return {"lat": row["lat"], "lon": row["lon"]}
    return {
        "names": names,
        "cradles": [where(row) for row in CAPITALS],
        "secondary_centres": [where(SEAT)],
        "towns": [where(TOWN)],
        "landmasses": [{"centroid": {"lat": _lat(18), "lon": _lon(36)}, "area_km2": 1e7}],
        "places_of_power": [{"kind": row["kind"], "lat": row["lat"], "lon": row["lon"]} for row in POWERS],
        "atlas_plates": inputs["summary"]["atlas_plates"],
    }


def test_the_players_gazetteer_lists_only_what_their_plates_letter(world):
    tmp_path, _offered = world
    (tmp_path / "world_summary.json").write_text(json.dumps(_summary_with_places()))
    _write(tmp_path, _campaign())
    player_atlas.render_plates(str(tmp_path), "c1")
    result = player_atlas.export(str(tmp_path), "c1")
    record = result["gazetteer"]
    # Cover, contents, legend, two plates, the gazetteer, the colophon.
    assert record["pages"] == 1 and record["first_page"] == 6
    reader = pypdf.PdfReader(result["path"])
    assert len(reader.pages) == result["pages"] == 3 + 1 + 2 + 1
    text = reader.pages[record["first_page"] - 1].extract_text()
    flat = " ".join(text.split())
    # The shown capital on the renamed regional plate (Plate II), the revealed
    # place of power, and public geography the fog has lifted from.
    assert "Anchor capital II" in flat
    assert "Glass Wood, The" in flat and "Mirrorwater" in flat
    # Nothing hidden, nothing under the fog, nothing the plates do not letter.
    assert _leaks(text) == [] and "Sunken Crown" not in text
    assert "Farmere" not in text
    full = "\n".join(page.extract_text() for page in reader.pages)
    assert _leaks(full) == []


def test_the_authors_book_indexes_what_the_players_book_leaves_out(world, monkeypatch):
    """The control for the test above: the same saved world, bound for the
    author, does list the hidden places, so their absence is the rules."""
    from world.pdf_atlas import _plan
    tmp_path, _offered = world
    (tmp_path / "world_summary.json").write_text(json.dumps(_summary_with_places()))
    (tmp_path / "plates").mkdir()
    for row in _inputs()["summary"]["atlas_plates"]:
        Image.new("RGB", (60, 30)).save(tmp_path / "plates" / f"{row['file']}.png")
    _plan_record, typeset = _plan(str(tmp_path), page="a4", labelled=True, edges="margins",
                                  plates_dir=None, facts=None, places=None, plate_regions=None)
    gazetteer = typeset["gazetteer"]
    names = {row["name"] for row in gazetteer["entries"]}
    assert {"Hollowmere", "Gloomhaven", "Brinewick", "Sunken Crown, The", "Farmere",
            "Anchor", "Glass Wood, The", "Mirrorwater"} <= names


def test_the_players_legend_keys_only_what_their_plates_show(world):
    """The legend is measured from the fields the players' plates were drawn
    from: the revealed place of power is keyed, the hidden one's kind is
    not, and a fogged copy keys its veil. The author's legend, bound from
    the same world, keys both places, so the absence is the rules."""
    from world.pdf_atlas import _plan
    tmp_path, _offered = world
    (tmp_path / "world_summary.json").write_text(json.dumps(_summary_with_places()))
    _write(tmp_path, _campaign())
    player_atlas.render_plates(str(tmp_path), "c1")
    result = player_atlas.export(str(tmp_path), "c1")
    legend = result["legend"]
    assert legend["pages"] == 1 and legend["first_page"] == 3
    assert legend["source"] == "measured"
    assert "power_feywood" in legend["keyed"] and "power_fungal" not in legend["keyed"]
    assert "veil" in legend["keyed"]
    reader = pypdf.PdfReader(result["path"])
    text = " ".join(reader.pages[2].extract_text().split())
    assert "Legend" in text and "Silverwood" in text and "Fungal forest" not in text
    assert "Only what the party has been shown is keyed" in text
    assert _leaks(text) == []

    (tmp_path / "plates").mkdir()
    for row in _inputs()["summary"]["atlas_plates"]:
        Image.new("RGB", (60, 30)).save(tmp_path / "plates" / f"{row['file']}.png")
    author, _typeset = _plan(str(tmp_path), page="a4", labelled=True, edges="margins",
                             plates_dir=None, facts=None, places=None, plate_regions=None)
    assert {"power_feywood", "power_fungal"} <= set(author["legend"]["keyed"])
    assert "veil" not in author["legend"]["keyed"]
