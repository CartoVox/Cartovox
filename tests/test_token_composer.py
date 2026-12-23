"""Unit and route tests for B16: Token and medallion composer."""
from __future__ import annotations

import base64
import io
import json
import zipfile
from pathlib import Path

from PIL import Image
import pytest

from world import foundry_module, props_studio, tabletop, token_composer, vtt_exporters
from studio_routes import world_exports, world_mutations, world_read


def _make_world(tmp_path: Path) -> Path:
    wdir = tmp_path / "w_tok"
    wdir.mkdir()
    (wdir / "world.json").write_text(
        json.dumps({"id": "w_tok", "name": "Testia", "active_revision": "rev1", "created_at": 1000}),
        encoding="utf-8",
    )
    (wdir / "world_config.json").write_text(json.dumps({"seed": 42}), encoding="utf-8")
    (wdir / "world_lore.json").write_text(
        json.dumps({
            "realms": [{"id": "C1", "name": "Valoria", "capital": "Oakhaven"}],
            "cities": [{"id": "city_1", "name": "Oakhaven", "realm": "Valoria", "lat": 12.0, "lon": 14.0}],
        }),
        encoding="utf-8",
    )
    (wdir / "world_summary.json").write_text(
        json.dumps({"names": {"realms": {"C1": "Valoria"}}, "stats": {"planet_radius_km": 6371.0}}),
        encoding="utf-8",
    )
    (wdir / "bestiary.json").write_text(
        json.dumps({"creatures": [{"id": "cr_wyrm", "name": "Ash Wyrm", "danger": 4, "description": "A fiery drake."}]}),
        encoding="utf-8",
    )
    # Create a character dossier file under codex/characters
    cdir = wdir / "codex" / "characters"
    cdir.mkdir(parents=True)
    (cdir / "elara.md").write_text(
        "---\nname: Elara Vance\nrole: Ranger\nhome: Oakhaven\n---\nScout of the northern marches.\n",
        encoding="utf-8",
    )
    return wdir


def test_upload_portrait_strips_exif_and_resizes(tmp_path):
    wdir = _make_world(tmp_path)
    # Create an oversized JPEG with EXIF metadata
    src = Image.new("RGB", (1600, 1200), (120, 80, 160))
    exif = src.getexif()
    exif[0x010F] = "SecretCameraMake"
    exif[0x0110] = "SecretModel"
    buf = io.BytesIO()
    src.save(buf, format="JPEG", exif=exif)
    b64 = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

    out = token_composer.upload_portrait(str(wdir), b64)
    assert out["portrait"].startswith("token_portraits/")
    assert max(out["width"], out["height"]) <= token_composer.MAX_PORTRAIT_SIDE

    saved_path = wdir / out["portrait"]
    assert saved_path.is_file()
    with Image.open(saved_path) as check:
        assert not check.getexif(), "EXIF metadata must be stripped on upload"
        assert max(check.size) <= token_composer.MAX_PORTRAIT_SIDE


@pytest.mark.parametrize("content", token_composer.CONTENT_KINDS)
@pytest.mark.parametrize("ring", token_composer.RING_STYLES)
def test_render_all_content_and_ring_combinations_transparent_png(tmp_path, content, ring):
    wdir = _make_world(tmp_path)
    portrait_rel = ""
    if content == "portrait":
        img = Image.new("RGB", (200, 200), (40, 160, 110))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        portrait_rel = token_composer.upload_portrait(str(wdir), base64.b64encode(buf.getvalue()).decode())["portrait"]

    png_bytes = token_composer.render_token_png(
        str(wdir),
        {
            "name": "Elara Vance",
            "subject_kind": "character",
            "subject_key": "Elara Vance",
            "content": content,
            "portrait": portrait_rel,
            "monogram": "EV",
            "ring": ring,
            "ring_color": "#336699",
            "banner_text": "Elara",
            "facing_deg": 90,
            "status_color": "#4fd18b",
            "size_px": 140,
        },
        size_px=140,
    )
    with Image.open(io.BytesIO(png_bytes)) as rendered:
        assert rendered.mode == "RGBA"
        assert rendered.size == (140, 140)
        # Corners must be transparent (alpha == 0)
        assert rendered.getpixel((0, 0))[3] == 0
        # Center must be opaque
        assert rendered.getpixel((70, 70))[3] == 255


def test_save_list_delete_and_printable_sheet_pdf(tmp_path):
    wdir = _make_world(tmp_path)
    saved = token_composer.save_token(str(wdir), {
        "name": "Elara Vance",
        "subject_kind": "character",
        "subject_key": "Elara Vance",
        "content": "monogram",
        "monogram": "EV",
        "ring": "gold",
        "size_px": 140,
    })
    assert len(saved["tokens"]) == 1
    tid = saved["saved"]["id"]
    assert token_composer.find_token_for_subject(str(wdir), "character", "Elara Vance")["id"] == tid

    for mm in token_composer.PRINT_MM_PRESETS:
        pdf = token_composer.render_token_sheet_pdf(str(wdir), [tid], size_mm=mm, copies=2)
        assert pdf.startswith(b"%PDF")
        assert len(pdf) > 2000

    after = token_composer.delete_token(str(wdir), tid)
    assert after["tokens"] == []


def test_props_studio_uses_composed_token_before_arms_fallback(tmp_path):
    wdir = _make_world(tmp_path)
    # Create a distinctive solid magenta portrait token for Elara Vance
    img = Image.new("RGB", (180, 180), (255, 0, 220))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    portrait = token_composer.upload_portrait(str(wdir), base64.b64encode(buf.getvalue()).decode())["portrait"]
    token_composer.save_token(str(wdir), {
        "name": "Elara Vance",
        "subject_kind": "character",
        "subject_key": "Elara Vance",
        "content": "portrait",
        "portrait": portrait,
        "ring": "gold",
    })
    found = token_composer.token_image_for(str(wdir), "character", "Elara Vance", 180)
    assert found is not None
    assert found.size == (180, 180)
    # Center pixel should carry our magenta portrait color
    r, g, b, a = found.getpixel((90, 90))
    assert r > 200 and b > 180 and g < 40 and a == 255


def test_vtt_exporters_and_tabletop_token_image(tmp_path):
    wdir = _make_world(tmp_path)
    (wdir / "maps").mkdir(exist_ok=True)
    Image.new("RGB", (280, 210), (140, 160, 120)).save(wdir / "maps" / "relief.png")
    token_composer.save_token(str(wdir), {
        "name": "Elara Vance",
        "subject_kind": "character",
        "subject_key": "Elara Vance",
        "content": "coin",
        "ring": "silver",
        "size_px": 140,
    })

    bundled = token_composer.export_vtt_tokens(str(wdir), size_px=140)
    assert len(bundled) == 1
    assert bundled[0]["filename"].startswith("tokens/")
    assert bundled[0]["filename"].endswith(".png")

    # VTT exporters bundle token PNGs
    for fmt in ("fgu", "owlbear", "roll20"):
        out = vtt_exporters.export_world_vtt(str(wdir), fmt)
        with zipfile.ZipFile(io.BytesIO(out["bytes"]), "r") as zf:
            names = zf.namelist()
            assert any(n.startswith("tokens/") and n.endswith(".png") for n in names), f"{fmt} missing bundled token PNG"

    # Tabletop token validation accepts safe composed token URL and rejects unsafe URLs
    tok = tabletop.token({
        "name": "Elara",
        "label": "Elara",
        "token_image": "/api/worlds/w_tok/export/token-png?id=tok_1234567890ab&size=140",
    })
    assert tok["token_image"].startswith("/api/worlds/")
    pub = tabletop._player_token(tok)
    assert pub["token_image"] == tok["token_image"]

    with pytest.raises(ValueError):
        tabletop.token({"name": "Bad", "label": "Bad", "token_image": "https://evil.example/x.png"})


def test_http_routes_read_mutate_and_export(tmp_path):
    wdir = _make_world(tmp_path)
    resp = world_read.get_tokens("w_tok", str(wdir), {}, {})
    assert resp.status == 200
    assert resp.body["tokens"] == []

    saved_resp = world_mutations.patch_tokens(
        "w_tok", str(wdir),
        {"action": "save", "token": {"name": "Valoria Seal", "subject_kind": "realm", "subject_key": "Valoria", "content": "monogram", "monogram": "V", "ring": "gold"}},
        {},
    )
    assert saved_resp.status == 200
    tid = saved_resp.body["saved"]["id"]

    png_resp = world_exports.get_token_png("w_tok", str(wdir), {"id": [tid], "size": ["100"]}, {})
    assert png_resp.status == 200
    assert png_resp.content_type == "image/png"
    with Image.open(io.BytesIO(png_resp.body)) as im:
        assert im.size == (100, 100)

    pdf_resp = world_exports.get_composed_token_sheet("w_tok", str(wdir), {"size_mm": ["25"], "copies": ["2"]}, {})
    assert pdf_resp.status == 200
    assert pdf_resp.content_type == "application/pdf"
    assert pdf_resp.body.startswith(b"%PDF")


def test_the_composer_saves_the_design_it_sends(tmp_path):
    """The form sends its design under "token"; read from the top level, every
    save made another plain gold "Token" and the author's design was lost."""
    from studio_routes.world_mutations import patch_tokens
    wdir = _make_world(tmp_path)
    form = {"id": "", "name": "Captain Veyra", "content": "monogram", "monogram": "VE",
            "ring": "silver", "banner_text": "Veyra"}
    saved = patch_tokens("w", str(wdir), {"action": "save", "token": form}, {}).body["saved"]
    assert (saved["name"], saved["monogram"], saved["ring"], saved["banner_text"]) == \
        ("Captain Veyra", "VE", "silver", "Veyra")
    again = patch_tokens("w", str(wdir), {"action": "save", "token": {**saved, "ring": "iron"}}, {}).body
    assert [(row["id"], row["ring"]) for row in again["tokens"]] == [(saved["id"], "iron")]


def test_a_seal_offers_the_authors_own_fonts(tmp_path, monkeypatch):
    from world import author_fonts
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    raw = Path("web/vendor/fonts/AtkinsonHyperlegible-Regular.ttf").read_bytes()
    entry = author_fonts.import_bytes(raw, "Seal.ttf", name="Seal Hand")["font"]
    offered = {row["id"]: row["label"] for row in token_composer.list_tokens(str(_make_world(tmp_path)))["fonts"]}
    assert offered.get(entry["spec"]) == "Seal Hand"
    assert author_fonts.is_author_font(entry["spec"])
