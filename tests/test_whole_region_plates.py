"""Regional plates framed on the whole region, with its border drawn.

A regional plate is named for the realm its hearth founded, but it used to be
framed on one fixed window around the hearth, so it showed a third of a
typical realm (20-68% of the six realms on a measured Quick world). The plate
is now framed on all of the realm by default, the closer view stays one
choice away, and the realm a plate is about is outlined with the land beyond
it quieted, so a reader can tell what is and is not part of it.
"""

from __future__ import annotations

import os
import tempfile
from types import SimpleNamespace

import numpy as np
from PIL import Image

from world import atlas
from world.config import CONFIG
from world.sphere import Grid

W, H = 144, 72


def _cells_in_window(grid, region, cells):
    """Whether every one of ``cells`` lies inside the plate's cell window."""
    r0, r1, c0, c1 = atlas.plate_window(grid, region)
    cols = np.where(cells[:, 1] < c0, cells[:, 1] + grid.w, cells[:, 1])
    return bool(((cells[:, 0] >= r0) & (cells[:, 0] < r1)
                 & (cols >= c0) & (cols < c1)).all())


def _world(realm_rows=slice(30, 36), realm_cols=slice(20, 70)):
    """A land band with one wide, low realm founded by the only hearth."""
    grid = Grid(W, H, 6371.0)
    land = np.zeros((H, W), bool)
    land[20:50, 10:90] = True
    elev = np.where(land, 300.0, -2000.0)
    realm = np.full((H, W), -1, np.int16)
    realm[realm_rows, realm_cols] = 0
    realm[~land] = -1
    hearth = {"row": 33, "col": 45}
    civ = SimpleNamespace(cradles=[hearth])
    settle = SimpleNamespace(realm=realm)
    names = {"world": "Testworld", "realms": {"C1": "Longmarch"}, "cities": {"C1": "Seat"}}
    hydro = SimpleNamespace()
    return grid, land, elev, hydro, civ, settle, names


def _regions(**framing):
    from world.plates import choose_plates
    grid, land, elev, hydro, civ, settle, names = _world()
    plates = choose_plates(grid, CONFIG, land, elev, hydro, civ, None, settle, names,
                           **framing)
    return grid, land, settle, [plate for plate in plates if plate["kind"] == "region"]


def test_a_regional_plate_holds_all_of_its_realm_by_default():
    grid, land, settle, (plate,) = _regions()
    held = np.argwhere((settle.realm == 0) & land)
    assert _cells_in_window(grid, plate["region"], held)
    assert plate["why"] == "realm Longmarch, framed whole"
    assert plate["subject"] == {"realm": 0}


def test_the_close_view_is_the_old_window_and_cuts_a_wide_realm():
    grid, land, settle, (plate,) = _regions(region_frame="close")
    held = np.argwhere((settle.realm == 0) & land)
    assert not _cells_in_window(grid, plate["region"], held)
    # Exactly the fixed-scale window it always was: one plate_region_km tall.
    lat0, lat1, _lon0, _lon1 = plate["region"]
    height = (lat1 - lat0) * np.pi * grid.radius_km / 180.0
    assert abs(height - CONFIG.plate_region_km) < 1.0
    assert plate["why"].startswith("hearth Seat")
    # The realm is still outlined where the close view shows it.
    assert plate["subject"] == {"realm": 0}


def test_without_an_outline_the_plate_names_no_subject():
    _grid, _land, _settle, (plate,) = _regions(outline=False)
    assert "subject" not in plate


def test_a_hearth_with_no_ground_keeps_the_close_view_and_no_outline():
    from world.plates import choose_plates
    grid, land, elev, hydro, civ, settle, names = _world()
    settle.realm[:] = -1
    plate = [p for p in choose_plates(grid, CONFIG, land, elev, hydro, civ, None,
                                      settle, names) if p["kind"] == "region"][0]
    assert plate["why"].startswith("hearth Seat") and "subject" not in plate


def test_a_small_realm_is_never_framed_closer_than_the_old_scale_allows():
    from world.plates import _whole_window
    grid = Grid(W, H, 6371.0)
    lat0, lat1, _a, _b = _whole_window(grid, np.array([[36, 72]]), 1500.0)
    assert (lat1 - lat0) * np.pi * grid.radius_km / 180.0 >= 1500.0 - 1e-6


def test_a_realm_across_the_date_line_is_framed_whole_across_it():
    from world.plates import _whole_window
    grid = Grid(W, H, 6371.0)
    cells = np.array([[r, c] for r in range(30, 40)
                      for c in list(range(0, 6)) + list(range(W - 8, W))])
    region = _whole_window(grid, cells, 900.0)
    _lat0, _lat1, lon0, lon1 = region
    assert lon1 > 180.0 and lon1 - lon0 < 90.0
    assert _cells_in_window(grid, region, cells)


def test_framing_is_recorded_only_when_it_differs_from_the_default():
    from world.plates import region_framing, region_framing_choice
    assert region_framing({}) == {"region_frame": "whole", "outline": True}
    assert region_framing(None) == {"region_frame": "whole", "outline": True}
    assert region_framing({"region_frame": "close", "region_outline": False}) == {
        "region_frame": "close", "outline": False}
    assert region_framing({"region_frame": "anything"})["region_frame"] == "whole"
    assert region_framing_choice({}) == {}
    assert region_framing_choice({"region_frame": "whole", "region_outline": True}) == {}
    assert region_framing_choice({"region_frame": "close", "region_outline": False}) == {
        "region_frame": "close", "region_outline": False}


def test_the_subject_mask_is_the_realms_ground_or_the_drawn_border(tmp_path):
    import json
    from world.plates import subject_mask
    grid, land, _elev, _hydro, _civ, settle, _names = _world()
    mask = subject_mask({"subject": {"realm": 0}}, grid, land, settle)
    assert mask is not None and mask.sum() == ((settle.realm == 0) & land).sum()
    assert subject_mask({"subject": {"realm": 5}}, grid, land, settle) is None
    assert subject_mask({}, grid, land, settle) is None
    assert subject_mask({"subject": {"realm": 0}}, grid, land, None) is None
    # A border the author drew is read back from the world folder by name.
    (tmp_path / "nation_brief.json").write_text(json.dumps({"realms": [
        {"name": "Aldmark", "border": [[-120, 10], [-60, 10], [-60, -10], [-120, -10]]}]}))
    drawn = subject_mask({"subject": {"border": "Aldmark"}}, grid, land, None, str(tmp_path))
    assert drawn is not None and drawn.any() and not (drawn & ~land).any()
    assert subject_mask({"subject": {"border": "Elsewhere"}}, grid, land, None,
                        str(tmp_path)) is None


def test_a_drawn_realms_plate_names_its_border_unless_outlines_are_off():
    from world.author_plates import region_plates
    grid = Grid(W, H, 6371.0)
    land = np.ones((H, W), bool)
    regions = [{"kind": "realm", "title": "Aldmark",
                "points": [[-80, 30], [-40, 30], [-40, -20], [-80, -20]]},
               {"kind": "child_map", "title": "Reach", "centre": {"lat": 0, "lon": 0},
                "radius_km": 500}]
    outlined = region_plates(grid, CONFIG, land, regions)
    assert outlined[0]["subject"] == {"border": "Aldmark"}
    assert "subject" not in outlined[1]
    assert all("subject" not in plate
               for plate in region_plates(grid, CONFIG, land, regions, outline=False))


def test_a_waiting_plate_keeps_its_subject():
    from world.plate_memory import deferred_plate
    record = deferred_plate({"kind": "region", "file": "11-a", "subject": {"realm": 2},
                             "extra": 1})
    assert record["subject"] == {"realm": 2} and "extra" not in record


# --- drawing the outline ------------------------------------------------------

def _render(subject, folder, name):
    grid = Grid(96, 48, 6371.0)
    rng = np.random.default_rng(3)
    elevation = np.where(np.arange(96)[None, :] < 70, 600.0, -1500.0) \
        + rng.random((48, 96)) * 50
    land = elevation > 0
    hydro = SimpleNamespace(
        is_river=np.zeros((48, 96), bool), drainage_km2=np.zeros((48, 96)),
        lake=np.zeros((48, 96), bool), salt_pan=np.zeros((48, 96), bool),
        river_reaches=[], deltas=[])
    path = os.path.join(folder, name)
    atlas.render_atlas(grid, CONFIG, elevation, land, hydro,
                       np.zeros(land.shape, np.int16), np.zeros(land.shape),
                       path, width_px=480, seed=1, mode="region",
                       label_mode="none", subject=subject)
    with Image.open(path) as image:
        return grid, land, np.asarray(image.convert("RGB"), dtype=np.float32)


def test_the_outline_quiets_the_land_beyond_and_leaves_the_rest_alone():
    with tempfile.TemporaryDirectory() as folder:
        grid, land, plain = _render(None, folder, "plain.png")
        subject = np.zeros(land.shape, bool)
        subject[:, 10:35] = True
        subject &= land
        _grid, _land, marked = _render(subject, folder, "marked.png")
    assert plain.shape == marked.shape
    px = plain.shape[1] / grid.w

    def block(c0, c1, image):
        # Rows away from the frame, the margin band and the poles.
        return image[int(10 * px):int(30 * px), int(c0 * px):int(c1 * px)]

    # Deep inside the subject: untouched.
    assert np.array_equal(block(18, 27, plain), block(18, 27, marked))
    # Open sea: untouched.
    assert np.array_equal(block(78, 92, plain), block(78, 92, marked))
    # Land well beyond the border: faded toward the paper, so lighter and
    # greyer than it was.
    beyond_plain, beyond_marked = block(48, 62, plain), block(48, 62, marked)
    assert beyond_marked.mean() > beyond_plain.mean() + 10
    assert np.ptp(beyond_marked, axis=2).mean() < np.ptp(beyond_plain, axis=2).mean()
    # The border itself is drawn: dark pixels appear along column 35.
    edge_plain, edge_marked = block(34, 37, plain), block(34, 37, marked)
    assert edge_marked.min() < edge_plain.min() or \
        (edge_marked.sum(axis=2) < 300).sum() > (edge_plain.sum(axis=2) < 300).sum()


def test_studio_records_the_framing_only_when_it_is_chosen():
    from studio_routes.jobs import _atlas_options
    default, error = _atlas_options({"atlas_options": {}})
    assert error is None
    assert "region_frame" not in default and "region_outline" not in default
    chosen, _ = _atlas_options({"atlas_options": {"region_frame": "close",
                                                  "region_outline": False}})
    assert chosen["region_frame"] == "close" and chosen["region_outline"] is False
    same, _ = _atlas_options({"atlas_options": {"region_frame": "whole",
                                                "region_outline": True}})
    assert "region_frame" not in same and "region_outline" not in same


def test_a_recipe_carries_the_framing_it_was_given():
    from world.world_recipe import _normalise_atlas_options
    assert "region_frame" not in _normalise_atlas_options({})
    kept = _normalise_atlas_options({"region_frame": "close", "region_outline": False})
    assert kept["region_frame"] == "close" and kept["region_outline"] is False


def test_waiting_plates_are_reframed_when_the_framing_changes(tmp_path):
    from unittest.mock import patch
    from world import deferred_atlas
    render_state = {"selection": {"include_regions": True, "region_plates": "mine"}}
    deferred = [{"kind": "world", "file": "00-world"},
                {"kind": "region", "file": "11-hearth", "title": "Hearth"}]
    asked = []
    fresh = [{"kind": "world", "file": "00-world"},
             {"kind": "region", "file": "11-hearth", "title": "Hearth", "mode": "region",
              "region": (0, 1, 2, 3), "width_px": 10, "why": "close"}]

    def plan(_inputs, _world_dir, selection):
        asked.append(dict(selection))
        return fresh, None

    with patch.object(deferred_atlas, "_saved_atlas_inputs", lambda _d: {}), \
            patch.object(deferred_atlas, "_fresh_plates", plan):
        out = deferred_atlas._replan_regions(str(tmp_path), render_state, deferred, "",
                                             None, region_frame="close")
        # Whose regions they are is kept; only the framing changed.
        assert asked == [{"region_plates": "mine", "region_frame": "close"}]
        assert render_state["selection"] == {"include_regions": True,
                                             "region_plates": "mine",
                                             "region_frame": "close"}
        assert [plate["why"] for plate in out if plate["kind"] == "region"] == ["close"]
        # Asking for what is recorded changes nothing.
        assert deferred_atlas._replan_regions(
            str(tmp_path), render_state, out, "", None, region_frame="close") is out
        # Back to the default clears the record rather than writing "whole".
        deferred_atlas._replan_regions(str(tmp_path), render_state, out, "", None,
                                       region_frame="whole", region_outline=True)
        assert render_state["selection"] == {"include_regions": True,
                                             "region_plates": "mine"}


def test_waiting_plates_planned_by_an_older_build_take_the_current_framing(tmp_path):
    from unittest.mock import patch
    from world import deferred_atlas
    render_state = {"selection": {"include_regions": True}}
    stale = [{"kind": "world", "file": "00-world"},
             {"kind": "region", "file": "11-hearth", "title": "Hearth", "region": [0, 1, 2, 3],
              "why": "hearth Seat, its coast and its range", "label_output": "named",
              "deferred_reason": "not enough memory"}]
    fresh = [{"kind": "world", "file": "00-world"},
             {"kind": "region", "file": "11-hearth", "title": "Hearth", "mode": "region",
              "region": (0, 5, 2, 9), "width_px": 10, "why": "realm Hearth, framed whole",
              "subject": {"realm": 0}},
             {"kind": "region", "file": "12-other", "title": "Other", "mode": "region",
              "region": (0, 5, 2, 9), "width_px": 10, "why": "drawn already"}]
    with patch.object(deferred_atlas, "_saved_atlas_inputs", lambda _d: {}), \
            patch.object(deferred_atlas, "_fresh_plates", lambda *_a: (fresh, None)):
        out = deferred_atlas._replan_regions(str(tmp_path), render_state, stale, "", None,
                                             region_frame="whole", region_outline=True)
    # The waiting plate is framed whole and outlined, still waits for the same
    # reason in the same lettering, and no finished plate is queued again.
    assert [plate["file"] for plate in out] == ["00-world", "11-hearth"]
    assert out[1]["subject"] == {"realm": 0} and out[1]["region"] == (0, 5, 2, 9)
    assert out[1]["label_output"] == "named"
    assert out[1]["deferred_reason"] == "not enough memory"
    assert render_state["deferred"] is out
    assert render_state["selection"] == {"include_regions": True}


def test_a_realm_against_the_seam_that_does_not_cross_it_stays_on_one_side():
    from world.plates import _whole_window
    grid = Grid(W, H, 6371.0)
    cells = np.array([[r, c] for r in range(30, 40) for c in range(W - 12, W)])
    region = _whole_window(grid, cells, 900.0)
    assert region[3] <= 180.0
    assert _cells_in_window(grid, region, cells)
