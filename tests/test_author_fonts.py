"""Your fonts: validation, storage, Render Studio, Atlas, Manuscript, SVG & PDF."""

from __future__ import annotations

import base64
import io
import os
import zipfile

import pytest
from fontTools.ttLib import TTFont

from studio_routes import author_fonts as font_routes
from world import atlas, atlas_label_edits, author_fonts, cartography, map_furniture, map_lettering, pdf_atlas
from world.manuscript import export as ms_export, storage as ms_storage
from world.paths import resource_path


def _vendor_font_bytes(name: str) -> bytes:
    path = resource_path("web", "vendor", "fonts", name)
    with open(path, "rb") as handle:
        return handle.read()


def _with_fs_type(raw: bytes, fs_type: int) -> bytes:
    with TTFont(io.BytesIO(raw)) as tt:
        tt["OS/2"].fsType = fs_type
        out = io.BytesIO()
        tt.save(out)
        return out.getvalue()


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


@pytest.fixture()
def font_base(tmp_path, monkeypatch):
    base = str(tmp_path / "data")
    monkeypatch.setattr(author_fonts, "data_root", lambda: base)
    return base


def test_import_list_preview_rename_remove_ttf_and_otf(font_base):
    ttf_raw = _vendor_font_bytes("AtkinsonHyperlegible-Regular.ttf")
    otf_raw = _vendor_font_bytes("OpenDyslexic-Regular.otf")

    res_ttf = author_fonts.import_bytes(ttf_raw, "Atkinson.ttf")
    entry_ttf = res_ttf["font"]
    with TTFont(io.BytesIO(ttf_raw)) as parsed:
        assert entry_ttf["characters"] == len(parsed.getBestCmap())
    assert author_fonts.listing()["fonts"][0]["characters"] == entry_ttf["characters"]
    assert entry_ttf["format"] == "ttf"
    assert entry_ttf["embeddable_pdf"] is True
    assert entry_ttf["subsettable"] is True
    assert os.path.isfile(os.path.join(font_base, "fonts", entry_ttf["filename"]))

    res_otf = author_fonts.import_bytes(otf_raw, "OpenDyslexic.otf")
    entry_otf = res_otf["font"]
    assert entry_otf["format"] == "otf"
    assert len(author_fonts.listing()["fonts"]) == 2

    # Serve raw bytes for preview
    served, mime = author_fonts.font_bytes(entry_ttf["id"])
    assert served == ttf_raw and mime == "font/ttf"
    served_otf, mime_otf = author_fonts.font_bytes(entry_otf["id"])
    assert served_otf == otf_raw and mime_otf == "font/otf"

    # Rename
    renamed = author_fonts.rename(entry_ttf["id"], "Map Hand Serif")
    assert renamed["font"]["name"] == "Map Hand Serif"
    assert author_fonts.get(entry_ttf["spec"])["name"] == "Map Hand Serif"

    # Remove
    author_fonts.delete(entry_ttf["id"])
    assert author_fonts.get(entry_ttf["id"]) is None
    assert not os.path.exists(os.path.join(font_base, "fonts", entry_ttf["filename"]))
    assert len(author_fonts.listing()["fonts"]) == 1


@pytest.mark.parametrize("filename,raw", [
    ("notes.txt", b"not a font"),
    ("web.woff2", b"wOF2" + b"\x00" * 64),
    ("fake.ttf", b"wOF2" + b"\x00" * 64),
    ("encrypted.ttf", b"\x00\x01\x00\x00" + bytes(range(256))),
    ("truncated.otf", b"OTTO\x00\x05\x00\x00"),
    ("empty.ttf", b""),
], ids=["text", "woff2", "fake_ttf", "encrypted", "truncated", "empty"])
def test_rejects_broken_non_font_and_encrypted_files(font_base, filename, raw):
    with pytest.raises(ValueError):
        author_fonts.import_bytes(raw, filename)
    assert author_fonts.listing()["fonts"] == []


def test_path_traversal_and_unknown_ids_rejected(font_base):
    for bad in ("../evil", "font_zz", "font:../evil", "", None):
        assert author_fonts.font_path(bad) is None
        with pytest.raises(ValueError):
            author_fonts.font_bytes(bad)
        with pytest.raises(ValueError):
            author_fonts.rename(bad, "Okay")
        with pytest.raises(ValueError):
            author_fonts.delete(bad)


def test_http_routes_roundtrip(font_base):
    ttf_raw = _vendor_font_bytes("AtkinsonHyperlegible-Regular.ttf")
    created = font_routes.post_fonts({"action": "import", "filename": "Atkinson.ttf", "data": _b64(ttf_raw)})
    assert created.status == 201
    fid = created.body["font"]["id"]

    listed = font_routes.get_fonts({})
    assert listed.status == 200 and listed.body["count"] == 1

    served = font_routes.get_font_file({"id": [fid]})
    assert served.content_type == "font/ttf" and served.body == ttf_raw

    renamed = font_routes.post_fonts({"action": "rename", "id": fid, "name": "Guild Roman"})
    assert renamed.status == 200 and renamed.body["font"]["name"] == "Guild Roman"

    deleted = font_routes.post_fonts({"action": "delete", "id": fid})
    assert deleted.status == 200 and deleted.body["count"] == 0

    bad = font_routes.post_fonts({"action": "import", "filename": "bad.ttf", "data": _b64(b"garbage")})
    assert bad.status == 400


def test_os2_fstype_permissions_and_pdf_refusal(font_base):
    base_raw = _vendor_font_bytes("AtkinsonHyperlegible-Regular.ttf")

    restricted_raw = _with_fs_type(base_raw, 0x0002)
    preview_print_raw = _with_fs_type(base_raw, 0x0004)
    no_subset_raw = _with_fs_type(base_raw, 0x0100)
    bitmap_only_raw = _with_fs_type(base_raw, 0x0200)

    r_entry = author_fonts.import_bytes(restricted_raw, "Restricted.ttf", name="Restricted Face")["font"]
    p_entry = author_fonts.import_bytes(preview_print_raw, "PrintOk.ttf", name="Print OK Face")["font"]
    n_entry = author_fonts.import_bytes(no_subset_raw, "NoSubset.ttf", name="No Subset Face")["font"]
    b_entry = author_fonts.import_bytes(bitmap_only_raw, "BitmapOnly.ttf", name="Bitmap Only Face")["font"]

    assert r_entry["embeddable_pdf"] is False
    assert p_entry["embeddable_pdf"] is True and p_entry["subsettable"] is True
    assert n_entry["embeddable_pdf"] is True and n_entry["subsettable"] is False
    assert b_entry["embeddable_pdf"] is False

    assert author_fonts.require_pdf_embeddable(p_entry["spec"])["id"] == p_entry["id"]
    assert author_fonts.require_pdf_embeddable(n_entry["spec"])["id"] == n_entry["id"]

    with pytest.raises(author_fonts.PdfEmbeddingForbiddenError, match="licence flag forbids embedding"):
        author_fonts.require_pdf_embeddable(r_entry["spec"])
    with pytest.raises(author_fonts.PdfEmbeddingForbiddenError, match="licence flag forbids embedding"):
        author_fonts.require_pdf_embeddable(b_entry["spec"])

    # Subsetting produces a smaller font for subsettable faces and full bytes for no-subsetting faces.
    sub_bytes, sub_mime, _ = author_fonts.subset_font_bytes(p_entry["spec"], "Eldoria")
    assert sub_mime == "font/ttf" and 0 < len(sub_bytes) < len(preview_print_raw)
    full_bytes, _, _ = author_fonts.subset_font_bytes(n_entry["spec"], "Eldoria")
    assert len(full_bytes) == len(no_subset_raw)
    assert author_fonts.subset_font_bytes(r_entry["spec"], "Eldoria") is None


def test_render_studio_validation_svg_embedding_and_pdf_refusal(font_base, tmp_path):
    base_raw = _vendor_font_bytes("AtkinsonHyperlegible-Regular.ttf")
    ok = author_fonts.import_bytes(base_raw, "Atkinson.ttf", name="Eldoria Serif")["font"]
    restricted = author_fonts.import_bytes(_with_fs_type(base_raw, 0x0002), "Locked.ttf", name="Locked Face")["font"]

    # Cartography validation accepts author fonts in layer_styles, captions and label_edits.
    appearance = cartography.clean_appearance({
        "layer_styles": {"labels": {"font": ok["spec"]}, "captions": {"font": ok["spec"]}, "cartouche": {"font": ok["spec"]}},
        "page_labels": [{"text": "High Vale", "x": 50, "y": 20, "font": ok["spec"]}],
        "label_edits": {"world": "w1", "items": [{"id": "cities:C1", "token": "0123456789abcdef", "font": ok["spec"]}]},
    }, ["labels", "captions", "cartouche"])
    assert appearance["layer_styles"]["labels"]["font"] == ok["spec"]
    assert appearance["page_labels"][0]["font"] == ok["spec"]

    # Captions SVG embeds subsetted @font-face.
    svg = map_lettering.svg_document(appearance, 800, 600)
    assert "@font-face" in svg
    assert "data:font/ttf;base64," in svg
    assert "Eldoria Serif" in svg

    # Furniture SVG embeds subsetted @font-face and PDF embeds / refuses properly.
    plan = {
        "resolution": {"width": 640, "height": 400},
        "appearance": appearance,
        "layer_ids": ["cartouche"],
        "world_dir": None,
    }
    cache = {}
    f_svg = map_furniture.svg_document(plan, None, ["cartouche"], cache)
    assert f_svg and "@font-face" in f_svg and "data:font/ttf;base64," in f_svg

    # Build a minimal single-layer manifest to test sheet_pdf with ok vs restricted font.
    from PIL import Image
    bundle_dir = tmp_path / "bundle"
    bundle_dir.mkdir()
    Image.new("RGBA", (640, 400), (235, 225, 200, 255)).save(bundle_dir / "paper.png")
    manifest = {
        "tiled": False,
        "composite_order": ["paper", "cartouche"],
        "layers": [{"id": "paper", "file": "paper.png"}, {"id": "cartouche", "file": "cartouche.png"}],
        "appearance": appearance,
    }
    pdf_path = str(bundle_dir / "sheet.pdf")
    assert map_furniture.sheet_pdf(plan, None, manifest, str(bundle_dir), {}, pdf_path) == pdf_path
    with open(pdf_path, "rb") as handle:
        pdf_bytes = handle.read()
    assert pdf_bytes.startswith(b"%PDF-") and len(pdf_bytes) > 1000

    # Restricted font must be refused with a plain message.
    bad_appearance = cartography.clean_appearance({
        "layer_styles": {"cartouche": {"font": restricted["spec"]}},
    }, ["cartouche"])
    bad_manifest = dict(manifest, appearance=bad_appearance)
    bad_plan = dict(plan, appearance=bad_appearance)
    with pytest.raises(author_fonts.PdfEmbeddingForbiddenError, match="Locked Face"):
        map_furniture.sheet_pdf(bad_plan, None, bad_manifest, str(bundle_dir), {}, str(bundle_dir / "bad.pdf"))


def test_atlas_plate_lettering_and_pdf_atlas_font_rules(font_base, tmp_path):
    base_raw = _vendor_font_bytes("AtkinsonHyperlegible-Regular.ttf")
    ok = author_fonts.import_bytes(base_raw, "Atkinson.ttf", name="Atlas Hand")["font"]
    restricted = author_fonts.import_bytes(_with_fs_type(base_raw, 0x0002), "Locked.ttf", name="Locked Atlas")["font"]

    world_dir = str(tmp_path / "world")
    os.makedirs(world_dir)

    doc = atlas_label_edits.apply_change(atlas_label_edits.empty(), {"font": ok["spec"]})
    atlas_label_edits.save(world_dir, doc)
    loaded = atlas_label_edits.load(world_dir)
    assert loaded["font"] == ok["spec"]
    assert atlas_label_edits.PlateEdits(loaded, "00-world").font == ok["spec"]

    # Pillow font resolves the imported file and falls back safely if missing.
    pil_font = atlas._font(18, ok["spec"])
    assert pil_font is not None
    fallback_font = atlas._font(18, "font:font_0000000000000000")
    assert fallback_font is not None

    # PDF atlas uses the chosen imported face.
    faces = pdf_atlas._font_properties(world_dir)
    assert faces["display"].get_file() == author_fonts.font_path(ok["spec"])

    # Switching to restricted font refuses PDF atlas export with plain message.
    doc_bad = atlas_label_edits.apply_change(loaded, {"font": restricted["spec"]})
    atlas_label_edits.save(world_dir, doc_bad)
    with pytest.raises(author_fonts.PdfEmbeddingForbiddenError, match="Locked Atlas"):
        pdf_atlas._font_properties(world_dir, enforce_embed=True)


def test_manuscript_style_html_epub_and_docx_use_author_font(font_base, tmp_path):
    base_raw = _vendor_font_bytes("AtkinsonHyperlegible-Regular.ttf")
    ok = author_fonts.import_bytes(base_raw, "Atkinson.ttf", name="Chronicle Book")["font"]

    style = ms_storage.normalise_style({"font": ok["spec"], "heading_font": ok["spec"]})
    assert style["font"] == ok["spec"] and style["heading_font"] == ok["spec"]

    manifest = {"title": "The Glass Crown", "style": style, "chapters": []}
    pages = [{"title": "Chapter One", "file": "ch1", "source": "ch1.md", "markdown": "Dawn broke over the ridge.\n"}]

    html_doc, _ = ms_export._book_html(manifest, pages)
    assert "@font-face" in html_doc
    assert "data:font/ttf;base64," in html_doc
    assert '"Chronicle Book"' in html_doc

    world_dir = str(tmp_path / "world")
    os.makedirs(world_dir)
    epub_bytes = ms_export._book_epub(manifest, pages, world_dir)
    with zipfile.ZipFile(io.BytesIO(epub_bytes)) as archive:
        names = set(archive.namelist())
        assert f"OEBPS/fonts/{ok['filename']}" in names
        css = archive.read("OEBPS/style.css").decode("utf-8")
        assert "@font-face" in css and "Chronicle Book" in css

    docx_bytes = ms_export._book_docx(manifest, pages, world_dir)
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as archive:
        styles_xml = archive.read("word/styles.xml").decode("utf-8")
        assert ok["family"] in styles_xml
