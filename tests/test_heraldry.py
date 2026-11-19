"""Realm arms (F-3 heraldry): the rule of tincture, blazons, drawings and a world's arms."""
import json
import random
import xml.etree.ElementTree as ET

import pytest

from world import heraldry as h


def context(index, **extra):
    return {"id": f"realm_{index}", "name": f"Realm {index}", "colour": "#bb6f65", "culture_index": index,
            "government": "", "pressures": {}, "geography": {}, **extra}


def test_every_generated_coat_keeps_the_rule_of_tincture():
    rng = random.Random(3)
    governments = ["Kingdom", "Merchant Republic", "Temple Oracle", "Warband Clan", "Assembly of Estates", ""]
    patterns = ["fishing port", "rain-fed agrarian heartland", "pastoral steppe", "mining town"]
    colours = ["#bb6f65", "#6889b7", "#9076b0", "#be9754", "#5b9781", "#a9678a", "#858f5e"]
    seen = set()
    for index in range(2000):
        spec = h.design(rng.randrange(10**6), context(
            index, colour=rng.choice(colours), government=rng.choice(governments),
            pressures={"settlement_pattern": rng.choice(patterns), "coastal": rng.random() < .3,
                       "elevation_m": rng.uniform(0, 3000)},
            geography={"rivers": ["R"] if rng.random() < .4 else [], "ranges": ["M"] if rng.random() < .4 else [],
                       "biomes": [{"biome": rng.choice(["Temperate broadleaf forest", "Hot desert", "Tundra"]),
                                   "share_pct": 40}]}))
        assert h.clean_spec(spec) == spec
        field = spec["field"]["tinctures"]
        if len(field) == 2:
            assert h.is_metal(field[0]) != h.is_metal(field[1])
        ordinary, charge = spec.get("ordinary"), spec.get("charge")
        if ordinary:
            assert h.is_metal(ordinary["tincture"]) != h.is_metal(field[0])
        if charge and charge["tincture"] != "counterchanged":
            under = ordinary["tincture"] if ordinary and ordinary["kind"] in ("chief", "pile", "cross", "saltire") else field[0]
            assert h.is_metal(charge["tincture"]) != h.is_metal(under)
        seen.add(h.blazon(spec))
    assert len(seen) > 1200          # varied, not a handful of stock coats


def test_the_same_world_always_gives_the_same_arms_and_the_realm_colour_leads():
    assert h.design(5, context(1)) == h.design(5, context(1))
    assert h.design(5, context(1)) != h.design(6, context(1)) or h.design(5, context(2)) != h.design(5, context(1))
    assert [h._nearest_tincture(c) for c in ("#bb6f65", "#6889b7", "#9076b0", "#be9754", "#5b9781")] == \
        ["gules", "azure", "purpure", "or", "vert"]


def test_a_sea_realm_bears_the_sea_and_a_crown_rules_a_kingdom():
    kinds = {h.design(seed, context(1, pressures={"coastal": True}, government="Kingdom")).get("charge", {}).get("kind")
             for seed in range(200)}
    assert {"anchor", "fish", "crown"} <= kinds
    # The sea is the realm's coastal line (civilization.COASTAL_KM, saved as
    # "coastal"), not a distance between cell centres read against its own number.
    inland = {h.design(seed, context(1, pressures={"coastal": False, "coast_distance_km": 10},
                                     government="Kingdom")).get("charge", {}).get("kind")
              for seed in range(200)}
    assert not {"anchor", "fish"} & inland


@pytest.mark.parametrize("spec, words", [
    ({"field": {"division": "plain", "tinctures": ["gules"]},
      "ordinary": {"kind": "fess", "line": "wavy", "tincture": "argent"},
      "charge": {"kind": "mullet", "arrangement": "three", "tincture": "or"}},
     "Gules, a fess wavy argent between three mullets or."),
    ({"field": {"division": "plain", "tinctures": ["azure"]},
      "ordinary": {"kind": "chief", "line": "plain", "tincture": "argent"},
      "charge": {"kind": "roundel", "arrangement": "three", "tincture": "gules"}},
     "Azure, on a chief argent three torteaux."),
    ({"field": {"division": "plain", "tinctures": ["vert"]}, "charge": {"kind": "anchor", "arrangement": "one", "tincture": "argent"}},
     "Vert, an anchor argent."),
    ({"field": {"division": "per pale", "tinctures": ["sable", "or"]}, "charge": {"kind": "tower", "arrangement": "one"}},
     "Per pale sable and or, a tower counterchanged."),
    ({"field": {"division": "plain", "tinctures": ["purpure"]},
      "ordinary": {"kind": "bordure", "line": "plain", "tincture": "or"},
      "charge": {"kind": "crescent", "arrangement": "two", "tincture": "argent"}},
     "Purpure, two crescents argent within a bordure or."),
    ({"field": {"division": "quarterly", "tinctures": ["gules", "argent"]}}, "Quarterly gules and argent."),
])
def test_blazons_read_as_heralds_write_them(spec, words):
    assert h.blazon(h.clean_spec(spec)) == words


@pytest.mark.parametrize("spec, message", [
    ({"field": {"division": "plain", "tinctures": ["gules"]}, "charge": {"kind": "mullet", "tincture": "azure"}},
     "rule of tincture"),
    ({"field": {"division": "per pale", "tinctures": ["gules", "azure"]}}, "one metal and one colour"),
    ({"field": {"division": "per fess", "tinctures": ["gules", "or"]},
      "ordinary": {"kind": "fess", "tincture": "argent"}}, "plain field"),
    ({"field": {"division": "plain", "tinctures": ["or"]},
      "ordinary": {"kind": "saltire", "line": "wavy", "tincture": "gules"}}, "drawn wavy"),
    ({"shape": "hexagon", "field": {"division": "plain", "tinctures": ["or"]}}, "shield"),
])
def test_arms_that_break_heraldry_are_refused_with_the_reason(spec, message):
    with pytest.raises(ValueError, match=message):
        h.clean_spec(spec)


def test_drawings_are_whole_svg_that_can_sit_side_by_side():
    one = h.svg(h.design(1, context(1)), size=100, title="Arms of Realm 1")
    two = h.svg(h.design(2, context(2)), size=100)
    for drawing in (one, two):
        root = ET.fromstring(drawing)
        assert root.tag.endswith("svg") and root.get("viewBox") == "0 0 200 240"
    ids = lambda text: {element.get("id") for element in ET.fromstring(text).iter() if element.get("id")}
    assert ids(one) and not ids(one) & ids(two)


@pytest.fixture
def world(tmp_path):
    (tmp_path / "world_config.json").write_text(json.dumps({"seed": 991}))
    (tmp_path / "world_summary.json").write_text(json.dumps({"realm_geography": {
        "C1": {"rivers": ["The Long River"], "ranges": [], "deserts": [], "biomes": []}}}))
    lore = {"cultures": [{"id": "culture_1"}, {"id": "culture_2"}],
            "realms": [{"id": "realm_1", "name": "Grimvhorzad", "culture_id": "culture_2", "government_type": "Kingdom",
                        "pressures": {"coast_distance_km": 20, "coastal": True}},
                       {"id": "realm_2", "name": "Herewald", "culture_id": "culture_1",
                        "arms": {"shape": "kite", "field": {"division": "plain", "tinctures": ["vert"]},
                                 "charge": {"kind": "tree", "arrangement": "one", "tincture": "or"}}}]}
    (tmp_path / "world_lore.json").write_text(json.dumps(lore))
    return tmp_path


def test_a_worlds_arms_are_drawn_to_files_and_an_authors_design_wins(world):
    rows = h.write(str(world))
    by_id = {row["id"]: row for row in rows}
    assert by_id["realm_2"]["authored"] and by_id["realm_2"]["blazon"] == "Vert, a tree or."
    assert not by_id["realm_1"]["authored"] and by_id["realm_1"]["spec"]["shape"] == h.SHAPES[1]
    assert (world / "arms" / "realm_1.svg").read_text().startswith("<svg")
    saved = json.loads((world / "arms" / "arms.json").read_text())
    assert [row["id"] for row in saved["realms"]] == ["realm_1", "realm_2"]
    # A realm that is gone takes its drawing with it; the rows go to the summary.
    (world / "arms" / "realm_9.svg").write_text("<svg/>")
    h.write(str(world))
    assert not (world / "arms" / "realm_9.svg").exists()
    assert h.summary_rows(rows)[0] == {"id": "realm_1", "key": "C1", "name": "Grimvhorzad",
                                       "blazon": by_id["realm_1"]["blazon"], "blazons": h.blazons(by_id["realm_1"]["spec"]), "authored": False,
                                       "path": "arms/realm_1.svg", "png": "arms/realm_1.png"}
    # The picture beside each drawing, for manuscripts; drawn once per design.
    picture = world / "arms" / "realm_1.png"
    assert picture.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    stamp = picture.stat().st_mtime_ns
    h.write(str(world))
    assert picture.stat().st_mtime_ns == stamp


def test_the_routes_read_the_arms_and_draw_a_design(world):
    from studio_routes.world_actions import post_arms_preview
    from studio_routes.world_reference_reads import get_arms
    listed = get_arms("w", str(world), {}, {}).body
    assert [row["path"] for row in listed["realms"]] == ["arms/realm_1.svg", "arms/realm_2.svg"]
    assert listed["options"]["tinctures"][0] == {"id": "or", "colour": h.TINCTURES["or"], "metal": True}
    drawn = post_arms_preview("w", str(world), {"spec": {"field": {"division": "plain", "tinctures": ["sable"]},
                                                          "charge": {"kind": "key", "arrangement": "two", "tincture": "or"}}}, {})
    assert drawn.status == 200 and drawn.body["valid"] and drawn.body["blazon"] == "Sable, two keys or."
    assert drawn.body["blazons"]["fr"] == "De sable à deux clés d’or."
    assert listed["realms"][0]["blazons"] == h.blazons(listed["realms"][0]["spec"])
    assert drawn.body["svg"].startswith("<svg")
    refused = post_arms_preview("w", str(world), {"spec": {"field": {"division": "plain", "tinctures": ["sable"]},
                                                            "charge": {"kind": "key", "tincture": "gules"}}}, {})
    assert refused.status == 200 and not refused.body["valid"] and "rule of tincture" in refused.body["reason"]


def test_overlapping_read_and_save_publish_one_complete_design(world, monkeypatch):
    """A first draw and a newer authored design must not share pending files."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from world import heraldry_png

    entered = threading.Event()
    release = threading.Event()
    second_started = threading.Event()
    second_finished = threading.Event()
    draw_png = heraldry_png.png

    def pause_first_picture(*args, **kwargs):
        if not entered.is_set():
            entered.set()
            assert release.wait(5), "The first drawing was never released"
        return draw_png(*args, **kwargs)

    def first_draw():
        return h.write(str(world))

    def authored_draw():
        second_started.set()
        try:
            return h.write(str(world))
        finally:
            second_finished.set()

    monkeypatch.setattr(heraldry_png, "png", pause_first_picture)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(first_draw)
        try:
            assert entered.wait(5), "The first drawing did not start"
            lore = json.loads((world / "world_lore.json").read_text())
            lore["realms"][1]["arms"]["field"]["tinctures"] = ["azure"]
            (world / "world_lore.json").write_text(json.dumps(lore))
            second = pool.submit(authored_draw)
            assert second_started.wait(5), "The overlapping save did not start"
            # Let an independent publisher finish; a serialized publisher
            # proceeds once the first drawing is released below.
            second_finished.wait(1)
        finally:
            release.set()
        assert len(first.result(timeout=10)) == len(second.result(timeout=10)) == 2

    expected = h.realm_arms(str(world))
    saved = json.loads((world / "arms" / "arms.json").read_text())
    for row, published in zip(expected, saved["realms"], strict=True):
        assert published["spec"] == row["spec"]
        assert (world / "arms" / f"{row['id']}.svg").read_text() == h.svg(
            row["spec"], title=f"Arms of {row['name']}: {row['blazon']}")
        assert (world / "arms" / f"{row['id']}.png").read_bytes() == draw_png(
            row["spec"], h.PNG_WIDTH)
    assert not list((world / "arms").glob("*.tmp"))


def test_failed_picture_publication_retains_the_design_marker_for_retry(world, monkeypatch):
    """A failed PNG must not mark its newer design as already drawn."""
    h.write(str(world))
    drawing = world / "arms" / "realm_2.svg"
    picture = world / "arms" / "realm_2.png"
    previous_svg, previous_png = drawing.read_bytes(), picture.read_bytes()
    lore = json.loads((world / "world_lore.json").read_text())
    lore["realms"][1]["arms"]["field"]["tinctures"] = ["azure"]
    (world / "world_lore.json").write_text(json.dumps(lore))
    replace = h.os.replace

    def fail_picture(source, destination):
        if str(destination) == str(picture):
            raise OSError("Picture publication failed")
        return replace(source, destination)

    with monkeypatch.context() as failed:
        failed.setattr(h.os, "replace", fail_picture)
        with pytest.raises(OSError, match="Picture publication failed"):
            h.write(str(world))
    assert drawing.read_bytes() == previous_svg
    assert picture.read_bytes() == previous_png
    assert not list((world / "arms").glob("*.tmp"))
    h.write(str(world))
    assert drawing.read_bytes() != previous_svg
    assert picture.read_bytes() != previous_png


def test_the_codex_realm_page_shows_the_arms_and_their_blazon(tmp_path):
    from world.codex import _write_realm_file
    realm = {"name": "Grimvhorzad", "capital": "Zothfelak", "culture_name": "The Zothfi"}
    _write_realm_file(str(tmp_path), realm, {}, {"by_id": {}},
                      arms={"path": "../assets/arms/realm_1.svg", "blazon": "Gules, a mullet or."})
    page = next(tmp_path.iterdir()).read_text()
    assert "![Arms of Grimvhorzad](../assets/arms/realm_1.svg)" in page
    assert "**Arms**: *Gules, a mullet or.*" in page


def test_the_picture_is_the_drawing():
    """The PNG draws what the SVG draws: the same tinctures in the same places."""
    import io
    import numpy as np
    from PIL import Image
    from world import heraldry_png
    spec = {"shape": "heater", "field": {"division": "per pale", "tinctures": ["or", "gules"]},
            "charge": {"kind": "mullet", "arrangement": "one", "tincture": "counterchanged"}}
    image = np.asarray(Image.open(io.BytesIO(heraldry_png.png(spec, 200))).convert("RGBA")).astype(int)
    height, width = image.shape[:2]
    assert (width, height) == (200, 240)
    assert image[236, 4, 3] == 0 and image[236, 195, 3] == 0      # beside the point: clear
    left, right = image[60, 30, :3], image[60, 170, :3]          # or to the left, gules to the right
    assert left[0] > 180 and left[1] > 130 and left[2] < 110
    assert right[0] > 120 and right[1] < 80 and right[2] < 80
    # The mullet counterchanged: gules where it lies on or, or where it lies on gules.
    centre_left, centre_right = image[110, 92, :3], image[110, 108, :3]
    assert centre_left[1] < 90 and centre_right[1] > 120
    for command in ("M10,10 h20 v20 h-20 Z", "M0,0 C10,0 10,10 0,10 Z", "M0,0 Q5,10 10,0 Z",
                    "M0,0 A5,5 0 0 1 10,0 Z", "M0,0 L10,0 V10 H0 Z"):
        assert heraldry_png.subpaths(command)[0], command


def test_pictures_drawn_ahead_are_the_ones_written(world, tmp_path_factory, monkeypatch):
    from world import heraldry_png
    plain = tmp_path_factory.mktemp("plain")
    for name in ("world_config.json", "world_summary.json", "world_lore.json"):
        (plain / name).write_bytes((world / name).read_bytes())
    h.write(str(plain))
    from world import generation_performance
    monkeypatch.setattr(generation_performance, "artwork_workers", lambda count, *a: 2)
    assert h.draw_ahead(str(world)) == 2
    drawn = []
    original = heraldry_png.png
    monkeypatch.setattr(heraldry_png, "png", lambda *a, **k: drawn.append(1) or original(*a, **k))
    h.write(str(world))
    # Nothing was drawn again, and every file is the one drawn without help.
    assert not drawn
    for name in sorted(path.name for path in (plain / "arms").iterdir()):
        assert (world / "arms" / name).read_bytes() == (plain / "arms" / name).read_bytes()
    assert h._drawn_ahead(str(world)) == {}


def test_arms_already_on_disk_are_not_drawn_ahead(world, tmp_path_factory, monkeypatch):
    """A rebuild keeps every realm's arms whose design marker and picture
    are on disk, so drawing them ahead beside it is work for nothing."""
    from world import generation_performance
    kept = tmp_path_factory.mktemp("kept")
    for name in ("world_config.json", "world_summary.json", "world_lore.json"):
        (kept / name).write_bytes((world / name).read_bytes())
    h.write(str(kept))
    monkeypatch.setattr(generation_performance, "artwork_workers", lambda count, *a: 2)
    assert h.draw_ahead(str(kept)) == 0
    # A picture gone from disk is drawn ahead again, and only that one.
    picture = sorted((kept / "arms").glob("*.png"))[0]
    picture.unlink()
    assert h.draw_ahead(str(kept)) == 1
    h.write(str(kept))
    assert picture.is_file()
    assert h._drawn_ahead(str(kept)) == {}


def test_no_more_than_two_pictures_are_drawn_ahead_at_once(world, monkeypatch):
    """Four supersampled canvases at once, beside the city plans and the
    first data maps, set a Quick build's peak; two finish before ``write``
    asks for them."""
    from world import generation_performance, heraldry_png
    rows = h.realm_arms(str(world))
    many = [{**rows[0], "spec": {**rows[0]["spec"], "shape": shape}}
            for shape in h.SHAPES]
    monkeypatch.setattr(h, "realm_arms", lambda *a, **k: many)
    monkeypatch.setattr(heraldry_png, "png", lambda *a, **k: b"")
    asked = []
    monkeypatch.setattr(generation_performance, "artwork_workers",
                        lambda count, *a: asked.append(count) or count)
    assert h.draw_ahead(str(world)) == len({h._design_key(row["spec"]) for row in many}) > 2
    assert asked == [h.AHEAD_WORKERS] == [2]
    h._drawn_ahead(str(world))


def test_a_design_changed_after_drawing_ahead_is_drawn_again(world, monkeypatch):
    from world import generation_performance, heraldry_png
    monkeypatch.setattr(generation_performance, "artwork_workers", lambda count, *a: 2)
    h.draw_ahead(str(world))
    lore = json.loads((world / "world_lore.json").read_text())
    lore["realms"][1]["arms"]["charge"]["tincture"] = "argent"
    (world / "world_lore.json").write_text(json.dumps(lore))
    drawn = []
    original = heraldry_png.png
    monkeypatch.setattr(heraldry_png, "png", lambda *a, **k: drawn.append(1) or original(*a, **k))
    rows = h.write(str(world))
    assert len(drawn) == 1
    assert (world / "arms" / "realm_2.png").read_bytes() == original(rows[1]["spec"], h.PNG_WIDTH)


def test_blazons_inflect_the_field_ordinary_and_accompanying_charges():
    design = h.clean_spec({"field": {"tinctures": ["azure"]},
                           "ordinary": {"kind": "fess", "line": "wavy", "tincture": "argent"},
                           "charge": {"kind": "mullet", "arrangement": "three", "tincture": "or"}})
    assert h.blazons(design) == {
        "fr": "D’azur à la fasce ondée d’argent accompagnée de trois étoiles d’or.",
        "de": "In Blau ein silberner gewellter Balken, begleitet von drei goldenen Sternen.",
        "pl": "W polu błękitnym pas falisty srebrny między trzema gwiazdami złotymi.",
        "es": "De azur, una faja ondada de plata acompañada de tres estrellas de oro.",
        "pt": "De azul, uma faixa ondada de prata acompanhada de três estrelas de ouro.",
    }


def test_every_valid_division_and_charge_has_a_counterchanged_blazon():
    for division in h.DIVISIONS[1:]:
        for kind in h.CHARGES:
            spec = h.clean_spec({"field": {"division": division, "tinctures": ["argent", "vert"]},
                                 "charge": {"kind": kind, "arrangement": "two"}})
            descriptions = h.blazons(spec)
            assert len(set(descriptions.values())) == 5
            assert descriptions["de"].endswith("in verwechselten Farben.")
            assert descriptions["pl"].endswith("barw przemiennych.")
