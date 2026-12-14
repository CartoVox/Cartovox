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
