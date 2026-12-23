"""A campaign's atlas for its players: the bound plates, drawn again with only
what the party knows.

The bound atlas (world/pdf_atlas.py) prints the author's plates, and the
plates letter everything: every capital and town, every place of power with
its own name, tinted and stamped where its magic lies, and the ley lines that
join them. A game master cannot hand that to a table. A player atlas is the
same binding of the same sheets, each drawn again from the saved fields by
the rules the campaign's player view already applies (the player handout and
the player vault read the same rules):

* a settlement is on a plate when the campaign shows its category (capitals,
  settlements, ports) and the fog, if on, has lifted where it stands;
* a place of power only once the campaign has revealed it: until then it has
  no name, no tint, no stamps, no key row and no ley line;
* roads, sea lanes and the forts that hold passes only when their categories
  are shown;
* with the campaign's fog on, the map is veiled where the party has not been;
* the title page carries the campaign's player title and player summary, not
  the author's thesis, and a plate named for something hidden is renamed;
* the gazetteer at the back indexes only what these plates letter where the
  party can read it (`player_places`).

A region world's players get the sheets of its region instead, by the same
rules (world/region_book.py).

Author landmarks, hotspots and hand-written labels are never drawn on plates,
so there is nothing of theirs to take out. What stays is public geography:
coasts, seas, ranges, rivers, lakes, continents and realms.

Hidden settlements are moved off every sheet rather than out of their lists:
a realm's number is its capital's, so dropping a capital from the list would
renumber and rename every realm after it.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Mapping, Optional, Set, Tuple

import numpy as np

from . import campaign_fog
from .lore_map import build_lore_overlay
from .player_handout import _campaign, campaign_features, visible
from .windows_safe import remove_tree, replace_file
from .ui_text import Joined, Text

#: Lore overlay categories a settlement can be shown under.
SETTLEMENT_CATEGORIES = ("capitals", "settlements", "ports")
#: Where a hidden settlement is put: outside every plate window.
OFF_THE_MAP = -1_000_000
#: The fog's colour on paper: the atlas's own parchment, nearly opaque.
VEIL = np.array((238, 228, 202), dtype=np.float32)
VEIL_OPACITY = 0.94
#: The fog is read on a lat/lon raster this size, then laid over each plate.
FOG_RASTER = (360, 180)
#: A settlement in the overlay is the same place as one in the atlas source
#: when they share a name and lie within this many degrees.
SAME_PLACE_DEG = 1.0
FOLDER = "player-atlas"


def _near(lat_a: float, lon_a: float, lat_b: float, lon_b: float,
          tolerance: float = SAME_PLACE_DEG) -> bool:
    d_lon = abs((lon_a - lon_b + 180.0) % 360.0 - 180.0)
    return abs(lat_a - lat_b) <= tolerance and d_lon <= tolerance


def shown_features(world_dir: str, campaign: Mapping[str, Any]) -> Tuple[List[Dict[str, Any]], float]:
    """The overlay places the party can see, and the planet's radius."""
    overlay = build_lore_overlay(world_dir)
    radius_km = float((overlay.get("planet") or {}).get("radius_km") or 6371.0)
    fog = campaign.get("fog")
    rows = [feature for feature in campaign_features(overlay, campaign)
            if visible(feature, campaign)
            and campaign_fog.visible(fog, float(feature["lon"]), float(feature["lat"]), radius_km)]
    return rows, radius_km


def _cell_lat_lon(grid: Any) -> Tuple[np.ndarray, np.ndarray]:
    lat = 90.0 - (np.arange(grid.h) + 0.5) * 180.0 / grid.h
    lon = -180.0 + (np.arange(grid.w) + 0.5) * 360.0 / grid.w
    return np.meshgrid(lat, lon, indexing="ij")


def _clear_regions(fantasy: Any, grid: Any, hidden: Set[int]) -> Tuple[np.ndarray, np.ndarray]:
    """The magic map without the hidden places' ground.

    The saved map holds a kind per cell, not a place, so a cell is given to
    the nearest place of its kind; the hidden ones' cells go back to plain
    ground, with no tint and no stamps.
    """
    id_map = np.array(fantasy.id_map, copy=True)
    intensity = np.array(fantasy.intensity, copy=True)
    regions = list(fantasy.regions)
    if not hidden:
        return id_map, intensity
    lat, lon = _cell_lat_lon(grid)
    lat_r, lon_r = np.radians(lat), np.radians(lon)
    from .planar_grid import sheet_of
    # A flat world's cells go to the nearest place straight across its sheet.
    sheet = sheet_of(grid)
    for fid in sorted({int(regions[i].get("fantasy_id") or 0) for i in hidden} - {0}):
        members = [i for i, row in enumerate(regions) if int(row.get("fantasy_id") or 0) == fid]
        cells = id_map == fid
        if not cells.any():
            continue
        distances = []
        for i in members:
            if sheet is not None:
                distances.append(sheet.km(lat[cells], lon[cells], float(regions[i]["lat"]),
                                          float(regions[i]["lon"])))
                continue
            a, b = math.radians(float(regions[i]["lat"])), math.radians(float(regions[i]["lon"]))
            cosine = (np.sin(lat_r[cells]) * math.sin(a)
                      + np.cos(lat_r[cells]) * math.cos(a) * np.cos(lon_r[cells] - b))
            distances.append(np.arccos(np.clip(cosine, -1.0, 1.0)))
        owner = np.asarray(members)[np.argmin(np.stack(distances), axis=0)]
        gone = np.isin(owner, sorted(hidden))
        where = np.flatnonzero(cells.ravel())[gone]
        id_map.ravel()[where] = 0
        intensity.ravel()[where] = 0.0
    return id_map, intensity


def player_inputs(inputs: Mapping[str, Any], campaign: Mapping[str, Any],
                  shown: List[Mapping[str, Any]]) -> Tuple[Dict[str, Any], Set[str]]:
    """The atlas inputs with only what the party knows, and the names left out."""
    names = copy.deepcopy(dict(inputs.get("names") or {}))
    cities = dict(names.get("cities") or {})
    powers = dict(names.get("powers") or {})
    hidden_names: Set[str] = set()
    shown_ids = {str(row["id"]) for row in shown}
    towns = [row for row in shown if row.get("category") in SETTLEMENT_CATEGORIES]

    civ = inputs["civilization"]
    kept_civ = {}
    for prefix, attribute in (("C", "cradles"), ("s", "secondary"), ("t", "towns")):
        rows = []
        for index, record in enumerate(getattr(civ, attribute, []) or [], 1):
            key = f"{prefix}{index}"
            name = str(cities.get(key) or record.get("name") or "")
            lat, lon = float(record.get("lat", 0.0)), float(record.get("lon", 0.0))
            is_shown = any(
                (prefix != "t" and str(row["id"]) == key)
                or (name and str(row.get("name")) == name and _near(float(row["lat"]), float(row["lon"]), lat, lon))
                for row in towns)
            if is_shown:
                rows.append(record)
                continue
            rows.append({**record, "row": OFF_THE_MAP, "col": OFF_THE_MAP,
                         "site_row": OFF_THE_MAP, "site_col": OFF_THE_MAP})
            cities.pop(key, None)
            if name:
                hidden_names.add(name)
        kept_civ[attribute] = rows
    civilization = SimpleNamespace(**{**vars(civ), **kept_civ})

    fantasy = inputs["fantasy"]
    regions = list(getattr(fantasy, "regions", []) or [])
    hidden_regions: Set[int] = set()
    revealed = [row for row in shown if row.get("category") == "wonders"]
    for index, region in enumerate(regions):
        number = index + 1
        secret = powers.get(f"P{number}")
        is_shown = any(str(row["id"]) in (f"P{number}", f"power_{number}")
                       or (secret and str(row.get("name")) == secret) for row in revealed)
        if not is_shown:
            hidden_regions.add(index)
            powers.pop(f"P{number}", None)
            if secret:
                hidden_names.add(str(secret))
    id_map, intensity = _clear_regions(fantasy, inputs["grid"], hidden_regions)
    kept_regions = [dict(row) if i not in hidden_regions else
                    # Nameless and of no kind: no label, no key row.
                    {**row, "name": "", "fantasy_id": 0}
                    for i, row in enumerate(regions)]
    centres = [(float(row["lat"]), float(row["lon"])) for i, row in enumerate(regions)
               if i not in hidden_regions]

    def joins_known(line) -> bool:
        if not line:
            return False
        ends = (line[0], line[-1])
        return all(any(_near(float(lat), float(lon), a, b, 1.5) for a, b in centres)
                   for lat, lon in ends)

    fantasy_out = SimpleNamespace(**{**vars(fantasy), "id_map": id_map, "intensity": intensity,
                                     "regions": kept_regions,
                                     "leylines": [line for line in getattr(fantasy, "leylines", []) or []
                                                  if joins_known(line)]})

    categories = set(campaign.get("visible_lore_categories") or [])
    settle = inputs["settlement"]
    changes: Dict[str, Any] = {}
    if "roads" not in categories:
        changes.update(roads=[], road_class=[], road_ends=[], road_drawn=[], road_names=[],
                       road_kind=[])
    if "railways" not in categories:
        changes.update(railways=[], railway_class=[], railway_ends=[], railway_drawn=[],
                       railway_names=[])
    if "river_services" not in categories:
        changes.update(river_services=[], river_service_class=[], river_service_ends=[],
                       river_service_drawn=[], river_service_names=[],
                       river_service_reaches=[], river_service_direction=[])
    if "sea_lanes" not in categories:
        changes.update(sea_lanes=[], sea_lane_ends=[], sea_lane_roles=[], sea_lane_drawn=[],
                       sea_lane_names=[])
    if "walls" not in categories:
        changes.update(walls=[], wall_points=[], wall_class=[], wall_drawn=[], wall_names=[])
    if "passes" not in categories:
        changes.update(forts=[])
    settlement = SimpleNamespace(**{**vars(settle), **changes})

    names["cities"] = cities
    names["powers"] = powers
    out = dict(inputs)
    out.update(names=names, civilization=civilization, fantasy=fantasy_out, settlement=settlement)
    # What else the atlas letters is public geography; a hidden name that is
    # also one of those (a realm called for its capital) is not a secret.
    public = _public_names(names)
    return out, {name for name in hidden_names if len(name) >= 3 and name not in public}


def _public_names(names: Mapping[str, Any]) -> Set[str]:
    public: Set[str] = set()
    for key in ("realms", "continents", "ranges", "rivers", "rivers_far"):
        public.update(str(value) for value in (names.get(key) or {}).values() if value)
    for key in ("ocean_sites", "water_sites", "lake_sites"):
        public.update(str(row.get("name")) for row in names.get(key) or [] if isinstance(row, Mapping) and row.get("name"))
    if names.get("world"):
        public.add(str(names["world"]))
    return public


#: Gazetteer kinds a player plate letters whatever the campaign's rules: the
#: public geography above. Deserts and natural regions are left out because
#: no plate letters them, so nothing on a player's page would answer them.
PUBLIC_GAZETTEER_KINDS = ("realms", "continents", "oceans", "waters", "lakes",
                          "rivers", "ranges")
_POWER_ID = re.compile(r"^(?:P|power_)(\d+)$")


def player_places(world_dir: str, campaign: Mapping[str, Any],
                  shown: List[Mapping[str, Any]], radius_km: float) -> List[Dict[str, Any]]:
    """The gazetteer of a player atlas: only what the players' plates letter.

    The same rules the plates are drawn by (`player_inputs`): a settlement
    when the party is shown it, matched as the plates match it, so a hidden
    town is in neither; a place of power once revealed; public geography
    wherever the fog has lifted at its point, since under the veil its name
    is printed but cannot be read. ``shown`` is already fogged.
    """
    from .pdf_atlas import gazetteer_places

    fog = campaign.get("fog")
    towns = [row for row in shown if row.get("category") in SETTLEMENT_CATEGORIES]
    revealed = {int(match.group(1)) for row in shown if row.get("category") == "wonders"
                for match in [_POWER_ID.match(str(row.get("id") or ""))] if match}
    places = []
    for place in gazetteer_places(world_dir):
        source = place["source"]
        fid = str(place.get("id") or "").split(":", 1)[-1]
        if source == "cities":
            keep = any((not fid.startswith("t") and str(row["id"]) == fid)
                       or (str(row.get("name")) == place["name"]
                           and _near(float(row["lat"]), float(row["lon"]), place["lat"], place["lon"]))
                       for row in towns)
        elif source == "powers":
            match = _POWER_ID.match(fid)
            keep = bool(match) and int(match.group(1)) in revealed
        elif source in PUBLIC_GAZETTEER_KINDS:
            keep = campaign_fog.visible(fog, place["lon"], place["lat"], radius_km)
        else:
            keep = False
        if keep:
            places.append(place)
    return places


def player_plate_regions(world_dir: str, record: Mapping[str, Any]) -> Dict[str, Any]:
    """Each drawn player plate's window: its author plate's, found by source.

    A player plate is renamed when its title names something hidden, so it
    is found by the author plate it was drawn from. The fingerprint holds
    the author's ``atlas_plates``, so a current record's windows are the
    saved ones.
    """
    from .manifest import read_json
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    saved = {str(row.get("file")): row.get("region")
             for row in summary.get("atlas_plates") or [] if isinstance(row, Mapping)}
    return {str(row["file"]): saved.get(str(row.get("source")))
            for row in record.get("plates") or [] if row.get("file")}


def player_legend(world_dir: str, campaign: Mapping[str, Any], record: Mapping[str, Any],
                  shown: List[Mapping[str, Any]]) -> Dict[str, Any]:
    """What the players' legend measures: the saved fields under the same rules.

    The fields are filtered exactly as the plates were drawn from them
    (`player_inputs`), so a place of power the party has not found has no
    row, and a road or sea lane is keyed only when its category is shown.
    Each plate keeps its author plate's drawing language, and a fogged copy
    keys the veil.
    """
    from .atlas_legend import legend_inputs
    from .manifest import read_json

    inputs = legend_inputs(world_dir)
    filtered = player_inputs(inputs, campaign, shown)[0] if inputs is not None else None
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    modes = {str(row.get("file")): str(row.get("mode") or row.get("kind") or "")
             for row in summary.get("atlas_plates") or [] if isinstance(row, Mapping)}
    return {"inputs": filtered, "player": True, "fogged": bool(record.get("fogged")),
            "modes": {str(row["file"]): modes.get(str(row.get("source"))) or str(row.get("kind") or "")
                      for row in record.get("plates") or [] if row.get("file")}}


def fog_raster(campaign: Mapping[str, Any], radius_km: float) -> Optional[np.ndarray]:
    """Where the party can see, 1.0, on a whole-world lat/lon raster; None with fog off."""
    fog = campaign_fog.clean(campaign.get("fog") or campaign_fog.empty())
    if not fog.get("enabled"):
        return None
    width, height = FOG_RASTER
    lats = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    lons = -180.0 + (np.arange(width) + 0.5) * 360.0 / width
    return np.array([[1.0 if campaign_fog.visible(fog, float(lon), float(lat), radius_km) else 0.0
                      for lon in lons] for lat in lats], dtype=np.float32)


def fog_veil(mask: np.ndarray) -> Callable:
    """The renderer's veil hook laying ``mask`` over a plate's window."""
    from PIL import Image, ImageFilter

    def veil(img, window, grid):
        r0, r1, c0, c1 = window
        height, width = mask.shape
        box = (c0 / grid.w * width, r0 / grid.h * height, c1 / grid.w * width, r1 / grid.h * height)
        # A sheet across the date line runs on past the raster's east edge,
        # so the fog is read from the raster laid twice side by side.
        whole = mask if c1 <= grid.w else np.concatenate((mask, mask), axis=1)
        seen = Image.fromarray((whole * 255).astype(np.uint8), "L").resize(
            img.size, Image.Resampling.BILINEAR, box=box)
        seen = seen.filter(ImageFilter.GaussianBlur(float(max(1.0, img.width / 400))))
        clear = np.asarray(seen, dtype=np.float32)[..., None] / 255.0
        art = np.asarray(img.convert("RGB"), dtype=np.float32)
        fogged = art * (1 - VEIL_OPACITY) + VEIL * VEIL_OPACITY
        return Image.fromarray(np.clip(art * clear + fogged * (1 - clear), 0, 255).astype(np.uint8))

    return veil


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "plate"


def plate_title(plate: Mapping[str, Any], number: int, hidden: Set[str], world: str) -> str:
    """A plate's title, unless it names something hidden."""
    title = str(plate.get("title") or "")
    if title and not any(name in title for name in hidden):
        return title
    if plate.get("kind") == "world":
        return world
    return f"{'Continent' if plate.get('kind') == 'continent' else 'Region'} {number}"


def fingerprint(campaign: Mapping[str, Any], summary: Mapping[str, Any], manifest: Mapping[str, Any]) -> str:
    """What decides a player plate: the campaign's player rules and the world's plates."""
    rules = {key: campaign.get(key) for key in (
        "visible_lore_categories", "revealed_feature_ids", "fog", "player_title")}
    source = {"plates": summary.get("atlas_plates"), "names": summary.get("names"),
              "revision": manifest.get("active_revision"), "rules": rules, "version": 1}
    return hashlib.sha256(json.dumps(source, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


class NotDrawn(LookupError):
    """The campaign's player plates are not drawn, or no longer current."""


def _paths(world_dir: str, campaign_id: str) -> Tuple[str, str, str]:
    root = os.path.join(world_dir, "exports", FOLDER, str(campaign_id))
    return root, os.path.join(root, "plates"), os.path.join(root, "plates.json")


def current_record(world_dir: str, campaign: Mapping[str, Any]) -> Dict[str, Any]:
    """The last drawing of this campaign's plates, with whether it still holds.

    ``state`` is ``complete`` (every plate drawn), ``partial`` (some deferred
    for want of memory), ``stopped``, ``stale`` (the rules or the world's
    plates changed since) or ``none``.
    """
    from .manifest import read_json
    from .region_book import player_book
    _root, plates_dir, record_path = _paths(world_dir, campaign["id"])
    book = player_book(world_dir, campaign, plates_dir)
    if book is not None:
        # A region world's players get their region's own sheets.
        stamp = book.stamp
    else:
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}
        stamp = fingerprint(campaign, summary, manifest)
    record = read_json(record_path, {}) or {}
    if not record:
        state = "none"
    elif record.get("fingerprint") != stamp:
        state = "stale"
    elif not all(os.path.isfile(os.path.join(plates_dir, row["file"])) for row in record.get("plates") or []):
        state = "stale"
    else:
        state = str(record.get("state") or "stopped")
    return {**record, "state": state, "fingerprint": stamp, "plates_dir": plates_dir}


def _render_region(world_dir: str, campaign: Mapping[str, Any], before: Mapping[str, Any],
                   progress, stop, log) -> Optional[Dict[str, Any]]:
    """Draw a region world's players' sheets (world/region_book.py), the
    ones already drawn under the same rules kept; None for other worlds."""
    from .manifest import atomic_write_json
    from .region_book import Stopped, player_book
    _root, plates_dir, record_path = _paths(world_dir, campaign["id"])
    book = player_book(world_dir, campaign, plates_dir)
    if book is None:
        return None
    if before["state"] == "complete":
        return {**before, "reused": True, "stopped": False}
    if before["state"] in ("none", "stale") and os.path.isdir(plates_dir):
        remove_tree(plates_dir)
    os.makedirs(plates_dir, exist_ok=True)
    rows = book.sheets()

    def save(state: str) -> Dict[str, Any]:
        record = {"fingerprint": book.stamp, "campaign": campaign["id"], "deferred": [], "state": state,
                  "fogged": book.fog is not None, "hidden_count": 0, "region": True,
                  "plates": [{key: row[key] for key in ("file", "title", "kind")} | {"source": row["id"]}
                             for row in rows if os.path.isfile(row["path"])]}
        atomic_write_json(record_path, record)
        return record

    def done(row) -> None:
        save("stopped")
        if log:
            log(f"player sheet {row['title']} drawn")
    save("stopped")
    try:
        book.draw(progress=progress or (lambda *_a: None), stop=stop or (lambda: False), done=done)
    except Stopped:
        return {**save("stopped"), "plates_dir": plates_dir, "reused": False, "stopped": True}
    record = save("complete")
    if progress:
        progress(1.0, Text("The players' plates are drawn"))
    return {**record, "plates_dir": plates_dir, "reused": False, "stopped": False}


def render_plates(world_dir: str, campaign_id: Optional[str] = None, *,
                  progress: Optional[Callable[[float, str], None]] = None,
                  stop: Optional[Callable[[], bool]] = None,
                  log: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Draw the player plates into the world's exports, reusing what still holds.

    Plates are drawn as the author's are: each planned against the memory
    allowance (world/performance.py), a plate that runs out of memory
    deferred rather than failing the rest, and a stop honoured between
    plates. What is drawn is recorded after every plate, so a stopped or
    partial run carries on where it left off; a plate deferred once is tried
    again at Draft size.
    """
    from . import atlas, deferred_atlas, performance
    from .manifest import atomic_write_json
    from .plate_memory import out_of_memory_note

    campaign = _campaign(world_dir, campaign_id)
    before = current_record(world_dir, campaign)
    region = _render_region(world_dir, campaign, before, progress, stop, log)
    if region is not None:
        return region
    stamp, plates_dir = before["fingerprint"], before["plates_dir"]
    _root, _dir, record_path = _paths(world_dir, campaign["id"])
    keep = before["state"] in ("complete", "partial", "stopped")
    if before["state"] == "complete":
        return {**before, "reused": True, "stopped": False}
    # A plate that ran out of memory at full size is tried again smaller.
    retry_small = keep and bool(before.get("deferred"))
    inputs = deferred_atlas._saved_atlas_inputs(world_dir, "draft" if retry_small else "")
    summary = inputs["summary"]
    authored = list(deferred_atlas._authored_completed_plates(list(summary.get("atlas_plates") or [])))
    if not authored:
        raise FileNotFoundError("This world has no atlas plates to draw a player copy of. "
                                "Draw the atlas first.")
    authored.sort(key=lambda row: str(row.get("file") or ""))
    shown, radius_km = shown_features(world_dir, campaign)
    filtered, hidden = player_inputs(inputs, campaign, shown)
    world = str(campaign.get("player_title") or "The known world")
    drawn = [row for row in before.get("plates") or []] if keep else []
    if not keep:
        if os.path.isdir(plates_dir):
            remove_tree(plates_dir)
    os.makedirs(plates_dir, exist_ok=True)
    done = {row["source"] for row in drawn if row.get("source")}
    mask = fog_raster(campaign, radius_km)
    veil = fog_veil(mask) if mask is not None else None
    cfg = inputs["cfg"]
    budget = performance.plate_budget(cfg)
    deferred: List[Dict[str, Any]] = []
    stopped = False
    total = len(authored)

    def save(state: str) -> Dict[str, Any]:
        record = {"fingerprint": stamp, "campaign": campaign["id"], "plates": drawn,
                  "deferred": deferred, "fogged": mask is not None, "state": state,
                  "hidden_count": len(hidden)}
        atomic_write_json(record_path, record)
        return record

    for index, plate in enumerate(authored):
        source = str(plate.get("file") or index)
        if source in done:
            continue
        if stop and stop():
            stopped = True
            break
        title = plate_title(plate, index, hidden, world)
        order = str(plate.get("file") or "00").split("-", 1)[0]
        filename = f"{order}-{_slug(title)}.png"
        heading = Text("Drawing the players' plate {number} of {total}", number=index + 1, total=total)

        def plate_progress(fraction, stage, index=index, heading=heading):
            if progress:
                progress((index + float(fraction)) / total, Joined((heading, stage), " — "))

        if progress:
            progress(index / total, heading)
        path = os.path.join(plates_dir, filename)
        width = (deferred_atlas.saved_plate_width(world_dir, plate)
                 or int(plate.get("width_px") or cfg.plate_width_region))
        if retry_small:
            cap = {"world": cfg.plate_width_world, "continent": cfg.plate_width_continent,
                   "region": cfg.plate_width_region}.get(str(plate.get("kind")))
            width = min(width, int(cap)) if cap else width
        try:
            atlas.render_atlas(
                filtered["grid"], cfg, filtered["elevation"], filtered["land"],
                filtered["hydrology"], filtered["biome_id"], filtered["canopy"], path,
                civ=filtered["civilization"], fantasy=filtered["fantasy"],
                settle=filtered["settlement"], tec=filtered["tectonics"], names=filtered["names"],
                region=tuple(plate.get("region") or (-90, 90, -180, 180)),
                width_px=width,
                title=title, mode=plate.get("mode"), seed=cfg.seed, label_mode="full",
                source_grid_limit=False,
                veil=veil, progress=plate_progress, budget_bytes=budget)
        except MemoryError as exc:
            # One plate, not the rest: it is left out of the book this time
            # and drawn again at Draft size next time.
            note = out_of_memory_note(exc)
            deferred.append({"source": source, "title": title, "note": note})
            if log:
                log(f"player plate {index + 1} deferred — {note}")
            if os.path.exists(path):
                os.unlink(path)
            continue
        finally:
            # The audit names every label offered, placed or not; it is the
            # author's diagnostic and does not travel with a player copy.
            atlas.PLATE_AUDITS.pop(str(path), None)
        drawn.append({"file": filename, "title": title, "kind": plate.get("kind"), "source": source})
        save("stopped")
        if log:
            log(f"player plate {index + 1} of {total} drawn")
    state = "stopped" if stopped else ("partial" if deferred else "complete")
    record = save(state)
    if progress and not stopped:
        progress(1.0, Text("The players' plates are drawn"))
    return {**record, "plates_dir": plates_dir, "reused": False, "stopped": stopped}


def export(world_dir: str, campaign_id: Optional[str] = None, *, page: str = "a4",
           edges: str = "margins", allow_partial: bool = False) -> Dict[str, Any]:
    """Bind the campaign's drawn player plates into the world's exports folder.

    Binding is quick; drawing is not, so this never draws. Plates that are
    not drawn or no longer current raise ``NotDrawn``: the player atlas job
    (``job_runners.run_player_atlas``) draws them first. A book missing
    plates deferred for memory is bound only when asked for by name.
    """
    import tempfile
    from .pdf_atlas import atlas_file_suffix, build_pdf_atlas

    campaign = _campaign(world_dir, campaign_id)
    record = current_record(world_dir, campaign)
    wanted = ("complete", "partial") if allow_partial else ("complete",)
    deferred = list(record.get("deferred") or [])
    if record["state"] == "partial" and not record.get("plates") and deferred:
        # Every plate was set aside for memory: say so, not "not drawn".
        count = len(deferred)
        note = str(deferred[0].get("note") or "not enough memory for this plate")
        raise NotDrawn(
            f"None of the {count} player plate{'s' if count != 1 else ''} fitted in memory, "
            f"so there is no book to bind yet ({note}). Draw the player atlas again to try "
            "them at Draft size, or close other programs to free memory first.")
    if record["state"] not in wanted or not record.get("plates"):
        raise NotDrawn("The player atlas is not drawn for this campaign yet, or its plates "
                       "are out of date. Draw it first.")
    facts = {"name": str(campaign.get("player_title") or "The known world"),
             "thesis": str(campaign.get("player_summary") or "").strip()}
    from .region_book import player_book
    book = player_book(world_dir, campaign, record["plates_dir"])
    if book is not None:
        # What the title page says of a region is its own, as its sheets are.
        facts.update({**book.facts(), "name": book.title})
        options = {"book": book}
    else:
        # The gazetteer is read again from the campaign's rules at binding
        # time, as the plates were at drawing: the record is current only when
        # those rules have not changed since.
        shown, radius_km = shown_features(world_dir, campaign)
        options = {"plates_dir": record["plates_dir"],
                   "places": player_places(world_dir, campaign, shown, radius_km),
                   "plate_regions": player_plate_regions(world_dir, record),
                   "legend": player_legend(world_dir, campaign, record, shown)}
    directory = os.path.join(world_dir, "exports")
    target = os.path.join(directory, f"player-atlas-{campaign['id']}-{page}{atlas_file_suffix(True, edges)}.pdf")
    handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    os.close(handle)
    try:
        result = build_pdf_atlas(world_dir, temporary, page=page, edges=edges,
                                 facts=facts, **options)
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    result.update(path=target, campaign=campaign["id"], fogged=record.get("fogged"),
                  deferred=list(record.get("deferred") or []), state=record["state"])
    return result
