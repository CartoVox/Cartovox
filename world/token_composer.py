"""Layered round token and medallion composer.

Builds transparent PNG VTT tokens and printable PDF token sheets from:
- Uploaded portraits (stored per-world in ``token_portraits/``, sized down, EXIF stripped)
- Character house arms or realm arms (world/heraldry.py + world/heraldry_png.py)
- Engraved coin silhouettes
- Wax-seal monograms (initials in a chosen font, including tongue script / author fonts)
- Bestiary creature silhouettes

Framed inside metallic (gold/silver/bronze/iron), parchment, ink, or painted
realm-colour rings with optional name banner, facing arrow, and status ring.
Consumed by Props Studio (wanted posters & charters), Tabletop, and VTT exports
(Foundry, Fantasy Grounds Unity, Owlbear Rodeo, Roll20).
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import math
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from .glyph_fallback import draw_text as draw_fallback_text

from .manifest import atomic_write_json, read_json
from .map_documents import synchronized
from .paths import resource_path
from .ui_text import Text
from .windows_safe import atomic_write_bytes

TOKENS_FILE = "tokens.json"
PORTRAIT_DIR = "token_portraits"
SCHEMA_VERSION = 1

MAX_TOKENS = 240
MAX_PORTRAIT_BYTES = 12 * 1024 * 1024
MAX_PORTRAIT_SIDE = 1024

CONTENT_KINDS = ("portrait", "house_arms", "realm_arms", "coin", "monogram", "creature")
SUBJECT_KINDS = ("character", "creature", "realm", "custom")
RING_STYLES = ("gold", "silver", "bronze", "iron", "parchment", "ink", "painted")
VTT_PX_PRESETS = (70, 100, 140, 200, 256)
PRINT_MM_PRESETS = (25, 32, 50)

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_TOKEN_ID_RE = re.compile(r"^tok_[0-9a-f]{12}$")

_RING_PALETTES: Dict[str, Tuple[Tuple[int, int, int], Tuple[int, int, int], Tuple[int, int, int]]] = {
    # (highlight, mid, shadow)
    "gold": ((248, 224, 142), (198, 152, 54), (104, 72, 18)),
    "silver": ((242, 246, 252), (176, 184, 198), (88, 96, 110)),
    "bronze": ((228, 178, 126), (168, 106, 58), (84, 48, 24)),
    "iron": ((154, 162, 172), (96, 104, 114), (42, 46, 54)),
    "parchment": ((244, 234, 206), (218, 200, 164), (124, 102, 70)),
    "ink": ((92, 86, 78), (38, 35, 32), (16, 14, 12)),
}


def _clean(value: Any, limit: int = 80, fallback: str = "") -> str:
    txt = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or ""))
    txt = re.sub(r"\s+", " ", txt).strip()
    return (txt or fallback)[:limit]


def _hex_rgb(value: Any, fallback: Tuple[int, int, int] = (146, 58, 46)) -> Tuple[int, int, int]:
    raw = str(value or "").strip()
    if _HEX_RE.match(raw):
        return (int(raw[1:3], 16), int(raw[3:5], 16), int(raw[5:7], 16))
    return fallback


def _slug(value: str) -> str:
    s = re.sub(r"[^\w.-]+", "_", str(value or "").strip()).strip("._-")
    return s[:48] or "token"


def _load_font(size_px: int, font_spec: str = "", world_dir: str = "") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    spec = str(font_spec or "").strip()
    if spec.startswith("tongue:") and world_dir:
        tongue = spec.split(":", 1)[1].strip()
        if tongue:
            try:
                from .tongue_font import world_font
                raw_ttf = world_font(world_dir, tongue)[0]
                if raw_ttf:
                    return ImageFont.truetype(io.BytesIO(raw_ttf), max(10, int(size_px)))
            except Exception:  # noqa: BLE001
                pass
    from . import author_fonts
    if spec and author_fonts.is_author_font(spec):
        fp = author_fonts.font_path(spec)
        if fp and os.path.isfile(fp):
            try:
                return ImageFont.truetype(fp, max(10, int(size_px)))
            except OSError:
                pass
    for rel in ("web/vendor/fonts/Cinzel-Variable.ttf", "web/vendor/fonts/AtkinsonHyperlegible-Regular.ttf",
                "web/vendor/fonts/Archivo-Variable.ttf"):
        p = resource_path(rel)
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, max(10, int(size_px)))
            except OSError:
                pass
    return ImageFont.load_default()


def _safe_portrait_path(world_dir: str, rel: str) -> Optional[Path]:
    text = str(rel or "").strip().replace("\\", "/")
    if not text.startswith(f"{PORTRAIT_DIR}/") or ".." in text.split("/"):
        return None
    base = Path(os.path.realpath(world_dir)) / PORTRAIT_DIR
    cand = (Path(os.path.realpath(world_dir)) / text).resolve()
    if not cand.is_relative_to(base.resolve()) or not cand.is_file():
        return None
    return cand


def upload_portrait(world_dir: str, data: Any) -> Dict[str, Any]:
    """Store an uploaded portrait inside ``token_portraits/``, sized down with EXIF stripped."""
    text = str(data or "").strip()
    if text.startswith("data:"):
        text = text.split(",", 1)[-1]
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(Text("This portrait could not be read. Use a PNG, JPEG or WebP image.")) from exc
    if not raw or len(raw) > MAX_PORTRAIT_BYTES:
        raise ValueError(Text("Portrait images can be at most 12 MB."))
    try:
        with Image.open(io.BytesIO(raw)) as opened:
            if opened.format not in ("PNG", "JPEG", "WEBP", "GIF"):
                raise ValueError(Text("This portrait could not be read. Use a PNG, JPEG or WebP image."))
            if opened.width * opened.height > 80_000_000:
                raise ValueError(Text("This portrait image is too large."))
            # Transpose using EXIF orientation, then drop all EXIF metadata on save.
            pic = ImageOps.exif_transpose(opened)
            pic.thumbnail((MAX_PORTRAIT_SIDE, MAX_PORTRAIT_SIDE), Image.Resampling.LANCZOS)
            has_alpha = pic.mode in ("RGBA", "LA", "P") and pic.convert("RGBA").getextrema()[3][0] < 255
            pic = pic.convert("RGBA" if has_alpha else "RGB")
    except ValueError:
        raise
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError(Text("This portrait could not be read. Use a PNG, JPEG or WebP image.")) from exc

    buf = io.BytesIO()
    if has_alpha:
        pic.save(buf, format="PNG", optimize=True)
        ext = "png"
    else:
        pic.save(buf, format="JPEG", quality=90)
        ext = "jpg"
    body = buf.getvalue()
    folder = Path(os.path.realpath(world_dir)) / PORTRAIT_DIR
    if folder.is_symlink():
        raise ValueError(Text("Invalid portrait folder."))
    folder.mkdir(exist_ok=True)
    fname = f"{hashlib.sha256(body).hexdigest()[:20]}.{ext}"
    target = folder / fname
    if not target.exists():
        atomic_write_bytes(target, body)
    return {"portrait": f"{PORTRAIT_DIR}/{fname}", "width": pic.width, "height": pic.height}


def _normalise_spec(raw: Mapping[str, Any]) -> Dict[str, Any]:
    tid = str(raw.get("id") or "").strip()
    if not _TOKEN_ID_RE.match(tid):
        tid = "tok_" + secrets.token_hex(6)
    content = str(raw.get("content") or "monogram").strip().lower()
    if content not in CONTENT_KINDS:
        content = "monogram"
    subject_kind = str(raw.get("subject_kind") or "custom").strip().lower()
    if subject_kind not in SUBJECT_KINDS:
        subject_kind = "custom"
    ring = str(raw.get("ring") or "gold").strip().lower()
    if ring not in RING_STYLES:
        ring = "gold"
    ring_color = str(raw.get("ring_color") or "#8c3b2f").strip()
    if not _HEX_RE.match(ring_color):
        ring_color = "#8c3b2f"
    bg_color = str(raw.get("bg_color") or "#1d2432").strip()
    if not _HEX_RE.match(bg_color):
        bg_color = "#1d2432"
    status_color = str(raw.get("status_color") or "").strip()
    if status_color and not _HEX_RE.match(status_color):
        status_color = ""
    try:
        facing = int(raw["facing_deg"]) % 360 if raw.get("facing_deg") not in (None, "") else None
    except (TypeError, ValueError):
        facing = None
    try:
        size_px = int(raw.get("size_px") or 256)
    except (TypeError, ValueError):
        size_px = 256
    size_px = max(48, min(1024, size_px))

    return {
        "id": tid,
        "name": _clean(raw.get("name"), 80, "Token"),
        "subject_kind": subject_kind,
        "subject_key": _clean(raw.get("subject_key"), 120),
        "content": content,
        "portrait": _clean(raw.get("portrait"), 160),
        "monogram": _clean(raw.get("monogram"), 4, "CV").upper(),
        "font": _clean(raw.get("font"), 80),
        "creature_shape": _clean(raw.get("creature_shape"), 40, "wyrm").lower(),
        "ring": ring,
        "ring_color": ring_color,
        "bg_color": bg_color,
        "banner_text": _clean(raw.get("banner_text"), 48),
        "facing_deg": facing,
        "status_color": status_color,
        "size_px": size_px,
        "updated_at": int(raw.get("updated_at") or time.time()),
    }


def _load_store(world_dir: str) -> Dict[str, Any]:
    raw = read_json(os.path.join(world_dir, TOKENS_FILE), None)
    if not isinstance(raw, Mapping) or not isinstance(raw.get("tokens"), list):
        return {"schema_version": SCHEMA_VERSION, "tokens": []}
    rows = []
    seen = set()
    for item in raw["tokens"][:MAX_TOKENS]:
        if not isinstance(item, Mapping):
            continue
        spec = _normalise_spec(item)
        if spec["id"] in seen:
            continue
        seen.add(spec["id"])
        rows.append(spec)
    return {"schema_version": SCHEMA_VERSION, "tokens": rows}


def list_tokens(world_dir: str) -> Dict[str, Any]:
    """Return saved tokens, presets, and selectable characters/creatures/realms."""
    store = _load_store(world_dir)
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    realms = [
        {"id": str(r.get("id") or r.get("name")), "name": _clean(r.get("name") or r.get("id"))}
        for r in (lore.get("realms") or lore.get("civilizations") or ())
        if isinstance(r, Mapping) and (r.get("name") or r.get("id"))
    ]
    try:
        from .manuscript.characters import list_characters
        chars = [{"id": str(c.get("id") or c.get("name")), "name": _clean(c.get("name") or c.get("id"))}
                 for c in list_characters(world_dir)]
    except Exception:  # noqa: BLE001
        chars = []
    try:
        bestiary = read_json(os.path.join(world_dir, "bestiary.json"), {}) or {}
        creatures = [{"id": str(c.get("id") or c.get("name")), "name": _clean(c.get("name") or c.get("id"))}
                     for c in (bestiary.get("creatures") or bestiary.get("entries") or ())
                     if isinstance(c, Mapping) and (c.get("name") or c.get("id"))]
    except Exception:  # noqa: BLE001
        creatures = []

    fonts: List[Dict[str, str]] = [{"id": "", "label": "Display serif"}]
    try:
        from . import author_fonts
        for f in author_fonts.listing()["fonts"]:
            fid = str(f.get("spec") or "")
            if fid:
                fonts.append({"id": fid, "label": _clean(f.get("name") or fid)})
    except Exception:  # noqa: BLE001
        pass
    try:
        from .name_forge import realm_tongues
        seen_t: set[str] = set()
        for row in realm_tongues(world_dir, read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}, lore):
            tname = _clean(row.get("tongue"), 60)
            if tname and tname not in seen_t:
                seen_t.add(tname)
                fonts.append({"id": f"tongue:{tname}", "label": f"{tname} (script)"})
    except Exception:  # noqa: BLE001
        pass

    return {
        "schema_version": SCHEMA_VERSION,
        "tokens": store["tokens"],
        "content_kinds": list(CONTENT_KINDS),
        "ring_styles": list(RING_STYLES),
        "vtt_px_presets": list(VTT_PX_PRESETS),
        "print_mm_presets": list(PRINT_MM_PRESETS),
        "characters": chars,
        "creatures": creatures,
        "realms": realms,
        "fonts": fonts,
    }


@synchronized
def save_token(world_dir: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
    store = _load_store(world_dir)
    spec = _normalise_spec(payload)
    rows = [t for t in store["tokens"] if t["id"] != spec["id"]]
    if len(rows) >= MAX_TOKENS:
        raise ValueError(Text("At most {limit} tokens can be saved per world.", limit=MAX_TOKENS))
    rows.append(spec)
    store["tokens"] = rows
    atomic_write_json(os.path.join(world_dir, TOKENS_FILE), store)
    out = list_tokens(world_dir)
    out["saved"] = spec
    return out


@synchronized
def delete_token(world_dir: str, token_id: Any) -> Dict[str, Any]:
    tid = str(token_id or "").strip()
    store = _load_store(world_dir)
    store["tokens"] = [t for t in store["tokens"] if t["id"] != tid]
    atomic_write_json(os.path.join(world_dir, TOKENS_FILE), store)
    return list_tokens(world_dir)


def find_token_for_subject(world_dir: str, subject_kind: str, subject_key: str) -> Optional[Dict[str, Any]]:
    """Find a saved token bound to a given character, creature, or realm (by key or name)."""
    kind = str(subject_kind or "").strip().lower()
    wanted = _clean(subject_key, 120).casefold()
    if not wanted:
        return None
    store = _load_store(world_dir)
    for row in store["tokens"]:
        if kind and row["subject_kind"] != kind:
            continue
        if row["subject_key"].casefold() == wanted or row["name"].casefold() == wanted:
            return row
    return None


# ==========================================================================
# Layered RGBA Token / Medallion Renderer
# ==========================================================================

def _arms_layer(world_dir: str, kind: str, key: str, inner_px: int) -> Optional[Image.Image]:
    try:
        from .heraldry import house_arms, realm_arms
        from .heraldry_png import png as arms_png
        lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        cfg = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
        seed = int(cfg.get("seed") or 1)
        spec, match = None, None
        if kind == "house_arms":
            houses = house_arms(world_dir, lore, summary, seed)
            wanted = key.casefold()
            match = next(
                (h for h in houses
                 if str(h.get("name") or "").casefold() == wanted
                 or any(str(m).casefold() == wanted for m in (h.get("members") or ()))),
                None,
            ) or (houses[0] if houses else None)
        else:
            realms = realm_arms(world_dir, lore, summary, seed)
            wanted = key.casefold()
            match = next(
                (r for r in realms
                 if str(r.get("id") or "").casefold() == wanted
                 or str(r.get("name") or "").casefold() == wanted),
                None,
            ) or (realms[0] if realms else None)
        if isinstance(match, Mapping):
            spec = match.get("spec") if isinstance(match.get("spec"), Mapping) else match
        side = max(48, int(inner_px * 0.72))
        if isinstance(match, Mapping) and match.get("image"):
            from . import arms_images
            art = arms_images.artwork(world_dir, "arms", match["image"], title=str(match.get("name") or ""))
            if art is not None:
                picture = Image.open(io.BytesIO(art[1])).convert("RGBA")
                picture.thumbnail((side, side), Image.Resampling.LANCZOS)
                return picture
        if spec:
            return Image.open(io.BytesIO(arms_png(spec, side))).convert("RGBA")
    except Exception:  # noqa: BLE001
        pass
    return None


def _draw_coin_silhouette(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, ink: Tuple[int, int, int]) -> None:
    # Laurel inner ring + stylized classical profile medallion silhouette
    draw.ellipse([cx - r * 0.78, cy - r * 0.78, cx + r * 0.78, cy + r * 0.78], outline=ink, width=max(2, int(r * 0.03)))
    head = [
        (cx - r * 0.12, cy - r * 0.42), (cx + r * 0.16, cy - r * 0.36),
        (cx + r * 0.28, cy - r * 0.14), (cx + r * 0.22, cy - r * 0.02),
        (cx + r * 0.28, cy + r * 0.06), (cx + r * 0.16, cy + r * 0.18),
        (cx + r * 0.10, cy + r * 0.34), (cx + r * 0.30, cy + r * 0.50),
        (cx - r * 0.32, cy + r * 0.50), (cx - r * 0.22, cy + r * 0.22),
        (cx - r * 0.30, cy - r * 0.12),
    ]
    draw.polygon(head, fill=ink)


def _draw_creature_silhouette(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, ink: Tuple[int, int, int]) -> None:
    # Heraldic dragon/wyrm wing-and-head emblem silhouette
    body = [
        (cx - r * 0.52, cy - r * 0.18), (cx - r * 0.16, cy - r * 0.48),
        (cx + r * 0.02, cy - r * 0.16), (cx + r * 0.26, cy - r * 0.44),
        (cx + r * 0.48, cy - r * 0.22), (cx + r * 0.28, cy + r * 0.04),
        (cx + r * 0.40, cy + r * 0.36), (cx + r * 0.08, cy + r * 0.22),
        (cx - r * 0.04, cy + r * 0.48), (cx - r * 0.22, cy + r * 0.20),
        (cx - r * 0.48, cy + r * 0.30), (cx - r * 0.32, cy + r * 0.02),
    ]
    draw.polygon(body, fill=ink)


def render_token_image(world_dir: str, spec_or_id: Mapping[str, Any] | str, *,
                       size_px: Optional[int] = None) -> Image.Image:
    """Render one layered round token/medallion as an RGBA Pillow Image (transparent outside ring)."""
    if isinstance(spec_or_id, str):
        store = _load_store(world_dir)
        found = next((t for t in store["tokens"] if t["id"] == spec_or_id), None)
        if not found:
            raise FileNotFoundError(Text("Token not found."))
        spec = found
    else:
        spec = _normalise_spec(spec_or_id)

    size = max(48, min(1024, int(size_px or spec["size_px"] or 256)))
    cx = cy = size / 2.0
    outer_r = size * 0.47
    ring_w = max(4.0, size * 0.095)
    inner_r = outer_r - ring_w

    # 1. Interior background disc (clipped cleanly to inner circle)
    bg_rgb = _hex_rgb(spec["bg_color"], (29, 36, 50))
    if spec["content"] == "coin":
        hi, mid, _sh = _RING_PALETTES.get(spec["ring"], _RING_PALETTES["gold"])
        bg_rgb = mid
    elif spec["content"] == "monogram":
        bg_rgb = (138, 32, 34)  # deep sealing-wax crimson

    interior = Image.new("RGBA", (size, size), (*bg_rgb, 255))
    idraw = ImageDraw.Draw(interior)
    content = spec["content"]

    if content == "portrait" and spec.get("portrait"):
        p_path = _safe_portrait_path(world_dir, spec["portrait"])
        if p_path is not None:
            with Image.open(p_path) as opened:
                art = opened.convert("RGBA")
                diam = int(round(inner_r * 2.08))
                scale = max(diam / max(1, art.width), diam / max(1, art.height))
                nw, nh = max(1, int(round(art.width * scale))), max(1, int(round(art.height * scale)))
                art = art.resize((nw, nh), Image.Resampling.LANCZOS)
                ox, oy = (nw - diam) // 2, (nh - diam) // 2
                art = art.crop((ox, oy, ox + diam, oy + diam))
                interior.paste(art, (int(round(cx - diam / 2)), int(round(cy - diam / 2))), art)
    elif content in ("house_arms", "realm_arms"):
        arms_img = _arms_layer(world_dir, content, spec["subject_key"] or spec["name"], int(inner_r * 2))
        if arms_img is not None:
            interior.paste(arms_img, (int(round(cx - arms_img.width / 2)), int(round(cy - arms_img.height / 2))), arms_img)
        else:
            # Fallback heraldic shield when world has no generated heraldry yet
            shield = [
                (cx - inner_r * 0.48, cy - inner_r * 0.52),
                (cx + inner_r * 0.48, cy - inner_r * 0.52),
                (cx + inner_r * 0.44, cy + inner_r * 0.12),
                (cx, cy + inner_r * 0.56),
                (cx - inner_r * 0.44, cy + inner_r * 0.12),
            ]
            idraw.polygon(shield, fill=(198, 152, 54, 255), outline=(245, 238, 220, 255))
    elif content == "coin":
        _draw_coin_silhouette(idraw, cx, cy, inner_r, (246, 232, 186))
    elif content == "creature":
        _draw_creature_silhouette(idraw, cx, cy, inner_r, (238, 226, 198))
    else:
        # Wax-seal monogram
        idraw.ellipse([cx - inner_r * 0.84, cy - inner_r * 0.84, cx + inner_r * 0.84, cy + inner_r * 0.84],
                      outline=(188, 72, 68, 255), width=max(2, int(size * 0.015)))
        mono_font = _load_font(int(round(inner_r * 0.82)), spec.get("font") or "", world_dir)
        mono = spec["monogram"] or "CV"
        draw_fallback_text(idraw, (cx + 2, cy + 2), mono, mono_font, (76, 14, 16, 220), anchor="mm")
        draw_fallback_text(idraw, (cx, cy), mono, mono_font, (246, 214, 164, 255), anchor="mm")

    # Apply circular interior mask
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    dist = np.hypot(xx - cx, yy - cy)
    inner_alpha = np.clip((inner_r + 1.0 - dist), 0.0, 1.0)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    mask_img = Image.fromarray((inner_alpha * 255).astype(np.uint8), "L")
    canvas.paste(interior, (0, 0), mask_img)

    # 2. Shaded bevel ring (gold/silver/bronze/iron/parchment/ink/painted)
    if spec["ring"] == "painted":
        base_c = _hex_rgb(spec["ring_color"], (140, 58, 46))
        hi = tuple(min(255, int(c * 1.28 + 20)) for c in base_c)
        mid = base_c
        sh = tuple(max(0, int(c * 0.55)) for c in base_c)
    else:
        hi, mid, sh = _RING_PALETTES.get(spec["ring"], _RING_PALETTES["gold"])

    ring_mask = np.clip((outer_r - dist) * 1.4, 0.0, 1.0) * np.clip((dist - (inner_r - 1.0)) * 1.4, 0.0, 1.0)
    # Directional metallic sheen from upper-left
    angle_light = np.clip(0.5 - 0.5 * ((xx - cx) + (yy - cy)) / max(1.0, outer_r * 1.4), 0.0, 1.0)
    bevel = np.sin(np.clip((dist - inner_r) / max(1.0, ring_w), 0.0, 1.0) * math.pi)
    shade = np.clip(0.35 + 0.65 * (0.65 * angle_light + 0.35 * bevel), 0.0, 1.0)
    hi_arr = np.asarray(hi, dtype=np.float32)
    mid_arr = np.asarray(mid, dtype=np.float32)
    sh_arr = np.asarray(sh, dtype=np.float32)
    ring_rgb = np.where(
        shade[..., None] >= 0.5,
        mid_arr + (hi_arr - mid_arr) * ((shade[..., None] - 0.5) * 2.0),
        sh_arr + (mid_arr - sh_arr) * (shade[..., None] * 2.0),
    )
    ring_rgba = np.dstack([np.clip(ring_rgb, 0, 255), np.clip(ring_mask * 255, 0, 255)]).astype(np.uint8)
    canvas = Image.alpha_composite(canvas, Image.fromarray(ring_rgba, "RGBA"))

    draw = ImageDraw.Draw(canvas)
    # Crisp inner & outer bevel hairline
    draw.ellipse([cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r], outline=(*sh, 230), width=max(1, size // 128))
    draw.ellipse([cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r], outline=(*hi, 200), width=max(1, size // 128))

    # 3. Optional status halo ring
    if spec.get("status_color"):
        sc = _hex_rgb(spec["status_color"], (80, 210, 140))
        sr = outer_r + max(2.0, size * 0.015)
        draw.ellipse([cx - sr, cy - sr, cx + sr, cy + sr], outline=(*sc, 235), width=max(2, size // 48))

    # 4. Optional facing pointer chevron on outer rim
    if spec.get("facing_deg") is not None:
        rad = math.radians(float(spec["facing_deg"]) - 90.0)
        tip = (cx + (outer_r + ring_w * 0.25) * math.cos(rad), cy + (outer_r + ring_w * 0.25) * math.sin(rad))
        left = (cx + (outer_r - ring_w * 0.55) * math.cos(rad - 0.16), cy + (outer_r - ring_w * 0.55) * math.sin(rad - 0.16))
        right = (cx + (outer_r - ring_w * 0.55) * math.cos(rad + 0.16), cy + (outer_r - ring_w * 0.55) * math.sin(rad + 0.16))
        draw.polygon([tip, left, right], fill=(*hi, 255), outline=(*sh, 255))

    # 5. Optional lower name banner
    banner = spec.get("banner_text") or ""
    if banner:
        bh = max(16, int(round(size * 0.14)))
        bw = int(round(size * 0.78))
        bx0 = int(round(cx - bw / 2))
        by0 = int(round(cy + inner_r * 0.52))
        draw.rounded_rectangle([bx0, by0, bx0 + bw, by0 + bh], radius=max(3, bh // 4),
                               fill=(22, 20, 18, 225), outline=(*hi, 240), width=max(1, size // 128))
        bfont = _load_font(max(10, int(round(bh * 0.62))), spec.get("font") or "", world_dir)
        draw_fallback_text(draw, (cx, by0 + bh / 2), banner[:32], bfont, (248, 240, 222, 255), anchor="mm")

    return canvas


def render_token_png(world_dir: str, spec_or_id: Mapping[str, Any] | str, *,
                     size_px: Optional[int] = None) -> bytes:
    """Render a transparent RGBA PNG of one token or medallion."""
    img = render_token_image(world_dir, spec_or_id, size_px=size_px)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def token_image_for(world_dir: str, subject_kind: str, subject_key: str, size_px: int = 256) -> Optional[Image.Image]:
    """Return a rendered RGBA Pillow Image if the subject has a saved token/medallion, else None."""
    found = find_token_for_subject(world_dir, subject_kind, subject_key)
    if not found:
        return None
    try:
        return render_token_image(world_dir, found, size_px=size_px)
    except Exception:  # noqa: BLE001
        return None


def render_token_sheet_pdf(world_dir: str, token_ids: Optional[Sequence[str]] = None, *,
                           size_mm: int = 32, copies: int = 1, dpi: int = 300) -> bytes:
    """Render a printable Letter PDF sheet of round tokens at exact 25/32/50 mm diameters."""
    store = _load_store(world_dir)
    selected = store["tokens"]
    if token_ids:
        wanted = {str(t).strip() for t in token_ids if str(t).strip()}
        selected = [t for t in selected if t["id"] in wanted]
    if not selected:
        raise ValueError(Text("Save at least one token before exporting a printable sheet."))

    mm = int(size_mm) if int(size_mm) in PRINT_MM_PRESETS else 32
    rep = max(1, min(12, int(copies or 1)))
    dpi_val = max(150, min(300, int(dpi)))
    px_per_mm = dpi_val / 25.4
    diam_px = max(48, int(round(mm * px_per_mm)))
    gap_px = max(12, int(round(5.0 * px_per_mm)))
    margin_px = int(round(12.7 * px_per_mm))  # 0.5 in margin
    page_w = int(round(8.5 * dpi_val))
    page_h = int(round(11.0 * dpi_val))

    rendered: List[Tuple[str, Image.Image]] = []
    for row in selected:
        im = render_token_image(world_dir, row, size_px=diam_px)
        for _ in range(rep):
            rendered.append((row["name"], im))

    cols = max(1, (page_w - 2 * margin_px + gap_px) // (diam_px + gap_px))
    rows_per_page = max(1, (page_h - 2 * margin_px + gap_px) // (diam_px + gap_px))
    per_page = cols * rows_per_page

    pages: List[Image.Image] = []
    for start in range(0, len(rendered), per_page):
        sheet = Image.new("RGB", (page_w, page_h), (255, 255, 255))
        draw = ImageDraw.Draw(sheet)
        for idx, (_name, tok) in enumerate(rendered[start:start + per_page]):
            r = idx // cols
            c = idx % cols
            x = margin_px + c * (diam_px + gap_px)
            y = margin_px + r * (diam_px + gap_px)
            sheet.paste(tok, (x, y), tok)
            # Subtle cut-line circle around each token
            draw.ellipse([x - 2, y - 2, x + diam_px + 2, y + diam_px + 2], outline=(190, 190, 190), width=1)
        pages.append(sheet)

    buf = io.BytesIO()
    pages[0].save(
        buf,
        format="PDF",
        save_all=len(pages) > 1,
        append_images=pages[1:],
        resolution=float(dpi_val),
        title=f"CartoVox Printable Token Sheet ({mm} mm)",
    )
    return buf.getvalue()


def export_vtt_tokens(world_dir: str, size_px: int = 140) -> List[Dict[str, Any]]:
    """Return rendered PNG bytes for every saved token so VTT exporters can bundle them."""
    store = _load_store(world_dir)
    out: List[Dict[str, Any]] = []
    for row in store["tokens"]:
        try:
            data = render_token_png(world_dir, row, size_px=size_px)
        except Exception:  # noqa: BLE001
            continue
        out.append({
            "id": row["id"],
            "name": row["name"],
            "subject_kind": row["subject_kind"],
            "subject_key": row["subject_key"],
            "filename": f"tokens/{_slug(row['name'])}_{row['id'][-6:]}.png",
            "bytes": data,
        })
    return out
