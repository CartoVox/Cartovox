"""Linked copies of saved library structures (C-19).

Placing a structure from the shared library can keep a link: a record in the
map's ``appearance.structure_links`` naming the library entry, the version it
was placed from (the entry's content digest) and, for each placed part, where
that part sits in the structure. The parts themselves are ordinary map
objects, so every sheet, SVG export, scene shadow and tabletop export draws a
linked copy exactly as it draws anything else, and a copy whose library entry
has been removed goes on drawing its last version with nothing to resolve.

A link is resolved when it is placed and when it is updated, here and in
``web/render-structure-links.js`` with the same arithmetic (the two are held
together by ``tests/test_structure_links.py``). Resolving lays the structure's
parts down at the copy's pose: where its centre is on the sheet, how far it
is turned, how large it is, and a tint mixed into its colours. The pose is
not stored; it is read back from the parts, so moving, turning or resizing a
copy with the ordinary editing tools is what the next update keeps. A part
recoloured by hand keeps its colour through updates too: its colour no longer
matches the structure's colour under the copy's tint, and that is the test.
Anything else changed on one part is replaced by the saved structure's part.
"""
from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional
import uuid

from .map_objects import IDENTIFIER, HEX_COLOR, MAX_OBJECTS

MAX_LINKS = 200
LINK_KEYS = {"id", "structure", "digest", "name", "group", "tint", "tint_strength", "members"}
MEMBER_KEYS = {"id", "source", "x", "y", "size", "angle", "fill", "stroke"}
STRUCTURE_ID = re.compile(r"structure_[0-9a-f]{32}")
DIGEST = re.compile(r"[0-9a-f]{64}")
#: A part's place in its structure, in the structure's canvas units from its
#: centre: a structure canvas is 1,000 units wide and at most 2,000 tall.
ANCHOR_LIMIT = 2000
MIN_SCALE, MAX_SCALE = .1, 4


def _number(value, low, high, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not low <= value <= high:
        raise ValueError(f"linked copy {label} must be a number from {low} to {high}")
    return float(value)


def _text(value, limit, label):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError(f"linked copy {label} needs printable text up to {limit} characters")
    return value.strip()


def clean(value, objects) -> List[Dict[str, Any]]:
    """The map's linked copies, checked against its objects.

    Every part a link names must be on the map and belong to no other link;
    the editor lets go of parts the author deletes before it saves.
    """
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_LINKS:
        raise ValueError(f"a map holds at most {MAX_LINKS} linked structure copies")
    present = {item["id"] for item in objects}
    seen, claimed, result = set(), set(), []
    for raw in value:
        if not isinstance(raw, dict) or set(raw) != LINK_KEYS:
            raise ValueError("invalid linked structure copy")
        item = dict(raw)
        for key in ("id", "group"):
            if not isinstance(item[key], str) or not IDENTIFIER.fullmatch(item[key]):
                raise ValueError(f"invalid linked copy {key}")
        if item["id"] in seen:
            raise ValueError("duplicate linked copy ID")
        seen.add(item["id"])
        if not isinstance(item["structure"], str) or not STRUCTURE_ID.fullmatch(item["structure"]):
            raise ValueError("a linked copy names an invalid library structure")
        if not isinstance(item["digest"], str) or not DIGEST.fullmatch(item["digest"]):
            raise ValueError("a linked copy names an invalid structure version")
        item["name"] = _text(item["name"], 80, "name")
        if item["tint"] != "" and (not isinstance(item["tint"], str) or not HEX_COLOR.fullmatch(item["tint"])):
            raise ValueError("a linked copy tint is a six-digit colour")
        item["tint"] = item["tint"].lower()
        item["tint_strength"] = _number(item["tint_strength"], 0, 1, "tint strength")
        members = item["members"]
        if not isinstance(members, list) or not 1 <= len(members) <= MAX_OBJECTS:
            raise ValueError("a linked copy needs its parts")
        item["members"], sources = [], set()
        for part in members:
            if not isinstance(part, dict) or set(part) != MEMBER_KEYS:
                raise ValueError("invalid linked copy part")
            for key in ("id", "source"):
                if not isinstance(part[key], str) or not IDENTIFIER.fullmatch(part[key]):
                    raise ValueError(f"invalid linked copy part {key}")
            if part["id"] not in present:
                raise ValueError("a linked copy names a part that is not on the map")
            if part["id"] in claimed or part["source"] in sources:
                raise ValueError("a map object can belong to one linked copy part")
            claimed.add(part["id"]); sources.add(part["source"])
            if part["fill"] != "none" and (not isinstance(part["fill"], str) or not HEX_COLOR.fullmatch(part["fill"])):
                raise ValueError("a linked copy part colour is a six-digit colour")
            if not isinstance(part["stroke"], str) or not HEX_COLOR.fullmatch(part["stroke"]):
                raise ValueError("a linked copy part ink is a six-digit colour")
            item["members"].append({
                "id": part["id"], "source": part["source"],
                "x": _number(part["x"], -ANCHOR_LIMIT, ANCHOR_LIMIT, "part position"),
                "y": _number(part["y"], -ANCHOR_LIMIT, ANCHOR_LIMIT, "part position"),
                "size": _number(part["size"], .25, 100, "part size"),
                "angle": _number(part["angle"], -180, 180, "part turn"),
                "fill": part["fill"].lower(), "stroke": part["stroke"].lower()})
        result.append(item)
    return result


# ---------------------------------------------------------------------------
# The shared arithmetic (mirrored in web/render-structure-links.js)
# ---------------------------------------------------------------------------

def norm_angle(value: float) -> float:
    """An angle in degrees as the editor keeps it, from −180 up to 180."""
    return ((value + 180) % 360 + 360) % 360 - 180


def _median(values: List[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


def tinted(colour: str, tint: str, strength: float) -> str:
    """A colour mixed toward the copy's tint; 'none' stays none."""
    if colour == "none" or not tint or strength <= 0:
        return colour
    out = "#"
    for i in (1, 3, 5):
        base, target = int(colour[i:i + 2], 16), int(tint[i:i + 2], 16)
        out += "%02x" % int(math.floor(base + (target - base) * strength + .5))
    return out


def anchors(spec) -> List[Dict[str, float]]:
    """Each structure part's place about the structure's centre, in canvas units.

    The centre is the middle of the parts' centres, as placement has always
    measured it, so a linked copy lands where an unlinked one would.
    """
    xs = [item["x"] for item in spec["objects"]]
    ys = [item["y"] for item in spec["objects"]]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    return [{"x": (item["x"] - cx) * 10, "y": (item["y"] - cy) * spec["canvas_height"] / 100}
            for item in spec["objects"]]


def pose(link, objects, height) -> Dict[str, float]:
    """Where a copy is, read back from its parts on the map.

    Turn and size are the medians of what each part's turn and size say, so
    one part turned or resized by hand does not tip the whole copy; the
    centre is then the mean of what each part's position says.
    """
    by_id = {item["id"]: item for item in objects}
    pairs = [(part, by_id[part["id"]]) for part in link["members"] if part["id"] in by_id]
    if not pairs:
        raise ValueError("This linked copy has no parts left on the map")
    deltas = [norm_angle(item["angle"] - part["angle"]) for part, item in pairs]
    first = deltas[0]
    rotation = norm_angle(_median([first + norm_angle(d - first) for d in deltas]))
    scale = _median([item["size"] / part["size"] for part, item in pairs])
    a = rotation * math.pi / 180
    c, s = math.cos(a), math.sin(a)
    tx = ty = 0.0
    for part, item in pairs:
        tx += item["x"] * 10 - scale * (part["x"] * c - part["y"] * s)
        ty += item["y"] * height / 100 - scale * (part["x"] * s + part["y"] * c)
    return {"x": tx / len(pairs) / 10, "y": ty / len(pairs) * 100 / height,
            "scale": scale, "rotation": rotation}


def _path(item):
    return list(item.get("group_path") or ([item["group"]] if item.get("group") else []))


def _assign(item, chain, labels):
    item["group"] = chain[0] if chain else ""
    item["group_path"] = list(chain) if len(chain) > 1 else []
    item["group_names"] = list(labels) if any(labels) else []
    return item


def _names(item):
    chain = _path(item)
    labels = item.get("group_names") or []
    return [labels[i] if i < len(labels) else "" for i in range(len(chain))]


def resolve(spec, where, *, link_id, group, prefix=(), prefix_names=(), layer="base", height=500,
            tint="", strength=0.0, previous=None, previous_tint=("", 0.0), object_ids=(), group_ids=(),
            assets=(), new_id: Callable[[], str] = lambda: str(uuid.uuid4()), structure="", digest=""):
    """Lay a saved structure down as a linked copy.

    ``where`` is the pose ``{x, y, scale, rotation}``; ``previous`` maps a
    structure part's id to the copy's earlier ``(part record, object)`` so an
    update keeps each part's map id and any colour the author gave it, which
    is any colour other than what ``previous_tint`` (the copy's tint and
    strength when it was last laid down) made of the part's own.
    Returns ``{objects, assets, link, adjusted}``: the copy's parts in the
    structure's drawing order, the map's artwork with the structure's merged
    in, the link record and whether the copy had to move to stay on the sheet.
    """
    previous = previous or {}
    scale, rotation = float(where["scale"]), norm_angle(float(where["rotation"]))
    if not MIN_SCALE - 1e-9 <= scale <= MAX_SCALE + 1e-9:
        raise ValueError("Choose a copy size from 10% to 400%")
    assets = [dict(asset) for asset in assets]
    asset_ids, taken_objects, taken_groups = {a["id"] for a in assets}, set(object_ids), set(group_ids)

    def fresh(taken):
        while True:
            identifier = new_id()
            if identifier not in taken:
                taken.add(identifier)
                return identifier

    mapped = {}
    for asset in spec["assets"]:
        match = next((a for a in assets if a["data"] == asset["data"]), None)
        if match is None:
            match = {**copy.deepcopy(asset), "id": fresh(asset_ids)}
            assets.append(match)
        mapped[asset["id"]] = match["id"]
    places = anchors(spec)
    a = rotation * math.pi / 180
    c, s = math.cos(a), math.sin(a)
    xs = [where["x"] * 10 + scale * (p["x"] * c - p["y"] * s) for p in places]
    ys = [where["y"] * height / 100 + scale * (p["x"] * s + p["y"] * c) for p in places]
    if max(xs) - min(xs) > 1000 + 1e-9 or max(ys) - min(ys) > height + 1e-9:
        raise ValueError("This structure is too large for this canvas at this copy size")
    dx = -min(xs) if min(xs) < 0 else 1000 - max(xs) if max(xs) > 1000 else 0.0
    dy = -min(ys) if min(ys) < 0 else height - max(ys) if max(ys) > height else 0.0
    inner = {}
    parts, members = [], []
    name = spec["name"]
    for index, original in enumerate(spec["objects"]):
        chain = _path(original)
        labels = _names(original)
        remapped = []
        for identifier in chain:
            if identifier not in inner:
                inner[identifier] = fresh(taken_groups)
            remapped.append(inner[identifier])
        full = [*prefix, group, *remapped]
        if len(full) > 8:
            raise ValueError("This copy would be nested deeper than eight groups")
        before = previous.get(original["id"])
        item = copy.deepcopy(original)
        item["id"] = before[1]["id"] if before else fresh(taken_objects)
        item["x"] = min(100.0, max(0.0, (xs[index] + dx) / 10))
        item["y"] = min(100.0, max(0.0, (ys[index] + dy) * 100 / height))
        item["size"] = original["size"] * scale
        if not .25 - 1e-9 <= item["size"] <= 100:
            raise ValueError("At this copy size a part would be smaller or larger than a map object can be")
        item["size"] = min(100.0, max(.25, item["size"]))
        item["angle"] = norm_angle(original["angle"] + rotation)
        item["layer"] = layer
        item["asset"] = mapped.get(original["asset"], "") if original["asset"] else ""
        item["texture"] = mapped.get(original["texture"], "") if original["texture"] else ""
        item["clip"] = ""
        for key in ("fill", "stroke"):
            item[key] = tinted(original[key], tint, strength)
            if before and before[1][key] != tinted(before[0][key], *previous_tint):
                item[key] = before[1][key]
        _assign(item, full, [*(prefix_names[i] if i < len(prefix_names) else "" for i in range(len(prefix))), name, *labels])
        parts.append(item)
        members.append({"id": item["id"], "source": original["id"], "x": places[index]["x"],
                        "y": places[index]["y"], "size": original["size"], "angle": original["angle"],
                        "fill": original["fill"], "stroke": original["stroke"]})
    link = {"id": link_id, "structure": structure, "digest": digest, "name": name, "group": group,
            "tint": tint, "tint_strength": float(strength), "members": members}
    return {"objects": parts, "assets": assets, "link": link, "adjusted": bool(dx or dy)}


def canvas_height(appearance, layers) -> float:
    """The editor's canvas height for a sheet: 500 for a world map, or the
    scene's proportions on a 1,000-unit width."""
    scene = appearance.get("scene") or {}
    if scene.get("space") == "local" or "scene" in layers or "scene_grid" in layers:
        from .map_scene import ratio
        x, y = ratio(scene.get("canvas", "wide"))
        return 1000 / (x / y)
    return 500.0


def update(appearance, layers, link_id, spec, digest, *, structure=None, new_id=None, absorb=()):
    """Lay one linked copy down again from ``spec`` at its current pose.

    Returns a new appearance (the argument is not changed) and whether the
    copy had to move to stay on the sheet. ``absorb`` names map objects that
    join the copy (parts the author added and saved to the structure), which
    are replaced by the structure's own parts with the same ids.
    """
    appearance = copy.deepcopy(appearance)
    links = appearance.get("structure_links") or []
    link = next((item for item in links if item["id"] == link_id), None)
    if link is None:
        raise ValueError("That linked copy is no longer on this map")
    objects = appearance["objects"]
    by_id = {item["id"]: item for item in objects}
    present = [part for part in link["members"] if part["id"] in by_id]
    if not present:
        raise ValueError("This linked copy has no parts left on the map")
    height = canvas_height(appearance, layers)
    where = pose(link, objects, height)
    first = by_id[present[0]["id"]]
    chain, labels = _path(first), _names(first)
    cut = chain.index(link["group"]) if link["group"] in chain else len(chain)
    previous = {part["source"]: (part, by_id[part["id"]]) for part in present}
    for identifier in absorb:
        if identifier in by_id and identifier not in previous:
            item = by_id[identifier]
            previous[identifier] = ({"fill": item["fill"], "stroke": item["stroke"]}, item)
    old_ids = {item["id"] for _, item in previous.values()}
    # Every id on the map stays taken, the old parts' too: the parts that keep
    # their ids are among them, and a new part must not take one.
    group_ids = {g for item in objects for g in _path(item)}
    keep_ids = {item["id"] for item in objects}
    result = resolve(spec, where, link_id=link["id"], group=link["group"], prefix=chain[:cut],
                     prefix_names=labels[:cut], layer=first.get("layer", "base"), height=height,
                     tint=link["tint"], strength=link["tint_strength"], previous=previous,
                     previous_tint=(link["tint"], link["tint_strength"]),
                     object_ids=keep_ids, group_ids=group_ids, assets=appearance.get("assets") or [],
                     new_id=new_id or (lambda: str(uuid.uuid4())),
                     structure=structure or link["structure"], digest=digest)
    at = min(index for index, item in enumerate(objects) if item["id"] in old_ids)
    kept = [item for item in objects[:at] if item["id"] not in old_ids]
    rest = [item for item in objects[at:] if item["id"] not in old_ids]
    appearance["objects"] = kept + result["objects"] + rest
    # Artwork only the old parts used, and nothing uses now, goes with them.
    used = {item[key] for item in appearance["objects"] for key in ("asset", "texture") if item[key]}
    dropped = {item[key] for _, item in previous.values() for key in ("asset", "texture") if item[key]} - used
    appearance["assets"] = [a for a in result["assets"] if a["id"] not in dropped]
    appearance["structure_links"] = [result["link"] if item["id"] == link_id else item for item in links]
    return appearance, result["adjusted"]


def detach(appearance, link_id):
    """Forget a copy's link; its parts stay as plain objects."""
    appearance = copy.deepcopy(appearance)
    appearance["structure_links"] = [item for item in appearance.get("structure_links") or []
                                     if item["id"] != link_id]
    return appearance


# ---------------------------------------------------------------------------
# Every saved map on this device
# ---------------------------------------------------------------------------

def _owners() -> Iterable[tuple]:
    """(kind, id, name, folder) for every world and scene with saved maps."""
    from .paths import worlds_root
    from . import scene_projects
    root = Path(worlds_root())
    if root.is_dir() and not root.is_symlink():
        for folder in sorted(root.iterdir()):
            if folder.name.startswith(".") or folder.is_symlink() or not (folder / "map_documents").is_dir():
                continue
            yield "world", folder.name, folder.name, folder
    try:
        scenes = scene_projects.root()
    except ValueError:
        return
    if scenes.is_dir():
        for folder in sorted(scenes.glob("scene_*")):
            if folder.is_symlink() or not (folder / "map_documents").is_dir():
                continue
            try:
                name = scene_projects.metadata(folder)["name"]
            except (OSError, ValueError, TypeError, KeyError):
                continue
            yield "scene", folder.name, name, folder


def owner_folder(owner: str) -> Path:
    """The folder of a world or scene named by its id, never outside the library."""
    from .paths import worlds_root
    from . import scene_projects
    if not isinstance(owner, str) or not IDENTIFIER.fullmatch(owner):
        raise ValueError("Invalid map owner")
    if re.fullmatch(r"scene_[0-9a-f]{32}", owner):
        return scene_projects.resolve(owner)
    root = Path(worlds_root())
    folder = root / owner
    if folder.is_symlink() or not folder.is_dir() or folder.resolve().parent != root.resolve():
        raise FileNotFoundError("World not found")
    return folder


def _saved_links(folder, identifier):
    """A saved map's name, revision and linked copies, read without decoding its art."""
    from . import map_documents as documents
    raw = documents._manifest(folder, identifier)
    snapshot = json.loads(documents._verified_bytes(folder, raw["history"][-1]["file"], "snapshot", "json",
                                                   documents.MAX_SNAPSHOT_BYTES))
    return raw, snapshot.get("appearance", {}).get("structure_links") or []


def usage(structure_id, digest=None, skip=None):
    """Which saved maps hold linked copies of a library structure.

    ``skip`` ({owner, document}) leaves out the map open in the editor.
    """
    from . import map_documents as documents
    if skip is not None and (not isinstance(skip, dict) or set(skip) - {"owner", "document"}):
        raise ValueError("Invalid map to leave out")
    if digest is not None and (not isinstance(digest, str) or not DIGEST.fullmatch(digest)):
        raise ValueError("Invalid structure version")
    rows = []
    with documents.LOCK:
        for kind, owner, owner_name, folder in _owners():
            for path in sorted((folder / "map_documents").glob("map-*.json")):
                identifier = path.stem[4:]
                if skip and skip.get("owner") == owner and skip.get("document") == identifier:
                    continue
                try:
                    raw, links = _saved_links(folder, identifier)
                except (OSError, ValueError, KeyError, TypeError):
                    continue
                mine = [link for link in links if link.get("structure") == structure_id]
                if mine:
                    rows.append({"kind": kind, "owner": owner, "owner_name": owner_name, "document": identifier,
                                 "name": raw["name"], "revision": raw["revision"], "copies": len(mine),
                                 "stale": sum(link.get("digest") != digest for link in mine) if digest else 0})
    return rows


def update_everywhere(structure_id, skip=None, new_id=None):
    """Bring every saved map's linked copies of a structure up to its library version.

    Each map changed is saved as a new version, so the one before stays in
    its history and ``undo_everywhere`` can put it back. ``skip`` is the map
    open in the editor, which updates its own copies as one undoable step.
    """
    from . import map_documents as documents, structure_library as library
    current = library.read(structure_id)
    spec, digest = current["structure"], current["entry"]["digest"]
    changes, failed = [], []
    for row in usage(structure_id, digest, skip):
        if not row["stale"]:
            continue
        folder = owner_folder(row["owner"])
        try:
            with documents.LOCK:
                document = documents.read_document(folder, row["document"])
                settings = document["settings"]
                appearance = settings["appearance"]
                copies = 0
                for link in list(appearance.get("structure_links") or []):
                    if link["structure"] == structure_id and link["digest"] != digest:
                        appearance, _ = update(appearance, settings["layers"], link["id"], spec, digest,
                                               new_id=new_id)
                        copies += 1
                library.adopt_originals(structure_id, folder)
                saved = documents.save_document(folder, {"id": document["id"], "revision": document["revision"],
                                                         "name": document["name"],
                                                         "settings": {**settings, "appearance": appearance}})
            changes.append({"kind": row["kind"], "owner": row["owner"], "owner_name": row["owner_name"],
                            "document": document["id"], "name": document["name"], "copies": copies,
                            "previous": document["revision"], "revision": saved["revision"]})
        except (OSError, ValueError, KeyError, TypeError) as error:
            failed.append({"owner_name": row["owner_name"], "name": row["name"], "error": str(error)})
    return {"digest": digest, "changes": changes, "failed": failed}


def undo_everywhere(changes):
    """Put back the versions an update replaced, where nobody has saved since."""
    from . import map_documents as documents
    if not isinstance(changes, list) or len(changes) > 5000:
        raise ValueError("Choose the update to undo")
    restored, kept = [], []
    for change in changes:
        if (not isinstance(change, dict) or not isinstance(change.get("document"), str)
                or type(change.get("previous")) is not int or type(change.get("revision")) is not int):
            raise ValueError("Invalid update record")
        folder = owner_folder(change.get("owner"))
        with documents.LOCK:
            document = documents.read_document(folder, change["document"])
            if document["revision"] != change["revision"]:
                kept.append(document["name"])
                continue
            before = documents.read_document(folder, change["document"], change["previous"])
            documents.save_document(folder, {"id": document["id"], "revision": document["revision"],
                                             "name": document["name"], "settings": before["settings"]})
            restored.append(document["name"])
    return {"restored": restored, "kept": kept}
