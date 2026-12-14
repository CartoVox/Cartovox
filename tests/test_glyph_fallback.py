"""Extended-Latin and IPA letters fall through to a face that carries them.

A bundled plate face is chosen for its look, not for every letter a world can
name. Pillow has no font-family fallback, so the raster helpers split a name
into runs by the face that has each glyph, measure those runs, and set them
on one line. ASCII keeps the old whole-string path, byte for byte.
"""
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont

from world import glyph_fallback
from world.labels import LabelPlacer


ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "web" / "vendor" / "fonts"
EXTENDED = "Poɔm Hɛkas Rigʃoma Ṫordum Ŋaðþæœ"


def _font(name="Newsreader-Variable.ttf", size=32):
    return ImageFont.truetype(str(VENDOR / name), size)


def test_every_letter_of_an_extended_latin_name_has_a_face_that_draws_it():
    for name in ("Newsreader-Variable.ttf", "Newsreader-Italic-Variable.ttf",
                 "Archivo-Variable.ttf", "Cinzel-Variable.ttf"):
        font = _font(name)
        runs = glyph_fallback.font_runs(EXTENDED, font)
        assert "".join(ch for ch, _face in runs) == EXTENDED
        for ch, face in runs:
            assert glyph_fallback.font_covers(face, ch), (name, ch, face.path)


def test_ascii_text_keeps_the_old_whole_string_and_the_same_pixels():
    font = _font()
    old = Image.new("L", (500, 80), 0)
    ImageDraw.Draw(old).text((8, 30), "Po m Hekas Rigoma Tordum", font=font, fill=255)
    new = Image.new("L", (500, 80), 0)
    glyph_fallback.draw_text(ImageDraw.Draw(new), (8, 30), "Po m Hekas Rigoma Tordum",
                             font, 255)
    assert ImageChops.difference(old, new).getbbox() is None


def test_the_width_used_for_placement_is_the_width_the_runs_draw():
    font = _font(size=30)
    draw = ImageDraw.Draw(Image.new("L", (800, 100), 0))
    width = glyph_fallback.text_length(draw, EXTENDED, font)
    assert width > 0
    runs = glyph_fallback.font_runs(EXTENDED, font)
    assert width == pytest.approx(glyph_fallback.run_width(draw, runs))


def test_a_placed_extended_latin_label_has_no_notdef_fallbacks_left():
    image = Image.new("RGB", (900, 240), (240, 235, 220))
    font = _font(size=30)
    placer = LabelPlacer(image, margin=0.0, water=None)
    box = placer.point((100, 100), EXTENDED, font, fill=(20, 18, 14),
                       halo=(240, 235, 220), radius=5, want=None)
    assert box and EXTENDED in placer.placed
    # Every glyph used a face whose cmap has it; the drawn runs carry no
    # .notdef, so the raster has ink for every non-space letter.
    runs = placer._runs(EXTENDED, font)
    assert all(glyph_fallback.font_covers(face, ch) for ch, face in runs)
    assert ImageChops.difference(
        image.crop((0, 0, 1, 1)), Image.new("RGB", (1, 1), (240, 235, 220))
    ).getbbox() is None


def test_a_matplotlib_face_without_a_letter_uses_dejavu_for_pdf_text():
    from matplotlib.font_manager import FontProperties
    import matplotlib
    import os
    root = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
    stix = FontProperties(fname=os.path.join(root, "STIXGeneral.ttf"))
    assert glyph_fallback.matplotlib_face_for_text(stix, "Po m") is stix
    fallback = glyph_fallback.matplotlib_face_for_text(stix, "Ṫordum")
    assert fallback.get_file() != stix.get_file()
    assert all(glyph_fallback.path_covers(fallback.get_file(), ch) for ch in "Ṫordum")


def test_a_vector_map_svg_carries_and_uses_the_fallback_face():
    from world import vector_map as vm
    def doc(text):
        return vm.VectorMap("Test", "", 200, 100, 70, 35, "equal-earth", "equal-earth",
                            0, "flat", "a4", [vm.Layer("labels", "Labels", [
                                vm.Label("name", text, 50, 50, 12, "#000")])])
    extended = vm.to_svg(doc("Poɔm Ṫordum"))
    assert "@font-face" in extended and "CartoVox Fallback Serif" in extended
    assert "serif, 'CartoVox Fallback Serif'" in extended
    ascii_only = vm.to_svg(doc("Po m Tordum"))
    assert "@font-face" not in ascii_only and "Fallback" not in ascii_only


def test_the_committed_city_fallback_subsets_cover_the_map_letters_and_ship_their_licence():
    from fontTools.ttLib import TTFont
    vendor = ROOT / "web" / "vendor" / "fonts"
    for family in ("Serif", "Sans"):
        with TTFont(vendor / f"CartoVoxFallback{family}.ttf") as font:
            cmap = font.getBestCmap()
            assert all(ord(ch) in cmap for ch in "ɔɛʃṪŋðþæœ")
        assert (vendor / f"CartoVoxFallback{family}.woff2").is_file()
        assert (vendor / f"CartoVoxFallback{family}.json").is_file()
    licence = (vendor / "LICENSE_DEJAVU.txt").read_text(encoding="utf-8")
    assert "Bitstream Vera" in licence or "DejaVu" in licence
