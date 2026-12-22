"""Full-wrap paperback/hardcover book cover builder for KDP, IngramSpark, and Lulu.

Computes exact spine width from page count and printer paper caliper, full-wrap
spread width and height with 0.125" bleed, safe zones, and back-cover barcode
box, and renders a print-ready 300 DPI RGB PDF (PDF/X-like) using the world's
saved maps and Your fonts (honouring OS/2 fsType embedding restrictions).
"""
from __future__ import annotations

import io
import math
import os
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .. import author_fonts
from ..glyph_fallback import draw_text, font_length, wrap_text
from ..paths import resource_path
from . import books
from .base import ManuscriptError
from .figures import figure_file, is_figure_path

CMYK_NOTICE = (
    "True CMYK PDF/X separation is not available with CartoVox's bundled PDF libraries. "
    "This exports the closest print-ready alternative: a 300 DPI high-resolution RGB PDF "
    "with full 0.125 in bleed, exact spine geometry, and trim guides, which KDP, "
    "IngramSpark, and Lulu accept and convert during intake."
)

PRINTERS: Dict[str, Dict[str, Any]] = {
    "kdp": {
        "id": "kdp",
        "label": "Amazon KDP",
        "bleed_in": 0.125,
        "min_spine_text_in": 0.25,
        "stocks": {
            "white": {"label": "White paper (0.002252 in/pg)", "caliper_in": 0.002252},
            "cream": {"label": "Cream paper (0.002500 in/pg)", "caliper_in": 0.0025},
            "color_standard": {"label": "Standard color (0.002252 in/pg)", "caliper_in": 0.002252},
            "color_premium": {"label": "Premium color (0.002347 in/pg)", "caliper_in": 0.002347},
        },
    },
    "ingramspark": {
        "id": "ingramspark",
        "label": "IngramSpark",
        "bleed_in": 0.125,
        "min_spine_text_in": 0.25,
        "stocks": {
            "white": {"label": "50# White (0.002252 in/pg)", "caliper_in": 0.002252},
            "cream": {"label": "50# Creme (0.002500 in/pg)", "caliper_in": 0.0025},
            "color_premium": {"label": "70# Color (0.002347 in/pg)", "caliper_in": 0.002347},
        },
    },
    "lulu": {
        "id": "lulu",
        "label": "Lulu",
        "bleed_in": 0.125,
        "min_spine_text_in": 0.25,
        "stocks": {
            "white": {"label": "60# White (0.002252 in/pg)", "caliper_in": 0.002252},
            "cream": {"label": "60# Cream (0.002500 in/pg)", "caliper_in": 0.0025},
            "color_premium": {"label": "80# Coated color (0.002347 in/pg)", "caliper_in": 0.002347},
        },
    },
}

TRIM_SIZES: Dict[str, Dict[str, Any]] = {
    "5x8": {"id": "5x8", "label": "5 × 8 in (Digest)", "width_in": 5.0, "height_in": 8.0},
    "5.5x8.5": {"id": "5.5x8.5", "label": "5.5 × 8.5 in (Trade)", "width_in": 5.5, "height_in": 8.5},
    "6x9": {"id": "6x9", "label": "6 × 9 in (Standard Trade)", "width_in": 6.0, "height_in": 9.0},
    "6.14x9.21": {"id": "6.14x9.21", "label": "6.14 × 9.21 in (Royal)", "width_in": 6.14, "height_in": 9.21},
    "7x10": {"id": "7x10", "label": "7 × 10 in (Large Trade)", "width_in": 7.0, "height_in": 10.0},
    "8.5x11": {"id": "8.5x11", "label": "8.5 × 11 in (Letter / RPG)", "width_in": 8.5, "height_in": 11.0},
}

_BUILTIN_FONTS: Dict[str, Tuple[str, str]] = {
    "cinzel": ("Cinzel (Display)", "web/vendor/fonts/Cinzel-Variable.ttf"),
    "archivo": ("Archivo (Sans)", "web/vendor/fonts/Archivo-Variable.ttf"),
    "atkinson": ("Atkinson Hyperlegible", "web/vendor/fonts/AtkinsonHyperlegible-Regular.ttf"),
}
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _slug(value: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "").strip()).strip("._-")
    return s[:64] or "book_cover"


def _hex_rgb(value: Any, fallback: Tuple[int, int, int]) -> Tuple[int, int, int]:
    raw = str(value or "").strip()
    if _HEX_RE.match(raw):
        return (int(raw[1:3], 16), int(raw[3:5], 16), int(raw[5:7], 16))
    return fallback


def compute_geometry(printer: str = "kdp", trim: str = "6x9",
                     stock: str = "cream", pages: int = 300) -> Dict[str, Any]:
    """Compute exact spine width, full wrap spread dimensions, and barcode box in inches."""
    p_key = str(printer or "kdp").strip().lower()
    if p_key not in PRINTERS:
        raise ManuscriptError(f"Unsupported printer preset: {printer}")
    p_info = PRINTERS[p_key]

    t_key = str(trim or "6x9").strip().lower()
    if t_key not in TRIM_SIZES:
        raise ManuscriptError(f"Unsupported trim size: {trim}")
    t_info = TRIM_SIZES[t_key]

    s_key = str(stock or "cream").strip().lower()
    stocks = p_info["stocks"]
    if s_key not in stocks:
        s_key = next(iter(stocks.keys()))
    caliper = float(stocks[s_key]["caliper_in"])

    try:
        page_count = int(pages)
    except (TypeError, ValueError) as exc:
        raise ManuscriptError("Page count must be a whole number.") from exc
    if page_count < 24 or page_count > 1200:
        raise ManuscriptError("Page count must be between 24 and 1200.")

    bleed = float(p_info["bleed_in"])
    trim_w = float(t_info["width_in"])
    trim_h = float(t_info["height_in"])
    spine_w = round(page_count * caliper, 4)
    full_w = round(bleed + trim_w + spine_w + trim_w + bleed, 4)
    full_h = round(bleed + trim_h + bleed, 4)

    # Standard 2.0" x 1.2" barcode box on lower-right of back cover, inset 0.5" from spine & bottom trim.
    barcode_w = 2.0
    barcode_h = 1.2
    barcode_x = round(bleed + trim_w - 0.5 - barcode_w, 4)
    barcode_y = round(bleed + trim_h - 0.5 - barcode_h, 4)

    return {
        "printer": p_key,
        "printer_label": p_info["label"],
        "trim": t_key,
        "trim_label": t_info["label"],
        "stock": s_key,
        "stock_label": stocks[s_key]["label"],
        "pages": page_count,
        "caliper_in": caliper,
        "bleed_in": bleed,
        "trim_width_in": trim_w,
        "trim_height_in": trim_h,
        "spine_width_in": spine_w,
        "spine_text_allowed": spine_w >= float(p_info["min_spine_text_in"]),
        "full_width_in": full_w,
        "full_height_in": full_h,
        "full_width_mm": round(full_w * 25.4, 2),
        "full_height_mm": round(full_h * 25.4, 2),
        "spine_width_mm": round(spine_w * 25.4, 2),
        "back_rect_in": [bleed, bleed, trim_w, trim_h],
        "spine_rect_in": [round(bleed + trim_w, 4), bleed, spine_w, trim_h],
        "front_rect_in": [round(bleed + trim_w + spine_w, 4), bleed, trim_w, trim_h],
        "barcode_rect_in": [barcode_x, barcode_y, barcode_w, barcode_h],
        "dpi": 300,
        "color_space": "RGB (300 DPI PDF/X-like)",
        "cmyk_available": False,
        "cmyk_notice": CMYK_NOTICE,
    }


def _available_maps(world_dir: str) -> List[Dict[str, str]]:
    maps: List[Dict[str, str]] = []
    candidates = [
        ("world_map.png", "World map (physical relief)"),
        ("political.png", "Political map"),
        ("biomes.png", "Biomes map"),
        ("parchment.png", "Parchment map"),
        ("relief.png", "Shaded relief"),
    ]
    for rel, label in candidates:
        if os.path.isfile(os.path.join(world_dir, rel)):
            maps.append({"id": rel, "label": label})
    return maps


def _available_fonts() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = [
        {"id": key, "label": label, "author_font": False, "pdf_embeddable": True}
        for key, (label, _rel) in _BUILTIN_FONTS.items()
    ]
    for row in (author_fonts.listing().get("fonts") or []):
        out.append({
            "id": row["spec"],
            "label": f"{row['name']} (Your font)",
            "author_font": True,
            "pdf_embeddable": bool(row.get("pdf_embeddable", True)),
        })
    return out


def cover_spec(world_dir: str, *, printer: str = "kdp", trim: str = "6x9",
               stock: str = "cream", pages: int = 300,
               book: Optional[str] = None) -> Dict[str, Any]:
    """Return full cover builder configuration, geometry, available maps and fonts."""
    geom = compute_geometry(printer=printer, trim=trim, stock=stock, pages=pages)
    book_defaults: Dict[str, Any] = {}
    if book:
        try:
            listing = books.list_manuscript(world_dir).get("books") or []
            matched = next((b for b in listing if b.get("id") == book), None)
            if matched:
                st = matched.get("style") or {}
                total_words = sum(int(c.get("words") or 0) for c in matched.get("chapters") or [])
                est_pages = max(24, min(1200, int(round(total_words / 275.0)) + 12)) if total_words > 0 else pages
                book_defaults = {
                    "title": st.get("cover_title") or matched.get("title") or "",
                    "subtitle": st.get("subtitle") or "",
                    "author": st.get("author") or "",
                    "blurb": st.get("description") or "",
                    "isbn": st.get("isbn") or "",
                    "estimated_pages": est_pages,
                }
        except Exception:  # noqa: BLE001
            pass

    return {
        "geometry": geom,
        "printers": [
            {
                "id": p["id"],
                "label": p["label"],
                "bleed_in": p["bleed_in"],
                "stocks": [{"id": sid, **sval} for sid, sval in p["stocks"].items()],
            }
            for p in PRINTERS.values()
        ],
        "trim_sizes": list(TRIM_SIZES.values()),
        "maps": _available_maps(world_dir),
        "fonts": _available_fonts(),
        "book_defaults": book_defaults,
        "cmyk_available": False,
        "cmyk_notice": CMYK_NOTICE,
    }


def _resolve_font_path(font_spec: str) -> Optional[str]:
    spec = str(font_spec or "cinzel").strip()
    if author_fonts.is_author_font(spec):
        # Strictly enforce OS/2 fsType PDF embedding rules from B5.
        author_fonts.require_pdf_embeddable(spec)
        path = author_fonts.font_path(spec)
        if path and os.path.isfile(path):
            return path
        raise ManuscriptError("The selected author font file could not be found.")
    entry = _BUILTIN_FONTS.get(spec.lower())
    if entry:
        candidate = resource_path(entry[1])
        if os.path.isfile(candidate):
            return candidate
    # Fallback to first bundled font present
    for _k, (_lbl, rel) in _BUILTIN_FONTS.items():
        candidate = resource_path(rel)
        if os.path.isfile(candidate):
            return candidate
    return None


def _load_pil_font(font_path: Optional[str], px_size: int):
    from PIL import ImageFont
    if font_path:
        try:
            return ImageFont.truetype(font_path, max(10, int(px_size)))
        except OSError:
            pass
    return ImageFont.load_default()


def _fit(text: str, font_path: Optional[str], size: int, width: int, most: int, least: int = 10):
    """``text`` as at most ``most`` lines of ``width``: the face, made smaller
    until every word of it fits, and the lines."""
    while True:
        font = _load_pil_font(font_path, size)
        lines = wrap_text(text, font, width)
        whole = all(not word.isascii() or font_length(word, font) <= width for word in text.split())
        if size <= least or (whole and len(lines) <= most):
            return font, lines
        size = max(least, int(size * 0.93))


def _resolve_map_image(world_dir: str, map_choice: str) -> Optional[str]:
    choice = str(map_choice or "").strip()
    if not choice:
        return None
    if is_figure_path(choice):
        p = figure_file(world_dir, choice)
        if p and os.path.isfile(p):
            return p
    safe_name = os.path.basename(choice)
    candidate = os.path.join(os.path.realpath(world_dir), safe_name)
    if os.path.realpath(candidate).startswith(os.path.realpath(world_dir) + os.sep) and os.path.isfile(candidate):
        return candidate
    return None


def render_cover_pdf(world_dir: str, options: Mapping[str, Any], *, dpi: int = 300) -> Dict[str, Any]:
    """Render a print-ready full-wrap cover PDF (front + spine + back with bleed & barcode zone)."""
    from PIL import Image, ImageDraw, ImageEnhance

    geom = compute_geometry(
        printer=str(options.get("printer") or "kdp"),
        trim=str(options.get("trim") or "6x9"),
        stock=str(options.get("stock") or "cream"),
        pages=int(options.get("pages") or 300),
    )
    font_path = _resolve_font_path(str(options.get("font") or "cinzel"))
    body_font_path = _resolve_font_path(str(options.get("body_font") or "atkinson"))

    dpi_val = max(72, min(300, int(dpi)))
    px = lambda inches: int(round(float(inches) * dpi_val))

    w_px = px(geom["full_width_in"])
    h_px = px(geom["full_height_in"])
    bg_rgb = _hex_rgb(options.get("bg_color"), (24, 30, 42))
    ink_rgb = _hex_rgb(options.get("text_color"), (245, 238, 220))
    accent_rgb = _hex_rgb(options.get("accent_color"), (206, 168, 92))
    shade = max(0, min(85, int(options.get("shade") or 42)))

    canvas = Image.new("RGB", (w_px, h_px), bg_rgb)

    # Optional map artwork stretched across the full wrap (cover-fit).
    map_path = _resolve_map_image(world_dir, str(options.get("map_image") or ""))
    if map_path:
        with Image.open(map_path) as src:
            art = src.convert("RGB")
            scale = max(w_px / max(1, art.width), h_px / max(1, art.height))
            nw, nh = max(1, int(round(art.width * scale))), max(1, int(round(art.height * scale)))
            art = art.resize((nw, nh), Image.Resampling.LANCZOS)
            ox, oy = (nw - w_px) // 2, (nh - h_px) // 2
            art = art.crop((ox, oy, ox + w_px, oy + h_px))
            if shade > 0:
                art = ImageEnhance.Brightness(art).enhance(1.0 - (shade / 100.0))
            canvas.paste(art, (0, 0))

    draw = ImageDraw.Draw(canvas)
    bx, by, bw, bh = [px(v) for v in geom["back_rect_in"]]
    sx, sy, sw, sh = [px(v) for v in geom["spine_rect_in"]]
    fx, fy, fw, fh = [px(v) for v in geom["front_rect_in"]]
    bcx, bcy, bcw, bch = [px(v) for v in geom["barcode_rect_in"]]

    title = str(options.get("title") or "Untitled World").strip()[:160]
    subtitle = str(options.get("subtitle") or "").strip()[:200]
    author = str(options.get("author") or "").strip()[:120]
    blurb = str(options.get("blurb") or "").strip()[:2000]
    isbn = str(options.get("isbn") or "").strip()[:32]
    crop_marks = str(options.get("crop_marks", "1")).lower() not in ("0", "false", "no")

    # Subtle decorative frame on front and back inside safe margin (0.35 in).
    safe = px(0.35)
    draw.rectangle([fx + safe, fy + safe, fx + fw - safe, fy + fh - safe], outline=accent_rgb, width=max(1, dpi_val // 100))

    # Front cover typography
    front_w = fw - 2 * safe - px(0.2)
    title_font, title_lines = _fit(title, font_path, max(18, int(round(fw * 0.085))), front_w, 5)
    sub_font, sub_lines = _fit(subtitle, body_font_path, max(12, int(round(fw * 0.042))), front_w, 4)
    author_font, author_lines = _fit(author, font_path, max(14, int(round(fw * 0.05))), front_w, 2)

    front_cx = fx + fw // 2
    y_cursor = fy + int(fh * 0.16)
    for line in title_lines:
        draw_text(draw, (front_cx, y_cursor), line, title_font, ink_rgb, anchor="ma")
        y_cursor += int(round(title_font.size * 1.18))
    if subtitle:
        y_cursor += int(round(fh * 0.02))
        for line in sub_lines:
            draw_text(draw, (front_cx, y_cursor), line, sub_font, ink_rgb, anchor="ma")
            y_cursor += int(round(sub_font.size * 1.31))
    for back, line in enumerate(reversed(author_lines)):
        draw_text(draw, (front_cx, fy + int(fh * 0.86) - int(back * author_font.size * 1.2)), line,
                  author_font, accent_rgb, anchor="ma")

    # Spine typography (rotated 90° clockwise, when spine >= 0.25 in)
    if geom["spine_text_allowed"] and sw >= 24:
        spine_label = f"{title}   —   {author}" if author else title
        spine_px = max(12, min(int(round(sw * 0.48)), int(round(dpi_val * 0.24))))
        spine_font, spine_lines = _fit(spine_label, font_path, spine_px, sh - 2 * safe, 1, least=8)
        strip = Image.new("RGBA", (sh, sw), (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(strip)
        draw_text(sdraw, (sh // 2, sw // 2), " ".join(spine_lines), spine_font, (*ink_rgb, 255), anchor="mm")
        rotated = strip.rotate(-90, expand=True)
        canvas.paste(rotated, (sx, sy), rotated)

    # Back cover blurb
    if blurb:
        blurb_px = max(11, int(round(bw * 0.036)))
        by_cursor = by + int(bh * 0.14)
        max_blurb_y = bcy - px(0.3)
        while True:
            # A long blurb is set smaller until the whole of it stands above the barcode.
            blurb_font = _load_pil_font(body_font_path, blurb_px)
            step, gap = blurb_px * 1.44, blurb_px * 0.7
            paragraphs = [wrap_text(para, blurb_font, bw - 2 * safe) or [""] for para in blurb.split("\n")]
            tall = sum(len(lines) * step + gap for lines in paragraphs)
            if by_cursor + tall <= max_blurb_y or blurb_px <= 10:
                break
            blurb_px -= 1
        for lines in paragraphs:
            for line in lines:
                draw_text(draw, (bx + safe, int(by_cursor)), line, blurb_font, ink_rgb)
                by_cursor += step
            by_cursor += gap

    # Back cover white ISBN / barcode zone (2.0" x 1.2")
    draw.rectangle([bcx, bcy, bcx + bcw, bcy + bch], fill=(255, 255, 255), outline=(40, 40, 40), width=max(1, dpi_val // 150))
    bc_font = _load_pil_font(body_font_path, max(10, int(round(bch * 0.14))))
    bc_label = f"ISBN {isbn}" if isbn else "BARCODE / ISBN ZONE"
    draw.text((bcx + bcw // 2, bcy + int(bch * 0.22)), bc_label, fill=(25, 25, 25), font=bc_font, anchor="mm")
    # Draw crisp placeholder bars inside barcode box so print proofs show exact placement.
    bar_top = bcy + int(bch * 0.38)
    bar_bot = bcy + int(bch * 0.84)
    bar_x = bcx + int(bcw * 0.12)
    bar_end = bcx + int(bcw * 0.88)
    step = max(2, (bar_end - bar_x) // 48)
    idx = 0
    while bar_x < bar_end:
        if (idx % 3 != 0) and ((idx * 7) % 5 != 0):
            draw.rectangle([bar_x, bar_top, min(bar_end, bar_x + max(1, step // 2)), bar_bot], fill=(20, 20, 20))
        bar_x += step
        idx += 1

    # Trim & spine fold guides inside the outer 0.125" bleed margin
    if crop_marks:
        bleed_px = px(geom["bleed_in"])
        mark_col = (220, 220, 220)
        mw = max(1, dpi_val // 150)
        for tx in (bx, sx, fx, fx + fw):
            draw.line([(tx, 0), (tx, max(2, bleed_px - 2))], fill=mark_col, width=mw)
            draw.line([(tx, h_px - max(2, bleed_px - 2)), (tx, h_px)], fill=mark_col, width=mw)
        for ty in (by, by + bh):
            draw.line([(0, ty), (max(2, bleed_px - 2), ty)], fill=mark_col, width=mw)
            draw.line([(w_px - max(2, bleed_px - 2), ty), (w_px, ty)], fill=mark_col, width=mw)

    out = io.BytesIO()
    canvas.save(
        out,
        format="PDF",
        resolution=float(dpi_val),
        title=f"{title} — Full-wrap cover ({geom['printer_label']} {geom['trim']})",
        author=author or "CartoVox",
    )
    pdf_bytes = out.getvalue()
    return {
        "bytes": pdf_bytes,
        "download_name": f"{_slug(title)}_{geom['printer']}_{geom['trim']}_full_wrap_cover.pdf",
        "content_type": "application/pdf",
        "geometry": geom,
        "cmyk_available": False,
        "cmyk_notice": CMYK_NOTICE,
    }
