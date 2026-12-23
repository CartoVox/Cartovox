"""Unit and API tests for B12 Beta-reader DOCX round trip and full-wrap cover builder."""

from __future__ import annotations

import base64
import io
import os
import re
import zipfile
import pytest

from studio_routes.world_exports import get_beta_docx_export, get_full_wrap_cover
from studio_routes.world_mutations import patch_manuscript_beta_docx
from studio_routes.world_read import dispatch_world_read_route
from world import author_fonts
from world.manuscript import books as ms_books
from world.manuscript import cover_builder, docx_roundtrip, suggestions


def _make_returned_docx(chapter_title: str) -> bytes:
    """Build a realistic Word .docx containing w:ins, w:del, and word/comments.xml."""
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        f'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>{chapter_title}</w:t></w:r></w:p>'
        "<w:p>"
        '<w:r><w:t xml:space="preserve">The </w:t></w:r>'
        '<w:del w:id="1" w:author="Mira" w:date="2026-11-25T10:00:00Z"><w:r><w:delText>old</w:delText></w:r></w:del>'
        '<w:ins w:id="2" w:author="Mira" w:date="2026-11-25T10:00:05Z"><w:r><w:t>ancient</w:t></w:r></w:ins>'
        '<w:r><w:t xml:space="preserve"> harbor </w:t></w:r>'
        '<w:commentRangeStart w:id="10"/>'
        '<w:r><w:t>slept beneath fog.</w:t></w:r>'
        '<w:commentRangeEnd w:id="10"/>'
        '<w:r><w:commentReference w:id="10"/></w:r>'
        "</w:p>"
        "<w:p><w:r><w:t>Lanterns swayed.</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    comments_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:comment w:id="10" w:author="Mira" w:date="2026-11-25T10:01:00Z">'
        "<w:p><w:r><w:t>Great opening image — mention the lighthouse bell here?</w:t></w:r></w:p>"
        "</w:comment></w:comments>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("word/comments.xml", comments_xml)
    return buf.getvalue()


def test_beta_docx_export_and_import_into_suggest_review(tmp_path):
    world_dir = str(tmp_path / "book_world")
    os.makedirs(world_dir, exist_ok=True)
    book = ms_books.create_book(world_dir, "Salt & Ash")
    bid = book["id"]
    book = ms_books.create_chapter(world_dir, bid, "Harbor Fog")
    ch_file = book["chapters"][-1]["file"]
    ms_books.save_chapter(world_dir, bid, ch_file, "The old harbor slept beneath fog.\n\nLanterns swayed.")

    # Export chapter as clean OOXML .docx via route
    exp_resp = get_beta_docx_export("book_world", world_dir, {"book": [bid], "chapter": [ch_file]}, {})
    assert exp_resp.status == 200
    assert exp_resp.content_type == docx_roundtrip.DOCX_MIME
    with zipfile.ZipFile(io.BytesIO(exp_resp.body), "r") as zf:
        names = set(zf.namelist())
        assert {"[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml"}.issubset(names)
        xml_txt = zf.read("word/document.xml").decode("utf-8")
        assert "Harbor Fog" in xml_txt
        assert "The old harbor slept beneath fog." in xml_txt

    # Re-import returned .docx with w:ins, w:del, and word/comments.xml via PATCH route
    returned = _make_returned_docx("Harbor Fog")
    imp_resp = patch_manuscript_beta_docx("book_world", world_dir, {
        "book": bid,
        "chapter": ch_file,
        "author": "Mira",
        "data_b64": base64.b64encode(returned).decode("ascii"),
    }, {})
    assert imp_resp.status == 200
    payload = imp_resp.body
    assert payload["insertions"] == 1
    assert payload["deletions"] == 1
    assert payload["comments"] == 1
    assert payload["suggestions_total"] == 2

    # Chapter Markdown now carries native CartoVox suggestion markers & note anchors.
    reloaded = ms_books.read_chapter(world_dir, bid, ch_file)
    md = reloaded["markdown"]
    assert '<!-- atlas:del id=beta_del_1 by="Mira"' in md
    assert '<!-- atlas:ins id=beta_ins_2 by="Mira"' in md
    assert "<!-- atlas:note id=beta_c_10 -->slept beneath fog.<!-- /atlas:note -->" in md
    assert suggestions.as_written(md).startswith("The old harbor ")
    assert suggestions.as_accepted(md).startswith("The ancient harbor ")
    # Comment is persisted in chapter annotations.
    notes = reloaded.get("annotations") or []
    assert any(n["id"] == "beta_c_10" and "lighthouse bell" in n["text"] and n.get("by") == "Mira" for n in notes)


RICH = """<!-- atlas:scene id=sc1 -->

<!-- atlas:layout align=center indent=0 -->
The *old* **har*bour*** cost 5 \\* 3 <!-- atlas:note id=n1 -->crowns<!-- /atlas:note -->.[^1]

* salt
* ash

Roses are red\\
Violets are blue.

![[01_relief.png|A map]]

<!-- atlas:scene id=sc2 -->

She <!-- atlas:ins id=i1 by="Me" at=2026-01-01T00:00:00Z -->never <!-- /atlas:ins -->slept.

[^1]: A note.
"""


def _changed(raw: bytes, *swaps) -> bytes:
    """The exported file with its document changed, as Word would save it."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as old, zipfile.ZipFile(out, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            if name == "word/document.xml":
                text = data.decode("utf-8")
                for before, after in swaps:
                    assert before in text, before
                    text = text.replace(before, after, 1)
                data = text.encode("utf-8")
            new.writestr(name, data)
    return out.getvalue()


def test_a_second_readers_comments_do_not_replace_the_firsts(tmp_path):
    """Word counts comments and changes from the start in every file, so the
    second reader's comment 10 was saved over the first reader's."""
    world_dir = str(tmp_path / "w")
    bid = ms_books.create_book(world_dir, "Salt")["id"]
    ch_file = ms_books.create_chapter(world_dir, bid, "Harbor Fog")["chapters"][-1]["file"]
    ms_books.save_chapter(world_dir, bid, ch_file, "The old harbor slept beneath fog.\n\nLanterns swayed.")
    first = _make_returned_docx("Harbor Fog")
    second = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(first)) as old, zipfile.ZipFile(second, "w") as new:
        for name in old.namelist():
            new.writestr(name, old.read(name).replace(b"Mira", b"Jonas").replace(b"ancient", b"weary")
                         .replace(b"Great opening image", b"Too slow"))
    docx_roundtrip.import_beta_docx(world_dir, bid, ch_file, first)
    docx_roundtrip.import_beta_docx(world_dir, bid, ch_file, second.getvalue())
    chapter = ms_books.read_chapter(world_dir, bid, ch_file)
    said = {note["by"]: note["text"] for note in chapter["annotations"]}
    assert said["Mira"].startswith("Great opening") and said["Jonas"].startswith("Too slow")
    ids = re.findall(r"<!-- atlas:\w+ id=(\S+)", chapter["markdown"])
    assert len(ids) == len(set(ids)) and {note["id"] for note in chapter["annotations"]} <= set(ids)
    # The same file again brings no second copy of its comment.
    again = docx_roundtrip.import_beta_docx(world_dir, bid, ch_file, first)
    assert again["comments"] == 0
    assert len(ms_books.read_chapter(world_dir, bid, ch_file)["annotations"]) == 2


def _run(text, kind="t"):
    return f'<w:r><w:{kind} xml:space="preserve">{text}</w:{kind}></w:r>'


def test_a_reader_sees_prose_and_an_untouched_file_changes_nothing():
    raw = docx_roundtrip.build_beta_docx_bytes("Harbour", RICH)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        document = archive.read("word/document.xml").decode("utf-8")
    texts = [row.text for row in docx_roundtrip.beta_paragraphs(RICH)]
    assert texts[:6] == ["* * *", "The old harbour cost 5 * 3 crowns.[^1]", "\u2022\tsalt", "\u2022\tash",
                         "Roses are red\nViolets are blue.", "[A map]"]
    assert "She slept." in texts and "atlas:" not in document and "<w:i/>" in document
    back = docx_roundtrip.parse_beta_docx(raw, chapter_title="Harbour", markdown=RICH)
    assert back["markdown"] == RICH
    assert (back["insertions"], back["deletions"], back["comments"]) == (0, 0, [])


def test_a_readers_changes_are_laid_over_the_chapter_as_it_is():
    """Scenes, private notes, layout, lists, a poem's lines and a pending
    suggestion used to be lost when a beta file came back."""
    raw = docx_roundtrip.build_beta_docx_bytes("Harbour", RICH)
    tracked = 'w:author="Mira" w:date="2026-11-25T10:00:00Z"'
    returned = _changed(
        raw,
        (_run("bour").replace("<w:r>", "<w:r><w:rPr><w:b/><w:i/></w:rPr>"),
         f'<w:del w:id="4" {tracked}>{_run("bour", "delText")}</w:del><w:ins w:id="5" {tracked}>{_run("vest_*")}</w:ins>'),
        ("ash</w:t>", "fine ash</w:t>"),                       # typed with tracking off
        ("She slept.", "She slept badly."),
        ("</w:body>", f"<w:p>{_run('A new last line.')}</w:p></w:body>"))
    back = docx_roundtrip.parse_beta_docx(returned, chapter_title="Harbour", markdown=RICH, default_author="Mira")
    made = back["markdown"]
    assert suggestions.as_written(made).strip() == suggestions.as_written(RICH).strip()
    accepted = suggestions.as_accepted(made)
    assert "The *old* **har*vest\\_\\**** cost 5 \\* 3" in accepted
    assert "* fine ash" in accepted and "slept badly." in accepted and "A new last line." in accepted
    for kept in ("<!-- atlas:scene id=sc1 -->", "<!-- atlas:layout align=center indent=0 -->",
                 "<!-- atlas:note id=n1 -->crowns<!-- /atlas:note -->", "Roses are red\\\nViolets are blue.",
                 "<!-- atlas:ins id=i1 ", "![[01_relief.png|A map]]", "[^1]: A note."):
        assert kept in made, kept
    assert back["deletions"] == 1 and back["insertions"] == 4


def test_a_new_opening_paragraph_stands_alone_and_leaves_the_scene_marker_whole():
    """It was put on the first line: glued to the first paragraph, or in
    front of the scene marker, which then no longer marked a scene."""
    new = f"<w:p>{_run('A new opening.')}</w:p>"
    for chapter in ("The harbour slept.\n\nNobody came.", "<!-- atlas:scene id=sc1 -->\n\nThe harbour slept.\n\nNobody came."):
        raw = docx_roundtrip.build_beta_docx_bytes("Harbour", chapter)
        first = next(text for text in ("* * *", "The harbour slept.") if text in zipfile.ZipFile(
            io.BytesIO(raw)).read("word/document.xml").decode("utf-8"))
        for before in {first, "The harbour slept."}:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                document = archive.read("word/document.xml").decode("utf-8")
            row = next(f"<w:p>{part}" for part in document.split("<w:p>") if before in part)
            made = docx_roundtrip.parse_beta_docx(_changed(raw, (row, new + row)), chapter_title="Harbour",
                                                  markdown=chapter)["markdown"]
            lines = [line for line in suggestions.as_accepted(made).splitlines() if line.strip()]
            scene = [line for line in chapter.splitlines() if "atlas:scene" in line]
            assert lines == scene + ["A new opening.", "The harbour slept.", "Nobody came."]


def test_a_paragraph_taken_out_with_tracking_off_is_proposed_not_lost():
    raw = docx_roundtrip.build_beta_docx_bytes("Harbour", RICH)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        document = archive.read("word/document.xml").decode("utf-8")
    poem = next(row for row in document.split("<w:p>") if "Roses" in row)
    back = docx_roundtrip.parse_beta_docx(_changed(raw, ("<w:p>" + poem, "")), chapter_title="Harbour", markdown=RICH)
    assert back["deletions"] == 1 and back["insertions"] == 0
    assert "Roses" in suggestions.as_written(back["markdown"])
    assert "Roses" not in suggestions.as_accepted(back["markdown"])


def test_full_wrap_cover_geometry_cmyk_notice_and_pdf_export(tmp_path):
    world_dir = str(tmp_path / "cover_world")
    os.makedirs(world_dir, exist_ok=True)
    # Create a tiny valid PNG map image in the world folder.
    from PIL import Image
    Image.new("RGB", (320, 200), (40, 80, 120)).save(os.path.join(world_dir, "world_map.png"))

    # KDP 6x9 cream 320 pages -> spine = 320 * 0.0025 = 0.800 in; full W = 0.125 + 6 + 0.8 + 6 + 0.125 = 13.05 in
    g_kdp = cover_builder.compute_geometry(printer="kdp", trim="6x9", stock="cream", pages=320)
    assert g_kdp["spine_width_in"] == pytest.approx(0.8, abs=1e-4)
    assert g_kdp["full_width_in"] == pytest.approx(13.05, abs=1e-4)
    assert g_kdp["full_height_in"] == pytest.approx(9.25, abs=1e-4)
    assert g_kdp["spine_text_allowed"] is True
    assert g_kdp["cmyk_available"] is False
    assert "True CMYK" in g_kdp["cmyk_notice"]

    # IngramSpark and Lulu presets also compute cleanly.
    g_ingram = cover_builder.compute_geometry(printer="ingramspark", trim="5.5x8.5", stock="white", pages=200)
    g_lulu = cover_builder.compute_geometry(printer="lulu", trim="8.5x11", stock="color_premium", pages=120)
    assert g_ingram["spine_width_in"] == pytest.approx(200 * 0.002252, abs=1e-4)
    assert g_lulu["spine_width_in"] == pytest.approx(120 * 0.002347, abs=1e-4)

    # Spec route returns printers, trims, maps, fonts, and CMYK notice.
    # Asked as the server asks it, the preview keeps the printer, size, paper and pages chosen.
    def spec(**query):
        return dispatch_world_read_route("/api/worlds/cover_world/manuscript/cover-spec",
                                         query=query, worlds_root=os.path.dirname(world_dir))

    spec_resp = spec(printer=["lulu"], trim=["8.5x11"], stock=["color_premium"], pages=["120"])
    assert spec_resp.status == 200
    assert spec_resp.body["geometry"] == g_lulu
    assert spec(pages=["many"]).status == 400
    assert any(m["id"] == "world_map.png" for m in spec_resp.body["maps"])
    assert spec_resp.body["cmyk_available"] is False

    # Export PDF route returns a valid PDF with exact MediaBox dimensions for 13.05 x 9.25 in.
    pdf_resp = get_full_wrap_cover("cover_world", world_dir, {
        "printer": ["kdp"],
        "trim": ["6x9"],
        "stock": ["cream"],
        "pages": ["320"],
        "title": ["Chronicles of Sunhaven"],
        "subtitle": ["Book One of the Salt Road"],
        "author": ["H. Voss"],
        "blurb": ["Across three shattered seas, an archivist races the tide."],
        "isbn": ["978-1-234567-89-0"],
        "map_image": ["world_map.png"],
        "dpi": ["150"],
    }, {})
    assert pdf_resp.status == 200
    assert pdf_resp.content_type == "application/pdf"
    assert pdf_resp.body.startswith(b"%PDF-")
    assert len(pdf_resp.body) > 2000


def test_full_wrap_cover_refuses_restricted_author_font(tmp_path, monkeypatch):
    world_dir = str(tmp_path / "restricted_font_world")
    os.makedirs(world_dir, exist_ok=True)
    fake_spec = "font:font_0123456789abcdef"

    def _forbid(spec, base=None):
        raise author_fonts.PdfEmbeddingForbiddenError("Restricted licence forbids PDF embedding.")

    monkeypatch.setattr(author_fonts, "require_pdf_embeddable", _forbid)
    resp = get_full_wrap_cover("restricted_font_world", world_dir, {
        "printer": ["kdp"], "trim": ["6x9"], "pages": ["200"], "font": [fake_spec], "dpi": ["72"],
    }, {})
    assert resp.status == 400
    assert "forbids" in resp.body["error"].lower() or "restricted" in resp.body["error"].lower()


def test_every_built_in_cover_font_is_a_file_the_app_ships():
    """The built-in faces once named files that never existed, so covers fell
    back to Pillow's default face without saying so."""
    import os
    from PIL import ImageFont
    from world.manuscript import cover_builder
    from world.paths import resource_path
    for key, (_label, relative) in cover_builder._BUILTIN_FONTS.items():
        path = resource_path(relative)
        assert os.path.isfile(path), (key, relative)
        assert relative.startswith("web/vendor/fonts/"), "the installer bundles web/vendor"
        ImageFont.truetype(str(path), 24)
        assert cover_builder._resolve_font_path(key) == str(path) or \
            os.path.samefile(cover_builder._resolve_font_path(key), path)


def test_the_whole_title_and_blurb_stand_on_the_cover_in_any_script(tmp_path, monkeypatch):
    from world.glyph_fallback import font_covers, font_runs
    from world.manuscript import cover_builder
    drawn = []
    real = cover_builder.draw_text

    def spy(draw, xy, text, font, fill, **kwargs):
        drawn.append(text)
        assert all(font_covers(face, ch) for ch, face in font_runs(text, font)), text
        return real(draw, xy, text, font, fill, **kwargs)

    monkeypatch.setattr(cover_builder, "draw_text", spy)
    title = "Летопись о чрезвычайно далёких королевствах северного моря и обо всём, что случилось потом"
    blurb = "Слово за словом. " * 110
    cover_builder.render_cover_pdf(str(tmp_path), {"title": title, "author": "Łukasz Żółć", "blurb": blurb}, dpi=72)
    said = " ".join(drawn)
    assert title in said and "Łukasz Żółć" in said and blurb.strip() in said
