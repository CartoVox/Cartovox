"""Your own symbol packs: imported safely, read by folder, drawn where asked."""

from __future__ import annotations

import base64
import io
import zipfile

import numpy as np
import pytest
from PIL import Image

from world import symbol_packs as packs
from world import map_symbols
from world import render_studio as rs
from test_render_studio import world  # noqa: F401  (fixture)


def _png(width=40, height=60, colour=(120, 80, 40, 255), margin=6) -> bytes:
    image = Image.new("RGBA", (width + 2 * margin, height + 2 * margin), (0, 0, 0, 0))
    image.paste(Image.new("RGBA", (width, height), colour), (margin, margin))
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def _zip(members) -> str:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members:
            archive.writestr(name, data)
    return base64.b64encode(out.getvalue()).decode("ascii")


def _files(members):
    return [{"path": name, "data": base64.b64encode(data).decode("ascii")} for name, data in members]


@pytest.fixture()
def base(tmp_path):
    return str(tmp_path / "data")


def test_a_zip_becomes_a_pack_read_by_its_folders(base):
    result = packs.import_pack({"name": "Inkwell", "zip": _zip([
        ("Inkwell/mountains/peak_a.png", _png()),
        ("Inkwell/mountains/peak_b_tint.png", _png(50, 30)),
        ("Inkwell/trees/pine/fir.png", _png(20, 50)),
        ("Inkwell/symbols/ships/cog.png", _png()),
        ("Inkwell/readme.txt", b"hello"),
        ("__MACOSX/Inkwell/._peak_a.png", b"junk"),
        ("Inkwell/drawn/serpent.svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>"),
    ])}, base)
    assert result["added"] == 4
    assert [entry["path"] for entry in result["to_draw"]] == ["drawn/serpent.svg"]
    assert any("readme.txt" in line for line in result["skipped"])
    pack = packs.symbols(result["pack"]["id"], base)
    by_name = {symbol["name"]: symbol for symbol in pack["symbols"]}
    assert by_name["peak a"]["kind"] == "mountains" and not by_name["peak a"]["tint"]
    assert by_name["peak b"]["tint"]
    assert by_name["fir"]["kind"] == "trees" and packs.tree_kind(by_name["fir"]) == 0
    assert (by_name["cog"]["kind"], by_name["cog"]["group"]) == ("symbols", "ships")
    # Trimmed to the drawn pixels.
    assert (by_name["peak a"]["w"], by_name["peak a"]["h"]) == (40, 60)
    image = packs.picture(pack["id"], by_name["peak a"]["id"], base)
    assert image.size == (40, 60)


@pytest.mark.parametrize("name", ["../evil.png", "/etc/evil.png", "C:/evil.png", "a/../../evil.png",
                                  "..\\evil.png"])
def test_a_zip_that_reaches_outside_the_pack_is_refused_whole(base, name):
    with pytest.raises(ValueError, match="unsafe path"):
        packs.import_pack({"zip": _zip([("mountains/ok.png", _png()), (name, _png())])}, base)
    assert packs.listing(base)["packs"] == []


def test_a_link_and_a_bomb_are_refused(base):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        info = zipfile.ZipInfo("mountains/link.png")
        info.external_attr = (0o120777 << 16)
        archive.writestr(info, "/etc/passwd")
    with pytest.raises(ValueError, match="link"):
        packs.import_pack({"zip": base64.b64encode(out.getvalue()).decode()}, base)
    bomb = _zip([("mountains/huge.png", b"\0" * (4 * 1024 * 1024))])
    with pytest.raises(ValueError, match="unpacks to far more"):
        packs.import_pack({"zip": bomb}, base)


def test_counts_and_sizes_are_capped(base, monkeypatch):
    monkeypatch.setattr(packs, "MAX_ZIP_MEMBERS", 3)
    with pytest.raises(ValueError, match="at most 3 files"):
        packs.import_pack({"zip": _zip([(f"trees/t{i}.png", _png()) for i in range(4)])}, base)
    monkeypatch.setattr(packs, "MAX_ZIP_MEMBERS", 6000)
    monkeypatch.setattr(packs, "MAX_PACK_SYMBOLS", 2)
    result = packs.import_pack({"files": _files([(f"trees/t{i}.png", _png()) for i in range(3)])}, base)
    assert result["added"] == 2 and "the pack is full" in result["skipped"][0]
    monkeypatch.setattr(packs, "MAX_INPUT_SIDE", 64)
    result = packs.add_files(result["pack"]["id"], _files([("hills/big.png", _png(100, 100))]), base)
    assert result["added"] == 0


def test_a_picture_that_is_not_one_is_skipped_not_stored(base):
    result = packs.import_pack({"files": _files([("hills/a.png", _png()), ("hills/b.png", b"not a png"),
                                                 ("hills/empty.png", _png(colour=(0, 0, 0, 0)))])}, base)
    assert result["added"] == 1 and len(result["skipped"]) == 2


def test_why_a_picture_was_left_out_reads_in_the_reader_language(base):
    from world.ui_text import say, sidecars
    result = packs.import_pack({"files": _files([("hills/a.png", _png()), ("hills/b.png", b"not a png"),
                                                 ("hills/empty.png", _png(colour=(0, 0, 0, 0)))])}, base)
    # The English is as it was; each reason carries its message.
    assert result["skipped"] == ["hills/b.png: This file could not be read as a picture",
                                 "hills/empty.png: the picture is empty"]
    said = sidecars(result)["i18n"]["skipped"]
    assert [message["key"] for message in said] == ["{path}: {reason}", "{path}: the picture is empty"]
    assert say(result["skipped"][1], "de") == "hills/empty.png: Das Bild ist leer"


def test_names_and_ids_never_become_paths(base):
    pack = packs.import_pack({"files": _files([("hills/a.png", _png())])}, base)["pack"]["id"]
    for bad in ("../x", "pack_zz", "", None):
        with pytest.raises(ValueError):
            packs.load(bad, base)
    for bad in ("../s0001", "s1", "s0001.png"):
        with pytest.raises(ValueError):
            packs.picture_path(pack, bad, base)
    packs.delete(pack, base)
    with pytest.raises(FileNotFoundError):
        packs.load(pack, base)


def test_a_pack_draws_render_studio_mountains_and_falls_back_elsewhere(world, tmp_path, monkeypatch):
    base = str(tmp_path / "data")
    monkeypatch.setattr(packs, "data_root", lambda: base)
    pack = packs.import_pack({"files": _files([("mountains/m.png", _png(60, 40, (200, 30, 30, 255)))])},
                             base)["pack"]["id"]
    layers = ["mountains", "forests"]
    plain = rs.render(world, str(tmp_path / "plain"), resolution=1024, layers=layers)
    mine = rs.render(world, str(tmp_path / "mine"), resolution=1024, layers=layers,
                     appearance={"symbol_pack": pack})

    def pixels(manifest, out, layer):
        item = next(entry for entry in manifest["layers"] if entry["id"] == layer)
        return np.asarray(Image.open(tmp_path / out / item["file"]).convert("RGBA"))
    red = pixels(mine, "mine", "mountains")
    drawn = red[..., 3] > 200
    assert drawn.any() and (red[drawn][:, 0] > 150).mean() > 0.6
    assert not np.array_equal(red, pixels(plain, "plain", "mountains"))
    # No trees in the pack: the forests are the stamp style's own.
    assert np.array_equal(pixels(mine, "mine", "forests"), pixels(plain, "plain", "forests"))
    # A pack this computer does not have draws the stamp style.
    missing = rs.render(world, str(tmp_path / "missing"), resolution=1024, layers=layers,
                        appearance={"symbol_pack": "pack_0123456789abcdef"})
    assert np.array_equal(pixels(missing, "missing", "mountains"), pixels(plain, "plain", "mountains"))


def test_the_world_map_library_puts_pictures_where_the_pack_has_them(base):
    pack = packs.import_pack({"files": _files([("trees/oak.png", _png()),
                                               ("hills/h_tint.png", _png(80, 30))])}, base)["pack"]["id"]
    library = packs.world_library(map_symbols.library("relief"), pack, "natural", base)
    kinds = {}
    for drawing in library["symbols"].values():
        kinds.setdefault(drawing["kind"], set()).add(drawing["layers"][0]["role"])
    assert kinds["broadleaf"] == {"image"} and kinds["hill"] == {"image"}
    assert "image" not in kinds["mountain"]
    hill = next(d for d in library["symbols"].values() if d["kind"] == "hill")["layers"][0]
    assert "tint=" in hill["href"] and hill["w"] == 1.0 and hill["h"] < 1.0


def test_a_picture_becomes_scatterable_artwork(base):
    result = packs.import_pack({"name": "Boats", "files": _files([("symbols/ships/cog.png", _png())])}, base)
    pack = result["pack"]["id"]
    asset = packs.artwork(pack, "s0001", base)
    from world.map_art import clean_assets
    assert clean_assets([asset])[0]["pack"] == "Boats"
