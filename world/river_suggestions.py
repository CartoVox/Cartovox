"""Read candidate river lines from the saved channel forest and split drainage."""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np

from .manifest import load_manifest, read_shared_json
from .river_inclusion import line_cells
from .river_lines import MAX_POINTS, _place, clean_points

MAX_ROUTES = 5


def _routes(source, width, head, water, receivers, target, meander):
    """Try unused branches first on successive walks. Never follow a dry sink.

    Equal-height steps use only the channel forest's ordering across flats.
    Some polar neighbours in that forest cannot be drawn by an ordinary
    lon/lat river line, so leave those edges out.
    """
    height = head.size // width

    def direction(a, b):
        ay, ax = divmod(a, width)
        by, bx = divmod(b, width)
        dx = (bx - ax + width // 2) % width - width // 2
        return by - ay, dx

    @lru_cache(maxsize=None)
    def steps(cell):
        options = []
        channel = receivers[0][cell]
        for other in dict.fromkeys(int(field[cell]) for field in receivers):
            if not 0 <= other < head.size or other == cell:
                continue
            dy, dx = direction(cell, other)
            if abs(dx) > 1 or abs(dy) > 1:
                continue
            if head[other] < head[cell] or (other == channel and head[other] == head[cell]):
                options.append((other, (dy, dx)))
        return options

    if water[source] or (target is not None and source in target):
        return []
    use = Counter()
    paths = []
    offers = []
    shown = set()
    while len(offers) < MAX_ROUTES:
        # Once a walk diverges from all previously returned paths, a shared
        # dead tail only needs exploring once at a given remaining budget.
        failed = {}
        path = [source]
        visiting = {source}

        def walk(cell, heading, matching):
            if (water[cell] if target is None else cell in target):
                return len(path) > 1 and not matching
            key = cell, matching
            if water[cell] or len(path) >= MAX_POINTS or len(path) >= failed.get(key, MAX_POINTS + 1):
                return False

            def preference(step):
                other, turn = step
                bends = heading is not None and turn != heading
                # At zero prefer the saved channel. At full meander prefer
                # a bend, where a second downhill receiver permits one.
                return (use[cell, other], (other != receivers[0][cell]) * (101 - meander)
                        - meander * bends, head[other], other)

            index = len(path)
            for other, turn in sorted(steps(cell), key=preference):
                if other in visiting:
                    continue
                same = tuple(i for i in matching if index < len(paths[i]) and paths[i][index] == other)
                path.append(other)
                visiting.add(other)
                if walk(other, turn, same):
                    return True
                path.pop()
                visiting.remove(other)
            failed[key] = len(path)
            return False

        if not walk(source, None, tuple(range(len(paths)))):
            break
        paths.append(path)
        use.update(zip(path, path[1:]))
        points = [list(_place(cell, width, height).values()) for cell in path]
        # The ordinary line rasteriser trims redundant corners. Compare the
        # actual staged footprints, and verify their descent too.
        cells = tuple(line_cells({"points": points}, width, height))
        if cells not in shown and len(cells) >= 2 and np.all(np.diff(head[list(cells)]) <= 0):
            offers.append({"points": points, "end": "join" if target is not None
                           else "lake" if water[path[-1]] == 2 else "sea"})
            shown.add(cells)
        # Deep braids can yield many different walks around the very same
        # raster corners. Keep preview work bounded on such a world.
        if len(paths) >= MAX_ROUTES * 4:
            break
    return offers


def suggest(world_dir, source, meander=0, parent=None, expected_revision=None):
    revision = str((load_manifest(world_dir) or {}).get("active_revision") or "legacy")
    if expected_revision and revision != expected_revision:
        raise RuntimeError(f"The active revision changed from {expected_revision} to {revision}")
    lon, lat = clean_points([source, source])[0]
    meander = float(meander)
    if not 0 <= meander <= 100:
        raise ValueError("Meander must be between 0 and 100")
    fields = ("channel_receiver", "flow_receiver_a", "flow_receiver_b")
    with np.load(Path(world_dir) / "world_data.npz", allow_pickle=False) as saved:
        if not {"land", "lake_id", "hydrology_routing_elevation_m", *fields} <= set(saved.files):
            raise FileNotFoundError("This world has no saved river routing; rebuild it first")
        land = saved["land"].astype(bool)
        head = saved["hydrology_routing_elevation_m"].ravel()
        # Model 2 records flooded, below-datum coastal land as an ocean
        # terminal. A dry inland hollow below datum is still land.
        if np.any(land.ravel() & (head < 0)):
            graph = read_shared_json(str(Path(world_dir) / "hydrology_graph.json"), {}) or {}
            for basin in graph.get("drainage_basins", []):
                if basin.get("terminal_kind") == "ocean":
                    land.flat[basin["terminal_cell"]] = False
        water = np.where(saved["lake_id"] >= 0, 2, ~land).ravel()
        receivers = [saved[key].ravel() for key in fields]
    height, width = land.shape
    cell = min(height - 1, int((90 - lat) * height / 180)) * width + int((lon + 180) * width / 360) % width
    target = None
    if parent is not None:
        target = set(line_cells({"points": clean_points(parent)}, width, height))
        target = {cell for cell in target if not water[cell]}
    return {"active_revision": revision,
            "routes": _routes(cell, width, head, water, receivers, target, meander)}
