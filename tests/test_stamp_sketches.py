"""Stamps sketched in CartoVox (world/stamp_sketches.py) kept in symbol packs."""
import base64
import io

import pytest
from PIL import Image

from world import stamp_sketches, style_packs, symbol_packs
from world.presentation import save_presentation


def _sketch(**extra):
    return {"grid": 32, "name": "Cairn", "kind": "symbols", "anchor": [16, 30],
            "paths": [{"points": [[8, 30], [16, 10], [24, 30]], "closed": True, "fill": "fill", "stroke": "ink", "width": 1}],
            **extra}


def test_every_starting_shape_is_clean_and_stands_on_its_foot():
    for row in stamp_sketches.templates():
        image, anchor_x, anchor_y = stamp_sketches.picture(row)
        assert image.width > 8 and image.height > 8
        assert 0.3 < anchor_x < 0.7 and 0.9 < anchor_y <= 1.1, row["id"]


def test_a_sketch_is_checked():
    with pytest.raises(ValueError):
        stamp_sketches.clean_sketch(_sketch(grid=20))
    with pytest.raises(ValueError):
        stamp_sketches.clean_sketch(_sketch(paths=[{"points": [[0, 0], [40, 2]]}]))
    with pytest.raises(ValueError):
        stamp_sketches.clean_sketch(_sketch(tint="rainbow"))
    open_path = stamp_sketches.clean_sketch(_sketch(paths=[{"points": [[1, 1], [5, 5], [9, 1]], "fill": "fill"}]))
    assert open_path["paths"][0]["fill"] == "none"


def test_a_mirror_draws_both_halves():
    half = _sketch(paths=[{"points": [[4, 30], [12, 10]], "stroke": "ink", "width": 2}], mirror="none")
    whole = dict(half, mirror="vertical")
    one = stamp_sketches.picture(stamp_sketches.clean_sketch(half))[0]
    two = stamp_sketches.picture(stamp_sketches.clean_sketch(whole))[0]
    assert two.width > one.width * 2


def test_saving_makes_a_pack_then_redraws_in_place(tmp_path):
    base = str(tmp_path)
    first = stamp_sketches.save({"sketch": _sketch(), "pack_name": "Isle sketches"}, base)
    pack = first["pack"]["id"]
    record = symbol_packs.symbols(pack, base)["symbols"][0]
    assert first["pack"]["name"] == "Isle sketches" and record["tint"] is True
    assert record["draw_mode"] == "sample_color" and record["sketch"]["name"] == "Cairn"
    assert 0.4 < record["anchor_x"] < 0.6 and record["anchor_y"] > 0.9
    again = stamp_sketches.save({"sketch": _sketch(name="Tall cairn", tint="fixed"), "pack": pack,
                                 "symbol": first["symbol"]}, base)
    rows = symbol_packs.symbols(pack, base)["symbols"]
    assert again["symbol"] == first["symbol"] and len(rows) == 1
    assert rows[0]["name"] == "Tall cairn" and rows[0]["tint"] is False and "draw_mode" not in rows[0]
    stamp_sketches.save({"sketch": _sketch(kind="mountains"), "pack": pack}, base)
    assert [row["kind"] for row in symbol_packs.symbols(pack, base)["symbols"]] == ["symbols", "mountains"]
    listed = stamp_sketches.listing(base)["sketches"]
    assert [row["name"] for row in listed] == ["Tall cairn", "Cairn"]


def test_a_picture_the_author_brought_in_is_never_redrawn(tmp_path):
    base = str(tmp_path)
    out = io.BytesIO()
    Image.new("RGBA", (8, 8), (10, 10, 10, 255)).save(out, "PNG")
    pack = symbol_packs.import_pack({"name": "Bought", "files": [
        {"path": "symbols/a.png", "data": base64.b64encode(out.getvalue()).decode()}]}, base)["pack"]["id"]
    with pytest.raises(ValueError):
        stamp_sketches.save({"sketch": _sketch(), "pack": pack, "symbol": "s0001"}, base)


def test_the_preview_is_the_same_picture_each_time():
    first = stamp_sketches.preview(_sketch(), "parchment")
    assert first == stamp_sketches.preview(_sketch(), "parchment")
    assert Image.open(io.BytesIO(first)).size == (480, 304)
    assert first != stamp_sketches.preview(_sketch(), "night")


def test_a_style_pack_carries_the_sketch_whole(tmp_path):
    home, away = str(tmp_path / "home"), str(tmp_path / "away")
    saved = stamp_sketches.save({"sketch": _sketch(), "pack_name": "Sketches"}, home)
    world = tmp_path / "world"
    world.mkdir()
    save_presentation(str(world), {"map_style": "natural"})
    data, _summary = style_packs.export_bytes(str(world), "Mine", drawing=f"pack:{saved['pack']['id']}", base=home)
    other = tmp_path / "other"
    other.mkdir()
    save_presentation(str(other), {"map_style": "natural"})
    result = style_packs.apply(str(other), {"file": base64.b64encode(data).decode()}, base=away)
    pack = result["symbol_drawing"].split(":", 1)[1]
    record = symbol_packs.symbols(pack, away)["symbols"][0]
    assert record["sketch"] == stamp_sketches.clean_sketch(_sketch())
    assert stamp_sketches.listing(away)["sketches"][0]["name"] == "Cairn"
