"""What a plate's key may claim: only the places of power a reader can find.

The key used to be built from the world's inventory: a place was keyed when
its anchor fell inside the frame, and a kind of magical ground when a single
cell of it did. A blight seated just inside the frame but blown downwind out
of it, or the last stray cell of a distant glass waste, was keyed with a
swatch the reader then hunted the sheet for in vain -- and on the world plate,
where a place below the naming threshold carries no name either, the key was
the only sign it existed at all.

Now the key is read from what is painted. Each kind's ground in the frame is
split into separate patches, and only a patch large enough to see at this
plate's scale counts (``KEY_MIN_SHARE`` of the frame's width, squared). Each
visible patch is credited to the nearest place of its kind, so a place is
keyed with the number of patches it shows and where they are, and a place
whose ground lies wholly outside the frame is not keyed however close its
anchor is. The same rule keys the bound atlas's legend
(world/atlas_legend.py), so the two never disagree.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

#: A patch of magical ground is keyed only when its area is at least this
#: share of the frame's width, squared -- about a 21-pixel square on a
#: 2,600-pixel plate, the size at which its colour reads as a place rather
#: than a speck.
KEY_MIN_SHARE = 0.008
#: And never fewer cells than this, however coarse the plate.
KEY_MIN_CELLS = 4


def min_patch_cells(ncol: int) -> int:
    """The fewest cells a keyed patch may have on a frame ``ncol`` cells wide."""
    side = KEY_MIN_SHARE * max(1, int(ncol))
    return max(KEY_MIN_CELLS, int(np.ceil(side * side)))


def patches(mask: np.ndarray) -> np.ndarray:
    """Four-connected pieces of ``mask``: 0.. on it, -1 off it.

    The frame is a crop, so its edges are edges: a patch cut by the frame is
    counted by what the frame shows of it.
    """
    mask = np.asarray(mask, dtype=bool)
    h, w = mask.shape
    labels = np.full(mask.size, -1, dtype=np.int64)
    cells = np.flatnonzero(mask.ravel())
    if not cells.size:
        return labels.reshape(h, w)
    index = np.arange(mask.size, dtype=np.int64).reshape(h, w)
    east = mask[:, :-1] & mask[:, 1:]
    south = mask[:-1] & mask[1:]
    u = np.concatenate([index[:, :-1][east], index[:-1][south]])
    v = np.concatenate([index[:, 1:][east], index[1:][south]])
    parent = np.arange(mask.size, dtype=np.int64)
    while u.size:
        pu, pv = parent[u], parent[v]
        differ = pu != pv
        if not differ.any():
            break
        u, v, pu, pv = u[differ], v[differ], pu[differ], pv[differ]
        np.minimum.at(parent, np.maximum(pu, pv), np.minimum(pu, pv))
        while True:
            jumped = parent[parent]
            if np.array_equal(jumped, parent):
                break
            parent = jumped
    labels[cells] = np.unique(parent[cells], return_inverse=True)[1]
    return labels.reshape(h, w)


def visible_patches(fid_crop: np.ndarray, fid: int,
                    min_cells: int) -> List[Dict[str, Any]]:
    """The patches of kind ``fid`` large enough to key, largest first.

    Each is ``{"cells", "rows": (top, bottom), "cols": (left, right),
    "centre": (row, col)}`` in the frame's own cells, bounds exclusive.
    """
    pieces = patches(np.asarray(fid_crop) == int(fid))
    if pieces.max(initial=-1) < 0:
        return []
    flat = pieces.ravel()
    on = flat >= 0
    sizes = np.bincount(flat[on])
    out = []
    for label in np.flatnonzero(sizes >= max(1, int(min_cells))):
        rows, cols = np.nonzero(pieces == label)
        out.append({"cells": int(sizes[label]),
                    "rows": (int(rows.min()), int(rows.max()) + 1),
                    "cols": (int(cols.min()), int(cols.max()) + 1),
                    "centre": (float(rows.mean()), float(cols.mean()))})
    out.sort(key=lambda patch: -patch["cells"])
    return out


def visible_kinds(fid_crop: np.ndarray, min_cells: int, to_px, width: float) -> List[int]:
    """The kinds with at least one patch visible on the drawn sheet."""
    present = sorted(int(v) for v in np.unique(np.asarray(fid_crop)) if int(v) > 0)
    return [fid for fid in present
            if any(_drawn_patch(patch, to_px, width)
                   for patch in visible_patches(fid_crop, fid, min_cells))]


def plate_key(regions: Sequence[Mapping[str, Any]], powers: Mapping[str, str],
              fid_crop: np.ndarray, anchor_of, kind_name: Mapping[int, str],
              min_cells: int) -> List[Dict[str, Any]]:
    """The places of power a plate's key carries, each with what it shows.

    ``regions`` are the world's places of power in their saved order (their
    names are ``powers["P<i>"]``); ``anchor_of(region)`` gives a region's
    anchor in the frame's cells as ``(row, col)``, inside the frame or not.
    Each visible patch goes to the nearest place of its kind; a kind with
    visible ground and no place of its own is keyed under the kind's name.

    Returns rows ``{"fid", "label", "ref", "count", "patches"}`` in the
    places' order, the kinds' after them.
    """
    rows: List[Dict[str, Any]] = []
    present = sorted(int(v) for v in np.unique(np.asarray(fid_crop)) if int(v) > 0)
    for fid in present:
        found = visible_patches(fid_crop, fid, min_cells)
        if not found:
            continue
        places = [(index, region) for index, region in enumerate(regions, 1)
                  if int(region.get("fantasy_id", region.get("id", 0)) or 0) == fid]
        if not places:
            rows.append({"fid": fid, "label": kind_name.get(fid, ""), "ref": None,
                         "order": (1, fid), "count": len(found), "patches": found})
            continue
        anchors = [anchor_of(region) for _index, region in places]
        owned: Dict[int, List[Dict[str, Any]]] = {}
        for patch in found:
            cy, cx = patch["centre"]
            nearest = min(range(len(places)), key=lambda k: (
                (anchors[k][0] - cy) ** 2 + (anchors[k][1] - cx) ** 2, k))
            owned.setdefault(nearest, []).append(patch)
        for k, held in owned.items():
            index, region = places[k]
            label = (powers.get(f"P{index}") or region.get("name")
                     or kind_name.get(fid, ""))
            rows.append({"fid": fid, "label": label, "ref": f"powers:P{index}",
                         "order": (0, index), "count": len(held), "patches": held})
    rows.sort(key=lambda row: row["order"])
    for row in rows:
        row.pop("order")
    return [row for row in rows if row["label"]]


def drawn_box(patch: Mapping[str, Any], to_px) -> List[float]:
    """A patch's pixel box ``[left, top, right, bottom]`` on the delivered
    plate, from its four corners placed by ``to_px(row, col)``."""
    (top, bottom), (left, right) = patch["rows"], patch["cols"]
    corners = [to_px(r, c) for r in (top, bottom) for c in (left, right)]
    xs = [x for x, _y in corners]
    ys = [y for _x, y in corners]
    return [min(xs), min(ys), max(xs), max(ys)]


def _drawn_patch(patch: Mapping[str, Any], to_px, width: float) -> bool:
    side = KEY_MIN_SHARE * width
    left, top, right, bottom = drawn_box(patch, to_px)
    w, h = right - left, bottom - top
    return w * h >= side * side and min(w, h) >= side / 2


def drawn_key(rows: Sequence[Mapping[str, Any]], to_px, width: float) -> List[Dict[str, Any]]:
    """The key rows whose ground is large enough to see as the plate is drawn.

    ``plate_key`` counts cells, and a cell is not the same size everywhere on
    a projected sheet: on the Equal Earth world plate a patch near a pole is
    a hairline along the top of the map, yet it was keyed as "1 area shown"
    beside a place the reader could find. Each patch is measured again on the
    delivered plate -- its box at least ``KEY_MIN_SHARE`` of the plate's
    width squared in area, and no thinner than half that side -- and a row
    with no patch left is dropped, so the key names only what can be found.
    """
    kept = []
    for row in rows:
        patches = [patch for patch in row["patches"] if _drawn_patch(patch, to_px, width)]
        if patches:
            kept.append({**row, "patches": patches, "count": len(patches)})
    return kept


def key_record(row: Mapping[str, Any], to_px, colour: Optional[Sequence[int]],
               kind: str = "") -> Dict[str, Any]:
    """A key row as the plate's audit carries it for the Atlas screen.

    ``to_px(row, col)`` places a frame cell on the delivered plate; each
    patch becomes the pixel box of its four corners there. ``kind`` is the
    kind of ground ("Silverwood"), which the screen's key says under a
    place's own name.
    """
    areas = [[round(v, 1) for v in drawn_box(patch, to_px)] for patch in row["patches"]]
    return {"label": str(row["label"]), "ref": row.get("ref"), "count": int(row["count"]),
            "kind": str(kind or ""),
            "colour": [int(v) for v in (colour or (128, 128, 128))], "areas": areas}
