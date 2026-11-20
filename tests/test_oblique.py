"""The map tilted until its terrain has a far side.

Every other sheet CartoVox draws is a plan view. This one has a horizon, and
the things that can go wrong with it are all forms of the same mistake --
drawing something the simulation did not say. So these tests hold three lines:

* the camera moves the picture rather than inventing one, and `project_points`
  predicts to within a pixel where a given piece of ground ended up, because
  that is what a label, a symbol or a legend leader will rely on;
* the pixels that *are* invented -- the sides of the terrain, which no top-down
  drawing has a colour for -- are marked as such rather than passed off as map;
* and the sheet says out loud that its vertical scale is fiction, because it is
  the one CartoVox output where nothing can be measured off the page.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from world import oblique, render_studio as rs
from test_render_studio import world  # shared small saved-world fixture


SIZE = 128


def _ramp_sheet(size: int = SIZE) -> np.ndarray:
    """A sheet whose colour changes smoothly from the horizon to the foot."""
    sheet = np.zeros((size, size, 4), dtype=np.uint8)
    sheet[..., 3] = 255
    ramp = np.linspace(20, 235, size).astype(np.uint8)
    for channel in range(3):
        sheet[..., channel] = ramp[:, None]
    return sheet


def _cone(size: int = SIZE, peak: float = 3000.0) -> np.ndarray:
    rows, columns = np.mgrid[0:size, 0:size]
    return np.clip(peak - 30.0 * np.hypot(rows - 60, columns - 64), 50.0, None)


def _flat(size: int = SIZE, height: float = 100.0) -> np.ndarray:
    return np.full((size, size), height)


def _project(sheet, elevation, **options):
    settings = dict(pitch_deg=55.0, metres_per_pixel=200.0, exaggeration=4.0,
                    sky_share=0.0)
    settings.update(options)
    return oblique.project_sheet(sheet, elevation, **settings)


# --- the tilt ---------------------------------------------------------------

def test_looking_straight_down_at_flat_ground_is_the_sheet_itself():
    """The projection is a generalisation of the plan view, not a replacement:
    at no tilt and no relief it has to give the picture back."""
    sheet = _ramp_sheet()
    view = _project(sheet, _flat(), pitch_deg=0.0, exaggeration=0.0,
                    supersample=1)
    assert view["size"] == (SIZE, SIZE)
    assert np.array_equal(view["image"], sheet)


def test_a_tilt_compresses_the_rows_toward_the_horizon():
    flat = _flat()
    tall = _project(_ramp_sheet(), flat, pitch_deg=0.0, exaggeration=0.0)
    tilted = _project(_ramp_sheet(), flat, pitch_deg=60.0, exaggeration=0.0)
    assert tilted["size"][1] < tall["size"][1]
    # And `plan_projection` says so before any terrain is loaded, which is what
    # a caller sizing a page has to be able to ask.
    predicted = oblique.plan_projection(SIZE, 60.0)
    assert predicted["cos_pitch"] == pytest.approx(0.5)
    assert tilted["size"][1] == pytest.approx(predicted["frame_rows"], abs=2)


def test_terrain_stands_up_out_of_the_sheet():
    flat = _project(_ramp_sheet(), _flat(), pitch_deg=55.0, exaggeration=4.0)
    hilly = _project(_ramp_sheet(), _cone(), pitch_deg=55.0, exaggeration=4.0)
    assert hilly["size"][1] > flat["size"][1], "the cone added no height"


def test_a_pitch_beyond_the_useful_range_is_refused_by_name():
    with pytest.raises(ValueError, match="degrees"):
        _project(_ramp_sheet(), _flat(), pitch_deg=85.0)
    with pytest.raises(ValueError, match="degrees"):
        _project(_ramp_sheet(), _flat(), pitch_deg=-1.0)


# --- occlusion --------------------------------------------------------------

def test_a_ridge_hides_the_ground_behind_it():
    """The whole point of a tilted camera: something can be in front of
    something else."""
    elevation = _flat(height=10.0)
    elevation[64, :] = 9000.0                     # a wall across the middle
    sheet = np.zeros((SIZE, SIZE, 4), dtype=np.uint8)
    sheet[..., 3] = 255
    sheet[..., 1] = 200                           # everything green
    sheet[:60, :, 0] = 255                        # except the far ground, red
    sheet[:60, :, 1] = 0

    view = _project(sheet, elevation, pitch_deg=65.0, exaggeration=6.0,
                    supersample=1, face_shade=1.0)
    image = view["image"]
    red = ((image[..., 0] > 200) & (image[..., 1] < 60)).sum()
    assert red == 0, f"{red} pixels of hidden ground came through the wall"


def test_a_ridge_hides_nothing_in_the_next_valley_along():
    """Columns are independent in this projection. A wall that covered half the
    map would be a bug that looked like depth."""
    elevation = _flat(height=10.0)
    elevation[64, :64] = 9000.0                   # a wall over the west half
    sheet = np.zeros((SIZE, SIZE, 4), dtype=np.uint8)
    sheet[..., 3] = 255
    sheet[..., 1] = 200
    sheet[:60, :, 0] = 255
    sheet[:60, :, 1] = 0

    image = _project(sheet, elevation, pitch_deg=65.0, exaggeration=6.0,
                     supersample=1, face_shade=1.0)["image"]
    visible = (image[..., 0] > 200) & (image[..., 1] < 60)
    assert visible[:, :64].sum() == 0, "the wall leaked"
    assert visible[:, 64:].sum() > 0, "the open east half went missing too"


# --- the pixels the map never had -------------------------------------------

def test_the_sides_of_the_terrain_are_shaded_because_no_sheet_drew_them():
    sheet = np.full((SIZE, SIZE, 4), 200, dtype=np.uint8)
    sheet[..., 3] = 255
    view = _project(sheet, _cone(), face_shade=0.5, supersample=1)
    tones = set(np.unique(view["image"][..., 0][view["image"][..., 3] > 0]))
    assert 200 in tones, "the ground itself was shaded"
    assert 100 in tones, "the sides were not marked as sides"


def test_the_marking_can_be_turned_off_for_the_bare_smear():
    sheet = np.full((SIZE, SIZE, 4), 200, dtype=np.uint8)
    sheet[..., 3] = 255
    view = _project(sheet, _cone(), face_shade=1.0, supersample=1)
    lit = view["image"][..., 0][view["image"][..., 3] > 0]
    assert set(np.unique(lit)) == {200}


def test_a_face_shade_outside_its_range_is_refused():
    with pytest.raises(ValueError, match="0 .black. to 1"):
        _project(_ramp_sheet(), _flat(), face_shade=1.4)


# --- how tall to stand it ---------------------------------------------------

def test_the_exaggeration_can_be_asked_for_as_a_share_of_the_picture():
    """"Eight times life size" means nothing without the scale of the sheet.
    At nineteen kilometres a pixel it is invisible; at four hundred metres a
    pixel it is a wall."""
    coarse = oblique.exaggeration_for(_cone(), rows=SIZE, pitch_deg=55.0,
                                      metres_per_pixel=19000.0, share=0.2)
    fine = oblique.exaggeration_for(_cone(), rows=SIZE, pitch_deg=55.0,
                                    metres_per_pixel=400.0, share=0.2)
    assert coarse > fine * 40


def test_the_chosen_exaggeration_puts_the_peak_where_it_was_asked_for():
    elevation = _cone()
    view = _project(_ramp_sheet(), elevation, exaggeration=None,
                    relief_share=0.25, sky_share=0.0, supersample=1)
    frame = view["size"][1]
    # The peak stands a quarter of the frame above the ground it sits on.
    lift = (float(elevation.max() - elevation.min())
            * view["exaggeration"] / view["metres_per_pixel"])
    assert lift == pytest.approx(frame * 0.25, rel=0.2)


def test_ground_with_no_relief_at_all_falls_back_rather_than_dividing_by_zero():
    assert oblique.exaggeration_for(_flat(), rows=SIZE, pitch_deg=55.0,
                                    metres_per_pixel=200.0) == \
        oblique.DEFAULT_EXAGGERATION


def test_the_sea_can_be_held_flat_under_its_own_bathymetry():
    """Saved sea floors are real terrain. Lifted with everything else they make
    a convincing seascape with hills in it."""
    elevation = _flat(height=-2000.0)
    elevation[:, 64:] = 1500.0
    lumpy = _project(_ramp_sheet(), elevation, sea_level=None)
    calm = _project(_ramp_sheet(), elevation, sea_level=0.0)
    assert calm["size"][1] < lumpy["size"][1]


# --- registration, which is what lettering will depend on -------------------

@pytest.mark.parametrize("over", [1, 3])
def test_the_finished_image_is_the_callers_to_write_on(over):
    """Whichever path produced it. A read-only array out of one branch and a
    writable one out of the other is a trap for whatever letters the sheet."""
    view = _project(_ramp_sheet(), _cone(), supersample=over)
    view["image"][0, 0] = (1, 2, 3, 4)


@pytest.mark.parametrize("over", [1, 3])
def test_a_marked_pixel_lands_where_project_points_says_it_will(over):
    sheet = _ramp_sheet()
    sheet[110, 20] = (255, 0, 0, 255)
    elevation = _cone()
    view = _project(sheet, elevation, supersample=over, face_shade=1.0)
    image = view["image"].astype(int)
    found = np.argwhere((image[..., 0] - image[..., 1]) > 60)
    assert len(found), "the marked ground never appeared"

    predicted = oblique.project_points(
        [(20, 110)], rows=SIZE, pitch_deg=55.0, elevations=[elevation[110, 20]],
        metres_per_pixel=200.0, exaggeration=4.0, top=view["top"])
    column, row = predicted[0]
    assert set(found[:, 1]) == {20} and column == 20
    assert abs(float(row) - float(found[:, 0].min())) <= 1.0


# --- the scan lines the camera would otherwise print on the mountain --------

def test_supersampling_averages_rows_instead_of_choosing_between_them():
    """Without it a shallow slope comes out in horizontal terraces: several
    source rows land on one output pixel and the rest are repeated."""
    sheet, elevation = _ramp_sheet(), _cone()
    tones = set(map(tuple, sheet[..., :3].reshape(-1, 3).tolist()))

    plain = _project(sheet, elevation, supersample=1, face_shade=1.0)["image"]
    smooth = _project(sheet, elevation, supersample=3, face_shade=1.0)["image"]

    def blended(image):
        body = image[..., 3] > 0
        seen = set(map(tuple, image[..., :3][body].reshape(-1, 3).tolist()))
        return len(seen - tones)

    assert blended(plain) == 0, "nothing was averaged"
    assert blended(smooth) > 20, "the averaging produced no new tones"


def test_supersampling_leaves_fewer_rows_that_merely_repeat_the_one_above():
    sheet, elevation = _ramp_sheet(), _cone()

    def terraced(over):
        image = _project(sheet, elevation, supersample=over,
                         face_shade=1.0)["image"].astype(int)
        body = image[..., 3] > 0
        same = (np.abs(np.diff(image[..., :3], axis=0)).sum(axis=2) == 0)
        return float((same & body[1:]).sum()) / max(int(body[1:].sum()), 1)

    assert terraced(3) < terraced(1)


def test_the_supersample_is_capped_rather_than_taken_on_trust():
    view = _project(_ramp_sheet(), _cone(), supersample=99)
    assert view["supersample"] == oblique.MAX_SUPERSAMPLE
    assert _project(_ramp_sheet(), _cone(), supersample=0)["supersample"] == 1


# --- the frame --------------------------------------------------------------

def test_there_is_sky_above_the_highest_point():
    view = _project(_ramp_sheet(), _cone(), sky_share=0.2, supersample=1)
    image = view["image"]
    band = int(view["size"][1] * 0.2)
    assert image[:band - 2, :, 3].max() == 0, "the sky band has terrain in it"
    assert image[band + 2:, :, 3].max() > 0


def test_the_sky_is_transparent_so_a_sheet_can_be_put_on_paper():
    view = _project(_ramp_sheet(), _cone(), sky_share=0.2)
    assert tuple(view["image"][0, 0]) == oblique.SKY


# --- refusals ---------------------------------------------------------------

def test_a_sheet_that_is_not_rgba_is_refused():
    with pytest.raises(ValueError, match="RGBA"):
        _project(np.zeros((SIZE, SIZE, 3), dtype=np.uint8), _flat())
    with pytest.raises(ValueError, match="8-bit"):
        _project(np.zeros((SIZE, SIZE, 4), dtype=np.float32), _flat())


def test_terrain_that_does_not_cover_the_sheet_is_refused():
    with pytest.raises(ValueError, match="same ground"):
        _project(_ramp_sheet(), _flat(size=64))


# --- and what it says about itself ------------------------------------------

def test_the_statement_refuses_to_let_the_sheet_be_measured():
    view = _project(_ramp_sheet(), _cone())
    statement = view["statement"]
    assert "Nothing on this sheet is measurable off the page" in statement
    assert f"{view['pitch_deg']:g} degrees from vertical" in statement
    assert "times life size" in statement
    # The invented pixels are named in the sheet's own words, not only in ours.
    assert "sides of the terrain are the camera's" in statement


# ===========================================================================
# The bridge: a finished render bundle, tilted
# ===========================================================================

LAYERS = ["ocean", "land", "biomes", "relief", "coastline"]


def test_the_elevation_is_the_one_the_sheet_was_drawn_from(world):
    """Not a re-sampling that happens to look similar. If these two ever drift,
    the camera lifts each pixel by its neighbour's height."""
    source = rs.Source(world)
    for window in (None, {"north": 50.0, "south": 34.0,
                          "west": -20.0, "east": -4.0}):
        plan = rs.plan(world, resolution=256, layers=["ocean", "land"],
                       window=window)
        width = plan["resolution"]["width"]
        height = plan["resolution"]["height"]
        tile = {"x": 0, "y": 0, "width": width, "height": height,
                "column": 0, "row": 0}
        drawn = rs._Window(source, plan, tile, None)
        elevation, metres = rs.sheet_elevation(source, plan)
        assert np.array_equal(elevation, drawn.surface)
        assert metres == pytest.approx(drawn.km_per_pixel_y * 1000.0)


def test_a_bundle_can_be_tilted_and_the_bundle_is_not_changed(world, tmp_path):
    """The layers are the authored product. This is a picture of them."""
    bundle = str(tmp_path / "bundle")
    rs.render(world, bundle, resolution=512, layers=LAYERS)
    before = {
        name: hashlib.sha256((tmp_path / "bundle" / "layers" / name).read_bytes()
                             ).digest()
        for name in os.listdir(os.path.join(bundle, "layers"))}
    manifest_before = (tmp_path / "bundle" / "render_manifest.json").read_bytes()

    report = rs.oblique_view(world, bundle, pitch_deg=55.0)
    assert os.path.isfile(report["file"])
    assert os.path.basename(report["file"]) == rs.OBLIQUE_FILENAME

    after = {
        name: hashlib.sha256((tmp_path / "bundle" / "layers" / name).read_bytes()
                             ).digest()
        for name in os.listdir(os.path.join(bundle, "layers"))}
    assert after == before
    assert (tmp_path / "bundle" / "render_manifest.json").read_bytes() == \
        manifest_before


def test_a_sky_stands_tall_over_the_tilt_and_the_far_ground_melts_into_it(world, tmp_path):
    """Under a sky the camera leaves a band of air the 3D view would show,
    not the strip a transparent sheet keeps, and the farthest ground is
    hazed nearly to the horizon's colour, as the 3D view's fog lays it."""
    bundle = str(tmp_path / "bundle")
    rs.render(world, bundle, resolution=512, layers=LAYERS)
    with Image.open(rs.oblique_view(world, bundle, pitch_deg=55.0)["file"]) as handle:
        alpha = np.asarray(handle)[..., 3]
    with Image.open(rs.oblique_view(world, bundle, pitch_deg=55.0, sky="day")["file"]) as handle:
        dressed = np.asarray(handle.convert("RGB")).astype(int)
    assert dressed.shape[0] > alpha.shape[0] * 1.15
    overhead, horizon = (np.array(colour) for colour in rs.OBLIQUE_SKIES["day"])
    assert np.abs(dressed[0, 0] - overhead).max() <= 2
    # The extra air is added above: the ground keeps its rows, one lower.
    solid = alpha > 0
    meets = solid.any(axis=0)
    first = int(np.median(np.argmax(solid[:, meets], axis=0))) + dressed.shape[0] - alpha.shape[0]
    # The farthest ground is nearly the horizon's colour; the nearest is not.
    assert np.abs(dressed[first + 1, meets] - horizon).max(axis=1).mean() < 30
    assert np.abs(dressed[-1, meets] - horizon).max(axis=1).mean() > 40


def test_the_tilted_picture_is_the_shape_the_camera_reported(world, tmp_path):
    bundle = str(tmp_path / "bundle")
    rs.render(world, bundle, resolution=512, layers=LAYERS)
    report = rs.oblique_view(world, bundle, pitch_deg=55.0)
    with Image.open(report["file"]) as handle:
        assert handle.size == (report["size"]["width"], report["size"]["height"])
        assert handle.mode == "RGBA"
        # Someone who opens this file away from CartoVox has to learn from the
        # file itself that its vertical scale is invented.
        described = handle.info.get("Description", "")
        assert "Nothing on this sheet is measurable off the page" in described
        assert "cell simulation" in described, (
            "the render's own statement was replaced rather than joined")


def test_the_paper_furniture_is_left_behind_rather_than_bent_over_a_hill(
        world, tmp_path):
    """A warped scale bar is worse than an absent one: the sheet's own
    statement says nothing on it is measurable, and a scale bar says
    otherwise."""
    bundle = str(tmp_path / "bundle")
    rs.render(world, bundle, resolution=512,
              layers=["ocean", "land", "scale_bar", "compass", "graticule"])
    report = rs.oblique_view(world, bundle)
    note = " ".join(report["notes"])
    assert "Left out of the tilt" in note
    for name in ("scale bar", "compass rose", "graticule"):
        assert name in note
    assert "still on the plan sheet" in note


def test_a_render_with_nothing_standing_on_the_ground_is_refused(
        world, tmp_path):
    bundle = str(tmp_path / "bundle")
    rs.render(world, bundle, resolution=512, layers=["scale_bar", "compass"])
    with pytest.raises(ValueError, match="paper furniture"):
        rs.oblique_view(world, bundle)


def test_ground_layers_are_not_mistaken_for_furniture(world, tmp_path):
    bundle = str(tmp_path / "bundle")
    rs.render(world, bundle, resolution=512, layers=["ocean", "land", "rivers"])
    assert not any("Left out" in note
                   for note in rs.oblique_view(world, bundle)["notes"])


def test_the_caveat_travels_in_plain_text_as_well_as_in_the_png(
        world, tmp_path):
    """A PNG text chunk is invisible to almost everybody, and the bundle is
    downloaded as a zip and opened somewhere else."""
    bundle = str(tmp_path / "bundle")
    rs.render(world, bundle, resolution=256,
              layers=["ocean", "land", "scale_bar"])
    report = rs.oblique_view(world, bundle)
    written = (tmp_path / "bundle" / rs.OBLIQUE_NOTES_FILENAME).read_text(
        encoding="utf-8")
    assert report["statement"] in written
    for note in report["notes"]:
        assert note in written


def test_a_whole_world_panorama_says_what_the_projection_does_to_the_poles(
        world, tmp_path):
    bundle = str(tmp_path / "bundle")
    rs.render(world, bundle, resolution=512, layers=LAYERS)
    notes = " ".join(rs.oblique_view(world, bundle)["notes"])
    assert "pole" in notes


def test_a_regional_panorama_is_not_lectured_about_the_poles(world, tmp_path):
    bundle = str(tmp_path / "bundle")
    rs.render(world, bundle, resolution=512, layers=LAYERS,
              window={"north": 50.0, "south": 34.0, "west": -40.0,
                      "east": -4.0})
    notes = " ".join(rs.oblique_view(world, bundle)["notes"])
    assert "pole" not in notes


def test_a_sheet_wider_than_the_camera_will_print_is_reduced_and_says_so(
        world, tmp_path):
    bundle = str(tmp_path / "bundle")
    rs.render(world, bundle, resolution=1024, layers=["ocean", "land"])
    report = rs.oblique_view(world, bundle, max_width=256)
    assert report["size"]["width"] == 256
    assert any("Reduced from" in note for note in report["notes"])
    # And the ground scale was reduced with it, or the terrain would stand four
    # times too tall for the pixels it stands in.
    plain = rs.oblique_view(world, bundle, max_width=4096)
    assert report["metres_per_pixel"] == pytest.approx(
        plain["metres_per_pixel"] * 4, rel=0.01)


def test_a_tiled_bundle_has_no_sheet_to_tilt_and_says_which(world, tmp_path):
    bundle = str(tmp_path / "bundle")
    manifest = rs.render(world, bundle, resolution=512, layers=["ocean"])
    manifest["tiled"] = True
    (tmp_path / "bundle" / "render_manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="tiled"):
        rs.oblique_view(world, bundle)


def test_an_author_scene_has_no_terrain_to_stand_up(world, tmp_path):
    bundle = str(tmp_path / "bundle")
    manifest = rs.render(world, bundle, resolution=512, layers=["ocean"])
    manifest["coordinates"] = {"space": "local"}
    (tmp_path / "bundle" / "render_manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="no elevation"):
        rs.oblique_view(world, bundle)


def test_a_bundle_drawn_before_the_coordinate_space_was_recorded_still_tilts(
        world, tmp_path):
    """The question is whether this is an author scene, not whether it says so.
    Local scenes are the newer of the two, so silence means a world map."""
    bundle = str(tmp_path / "bundle")
    manifest = rs.render(world, bundle, resolution=256, layers=["ocean", "land"])
    manifest.pop("coordinates", None)
    manifest.pop("window", None)
    (tmp_path / "bundle" / "render_manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8")
    assert rs.oblique_view(world, bundle)["size"]["width"] == 256


def test_the_listing_says_which_renders_can_be_tilted(world, tmp_path):
    rs.render(world, os.path.join(rs.renders_dir(world), "sheet"),
              resolution=256, layers=["ocean", "land"])
    entries = rs.list_renders(world)
    assert entries and all(entry["tiltable"] for entry in entries)


# --- the way in -------------------------------------------------------------

def test_both_ends_of_the_route_are_registered():
    from studio_routes.world_actions import WORLD_ACTION_ROUTES
    from studio_routes.world_tools import WORLD_TOOL_ROUTES

    assert any(route.pattern.endswith("/render-studio/oblique")
               for route in WORLD_ACTION_ROUTES), "nothing builds one"
    assert any(route.pattern.endswith("/render-studio/oblique")
               for route in WORLD_TOOL_ROUTES), "nothing serves it back"


def test_the_control_reaches_the_route_it_names():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "web"
              / "render-studio.js").read_text(encoding="utf-8")
    assert "data-render-oblique" in source
    assert "render-studio/oblique" in source
    assert "entry.tiltable" in source


def test_zero_relief_flattens_saved_hills_without_changing_their_colours():
    sheet = _ramp_sheet()
    flattened = oblique.project_sheet(sheet, _cone(), pitch_deg=0,
        metres_per_pixel=200, relief_share=0, supersample=1, sky_share=0)
    assert flattened['exaggeration'] == 0
    assert np.array_equal(flattened['image'], sheet)
    assert oblique.exaggeration_for(_flat(), rows=SIZE, pitch_deg=58,
        metres_per_pixel=200, share=0) == 0


@pytest.mark.parametrize('settings', [
    {'relief_share': float('nan')}, {'relief_share': float('inf')},
    {'relief_share': -1}, {'relief_share': 1.1},
    {'exaggeration': float('nan')}, {'exaggeration': -1},
])
def test_invalid_relief_is_rejected_before_allocating_a_projection(settings):
    with pytest.raises(ValueError, match='Relief|Exaggeration'):
        _project(_ramp_sheet(), _cone(), **settings)


def test_camera_controls_change_saved_output_and_leave_artwork_and_terrain_intact(world, tmp_path):
    from studio_routes.world_actions import post_render_studio_oblique
    bundle = os.path.join(rs.renders_dir(world), 'camera-controls')
    rs.render(world, bundle, resolution=256, layers=LAYERS)
    source = Path(world)
    before = {p: p.read_bytes() for p in [source / 'world_data.npz',
        Path(bundle) / 'render_manifest.json', *sorted((Path(bundle) / 'layers').glob('*.png'))]}
    first = post_render_studio_oblique('world', world, {
        'name': 'camera-controls', 'pitch': 35, 'relief': .11, 'shade': .9}, {})
    first_pixels = Path(bundle, 'oblique.png').read_bytes()
    second = post_render_studio_oblique('world', world, {
        'name': 'camera-controls', 'pitch': 65, 'relief': .44, 'shade': .4}, {})
    assert first.status == second.status == 200
    assert second.body['exaggeration'] > first.body['exaggeration']
    assert second.body['face_shade'] == .4
    assert second.body['relief_share'] == .44
    assert Path(bundle, 'oblique.png').read_bytes() != first_pixels
    assert {p: p.read_bytes() for p in before} == before


# --- names standing upright -------------------------------------------------

NAMED = ["ocean", "land", "labels"]


def _tilt_pixels(report) -> np.ndarray:
    with Image.open(report["file"]) as handle:
        return np.asarray(handle.convert("RGBA")).copy()


def _labels(bundle) -> dict:
    return json.loads((Path(bundle) / rs.LABEL_RECORDS_FILENAME).read_text(
        encoding="utf-8"))


def test_a_bundle_keeps_its_placed_names_as_data(world, tmp_path):
    """The camera letters the sheet from the placement the render chose, so
    the render has to keep it: the same names, at the same anchors."""
    bundle = str(tmp_path / "bundle")
    manifest = rs.render(world, bundle, resolution=512, layers=NAMED)
    assert manifest["label_records"] == rs.LABEL_RECORDS_FILENAME
    document = _labels(bundle)
    assert document["resolution"] == manifest["resolution"]
    names = {record["name"] for record in document["labels"]}
    assert {"Harrowmoot", "The Still Water"} <= names
    svg = (Path(bundle) / "labels.svg").read_text(encoding="utf-8")
    for record in document["labels"]:
        assert f">{record['name']}<" in svg
        assert len(record["ink"]) == len(record["halo"]) == 4


def test_without_the_option_names_lie_on_the_ground_as_before(world, tmp_path):
    """Off is the picture this always drew: the labels layer tilted with the
    ground, and nothing in the description about upright names."""
    bundle = str(tmp_path / "bundle")
    rs.render(world, bundle, resolution=256, layers=NAMED)
    plain = rs.oblique_view(world, bundle, pitch_deg=50.0)
    first = Path(plain["file"]).read_bytes()
    assert "upright_labels" not in plain
    assert not any("upright" in note for note in plain["notes"])
    again = rs.oblique_view(world, bundle, pitch_deg=50.0, upright_labels=False)
    assert Path(again["file"]).read_bytes() == first
    with Image.open(again["file"]) as handle:
        assert "upright_labels" not in handle.info.get("render_bundle", "")
        assert "upright_labels" not in json.dumps(handle.info)


def test_upright_names_leave_the_flat_lettering_out_of_the_tilt(world, tmp_path):
    """With no names to stand, the upright view is the ground alone: the
    lettering the plan sheet laid on the ground is not tilted with it."""
    named = str(tmp_path / "named")
    rs.render(world, named, resolution=256, layers=NAMED)
    document = _labels(named)
    document["labels"] = []
    (Path(named) / rs.LABEL_RECORDS_FILENAME).write_text(
        json.dumps(document), encoding="utf-8")
    bare = str(tmp_path / "bare")
    rs.render(world, bare, resolution=256, layers=["ocean", "land"])

    upright = rs.oblique_view(world, named, pitch_deg=50.0, upright_labels=True)
    ground = rs.oblique_view(world, bare, pitch_deg=50.0)
    assert np.array_equal(_tilt_pixels(upright), _tilt_pixels(ground))
    assert upright["upright_labels"]["standing"] == 0


def test_an_upright_name_stands_on_its_projected_anchor(world, tmp_path):
    """One name, at a known place: everything the lettering added to the
    tilted ground sits above the point `project_points` moves that place to,
    centred on it, with its foot on it."""
    named = str(tmp_path / "named")
    rs.render(world, named, resolution=256, layers=NAMED)
    document = _labels(named)
    record = next(item for item in document["labels"] if not item["water"])
    record.update(x=96.0, y=80.0, marker_radius=None)
    document["labels"] = [record]
    (Path(named) / rs.LABEL_RECORDS_FILENAME).write_text(
        json.dumps(document), encoding="utf-8")
    bare = str(tmp_path / "bare")
    rs.render(world, bare, resolution=256, layers=["ocean", "land"])

    upright = rs.oblique_view(world, named, pitch_deg=50.0, upright_labels=True)
    ground = rs.oblique_view(world, bare, pitch_deg=50.0)
    assert upright["upright_labels"] == {
        "standing": 1, "hidden": 0, "crowded": 0, "off_frame": 0}
    changed = np.argwhere(np.any(
        _tilt_pixels(upright) != _tilt_pixels(ground), axis=-1))
    assert changed.size

    source = rs.Source(world)
    elevation, metres = rs.sheet_elevation(
        source, json.loads((Path(named) / "render_manifest.json").read_text()))
    (px, py), = oblique.project_points(
        [(96.0, 80.0)], rows=elevation.shape[0], pitch_deg=50.0,
        elevations=[max(float(elevation[80, 96]), 0.0)],
        metres_per_pixel=metres, exaggeration=upright["exaggeration"],
        top=_tilt_top(world, bare))
    rows, columns = changed[:, 0], changed[:, 1]
    # Its foot is the anchor (the tick's halo reaches a pixel or two past it)
    # and the whole name rises above it, upright: taller than the plan sheet's
    # foreshortened lettering would be, and centred on the anchor's column.
    assert abs(rows.max() - py) <= 3
    assert rows.min() < py - record["size"]
    assert abs((columns.min() + columns.max()) / 2 - px) <= 3


def _tilt_top(world, bundle) -> float:
    """The frame origin the camera used for this bundle's ground."""
    manifest = json.loads((Path(bundle) / "render_manifest.json").read_text())
    elevation, metres = rs.sheet_elevation(rs.Source(world), manifest)
    sheet = np.zeros(elevation.shape + (4,), dtype=np.uint8)
    return oblique.project_sheet(
        sheet, elevation, pitch_deg=50.0, metres_per_pixel=metres,
        sea_level=0.0)["top"]


def test_names_off_the_frame_are_counted_not_drawn(world, tmp_path):
    named = str(tmp_path / "named")
    rs.render(world, named, resolution=256, layers=NAMED)
    document = _labels(named)
    record = dict(document["labels"][0], x=900.0)
    document["labels"] = [record]
    (Path(named) / rs.LABEL_RECORDS_FILENAME).write_text(
        json.dumps(document), encoding="utf-8")
    report = rs.oblique_view(world, named, upright_labels=True)
    assert report["upright_labels"]["off_frame"] == 1
    assert any("outside the picture" in note for note in report["notes"])


def test_a_render_without_names_says_there_is_nothing_to_stand(world, tmp_path):
    bundle = str(tmp_path / "bundle")
    rs.render(world, bundle, resolution=256, layers=["ocean", "land"])
    report = rs.oblique_view(world, bundle, upright_labels=True)
    assert "upright_labels" not in report
    assert any("no place names" in note for note in report["notes"])


def test_a_render_drawn_before_names_were_kept_asks_to_be_drawn_again(
        world, tmp_path):
    bundle = str(tmp_path / "bundle")
    rs.render(world, bundle, resolution=256, layers=NAMED)
    (Path(bundle) / rs.LABEL_RECORDS_FILENAME).unlink()
    with pytest.raises(ValueError, match="Draw it again"):
        rs.oblique_view(world, bundle, upright_labels=True)


def test_the_route_stands_names_up_only_when_asked(world, tmp_path):
    from studio_routes.world_actions import post_render_studio_oblique
    bundle = os.path.join(rs.renders_dir(world), 'upright-names')
    rs.render(world, bundle, resolution=256, layers=NAMED)
    lying = post_render_studio_oblique('world', world, {
        'name': 'upright-names', 'upright_labels': 'yes'}, {})
    standing = post_render_studio_oblique('world', world, {
        'name': 'upright-names', 'upright_labels': True}, {})
    assert lying.status == standing.status == 200
    assert 'upright_labels' not in lying.body
    assert standing.body['upright_labels']['standing'] >= 1


def test_flyover_exports_the_first_and_last_terrain_cameras(world, tmp_path, monkeypatch):
    import io
    import zipfile
    from world import render_flyover
    bundle = tmp_path / "flight"
    rs.render(world, str(bundle), resolution=256, layers=LAYERS)
    monkeypatch.setattr(rs, "resolve_render", lambda *_: str(bundle))
    points = [dict(x=.25, y=.25, zoom=2, pitch=35), dict(x=.75, y=.75, zoom=3, pitch=60)]
    animated = render_flyover.export(world, 'flight', points, 'webp')
    with Image.open(io.BytesIO(animated)) as image:
        assert image.n_frames == 11
        assert image.size == (480, 270)
    data = render_flyover.export(world, 'flight', points, 'zip')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert len(archive.namelist()) == 11
        assert archive.read('frame-0001.png') != archive.read('frame-0011.png')
    with pytest.raises(ValueError):
        list(render_flyover.cameras([points[0], {**points[1], 'x': 2}]))
