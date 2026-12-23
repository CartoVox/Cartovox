"""A name in any script is letters in every picture and PDF, not empty boxes."""
import io
import json
import shutil
import subprocess
import sys

import numpy as np
import pytest
from pypdf import PdfReader

from world import glyph_fallback
from world.print_text import markdown_pdf

BUNDLED = ("القدس", "ירושלים", "दिल्ली", "กรุงเทพ", "ភ្នំពេញ", "Αθήνα", "Москва", "თბილისი")


def embedded(data):
    fonts = set()
    for page in PdfReader(io.BytesIO(data)).pages:
        for font in (page["/Resources"].get("/Font") or {}).values():
            fonts.add(str(font.get_object()["/BaseFont"]))
    return fonts


@pytest.mark.parametrize("name", BUNDLED)
def test_a_booklet_sets_every_bundled_script_in_a_face_that_has_it(name):
    fonts = embedded(markdown_pdf(f"# {name}\n\n- The road to {name}"))
    assert not any("LastResort" in font for font in fonts), fonts


def test_a_vector_map_label_is_set_in_a_face_that_has_it():
    # The faces are chosen for a face named by file and one named by family.
    from matplotlib import font_manager
    for prop in (font_manager.FontProperties(family=["DejaVu Serif"]),
                 font_manager.FontProperties(fname=glyph_fallback.mpl_font_dir() + "/DejaVuSerif.ttf")):
        paths = [str(getattr(path, "path", path)) for path in font_manager.fontManager._find_fonts_by_props(prop)]
        assert paths[0].endswith("DejaVuSerif.ttf")
        assert all(any(path.endswith(face) for path in paths) for face in glyph_fallback.SCRIPT_FACES)
        assert len(paths) == len(set(paths))


def test_the_faces_come_with_matplotlib_whichever_is_loaded_first():
    check = ("from matplotlib import font_manager as fm; "
             "assert fm.FontManager._find_fonts_by_props.cartovox_scripts")
    for first in ("import world", "import matplotlib.font_manager, world"):
        subprocess.run([sys.executable, "-c", f"{first}; {check}"], check=True, timeout=60)


def test_chinese_japanese_and_korean_use_a_face_of_the_system(monkeypatch):
    if not glyph_fallback.host_script_faces():
        pytest.skip("this system has no such face")
    face = glyph_fallback.ImageFont.truetype(glyph_fallback.mpl_font_dir() + "/DejaVuSerif.ttf", 20)
    wanted = [ch for ch in "東京서울" if any(glyph_fallback.path_covers(path, ch)
                                          for path in glyph_fallback.host_script_faces())]
    assert wanted and all(glyph_fallback.font_covers(chosen, ch)
                          for ch, chosen in glyph_fallback.font_runs("".join(wanted), face))
    assert not any("LastResort" in font for font in embedded(markdown_pdf("# " + "".join(wanted))))


def test_a_face_whose_terms_forbid_embedding_is_left_out(monkeypatch, tmp_path):
    from fontTools.ttLib import TTFont
    source = glyph_fallback.mpl_font_dir() + "/DejaVuSans.ttf"
    font = TTFont(source)
    font["OS/2"].fsType = 0x0002
    font.save(tmp_path / "held.ttf")
    assert glyph_fallback._may_embed(source) and not glyph_fallback._may_embed(str(tmp_path / "held.ttf"))


def test_letters_of_two_faces_stand_on_one_baseline():
    from PIL import Image, ImageDraw
    from world.glyph_fallback import draw_text, text_bbox
    face = glyph_fallback.ImageFont.truetype("web/vendor/fonts/Cinzel-Variable.ttf", 60)
    assert glyph_fallback.fallback_fonts(face) and not glyph_fallback.font_covers(face, "Н")
    foot = {}
    for text in ("НHН", "Н"):
        image = Image.new("L", (400, 200))
        draw = ImageDraw.Draw(image)
        draw_text(draw, (20, 40), text, face, 255)
        foot[text] = image.crop((0, 0, 60, 200)).getbbox()[3], image.getbbox()[3]
        left, top, right, bottom = text_bbox(draw, (20, 40), text, face)
        ink = image.getbbox()
        assert left <= ink[0] + 1 and top <= ink[1] + 1 and right >= ink[2] - 1 and bottom >= ink[3] - 1
    assert abs(foot["НHН"][0] - foot["НHН"][1]) <= 1


def test_a_line_is_measured_and_broken_in_the_faces_that_draw_it():
    from world.glyph_fallback import font_length, wrap_text
    face = glyph_fallback.ImageFont.truetype("web/vendor/fonts/Cinzel-Variable.ttf", 40)
    lines = wrap_text("Северная империя " + "ж" * 40, face, 300)
    assert all(font_length(line, face) <= 300 for line in lines)
    assert "".join(lines).replace(" ", "") == "Севернаяимперия" + "ж" * 40


def test_a_drawing_sets_measures_and_boxes_words_in_any_script():
    from PIL import Image, ImageDraw
    from world.glyph_fallback import ScriptDraw, face_for, font_length
    face = glyph_fallback.ImageFont.truetype("web/vendor/fonts/Cinzel-Variable.ttf", 40)
    image = Image.new("L", (600, 80))
    draw = ScriptDraw(ImageDraw.Draw(image))
    assert draw.textlength("Москва", font=face) == font_length("Москва", face)
    draw.text((300, 10), "Москва", fill=255, font=face, anchor="ma")
    left, _top, right, _bottom = draw.textbbox((300, 10), "Москва", font=face, anchor="ma")
    ink = image.getbbox()
    assert abs(ink[0] - left) <= 4 and abs(ink[2] - right) <= 4
    draw.rectangle((0, 0, 5, 5), fill=255)
    assert image.getpixel((2, 2)) == 255
    assert face_for("Ash", face) is face
    assert all(glyph_fallback.font_covers(face_for("Град Ash", face), ch) for ch in "ГрадAsh")


def test_a_region_sheet_and_a_caption_letter_names_in_any_script():
    from PIL import Image
    from world import map_lettering, region_sheet
    from world.glyph_fallback import font_covers
    place = {"class": "city", "population": 9000, "at": [.4, .5]}
    pictures = []
    for name in ("Москва", "Осквам"):
        image = Image.new("RGBA", (800, 400), (200, 200, 180, 255))
        region_sheet._draw_marks(image, {"places": [{**place, "name": name}]})
        pictures.append(image.tobytes())
    # Two names of the same letters in another order: boxes would look alike.
    assert pictures[0] != pictures[1]
    record = dict(text="Море", x=50, y=50, size=1, font="display", angle=0, curve=0, path=None, spacing=0, role="sea",
                  upright=True, path_offset=50, path_shift=0)
    laid = map_lettering.layout(record, {"layer_styles": {}}, 1000, 500, {})
    assert all(font_covers(laid["font"], ch) for ch in "Море")


NAMES = {"กรุงเทพ": 1, "القاهرة الكبرى": 1, "दिल्ली": 1, "서울": 2, "東京": 2, "Łódź": 4}


@pytest.mark.parametrize("name, pieces", NAMES.items())
def test_a_large_map_letters_any_script_and_shapes_it_whole(name, pieces):
    """One Thai town used to stop the whole continent sheet."""
    from world.large_map_draw import Lettering, Scene, draw_band, rgba, shaped, text_pieces, text_width
    from world.large_maps import _text_line
    assert len(text_pieces(name)) == pieces
    ink = rgba("#000000")
    line = _text_line(name, "serif", 40.0, 20.0, 40.0, ink)
    assert len(line.glyphs) == pieces and text_width("serif", name, 40.0) > 20
    # The same name as the label engine lays it: a slot for every character.
    slots = shaped([(ch, 20.0 + 20.0 * i, 40.0, 0.0, 20.0) for i, ch in enumerate(name)])
    assert sum(slot for *_rest, slot in slots) == 20.0 * len(name)
    for item in (line, Lettering(slots, "serif", 40.0, ink)):
        band = np.full((80, 500, 3), 255, np.uint8)
        draw_band(Scene(500, 80, [("labels", [item])], {}), band, 0)
        assert (band < 128).any(axis=2).sum() > 40


@pytest.mark.skipif(not shutil.which("node"), reason="node runs the viewer's code")
def test_the_viewer_pieces_a_name_as_the_large_map_does():
    from world.large_map_draw import shaped
    lines = {name: [[ch, 20 * i, 5, 0, 20] for i, ch in enumerate(name)] for name in NAMES}
    code = """const {shapedGlyphs}=require('./web/continent-labels.js');
      const lines=JSON.parse(process.argv[1]); const out={};
      for(const [name,rows] of Object.entries(lines))
        out[name]=shapedGlyphs(rows.map(([ch,x,y,angle,advance])=>({ch,x,y,angle,advance})))
          .map(g=>[g.ch,g.x,g.y,g.angle,g.advance]);
      process.stdout.write(JSON.stringify(out));"""
    run = subprocess.run(["node", "-e", code, json.dumps(lines)], capture_output=True, text=True, check=True)
    drawn = json.loads(run.stdout)
    for name, rows in lines.items():
        assert drawn[name] == [list(piece) for piece in shaped([tuple(row) for row in rows])]


def test_a_missing_cjk_font_is_named_before_an_export(monkeypatch, tmp_path):
    """Without a system face, Chinese, Japanese and Korean are named, and
    the export check says that installing a font helps."""
    monkeypatch.setattr(glyph_fallback, "host_script_faces", lambda: ())
    assert glyph_fallback.undrawable_scripts(["Ash", "Москва", "กรุงเทพ"]) == ()
    assert glyph_fallback.undrawable_scripts(["北京"]) == ("Chinese or Japanese characters",)
    assert glyph_fallback.undrawable_scripts(["とうきょう"]) == ("Japanese",)
    assert glyph_fallback.undrawable_scripts(["東京"]) == ("Chinese or Japanese characters",)
    assert glyph_fallback.undrawable_scripts(["서울"]) == ("Korean",)
    warning = glyph_fallback.script_font_warning(["北京", "서울"])
    assert warning and "Chinese or Japanese characters, Korean" in warning
    assert "Chinese cannot" not in warning
    assert "Installing a font for them helps." in warning
    world = tmp_path / "named"
    world.mkdir()
    (world / "world_summary.json").write_text(
        json.dumps({"names": {"cities": {"C1": "とうきょう"}}}), encoding="utf-8")
    notice = glyph_fallback.world_script_font_notice(str(world))
    assert notice["scripts"] == ["Japanese"]
    assert "Japanese cannot be drawn on this computer." in notice["warning"]
    assert "Installing a font for it helps." in notice["warning"]
    plan = glyph_fallback.with_script_font_notice({"ready": True}, str(world))
    assert plan["ready"] is True and plan["undrawable_scripts"] == ["Japanese"]
    from studio_routes.world_exports import WORLD_EXPORT_ROUTES, get_script_fonts
    assert any(route.pattern.endswith("/export/script-fonts") for route in WORLD_EXPORT_ROUTES)
    body = get_script_fonts("named", str(world), {}, {}).body
    assert body["scripts"] == ["Japanese"]
    assert "Installing a font for it helps." in body["warning"]
