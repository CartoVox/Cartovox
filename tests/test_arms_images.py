"""Imported pictures for arms and flags: bounded, sanitised, and used everywhere."""
import base64
import io
import json
from pathlib import Path

import pytest
from PIL import Image

from world import arms_images, flags, heraldry
from world.lore_override import apply_lore_overrides, get_lore_overrides, save_lore_overrides


def picture_data(fmt="PNG", size=(80, 60), colour=(200, 10, 10)):
    output = io.BytesIO()
    Image.new("RGB", size, colour).save(output, format=fmt)
    mime = "image/png" if fmt == "PNG" else "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(output.getvalue()).decode()


def svg_data(text):
    return "data:image/svg+xml;base64," + base64.b64encode(text.encode("utf-8")).decode()


def flag_spec():
    return {**flags.options()["default"], "pattern": "horizontal", "emblem": ""}


@pytest.fixture
def world(tmp_path):
    (tmp_path / "world_config.json").write_text(json.dumps({"seed": 991}))
    (tmp_path / "world_summary.json").write_text(json.dumps({"realm_geography": {}}))
    lore = {"cultures": [], "realms": [
        {"id": "realm_1", "name": "Grimvhorzad", "flag": flag_spec()}]}
    (tmp_path / "world_lore.json").write_text(json.dumps(lore))
    return tmp_path


def test_a_png_import_is_kept_and_shown_as_svg_and_png(world):
    result = arms_images.store(str(world), "arms", "realms", "realm_1",
                               picture_data(), name="my arms.png")
    assert result["image"] == {"file": "arms/imported/realms/realm_1.png", "name": "my arms.png"}
    assert (world / "arms" / "imported" / "realms" / "realm_1.png").is_file()
    assert arms_images.clean_meta(result["image"], "arms") == result["image"]
    assert arms_images.available(str(world), "arms", result["image"])
    svg, png = arms_images.artwork(str(world), "arms", result["image"], title="Arms of Grimvhorzad")
    assert svg.startswith(b"<svg") and b"<title>Arms of Grimvhorzad</title>" in svg
    assert b"data:image/png;base64," in svg
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(png)) as picture:
        assert picture.size == (80, 60)
    # A record outside the world's pictures folder is refused.
    with pytest.raises(ValueError):
        arms_images.clean_meta({"file": "arms/imported/realms/../../evil.png"}, "arms")
    with pytest.raises(ValueError):
        arms_images.clean_meta({"file": "flags/imported/realm_1.png"}, "arms")


def test_a_jpeg_import_becomes_a_png_and_a_still_svg_wraps_it(world):
    result = arms_images.store(str(world), "arms", "places", "C1", picture_data("JPEG"))
    assert result["image"]["file"] == "arms/imported/places/C1.png"
    svg, png = arms_images.artwork(str(world), "arms", result["image"])
    with Image.open(io.BytesIO(png)) as picture:
        assert picture.format == "PNG" and picture.size == (80, 60)
    assert b'viewBox="0 0 80 60"' in svg


def test_imports_are_size_capped_and_only_png_jpeg_or_svg(world):
    huge = "data:image/png;base64," + base64.b64encode(b"x" * (arms_images.MAX_BYTES + 3)).decode()
    with pytest.raises(ValueError, match="at most 4 MB"):
        arms_images.store(str(world), "arms", "realms", "realm_1", huge)
    with pytest.raises(ValueError, match="Choose a PNG, JPEG or SVG picture"):
        arms_images.store(str(world), "arms", "realms", "realm_1",
                          "data:image/gif;base64," + base64.b64encode(b"GIF89a").decode())
    with pytest.raises(ValueError, match="Choose a PNG, JPEG or SVG picture"):
        arms_images.store(str(world), "arms", "realms", "realm_1", "")


def test_an_imported_svg_is_sanitised_and_keeps_only_its_own_references(world):
    hostile = """<svg xmlns="http://www.w3.org/2000/svg" width="40" height="30" onload="alert(1)">
      <script>alert(2)</script>
      <foreignObject><body xmlns="http://www.w3.org/1999/xhtml">x</body></foreignObject>
      <image href="https://example.invalid/outside.png" width="10" height="10"/>
      <rect width="10" height="10" fill="url(https://example.invalid/paint)"/>
      <path d="M0,0 L10,10" style="fill:url(javascript:alert(3));stroke:red"/>
      <a href="javascript:alert(4)"><text x="2" y="12">safe</text></a>
    </svg>"""
    raster = picture_data()
    result = arms_images.store(str(world), "flags", None, "realm_1", svg_data(hostile),
                               raster=raster, name="hostile.svg")
    stored = (world / result["image"]["file"]).read_text()
    assert "script" not in stored.lower()
    assert "onload" not in stored.lower()
    assert "foreignObject" not in stored
    assert "example.invalid" not in stored
    assert "javascript" not in stored.lower()
    assert "safe" in stored and 'viewBox="0 0 40 30"' in stored
    svg, png = arms_images.artwork(str(world), "flags", result["image"], title="Flag of Grimvhorzad")
    assert b"<image" not in svg or b"data:image/png;base64," in svg
    assert png.startswith(b"\x89PNG\r\n\x1a\n")


def test_an_svg_needs_a_drawn_preview_unless_it_embeds_a_raster(world):
    vector = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10"/></svg>'
    with pytest.raises(ValueError, match="needs a drawn preview"):
        arms_images.store(str(world), "flags", None, "realm_1", svg_data(vector))
    embedded = (f'<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60">'
                f'<image href="{picture_data()}" width="80" height="60"/></svg>')
    result = arms_images.store(str(world), "flags", None, "realm_1", svg_data(embedded))
    assert result["image"]["file"].endswith(".svg")
    assert (world / "flags" / "imported" / "realm_1.png").is_file()


def test_a_realm_arms_import_replaces_the_drawing_and_returns_to_it(world):
    generated = {row["id"]: heraldry.svg(row["spec"], title=f"Arms of {row['name']}: {row['blazon']}")
                 for row in heraldry.realm_arms(str(world))}
    result = arms_images.store(str(world), "arms", "realms", "realm_1", picture_data())
    overrides = get_lore_overrides(str(world))
    overrides["realms"] = {"realm_1": {"arms_image": result["image"]}}
    save_lore_overrides(str(world), overrides)
    lore = apply_lore_overrides(json.loads((world / "world_lore.json").read_text()), overrides)
    rows = heraldry.write(str(world), lore=lore)
    assert rows[0]["authored"] and rows[0]["image"] == result["image"] and rows[0]["blazon"] == ""
    assert b"data:image/png;base64," in (world / "arms" / "realm_1.svg").read_bytes()
    assert (world / "arms" / "realm_1.png").read_bytes().startswith(b"\x89PNG")
    saved = json.loads((world / "arms" / "arms.json").read_text())["realms"][0]
    assert saved["imported"] is True and saved["blazon"] == ""
    # Back to the generated design: the drawing is byte-for-byte what it was.
    overrides["realms"] = {"realm_1": {}}
    save_lore_overrides(str(world), overrides)
    rows = heraldry.write(str(world))
    assert not rows[0]["authored"] and rows[0]["blazon"]
    assert (world / "arms" / "realm_1.svg").read_text() == generated["realm_1"]


def test_a_flag_import_replaces_the_drawn_flag_and_returns_to_it(world):
    lore = json.loads((world / "world_lore.json").read_text())
    drawn = flags.write(str(world), lore)[0]
    before = (world / drawn["path"]).read_bytes(), (world / drawn["png"]).read_bytes()
    result = arms_images.store(str(world), "flags", None, "realm_1", picture_data())
    realm = lore["realms"][0]
    realm["flag_image"] = result["image"]
    rows = flags.write(str(world), lore)
    assert rows[0]["image"] == result["image"]
    assert b"data:image/png;base64," in (world / rows[0]["path"]).read_bytes()
    assert rows[0]["png"] == "flags/realm_1.png"
    # The picture is exported as the flag's PNG, not a drawing of the draft.
    with Image.open(world / rows[0]["png"]) as image:
        assert image.size == (80, 60)
    realm.pop("flag_image")
    rows = flags.write(str(world), lore)
    assert "image" not in rows[0]
    assert ((world / rows[0]["path"]).read_bytes(), (world / rows[0]["png"]).read_bytes()) == before


def test_a_house_and_a_town_can_import_their_arms(tmp_path, monkeypatch):
    from studio_routes.society import get_more_arms, get_more_arms_file
    from tests.test_markets import marketed
    from world.manuscript.characters import create_character

    summary, lore = marketed()
    lore["realm_settlements"] = {"realm_a": [{"id": "C1", "name": "Aldhaven"}]}
    (tmp_path / "world_summary.json").write_text(json.dumps(summary))
    (tmp_path / "world_lore.json").write_text(json.dumps(lore))
    realm = {"id": "realm_a", "key": "C1", "name": "Westmark", "authored": False,
             "image": None,
             "spec": heraldry.clean_spec({"shape": "heater", "field": {"division": "plain",
                                                                       "tinctures": ["gules"]}})}
    monkeypatch.setattr(heraldry, "realm_arms", lambda *args, **kwargs: [realm])
    monkeypatch.setattr(heraldry, "ensure", lambda *args, **kwargs: None)
    create_character(str(tmp_path), "Aldric Vane", {"house": "Vane", "realm": "Westmark"})
    house = arms_images.store(str(tmp_path), "arms", "houses", "vane", picture_data())
    town = arms_images.store(str(tmp_path), "arms", "places", "C1", picture_data("JPEG"))
    overrides = get_lore_overrides(str(tmp_path))
    overrides["arms_images"] = {"houses": {"vane": house["image"]}, "places": {"C1": town["image"]}}
    save_lore_overrides(str(tmp_path), overrides)

    body = get_more_arms("w", str(tmp_path), {}, {}).body
    house_row = next(row for row in body["houses"] if row["id"] == "vane")
    town_row = next(row for row in body["places"] if row["id"] == "C1")
    assert house_row["image"] == house["image"] and "<image" in house_row["svg"]
    assert town_row["image"] == town["image"] and "<image" in town_row["svg"]
    assert (tmp_path / "arms" / "houses" / "vane.svg").read_bytes().startswith(b"<svg")
    assert (tmp_path / "arms" / "places" / "C1.png").read_bytes().startswith(b"\x89PNG")
    exported = get_more_arms_file("w", str(tmp_path), {"id": ["C1"], "format": ["png"]}, {})
    assert exported.content_type == "image/png"
    with Image.open(io.BytesIO(exported.body)) as image:
        assert image.size == (80, 60)
    assert heraldry.drawn_arms(str(tmp_path), "houses", house_row)["svg"] == "arms/houses/vane.svg"
    assert not house_row["blazon"]


def test_saved_worlds_without_imports_stay_byte_identical(world):
    heraldry.write(str(world))
    flags.write(str(world), json.loads((world / "world_lore.json").read_text()))
    before = {path.name: path.read_bytes() for path in (world / "arms").iterdir() if path.is_file()}
    flags_before = {path.name: path.read_bytes() for path in (world / "flags").iterdir() if path.is_file()}
    heraldry.write(str(world))
    flags.write(str(world), json.loads((world / "world_lore.json").read_text()))
    after = {path.name: path.read_bytes() for path in (world / "arms").iterdir() if path.is_file()}
    flags_after = {path.name: path.read_bytes() for path in (world / "flags").iterdir() if path.is_file()}
    assert before == after and flags_before == flags_after
    assert not (world / "arms" / "imported").exists()
    assert not (world / "flags" / "imported").exists()


def test_the_import_routes_keep_the_picture_and_refuse_bad_records(world):
    from studio_routes.world_actions import post_arms_import, post_flags_import
    arms = post_arms_import('w', str(world), {"target": "realm_1", "group": "realms",
                                              "data": picture_data()}, {})
    assert arms.status == 200 and arms.body["image"]["file"] == "arms/imported/realms/realm_1.png"
    flag = post_flags_import('w', str(world), {"target": "realm_1", "data": picture_data("JPEG")}, {})
    assert flag.status == 200 and flag.body["image"]["file"] == "flags/imported/realm_1.png"
    refused = post_arms_import('w', str(world), {"target": "../escape", "group": "realms",
                                                 "data": picture_data()}, {})
    assert refused.status == 400 and "Choose whose arms" in refused.body["error"]
    overrides = get_lore_overrides(str(world))
    overrides["realms"] = {"realm_1": {"arms_image": {"file": "arms/imported/realms/realm_1.exe"}}}
    with pytest.raises(ValueError, match="imported pictures folder"):
        save_lore_overrides(str(world), overrides)


def test_an_svg_cannot_smuggle_javascript_through_entities_or_animation():
    from world import arms_images

    raw = (b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10">'
           b'<a href="#x"><set attributeName="href" to="java&#9;script:alert(1)"/>'
           b'<animate attributeName="xlink:href" values="javascript:alert(1)"/>'
           b'<rect width="10" height="10" fill="red" data-x="java&#10;script:alert(1)"/></a></svg>')
    cleaned = arms_images.sanitize_svg(raw).decode("utf-8")
    assert "<set" not in cleaned and "<animate" not in cleaned
    assert "script:" not in cleaned.replace("\t", "").replace("\n", "")
    assert "<rect" in cleaned
