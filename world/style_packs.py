"""Style packs: a world's whole cartographic style in one shareable file.

"Bundle all five into a single exportable/importable .cvxstyle archive"
(UI-UX follow-up 5.1). A style pack carries every style choice CartoVox
keeps apart today:

* the World map's look and its shallows (world/presentation.py);
* the world's colour ramps (world/colour_ramps.py);
* its compass roses, borders and cartouches (world/furniture_designs.py);
* how the World map draws its symbols: the look's own, line art, or one of
  the author's symbol packs (world/symbol_packs.py), whose pictures travel
  inside the file;
* the Render Studio side of a style: an art direction, a paper, a stamp
  style, a symbol pack, the label and caption faces, and which of the
  pack's compass and border designs a sheet takes;
* the author's own fonts those faces name (world/author_fonts.py), the font
  file itself only when its licence flags allow it to be installed
  elsewhere; otherwise by name, and an import says which are missing.

A ``.cvxstyle`` file is a zip holding ``style.json`` (this module's
manifest), ``symbol-packs/<ref>/<id>.png`` and ``fonts/<ref>.<ttf|otf>``.
Inside a file a pack or a font is named by a ``ref``; on import each is
matched to one already on this computer (the same pictures, the same font)
or added to the author's libraries.

Applying a pack is presentation only: nothing here touches the simulation
or a saved field. Before anything is written the world's own style is kept
in ``style_pack_undo.json`` so one Undo puts it back. The Render Studio part
is kept in ``style_pack.json``; Render Studio takes it into a composition
when the author asks (web/render-recipes.js), so a sheet never changes
under its maker. Six built-in presets are made only from the ingredients
above.
"""
from __future__ import annotations

import io
import json
import os
import re
import zipfile
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .ui_text import Text

FORMAT = "cartovox-style"
VERSION = 1
SUFFIX = ".cvxstyle"
MANIFEST = "style.json"
STATE_FILE = "style_pack.json"
UNDO_FILE = "style_pack_undo.json"

#: A file as it arrives, its members, what it unpacks to, and its manifest.
MAX_FILE_BYTES = 200 * 1024 * 1024
MAX_MEMBERS = 4200
MAX_UNPACKED = 600 * 1024 * 1024
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
MAX_RATIO = 120
#: Symbol packs and fonts one style may carry.
MAX_PACKS = 4
MAX_FONTS = 6

STAMP_STYLES = ("drawn", "painted", "line_art")
BUILT_IN_FACES = ("serif", "italic", "display")
FACE_LAYERS = ("labels", "captions")
DRAWINGS = ("", "line_art")
_REF = re.compile(r"[a-z][a-z0-9]{0,15}")
_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
_LOCAL_PACK = re.compile(r"pack:(pack_[0-9a-f]{16})")


# ---------------------------------------------------------------------------
# Checking
# ---------------------------------------------------------------------------

def _text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _art_directions() -> Tuple[str, ...]:
    from .cartography import ART_DIRECTIONS
    return tuple(row["id"] for row in ART_DIRECTIONS)


def _paper_designs() -> Tuple[str, ...]:
    from .paper_texture import catalog
    return tuple(row["id"] for row in catalog()["designs"])


def clean_map_look(value: Any) -> Dict[str, str]:
    from .map_appearance import MAP_STYLES, SHALLOWS
    if not isinstance(value, Mapping):
        raise ValueError(Text("A style pack names a map look"))
    style = str(value.get("map_style") or "")
    shallows = str(value.get("shallows") or "glow")
    if style not in MAP_STYLES:
        raise ValueError(Text("Unknown map style"))
    if shallows not in SHALLOWS:
        raise ValueError(Text("Unknown coastal shallows"))
    return {"map_style": style, "shallows": shallows}


def _pack_name(value: Any, local: bool) -> Optional[str]:
    """A symbol pack as a style names it: ``pack:<id>`` on this computer,
    ``ref:<ref>`` inside a file."""
    if value in (None, ""):
        return None
    text = str(value)
    if local and _LOCAL_PACK.fullmatch(text):
        return text
    if not local and text.startswith("ref:") and _REF.fullmatch(text[4:]):
        return text
    raise ValueError(Text("Unknown symbol pack"))


def clean_drawing(value: Any, local: bool) -> str:
    """How the World map draws its symbols: the look's own, line art, or a pack."""
    if value in DRAWINGS or value is None:
        return value or ""
    return _pack_name(value, local) or ""


def _face(value: Any, local: bool) -> str:
    text = str(value or "serif")
    if text in BUILT_IN_FACES:
        return text
    if local:
        from .author_fonts import font_id_from_spec
        if font_id_from_spec(text):
            return text
    elif text.startswith("ref:") and _REF.fullmatch(text[4:]):
        return text
    raise ValueError(Text("Unknown font."))


def clean_studio(value: Any, local: bool) -> Dict[str, Any]:
    """The Render Studio side of a style, every field checked."""
    if value is None:
        value = {}
    if not isinstance(value, Mapping):
        raise ValueError(Text("A style's Render Studio choices are a record"))
    out: Dict[str, Any] = {"art_direction": None, "paper": None, "stamp_style": None,
                           "symbol_pack": None, "fonts": {}, "compass": None, "border": None, "cartouche": None}
    direction = value.get("art_direction")
    if direction not in (None, ""):
        if direction not in _art_directions():
            raise ValueError(Text("Unknown art direction"))
        out["art_direction"] = direction
    paper = value.get("paper")
    if paper is not None:
        if (not isinstance(paper, Mapping) or paper.get("design") not in _paper_designs()
                or not _COLOUR.fullmatch(str(paper.get("color") or ""))
                or isinstance(paper.get("opacity"), bool)
                or not isinstance(paper.get("opacity"), (int, float))
                or not 0.0 <= float(paper["opacity"]) <= 1.0):
            raise ValueError(Text("A style's paper is a design, a colour and an opacity"))
        out["paper"] = {"design": paper["design"], "opacity": round(float(paper["opacity"]), 3),
                        "color": str(paper["color"]).lower()}
    stamp = value.get("stamp_style")
    if stamp not in (None, ""):
        if stamp not in STAMP_STYLES:
            raise ValueError(Text("Unknown stamp style"))
        out["stamp_style"] = stamp
    out["symbol_pack"] = _pack_name(value.get("symbol_pack"), local)
    fonts = value.get("fonts") or {}
    if not isinstance(fonts, Mapping):
        raise ValueError(Text("Unknown font."))
    for layer in FACE_LAYERS:
        if fonts.get(layer) not in (None, ""):
            out["fonts"][layer] = _face(fonts[layer], local)
    for kind in ("compass", "border", "cartouche"):
        name = _text(value.get(kind), 60)
        out[kind] = name or None
    return out


def clean_manifest(value: Any) -> Dict[str, Any]:
    """A style pack's manifest as a file carries it, or ValueError."""
    from .colour_ramps import clean_ramps
    from .furniture_designs import clean_designs
    from .symbol_packs import KINDS
    if not isinstance(value, Mapping) or value.get("format") != FORMAT:
        raise ValueError(Text("This file is not a CartoVox style pack"))
    if value.get("version") != VERSION:
        raise ValueError(Text("This style pack was made by a newer CartoVox"))
    name = _text(value.get("name"), 60) or "Style"
    out: Dict[str, Any] = {
        "format": FORMAT, "version": VERSION, "name": name, "note": _text(value.get("note"), 280),
        "map_look": clean_map_look(value.get("map_look")),
        "colour_ramps": clean_ramps(value.get("colour_ramps") or []),
        "furniture_designs": clean_designs(value.get("furniture_designs") or []),
        "symbol_drawing": clean_drawing(value.get("symbol_drawing"), local=False),
        "studio": clean_studio(value.get("studio"), local=False),
        "symbol_packs": [], "fonts": [],
    }
    packs = value.get("symbol_packs") or []
    if not isinstance(packs, list) or len(packs) > MAX_PACKS:
        raise ValueError(Text("A style pack carries at most {count} symbol packs", count=MAX_PACKS))
    for pack in packs:
        if not isinstance(pack, Mapping) or not _REF.fullmatch(str(pack.get("ref") or "")):
            raise ValueError(Text("Unknown symbol pack"))
        symbols = pack.get("symbols")
        if not isinstance(symbols, list) or not symbols:
            raise ValueError(Text("No PNG, WebP or SVG pictures were found"))
        for record in symbols:
            if (not isinstance(record, Mapping) or record.get("kind") not in KINDS
                    or not re.fullmatch(r"s[0-9]{4}", str(record.get("id") or ""))):
                raise ValueError(Text("A carried symbol is a record"))
        out["symbol_packs"].append({"ref": pack["ref"], "name": _text(pack.get("name"), 60) or "Symbols",
                                    "symbols": [dict(record) for record in symbols]})
    fonts = value.get("fonts") or []
    if not isinstance(fonts, list) or len(fonts) > MAX_FONTS:
        raise ValueError(Text("A style pack names at most {count} fonts", count=MAX_FONTS))
    for font in fonts:
        if not isinstance(font, Mapping) or not _REF.fullmatch(str(font.get("ref") or "")):
            raise ValueError(Text("Unknown font."))
        file = font.get("file")
        if file is not None and not re.fullmatch(r"fonts/[a-z][a-z0-9]{0,15}\.(?:ttf|otf)", str(file)):
            raise ValueError(Text("Unknown font."))
        out["fonts"].append({"ref": font["ref"], "name": _text(font.get("name"), 80) or "Font",
                             "family": _text(font.get("family"), 80), "subfamily": _text(font.get("subfamily"), 40),
                             "file": file})
    refs = {pack["ref"] for pack in out["symbol_packs"]}
    for named in (out["symbol_drawing"], out["studio"]["symbol_pack"]):
        if named and named.startswith("ref:") and named[4:] not in refs:
            raise ValueError(Text("Unknown symbol pack"))
    font_refs = {font["ref"] for font in out["fonts"]}
    for face in out["studio"]["fonts"].values():
        if face.startswith("ref:") and face[4:] not in font_refs:
            raise ValueError(Text("Unknown font."))
    return out


# ---------------------------------------------------------------------------
# The built-in presets, made only from existing ingredients
# ---------------------------------------------------------------------------

def _compass(name, points, rings, ticks, fleur, letters, ink, accent, fill, weight):
    return {"name": name, "kind": "compass", "params": {
        "points": points, "rings": rings, "ticks": ticks, "fleur": fleur, "letters": letters,
        "ink": ink, "accent": accent, "fill": fill, "weight": weight}}


def _border(name, pattern, rules, ink, accent, fill, band, weight):
    return {"name": name, "kind": "border", "params": {
        "pattern": pattern, "rules": rules, "ink": ink, "accent": accent, "fill": fill,
        "band": band, "weight": weight}}


def _preset(name, note, look, shallows, ramps, compass, border, drawing, direction, paper, stamp, faces):
    return {"format": FORMAT, "version": VERSION, "name": name, "note": note,
            "map_look": {"map_style": look, "shallows": shallows},
            "colour_ramps": ramps, "furniture_designs": [compass, border],
            "symbol_drawing": drawing,
            "studio": {"art_direction": direction, "paper": paper, "stamp_style": stamp,
                       "symbol_pack": None, "fonts": {"labels": faces[0], "captions": faces[1]},
                       "compass": compass["name"], "border": border["name"]},
            "symbol_packs": [], "fonts": []}


PRESETS: Dict[str, Dict[str, Any]] = {
    "portolan": _preset(
        "Portolan chart", "Warm vellum, a web of winds from a great rose, red and green inks and pen-drawn hills.",
        "portolan", "ripples",
        [{"name": "Portolan inks", "kind": "realms",
          "colours": ["#a8321e", "#2f5d3a", "#c08a2b", "#1f3f6b", "#6b2f5a", "#3b3b3b"]}],
        _compass("Portolan rose", 32, 1, False, True, "none", "#2b211a", "#a8321e", "#efe3c8", 1.0),
        _border("Portolan rope", "rope", 1, "#2b211a", "#a8321e", "#efe3c8", 1.2, 1.0),
        "line_art", "portolan", {"design": "parchment", "opacity": 0.7, "color": "#6f5232"}, "line_art",
        ("display", "display")),
    "pen_and_ink": _preset(
        "Pen and ink", "Black ink on rice paper: grey washes for height, fine ruled borders and line-art symbols.",
        "ink_wash", "flat",
        [{"name": "Ink wash", "kind": "relative",
          "stops": [[0, "#f4efe4"], [50, "#9a958c"], [100, "#2a2724"]]}],
        _compass("Pen rose", 8, 2, True, False, "N", "#1d1b18", "#1d1b18", "#f7f3ea", 0.8),
        _border("Ruled border", "plain", 2, "#1d1b18", "#1d1b18", "#f7f3ea", 0.8, 0.8),
        "line_art", "engraved", {"design": "grain", "opacity": 0.3, "color": "#4a4238"}, "line_art",
        ("italic", "display")),
    "victorian_survey": _preset(
        "Victorian survey", "Hand-tinted districts on buff paper, a sixteen-point rose with degree ticks and a chequered frame.",
        "vintage", "soft",
        [{"name": "Survey tints", "kind": "realms",
          "colours": ["#d9b26f", "#a7c08f", "#e2a0a0", "#9fb7d6", "#c9b4d8", "#e6d28c"]}],
        _compass("Survey rose", 16, 2, True, True, "NESW", "#3a2a1c", "#8a3b2a", "#f3e8cf", 1.0),
        _border("Survey chequer", "chequer", 2, "#3a2a1c", "#3a2a1c", "#f3e8cf", 1.0, 1.0),
        "", "engraved", {"design": "parchment", "opacity": 0.55, "color": "#6f5638"}, "drawn",
        ("serif", "display")),
    "orbital_telemetry": _preset(
        "Orbital telemetry", "The world seen from orbit, read in cold false colour, with a reticle for a compass.",
        "satellite", "glow",
        [{"name": "Telemetry", "kind": "relative",
          "stops": [[0, "#081a2b"], [35, "#1f6f8b"], [65, "#7fd1c7"], [100, "#f2f7a8"]]},
         {"name": "Thermal band", "kind": "temperature",
          "stops": [[-40, "#2b1a5e"], [0, "#3f8fc4"], [20, "#f2d36b"], [45, "#c4372b"]]}],
        _compass("Telemetry reticle", 4, 2, True, False, "N", "#bfe8ff", "#4fd1ff", "#0b1a26", 0.7),
        _border("Telemetry frame", "plain", 1, "#4fd1ff", "#bfe8ff", "#0b1a26", 0.6, 0.7),
        "", "night", {"design": "grain", "opacity": 0.1, "color": "#000000"}, "drawn",
        ("display", "display")),
    "woodcut": _preset(
        "Woodcut", "Bold black lines cut into cream paper, a red second ink and a vine running round the frame.",
        "woodcut", "flat",
        [{"name": "Woodblock inks", "kind": "realms", "colours": ["#1b1714", "#8a2a1e", "#3c5a3a", "#b08a3a"]}],
        _compass("Woodcut rose", 8, 1, False, True, "N", "#1b1714", "#8a2a1e", "#f1e6cc", 1.6),
        _border("Woodcut vine", "vine", 2, "#1b1714", "#8a2a1e", "#f1e6cc", 1.4, 1.4),
        "line_art", "woodcut", {"design": "woodgrain", "opacity": 0.3, "color": "#2a2420"}, "line_art",
        ("display", "display")),
    "night_atlas": _preset(
        "Night atlas", "Slate land on near-black water, gilt furniture and bright names for dark rooms and screens.",
        "night", "soft",
        [{"name": "Night glow", "kind": "relative",
          "stops": [[0, "#0b0f1a"], [50, "#2c4a7a"], [100, "#f2c86d"]]}],
        _compass("Gilt rose", 16, 1, False, True, "N", "#f2c86d", "#8fd3ff", "#10141f", 1.0),
        _border("Gilt rule", "plain", 2, "#f2c86d", "#8fd3ff", "#10141f", 1.0, 1.0),
        "", "night", {"design": "grain", "opacity": 0.2, "color": "#000000"}, "drawn",
        ("serif", "display")),
    "adventure": _preset(
        "Illustrated adventure atlas", "Luminous water, storybook terrain, warm ink and confident display lettering.",
        "illustrated", "glow",
        [{"name": "Adventure", "kind": "realms", "colours": ["#246b70", "#d8bd7d", "#6b9f4d", "#b45f42"]}],
        _compass("Adventure", 8, 1, False, False, "N", "#4a3025", "#246b70", "#eadcb9", 1),
        _border("Adventure frame", "rope", 1, "#4a3025", "#8b6241", "#eadcb9", 1, 1),
        "", "adventure", {"design": "grain", "opacity": .4, "color": "#7a5c38"}, "drawn", ("serif", "display")),
    "hydrographic": _preset(
        "Admiralty chart", "Deep navy water and cool blue terrain for pale survey linework.",
        "admiralty", "flat",
        [{"name": "Depth", "kind": "relative", "stops": [[0, "#183249"], [50, "#638ca1"], [100, "#d9e8ea"]]}],
        _compass("Admiralty", 16, 2, True, False, "NESW", "#243849", "#688891", "#e6e9de", 1),
        _border("Chart frame", "chequer", 2, "#243849", "#688891", "#e6e9de", 1, 1),
        "line_art", "engraved", {"design": "grain", "opacity": .15, "color": "#688891"}, "line_art", ("serif", "display")),
}


def preset(preset_id: str) -> Dict[str, Any]:
    if preset_id not in PRESETS:
        raise ValueError(Text("Unknown style preset"))
    return clean_manifest(PRESETS[preset_id])


def presets() -> List[Dict[str, Any]]:
    """The presets as the gallery lists them: name, note and swatches."""
    from .map_appearance import style_options
    swatches = {row["id"]: row["swatches"] for row in style_options()}
    return [{"id": key, "name": spec["name"], "note": spec["note"],
             "map_style": spec["map_look"]["map_style"],
             "swatches": swatches.get(spec["map_look"]["map_style"], [])}
            for key, spec in PRESETS.items()]


# ---------------------------------------------------------------------------
# The world's own style
# ---------------------------------------------------------------------------

def load_state(world_dir: str) -> Dict[str, Any]:
    """The style choices the world keeps beyond its look, ramps and designs."""
    from .manifest import read_json
    data = read_json(os.path.join(world_dir, STATE_FILE), {}) or {}
    if not isinstance(data, Mapping):
        data = {}
    try:
        studio = clean_studio(data.get("studio"), local=True)
    except ValueError:
        studio = clean_studio(None, local=True)
    try:
        drawing = clean_drawing(data.get("symbol_drawing"), local=True)
    except ValueError:
        drawing = ""
    return {"name": _text(data.get("name"), 60), "source": _text(data.get("source"), 100),
            "symbol_drawing": drawing, "studio": studio}


def _save_state(world_dir: str, state: Optional[Mapping[str, Any]]) -> None:
    from .manifest import atomic_write_json
    target = os.path.join(world_dir, STATE_FILE)
    if state is None:
        if os.path.exists(target):
            os.remove(target)
        return
    atomic_write_json(target, {"schema_version": 1, **state})


def save_studio(world_dir: str, studio: Any, name: Any = None) -> Dict[str, Any]:
    """Keep Render Studio's choices as the world's style (Render Studio's
    "Keep as this world's style")."""
    state = load_state(world_dir)
    state["studio"] = clean_studio(studio, local=True)
    if name is not None:
        state["name"] = _text(name, 60)
    _save_state(world_dir, state)
    return read(world_dir)


def current(world_dir: str, drawing: Any = None) -> Dict[str, Any]:
    """The world's style now, with its packs and fonts as this computer names
    them. ``drawing`` is the World map's symbol drawing as the page holds it."""
    from .colour_ramps import load as load_ramps
    from .furniture_designs import load as load_designs
    from .presentation import load_presentation
    presentation = load_presentation(world_dir)
    state = load_state(world_dir)
    try:
        symbol_drawing = clean_drawing(drawing, local=True) if drawing is not None else state["symbol_drawing"]
    except ValueError:
        symbol_drawing = state["symbol_drawing"]
    return {"name": state["name"], "source": state["source"],
            "map_look": {"map_style": presentation["map_style"], "shallows": presentation["shallows"]},
            "colour_ramps": load_ramps(world_dir), "furniture_designs": load_designs(world_dir),
            "symbol_drawing": symbol_drawing, "studio": state["studio"]}


def read(world_dir: str) -> Dict[str, Any]:
    """What the Style packs panel shows: the world's style, the presets, and
    whether an Undo is waiting."""
    style = current(world_dir)
    return {"style": style, "presets": presets(), "suffix": SUFFIX,
            "undo": os.path.isfile(os.path.join(world_dir, UNDO_FILE))}


# ---------------------------------------------------------------------------
# Writing a file
# ---------------------------------------------------------------------------

def _font_carriable(entry: Mapping[str, Any]) -> bool:
    """A font file travels only when its licence flags let it be installed
    on another computer: no usage restriction and outlines allowed."""
    fs_type = int(entry.get("fs_type") or 0)
    return (fs_type & 0x000F) == 0 and not fs_type & 0x0200


def export_bytes(world_dir: str, name: Any = None, note: Any = None, drawing: Any = None,
                 base: Optional[str] = None) -> Tuple[bytes, Dict[str, Any]]:
    """The world's style as a ``.cvxstyle`` file, and what it carries."""
    from . import author_fonts, symbol_packs
    style = current(world_dir, drawing)
    studio = dict(style["studio"])
    studio["fonts"] = dict(studio["fonts"])
    members: Dict[str, bytes] = {}
    packs: List[Dict[str, Any]] = []
    refs: Dict[str, str] = {}

    def pack_ref(named: Optional[str]) -> Optional[str]:
        if not named:
            return None
        pack_id = named.split(":", 1)[1]
        if pack_id in refs:
            return refs[pack_id]
        try:
            pack_name, entries = symbol_packs.carried(pack_id, base)
        except (OSError, ValueError):
            return None
        ref = f"p{len(packs) + 1}"
        refs[pack_id] = f"ref:{ref}"
        for record, raw in entries:
            members[f"symbol-packs/{ref}/{record['id']}.png"] = raw
        packs.append({"ref": ref, "name": pack_name, "symbols": [record for record, _raw in entries]})
        return refs[pack_id]

    symbol_drawing = style["symbol_drawing"]
    if symbol_drawing.startswith("pack:"):
        symbol_drawing = pack_ref(symbol_drawing) or ""
    studio["symbol_pack"] = pack_ref(studio["symbol_pack"])
    fonts: List[Dict[str, Any]] = []
    for layer, face in list(studio["fonts"].items()):
        if face in BUILT_IN_FACES:
            continue
        entry = author_fonts.get(face, base)
        if not entry:
            # A font this computer no longer has: the face falls back, as a
            # sheet that names it does.
            studio["fonts"][layer] = "serif"
            continue
        known = next((row for row in fonts if row["id"] == entry["id"]), None)
        if not known:
            ref = f"f{len(fonts) + 1}"
            path = author_fonts.font_path(entry["id"], base)
            file = None
            if _font_carriable(entry) and path:
                file = f"fonts/{ref}.{entry['format']}"
                with open(path, "rb") as handle:
                    members[file] = handle.read()
            known = {"id": entry["id"], "ref": ref, "name": entry["name"], "family": entry.get("family", ""),
                     "subfamily": entry.get("subfamily", ""), "file": file}
            fonts.append(known)
        studio["fonts"][layer] = f"ref:{known['ref']}"
    manifest = clean_manifest({
        "format": FORMAT, "version": VERSION,
        "name": _text(name, 60) or style["name"] or "My style", "note": note or "",
        "map_look": style["map_look"], "colour_ramps": style["colour_ramps"],
        "furniture_designs": style["furniture_designs"], "symbol_drawing": symbol_drawing,
        "studio": studio, "symbol_packs": packs,
        "fonts": [{key: value for key, value in row.items() if key != "id"} for row in fonts],
    })
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False))
        for member, raw in sorted(members.items()):
            archive.writestr(member, raw)
    summary = {"name": manifest["name"], "packs": [pack["name"] for pack in packs],
               "fonts_carried": [row["name"] for row in fonts if row["file"]],
               "fonts_named": [row["name"] for row in fonts if not row["file"]]}
    return out.getvalue(), summary


def download_name(name: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.")[:60] or "style"
    return f"{stem}{SUFFIX}"


# ---------------------------------------------------------------------------
# Reading a file
# ---------------------------------------------------------------------------

def _member_path(name: str) -> List[str]:
    parts = name.replace("\\", "/").split("/")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or any(part in ("..", "") for part in parts[:-1]) \
            or parts[-1] == "..":
        raise ValueError(Text("This style pack holds an unsafe path: {path}", path=repr(name[:80])))
    return parts


def read_pack(raw: bytes) -> Tuple[Dict[str, Any], Dict[str, List[Tuple[Dict[str, Any], bytes]]], Dict[str, bytes]]:
    """``(manifest, pictures by pack ref, font files by ref)`` from a file,
    read in memory and never extracted by name."""
    from .symbol_packs import MAX_FILE_BYTES as MAX_PICTURE_BYTES
    from .author_fonts import MAX_FONT_BYTES
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError(Text("A style pack can be at most {size} MiB", size=MAX_FILE_BYTES // (1024 * 1024)))
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except (zipfile.BadZipFile, OSError) as error:
        raise ValueError(Text("This file is not a CartoVox style pack")) from error
    with archive:
        members = archive.infolist()
        if len(members) > MAX_MEMBERS:
            raise ValueError(Text("A style pack can hold at most {count} files", count=MAX_MEMBERS))
        unpacked = 0
        found: Dict[str, zipfile.ZipInfo] = {}
        for info in members:
            _member_path(info.filename)
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError(Text("This style pack holds an unsafe path: {path}", path=repr(info.filename[:80])))
            if info.flag_bits & 0x1:
                raise ValueError(Text("Encrypted zips cannot be imported"))
            unpacked += info.file_size
            if info.file_size > 1024 * 1024 and info.file_size > MAX_RATIO * max(info.compress_size, 1):
                raise ValueError(Text("This style pack unpacks to far more than its size"))
            if not info.is_dir():
                found[info.filename] = info
        if unpacked > MAX_UNPACKED:
            raise ValueError(Text("This style pack unpacks to more than {size} MiB", size=MAX_UNPACKED // (1024 * 1024)))

        def take(name: str, limit: int) -> bytes:
            info = found.get(name)
            if info is None or info.file_size > limit:
                raise ValueError(Text("This style pack is missing {path}", path=name))
            with archive.open(info) as handle:
                data = handle.read(limit + 1)
            if len(data) > limit:
                raise ValueError(Text("This style pack is missing {path}", path=name))
            return data

        try:
            manifest = clean_manifest(json.loads(take(MANIFEST, MAX_MANIFEST_BYTES).decode("utf-8")))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(Text("This file is not a CartoVox style pack")) from error
        pictures = {}
        for pack in manifest["symbol_packs"]:
            pictures[pack["ref"]] = [(record, take(f"symbol-packs/{pack['ref']}/{record['id']}.png", MAX_PICTURE_BYTES))
                                     for record in pack["symbols"]]
        fonts = {font["ref"]: take(font["file"], MAX_FONT_BYTES) for font in manifest["fonts"] if font["file"]}
    return manifest, pictures, fonts


def source(body: Mapping[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, bytes], str]:
    """A request's style: a built-in ``preset`` or a ``file`` (base64)."""
    import base64
    import binascii
    if body.get("discover_entry"):
        from .discover_catalogue import entry, load
        row = entry(load(), body["discover_entry"])
        if row.get("kind") != "style" or "manifest" not in row["recipe"]:
            raise ValueError(Text("Unknown style preset"))
        return clean_manifest(row["recipe"]["manifest"]), {}, {}, f"discover:{row['id']}"
    if body.get("preset"):
        return preset(str(body["preset"])), {}, {}, f"preset:{body['preset']}"
    data = body.get("file")
    if not isinstance(data, str) or len(data) > MAX_FILE_BYTES * 4 // 3 + 8:
        raise ValueError(Text("Choose a built-in style or a {suffix} file", suffix=SUFFIX))
    try:
        raw = base64.b64decode(data.split(",", 1)[-1] if data.startswith("data:") else data, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ValueError(Text("The file's data is not valid base64")) from error
    manifest, pictures, fonts = read_pack(raw)
    return manifest, pictures, fonts, "file"


# ---------------------------------------------------------------------------
# What applying a style would change, and applying it
# ---------------------------------------------------------------------------

def _merged(kept: List[Dict[str, Any]], incoming: List[Dict[str, Any]], *, furniture: bool = False) -> Tuple[List[Dict[str, Any]], List[str], List[str]]:
    """``kept`` with ``incoming`` laid over it by name: (rows, added, replaced)."""
    def body(row: Mapping[str, Any]) -> Dict[str, Any]:
        return {key: value for key, value in row.items() if key != "id"}

    def identity(row: Mapping[str, Any]) -> tuple:
        return (row["kind"] if furniture else None, row["name"].casefold())

    by_name = {identity(row): index for index, row in enumerate(kept)}
    rows = [dict(row) for row in kept]
    added, replaced = [], []
    for row in incoming:
        key = identity(row)
        if key in by_name:
            index = by_name[key]
            if body(rows[index]) != body(row):
                replaced.append(row["name"])
            updated = body(row)
            if "id" in rows[index]:
                updated["id"] = rows[index]["id"]
            rows[index] = updated
        else:
            by_name[key] = len(rows)
            rows.append(body(row))
            added.append(row["name"])
    return rows, added, replaced


def _resolve(manifest: Mapping[str, Any], pictures, base: Optional[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """How the file's packs and fonts meet this computer's libraries:
    [{ref, name, status, id}] for each, status ``have``, ``add`` or ``missing``."""
    from . import author_fonts, symbol_packs
    packs = []
    for pack in manifest["symbol_packs"]:
        entries = pictures.get(pack["ref"], [])
        same = symbol_packs.find_same(symbol_packs.content_digest(entries), base) if entries else None
        packs.append({"ref": pack["ref"], "name": pack["name"], "count": len(pack["symbols"]),
                      "status": "have" if same else "add", "id": same})
    fonts = []
    local = author_fonts.listing(base)["fonts"]
    for font in manifest["fonts"]:
        match = next((row for row in local
                      if (font["family"] and row.get("family") == font["family"]
                          and row.get("subfamily", "") == font["subfamily"])
                      or row.get("name") == font["name"]), None)
        status = "have" if match else "add" if font["file"] else "missing"
        fonts.append({"ref": font["ref"], "name": font["name"], "status": status,
                      "id": match["id"] if match else None})
    return packs, fonts


def _drawing_label(value: str, base: Optional[str] = None) -> str:
    """A symbol drawing as the panel says it: a pack by its name."""
    if not value.startswith("pack:"):
        return value
    from .symbol_packs import load
    try:
        return f"pack:{load(value[5:], base)['name']}"
    except (OSError, ValueError, KeyError):
        return "pack:"


def changes(world_dir: str, manifest: Mapping[str, Any], drawing: Any = None,
            packs: Optional[List[Mapping[str, Any]]] = None, base: Optional[str] = None) -> List[Dict[str, Any]]:
    """What applying ``manifest`` to the world would change, part by part:
    each row a ``part``, what it is (``from``) and what it becomes (``to``),
    or for the lists which names are ``added`` and ``replaced``."""
    style = current(world_dir, drawing)
    rows: List[Dict[str, Any]] = []
    for key in ("map_style", "shallows"):
        before, after = style["map_look"][key], manifest["map_look"][key]
        if before != after:
            rows.append({"part": key, "from": before, "to": after})
    for part in ("colour_ramps", "furniture_designs"):
        _rows, added, replaced = _merged(style[part], manifest[part], furniture=part == "furniture_designs")
        if added or replaced:
            rows.append({"part": part, "added": added, "replaced": replaced})
    by_ref = {pack["ref"]: pack for pack in packs or []}
    now = style["symbol_drawing"]
    target = manifest["symbol_drawing"]
    if target.startswith("ref:"):
        pack = by_ref.get(target[4:]) or {}
        if not (pack.get("id") and now == f"pack:{pack['id']}"):
            rows.append({"part": "symbol_drawing", "from": _drawing_label(now, base),
                         "to": f"pack:{pack.get('name', '')}"})
    elif target != now:
        rows.append({"part": "symbol_drawing", "from": _drawing_label(now, base), "to": target})
    studio, kept = manifest["studio"], style["studio"]
    for key in ("art_direction", "stamp_style", "compass", "border", "cartouche"):
        if studio[key] and studio[key] != kept[key]:
            rows.append({"part": key, "from": kept[key] or "", "to": studio[key]})
    if studio["paper"] and studio["paper"] != kept["paper"]:
        rows.append({"part": "paper", "from": (kept["paper"] or {}).get("design", ""),
                     "to": studio["paper"]["design"]})
    if studio["symbol_pack"]:
        rows.append({"part": "symbol_pack", "from": "",
                     "to": (by_ref.get(studio["symbol_pack"][4:]) or {}).get("name", "")})
    fonts = {font["ref"]: font["name"] for font in manifest.get("fonts", [])}
    for layer, face in studio["fonts"].items():
        shown = fonts.get(face[4:], face) if face.startswith("ref:") else face
        if face != kept["fonts"].get(layer):
            rows.append({"part": f"font_{layer}", "from": kept["fonts"].get(layer, ""), "to": shown})
    return rows


def preview(world_dir: str, body: Mapping[str, Any], base: Optional[str] = None) -> Dict[str, Any]:
    """What applying a style would change, with nothing written."""
    manifest, pictures, _fonts, origin = source(body)
    packs, fonts = _resolve(manifest, pictures, base)
    return {"name": manifest["name"], "note": manifest["note"], "source": origin,
            "changes": changes(world_dir, manifest, body.get("drawing"), packs, base),
            "packs": packs, "fonts": fonts}


def _snapshot(world_dir: str, drawing: Any) -> Dict[str, Any]:
    from .manifest import read_json
    style = current(world_dir, drawing)
    state = read_json(os.path.join(world_dir, STATE_FILE), None)
    return {"schema_version": 1, "map_look": style["map_look"], "colour_ramps": style["colour_ramps"],
            "furniture_designs": style["furniture_designs"], "symbol_drawing": style["symbol_drawing"],
            "state": state if isinstance(state, Mapping) else None}


def apply(world_dir: str, body: Mapping[str, Any], base: Optional[str] = None) -> Dict[str, Any]:
    """Apply a style to the world: its packs and fonts joined to this
    computer's libraries first, the world's style kept for Undo, then the
    look, the ramps, the designs and the Render Studio choices written."""
    from . import author_fonts, colour_ramps, furniture_designs, symbol_packs
    from .manifest import atomic_write_json
    from .presentation import save_presentation
    manifest, pictures, font_files, origin = source(body)
    packs, fonts = _resolve(manifest, pictures, base)
    drawing_now = body.get("drawing")
    rows = changes(world_dir, manifest, drawing_now, packs, base)
    style = current(world_dir, drawing_now)
    ramps, _added, _replaced = _merged(style["colour_ramps"], manifest["colour_ramps"])
    designs, _added, _replaced = _merged(style["furniture_designs"], manifest["furniture_designs"], furniture=True)
    # Checked whole before anything is written, so a style that would
    # overfill the world's shelves changes nothing.
    colour_ramps.clean_ramps(ramps)
    furniture_designs.clean_designs(designs)
    pack_ids: Dict[str, str] = {}
    for pack in packs:
        if pack["status"] == "add":
            summary = symbol_packs.restore(pack["name"], pictures[pack["ref"]], base)
            pack["id"], pack["status"] = summary["id"], "added"
        pack_ids[pack["ref"]] = pack["id"]
    font_ids: Dict[str, Optional[str]] = {}
    for font in fonts:
        if font["status"] == "add":
            spec = next(row for row in manifest["fonts"] if row["ref"] == font["ref"])
            added = author_fonts.import_bytes(font_files[font["ref"]], os.path.basename(spec["file"]),
                                              name=spec["name"], base=base)
            font["id"], font["status"] = added["font"]["id"], "added"
        font_ids[font["ref"]] = font["id"]

    def local_pack(named: Optional[str]) -> Optional[str]:
        return f"pack:{pack_ids[named[4:]]}" if named and named.startswith("ref:") and pack_ids.get(named[4:]) else None

    studio = dict(manifest["studio"])
    studio["symbol_pack"] = local_pack(studio["symbol_pack"])
    studio["fonts"] = {layer: (author_fonts.spec_for(font_ids[face[4:]]) if font_ids.get(face[4:]) else "serif")
                       if face.startswith("ref:") else face
                       for layer, face in studio["fonts"].items()}
    drawing = manifest["symbol_drawing"]
    if drawing.startswith("ref:"):
        drawing = local_pack(drawing) or ""
    atomic_write_json(os.path.join(world_dir, UNDO_FILE), _snapshot(world_dir, drawing_now))
    save_presentation(world_dir, dict(manifest["map_look"]))
    colour_ramps.save(world_dir, ramps)
    furniture_designs.save(world_dir, designs)
    _save_state(world_dir, {"name": manifest["name"], "source": origin, "symbol_drawing": drawing,
                            "studio": clean_studio(studio, local=True)})
    return {**read(world_dir), "applied": manifest["name"], "changes": rows, "packs": packs,
            "fonts": fonts, "map_look": manifest["map_look"], "symbol_drawing": drawing}


def undo(world_dir: str) -> Dict[str, Any]:
    """Put back the style the world had before the last style was applied."""
    from . import colour_ramps, furniture_designs
    from .manifest import read_json
    from .presentation import save_presentation
    path = os.path.join(world_dir, UNDO_FILE)
    kept = read_json(path, None)
    if not isinstance(kept, Mapping):
        raise ValueError(Text("There is no style to put back"))
    look = clean_map_look(kept.get("map_look"))
    save_presentation(world_dir, look)
    colour_ramps.save(world_dir, kept.get("colour_ramps") or [])
    furniture_designs.save(world_dir, kept.get("furniture_designs") or [])
    state = kept.get("state")
    _save_state(world_dir, dict(state) if isinstance(state, Mapping) else None)
    os.remove(path)
    try:
        drawing = clean_drawing(kept.get("symbol_drawing"), local=True)
    except ValueError:
        drawing = ""
    return {**read(world_dir), "map_look": look, "symbol_drawing": drawing}
