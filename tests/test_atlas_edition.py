"""The bound atlas as a book: plate numerals, running heads, and a legend
measured from the plates it keys.

Every claim here is read back out of a real bound PDF or out of the plan the
binding prints from, not out of the code that wrote it.
"""

from __future__ import annotations

import json
import math
import os

import numpy as np
import pytest
from PIL import Image
from atlas_helpers import stamp_atlas

from world import atlas_job_runners
from world import atlas_legend
from world.atlas_legend import legend_inputs, numeral_list, roman
from world.pdf_atlas import (HEAD_BAND_MM, MARGIN_MM, PAGE_SIZES_MM, RUNNING_HEAD_MM,
                             _plate_placement, atlas_plan, build_pdf_atlas)

pypdf = pytest.importorskip("pypdf")

W, H = 360, 180


def _lat(row):
    return 90.0 - (row + 0.5) * 180.0 / H


def _lon(col):
    return -180.0 + (col + 0.5) * 360.0 / W


def _plate(path, width, height, seed=0):
    rng = np.random.default_rng(seed)
    Image.fromarray(rng.integers(40, 210, size=(height, width, 3), dtype=np.uint8)).save(path)


#: The region plate's window: rows 40..80, columns 160..220.
REGION = [_lat(79) - 0.25, _lat(40) + 0.25, _lon(160) - 0.5, _lon(219) + 0.5]


def _world(tmp_path, *, source=True, projection="equirectangular", leylines=True,
           polar_power=False):
    """Two plates: the world, and a region with a town, a fort, a track and
    a ley line in it. A second town and a track lie outside the region."""
    root = tmp_path / "world_edition"
    (root / "plates").mkdir(parents=True)
    _plate(root / "plates" / "00-world.png", 900, 450, 1)
    _plate(root / "plates" / "12-the-salt-reach.png", 700, 500, 2)
    (root / "world.json").write_text(json.dumps({"name": "Anoren", "seed": 41, "preset": "balanced"}))
    (root / "world_config.json").write_text(json.dumps({
        "width": W, "height": H, "seed": 41, "radius_km": 6000.0,
        "draw_leylines": leylines}))
    (root / "presentation.json").write_text(json.dumps({"projection": projection}))
    (root / "world_summary.json").write_text(json.dumps({
        "names": {"world": "Anoren"},
        "planet": {"radius_km": 6000.0},
        "atlas_plates": [
            {"file": "00-world", "kind": "world", "mode": "world",
             "region": [-90.0, 90.0, -180.0, 180.0]},
            {"file": "12-the-salt-reach", "kind": "region", "mode": "region", "region": REGION},
        ]}))
    if not source:
        stamp_atlas(root)
        return str(root)
    land = np.zeros((H, W), dtype=bool)
    land[30:150, 40:320] = True
    elevation = np.where(land, 400.0, -3000.0).astype(np.float32)
    elevation[50:60, 170:180] = 2600.0          # a range inside the region
    biome = np.zeros((H, W), dtype=np.int16)
    from world.biomes import BIOME_NAMES
    grass = BIOME_NAMES.index("Temperate grassland")
    boreal = BIOME_NAMES.index("Boreal forest")
    biome[land] = grass
    biome[30:60, 40:320] = boreal
    realm = np.where(land, 0, -1).astype(np.int16)
    fantasy = np.zeros((H, W), dtype=np.int16)
    fantasy[100:110, 60:70] = 3                 # fungal ground, outside the region
    if polar_power:
        from world.fantasy import FANTASY_INDEX
        fantasy[0:2, 120:180] = FANTASY_INDEX["sunken"]
        fantasy[65:73, 178:188] = FANTASY_INDEX["fungal"]
    river = np.zeros((H, W), dtype=bool)
    river[70, 165:200] = True
    lake = np.zeros((H, W), dtype=bool)
    np.savez_compressed(
        root / "world_data.npz", land=land, elevation=elevation, biome_id=biome, realm=realm,
        fantasy_id=fantasy, fantasy_intensity=(fantasy > 0).astype(np.float32),
        is_river=river, lake=lake, boundary_type=np.zeros((H, W), dtype=np.int8))
    track_inside = [[60, 170], [61, 172], [62, 174], [63, 176]]
    track_outside = [[120, 60], [121, 62], [122, 64], [123, 66]]
    (root / "atlas_source.json").write_text(json.dumps({
        "civilization": {
            "cradles": [{"row": 50, "col": 190}],
            "secondary": [{"row": 120, "col": 100}],
            "towns": [{"row": 65, "col": 200}, {"row": 130, "col": 250}],
        },
        "settlement": {
            "roads": [track_inside, track_outside], "road_class": ["track", "trunk"],
            "sea_lanes": [], "forts": [{"row": 55, "col": 185}],
        },
        "fantasy": {"regions": [{"fantasy_id": 3, "lat": _lat(105), "lon": _lon(65)}],
                    "leylines": [[[_lat(45), _lon(165)], [_lat(55), _lon(185)],
                                  [_lat(70), _lon(200)], [_lat(75), _lon(210)]]]},
    }))
    stamp_atlas(root)
    return str(root)


# --- numerals -------------------------------------------------------------

def test_plates_are_numbered_in_roman_and_runs_print_as_ranges():
    assert [roman(n) for n in (1, 4, 9, 14, 40, 1999)] == ["I", "IV", "IX", "XIV", "XL", "MCMXCIX"]
    assert numeral_list([2, 3, 4, 7, 9, 10]) == "II–IV, VII, IX, X"
    assert numeral_list([5]) == "V" and numeral_list([]) == ""
    with pytest.raises(ValueError):
        roman(0)


def test_each_plate_page_carries_a_running_head_and_its_numeral(tmp_path):
    world = _world(tmp_path)
    target = str(tmp_path / "book.pdf")
    result = build_pdf_atlas(world, target, page="a4")
    reader = pypdf.PdfReader(target)
    plates = [row for row in result["contents"] if row["numeral"]]
    assert [(row["numeral"], row["title"]) for row in plates] == [
        ("I", "World"), ("II", "The Salt Reach")]
    for row, section in zip(plates, ("The world", "Regions")):
        text = " ".join(reader.pages[row["page"] - 1].extract_text().split())
        # The head: the world on one side, the section and plate on the other.
        assert "Anoren" in text and f"{section} · Plate {row['numeral']}" in text
        # The caption: the numeral, then the title, then the page number.
        assert f"PLATE {row['numeral']} {row['title']}" in text
        assert str(row["page"]) in text.split()
    contents = " ".join(reader.pages[1].extract_text().split())
    assert "Legend 3" in contents
    assert "I World — the known world 4" in contents
    assert "II The Salt Reach 5" in contents
    assert result["plate_numerals"][1] == {"file": "12-the-salt-reach.png", "numeral": "II",
                                           "page": 5, "title": "The Salt Reach"}


@pytest.mark.parametrize("page", sorted(PAGE_SIZES_MM))
@pytest.mark.parametrize("pixels", [(4800, 2721), (4200, 3150), (3600, 2700), (1200, 2400)])
def test_a_plate_never_reaches_up_into_its_running_head(page, pixels):
    placement = _plate_placement(page, *pixels)
    _width, height = placement["page_inches"]
    drawn_h = placement["printed_inches"][1]
    margin, head = MARGIN_MM / 25.4, HEAD_BAND_MM / 25.4
    caption = placement["caption_inches"]
    top_of_plate = (height - drawn_h + caption - head) / 2 + drawn_h
    rule = height - (RUNNING_HEAD_MM + 2.5) / 25.4
    assert top_of_plate <= rule - 2.0 / 25.4 + 1e-9, (page, pixels)
    bottom_of_plate = top_of_plate - drawn_h
    assert bottom_of_plate >= margin + caption - 1e-9


# --- the legend -----------------------------------------------------------

def test_the_legend_keys_what_each_plate_draws_at_its_scale(tmp_path):
    plan = atlas_plan(_world(tmp_path), page="a4")
    legend = plan["legend"]
    assert legend["pages"] == 1 and legend["first_page"] == 3 and legend["source"] == "measured"
    assert plan["first_plate_page"] == 4
    keyed = set(legend["keyed"])
    # Settlements: the capital is in the region, the city only on the world
    # plate; towns, the fort and stamped terrain only close in.
    assert {"capital", "city", "town", "fort", "mountain", "tree_conifer"} <= keyed
    # A track is never drawn on the world plate, and the one inside the
    # region is; the trunk road outside it is drawn on the world plate.
    assert {"road_track", "road_trunk"} <= keyed
    assert {"river", "frontier", "leyline", "graticule", "sea"} <= keyed
    assert "power_fungal" in keyed and "lake" not in keyed and "sea_lane" not in keyed
    assert "ground:Temperate grassland" in keyed and "ground:Boreal forest" in keyed


def test_the_legend_says_which_plates_show_a_mark_when_not_all_do(tmp_path):
    world = _world(tmp_path)
    from world.pdf_atlas import plate_sequence
    plates = plate_sequence(world)
    regions = {"00-world.png": [-90.0, 90.0, -180.0, 180.0], "12-the-salt-reach.png": REGION}
    for plate in plates:
        plate["mode"] = "world" if plate["kind"] == "world" else "region"
    facts = atlas_legend.measure(world, plates, regions,
                                 {"00-world.png": 10.0, "12-the-salt-reach.png": 8.0},
                                 inputs=legend_inputs(world))
    rows = {row["id"]: row for row in facts["rows"]}
    assert rows["town"]["plates"] == [2] and rows["town"]["note"] == "Plate II"
    assert rows["road_track"]["plates"] == [2]
    assert rows["road_trunk"]["plates"] == [1] and rows["road_trunk"]["note"] == "Plate I"
    assert rows["power_fungal"]["plates"] == [1]
    # The capital is a stamp on the region and a dot on the world plate.
    assert [chip["type"] for chip in rows["capital"]["chips"]] == ["sprite", "dot"]
    assert "a dot on the world plate" in rows["capital"]["note"]
    assert rows["city"]["plates"] == [1]
    # The ley line only on a regional plate, and only when the world draws them.
    assert rows["leyline"]["plates"] == [2]
    shares = [row["share"] for row in facts["rows"] if row["section"] == "ground"]
    assert shares == sorted(shares, reverse=True) and math.isclose(sum(shares), 1.0, abs_tol=0.01)


def test_ley_lines_are_not_keyed_on_a_world_that_does_not_draw_them(tmp_path):
    plan = atlas_plan(_world(tmp_path, leylines=False))
    assert "leyline" not in plan["legend"]["keyed"]


def test_each_plate_scale_is_its_ground_over_its_printed_width(tmp_path):
    world = _world(tmp_path)
    plan = atlas_plan(world, page="a4")
    scales = {row["plate"]: row for row in plan["legend"]["scales"]}
    printed = {row["file"]: _plate_placement("a4", *row["pixels"])["printed_inches"][0]
               for row in plan["density"]["plates"]}
    circumference = 2 * math.pi * 6000.0
    world_km_per_cm = circumference / (printed["00-world.png"] * 2.54)
    assert scales["I"]["km_per_cm"] == pytest.approx(world_km_per_cm, rel=1e-3)
    assert scales["I"]["basis"] == "at the equator"
    # The region's window is 60 cells of a 360-cell grid across.
    region_km_per_cm = circumference * 60 / 360 / (printed["12-the-salt-reach.png"] * 2.54)
    assert scales["II"]["km_per_cm"] == pytest.approx(region_km_per_cm, rel=1e-3)
    assert scales["II"]["basis"] == "along the meridians"
    denominator = scales["II"]["denominator"]
    assert denominator == pytest.approx(region_km_per_cm * 1e5, rel=0.05)
    assert len(str(denominator).rstrip("0")) <= 2, "two significant figures"
    # Printed on the page as the plan says.
    target = str(tmp_path / "book.pdf")
    build_pdf_atlas(world, target, page="a4")
    text = " ".join(pypdf.PdfReader(target).pages[2].extract_text().split())
    assert f"1 : {denominator:,}" in text
    assert "Legend" in text and "Plate carrée" in text and "Town" in text


def test_the_world_plates_projection_is_keyed_and_a_folded_one_has_no_single_scale(tmp_path):
    plan = atlas_plan(_world(tmp_path, projection="equal-earth"))
    projections = {row["id"]: row for row in plan["legend"]["projections"]}
    assert projections["equal-earth"]["plates"] == [1]
    assert projections["plate-carree"]["plates"] == [2]
    assert plan["legend"]["scales"][0]["denominator"] is not None
    folded = atlas_plan(_world(tmp_path / "b", projection="cahill"))
    assert folded["legend"]["scales"][0]["denominator"] is None
    assert folded["legend"]["scales"][1]["denominator"] is not None


def test_the_bound_legend_keys_power_ground_as_drawn_on_the_page(tmp_path):
    world = _world(tmp_path / "projected", projection="equal-earth", polar_power=True)
    straight = _world(tmp_path / "straight", polar_power=True)
    assert "power_sunken" in atlas_plan(straight)["legend"]["keyed"]
    plan = atlas_plan(world, page="a4")
    assert "power_sunken" not in plan["legend"]["keyed"]
    assert {"power_fungal", "capital", "town", "road_track"} <= set(plan["legend"]["keyed"])

    target = str(tmp_path / "projected.pdf")
    build_pdf_atlas(world, target, page="a4")
    text = " ".join(pypdf.PdfReader(target).pages[2].extract_text().split())
    from world.fantasy import FANTASY_INDEX, FANTASY_NAME
    assert FANTASY_NAME[FANTASY_INDEX["sunken"]] not in text
    assert FANTASY_NAME[FANTASY_INDEX["fungal"]] in text


def test_a_world_without_its_renderer_source_keys_scales_only(tmp_path):
    plan = atlas_plan(_world(tmp_path, source=False))
    legend = plan["legend"]
    assert legend["source"] == "scales" and legend["keyed"] == []
    assert len(legend["scales"]) == 2 and legend["pages"] == 1


def test_the_legend_swatches_are_the_plates_own_stamps(tmp_path):
    """A stamp swatch is the renderer's sprite on the plates' paper, not a
    blank chip: it holds pixels darker than the paper."""
    images = atlas_legend.chip_image([{"type": "sprite", "kind": "city", "args": (3,)},
                                      {"type": "river"}, {"type": "ground", "biome": "Boreal forest"}],
                                     seed=41)
    paper = np.array(atlas_legend.PLATE_PAPER)
    for image in images[:2]:
        pixels = np.asarray(image.convert("RGB")).reshape(-1, 3).astype(int)
        assert (np.abs(pixels - paper).sum(axis=1) > 60).mean() > 0.02
    from world.atlas import PALETTES
    ground = np.asarray(images[2].convert("RGB"))[5, 5]
    assert tuple(int(v) for v in ground) == PALETTES["atlas"][0]["Boreal forest"]


def test_every_page_number_after_the_legend_moves_by_its_pages_only(tmp_path):
    """The legend is the one addition in front of the plates: with it the
    plates and the gazetteer start exactly its page count later."""
    world = _world(tmp_path)
    plan = atlas_plan(world, page="a5")
    shift = plan["legend"]["pages"]
    assert shift >= 1
    assert [row["page"] for row in plan["plate_numerals"]] == [3 + shift, 4 + shift]
    assert os.path.isfile(os.path.join(world, "atlas_source.json"))


# --- the Atlas Edition: the book as an output of building -----------------

from world import atlas_edition  # noqa: E402


def test_an_edition_is_a_paper_create_offers_or_none():
    assert [atlas_edition.normalise_edition(v) for v in ("A4", "a3", "letter", "", None, "a5", "tabloid")] == [
        "a4", "a3", "letter", "none", "none", "none", "none"]
    assert atlas_edition.lettering_books("named") == [True]
    assert atlas_edition.lettering_books("unlabelled") == [False]
    assert atlas_edition.lettering_books("both") == [True, False]


def test_the_book_waits_for_its_last_plate_then_binds_beside_the_world(tmp_path):
    world = _world(tmp_path)
    lines = []
    waiting = atlas_edition.after_plates(world, "a4", "named",
                                         {"requested_count": 2, "completed_count": 1},
                                         log=lines.append)
    assert waiting["state"] == "waiting" and waiting["books"] == []
    assert not os.path.exists(os.path.join(world, "exports", "atlas-a4.pdf"))
    assert "1 of 2 plates are drawn" in lines[-1]
    bound = atlas_edition.after_plates(world, "a4", "named",
                                       {"requested_count": 2, "completed_count": 2},
                                       log=lines.append)
    assert bound["state"] == "bound" and bound["page"] == "a4"
    (book,) = bound["books"]
    assert book["file"] == os.path.join("exports", "atlas-a4.pdf") and book["labelled"]
    reader = pypdf.PdfReader(os.path.join(world, book["file"]))
    assert len(reader.pages) == book["pages"] and book["plates"] == 2
    assert "Legend" in reader.pages[2].extract_text()
    assert lines[-1].startswith("[atlas edition] bound atlas-a4.pdf")
    assert atlas_edition.after_plates(world, "none", "named", {})["state"] == "none"


def test_both_letterings_bind_the_lettered_book_and_the_one_to_paint_on(tmp_path):
    world = _world(tmp_path)
    for name in ("00-world", "12-the-salt-reach"):
        Image.open(os.path.join(world, "plates", f"{name}.png")).save(
            os.path.join(world, "plates", f"{name}-unlabelled.png"))
    stamp_atlas(world)
    result = atlas_edition.bind(world, "letter", "both")
    assert [book["file"] for book in result["books"]] == [
        os.path.join("exports", "atlas-letter.pdf"),
        os.path.join("exports", "atlas-letter-unlabelled.pdf")]
    # The book to paint on has no gazetteer: its plates name nothing.
    lettered, bare = (pypdf.PdfReader(os.path.join(world, book["file"])) for book in result["books"])
    assert len(bare.pages) <= len(lettered.pages)


def test_a_book_that_cannot_be_bound_is_reported_not_raised(tmp_path, monkeypatch):
    import world.pdf_atlas as pdf_atlas

    def broken(*_args, **_kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(pdf_atlas, "export_pdf_atlas", broken)
    lines = []
    result = atlas_edition.bind(_world(tmp_path), "a4", "named", log=lines.append)
    assert result["state"] == "failed" and "disk full" in result["error"]
    assert "could not be bound" in lines[-1]


def test_the_edition_rides_in_the_recipe_and_is_read_back_for_a_finished_run(tmp_path):
    from world.world_recipe import _normalise_atlas_options
    assert _normalise_atlas_options({"edition": "a3"})["edition"] == "a3"
    assert _normalise_atlas_options({"edition": "a5"})["edition"] == "none"
    assert _normalise_atlas_options({})["edition"] == "none"
    world = _world(tmp_path)
    assert atlas_edition.requested_edition(world) == "none"
    with open(os.path.join(world, "world_recipe.json"), "w", encoding="utf-8") as handle:
        json.dump({"atlas_options": {"edition": "a3", "label_output": "named"}}, handle)
    assert atlas_edition.requested_edition(world) == "a3"


def test_the_generate_route_accepts_a_paper_and_refuses_anything_else():
    from studio_routes.jobs import _atlas_options
    options, error = _atlas_options({"atlas_options": {"edition": "a4"}})
    assert error is None and options["edition"] == "a4"
    options, error = _atlas_options({"atlas_options": {}})
    assert error is None and options["edition"] == "none"
    options, error = _atlas_options({"atlas_options": {"edition": "a5"}})
    assert options is None and error.status == 400


def test_the_cost_line_states_what_binding_adds_after_the_plates():
    from world.generation_preflight import preflight
    from world.presets import get_preset_config
    cfg = get_preset_config("balanced")
    plain = preflight(cfg=cfg, tier="full", atlas=True, atlas_options={"label_output": "named"})
    assert plain["edition"]["books"] == 0 and plain["shape"]["edition"] == "none"
    one = preflight(cfg=cfg, tier="full", atlas=True,
                    atlas_options={"label_output": "named", "edition": "a4"})
    two = preflight(cfg=cfg, tier="full", atlas=True,
                    atlas_options={"label_output": "both", "edition": "a4"})
    assert one["shape"]["edition"] == "a4" and one["edition"]["books"] == 1
    from world.generation_preflight import _plate_output_pixels
    expected = atlas_edition.bind_seconds(_plate_output_pixels(cfg, one["shape"]))
    low, high = one["edition"]["range_seconds"]
    assert low <= expected <= high and high < 90, "seconds, not minutes"
    assert one["edition"]["text"].startswith("The bound A4 atlas adds ")
    assert "sec" in one["edition"]["time_text"]
    # Both letterings bind two books: twice the time and twice the bytes.
    assert two["edition"]["books"] == 2
    assert two["edition"]["range_bytes"][0] == 2 * one["edition"]["range_bytes"][0]
    # The build's own estimate is unchanged by the book.
    assert one["time"] == preflight(cfg=cfg, tier="full", atlas=True,
                                    atlas_options={"label_output": "named"})["time"]
    # Without the atlas there are no plates to bind.
    off = preflight(cfg=cfg, tier="full", atlas=False, atlas_options={"edition": "a4"})
    assert off["edition"]["books"] == 0


def test_a_deferred_run_that_draws_the_last_plate_binds_the_requested_book(tmp_path, monkeypatch):
    import world.deferred_atlas as deferred_atlas
    from world import job_runners

    world = _world(tmp_path)
    with open(os.path.join(world, "world_recipe.json"), "w", encoding="utf-8") as handle:
        json.dump({"atlas_options": {"edition": "a4", "label_output": "named"}}, handle)
    monkeypatch.setattr(deferred_atlas, "render_deferred_atlas", lambda *_a, **_k: {
        "deferred": [], "completed_plate_count": 1,
        "atlas_render": {"requested_count": 1, "completed_count": 1}})
    monkeypatch.setattr(job_runners, "record_revision", lambda *_a, **_k: None)

    class Handle:
        def __init__(self):
            self.lines, self.done, self.fields = [], None, {}
        progress = staticmethod(lambda *_a: None)
        yielding_progress = progress
        stop_requested = staticmethod(lambda: False)

        def log(self, line):
            self.lines.append(line)

        def update(self, **fields):
            self.fields.update(fields)

        def complete(self, step, *, outputs=None, **_kwargs):
            self.done = (step, outputs)

        def fail(self, exc, *_a, **_k):
            raise exc

    handle = Handle()
    atlas_job_runners.run_deferred_atlas(handle, atlas_job_runners.DeferredAtlasSpec(
        world_dir=world, quality="", label_output=""))
    step, outputs = handle.done
    assert step == "All requested atlas plates are ready"
    assert outputs["atlas_edition"]["state"] == "bound"
    assert os.path.isfile(os.path.join(world, "exports", "atlas-a4.pdf"))
    assert handle.fields["current_step"] == "Binding the Atlas Edition"


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node is required")
def test_create_names_the_book_in_its_output_line():
    import subprocess
    module = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "web", "create-workflow.js")
    script = (f"const w = require({json.dumps(module)});"
              "process.stdout.write(JSON.stringify({"
              "none: w.actionModel({atlas: true, tier: 'full', edition: 'none'}),"
              "a4: w.actionModel({atlas: true, tier: 'full', edition: 'a4'}),"
              "letter: w.actionModel({atlas: true, tier: 'full', edition: 'letter'}),"
              "off: w.actionModel({atlas: false, tier: 'full', edition: 'a4'})}));")
    result = json.loads(subprocess.run(["node", "-e", script], capture_output=True,
                                       text=True, timeout=60, check=True).stdout)
    assert result["none"]["consequence"] == "Saved world + selected illustrated plates"
    assert result["a4"]["consequence"] == (
        "Saved world + selected illustrated plates + bound A4 atlas")
    assert "into an A4 book" in result["a4"]["note"]
    assert "into a Letter book" in result["letter"]["note"]
    assert "bound" not in result["off"]["consequence"]


def test_the_binding_estimate_holds_the_bindings_it_was_measured_from():
    """The constants against the runs the module docstring cites: 65 MP of
    publication plates in 7.2-8.5 s, 33 MP of Draft plates in 3.6-4.1 s."""
    for megapixels, low, high in ((65, 7.2, 8.5), (33, 3.6, 4.1)):
        guess = atlas_edition.bind_seconds(megapixels * 1e6)
        assert guess * atlas_edition.BIND_BAND[0] <= low
        assert high <= guess * atlas_edition.BIND_BAND[1]
