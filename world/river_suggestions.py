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

    def next_path(paths, use):
        """Depth-first over saved receivers, backtracking from dry hollows.

        The same tail can be reached via many forks. Once a prefix differs
        from the previously offered paths, explore its tail only once.
        Keeping the stack explicitly also handles rivers thousands of cells long.
        """
        def choices(cell, heading):
            # A stable threshold per fork lets progressively more bends win
            # as the slider rises, without inventing a step across a divide.
            threshold = 1 + ((cell * 2654435761) & 0xffffffff) % 99

            def preference(step):
                other, turn = step
                bend = heading is not None and turn != heading
                away = other != receivers[0][cell]
                return use[cell, other], away * threshold - meander * bend, head[other], other

            return iter(sorted(steps(cell), key=preference))

        stack = [(source, tuple(range(len(paths))), choices(source, None))]
        visited = set()
        while stack:
            cell, matching, options = stack[-1]
            step = next(options, None)
            if step is None:
                stack.pop()
                continue
            other, turn = step
            index = len(stack)
            same = tuple(i for i in matching if index < len(paths[i]) and paths[i][index] == other)
            if (water[other] if target is None else other in target):
                if not same:
                    return [item[0] for item in stack] + [other]
                continue
            if water[other] or (other, same) in visited:
                continue
            visited.add((other, same))
            stack.append((other, same, choices(other, turn)))
        return None

    if water[source] or (target is not None and source in target):
        return []
    use = Counter()
    paths = []
    offers = []
    shown = set()
    # Many different walks can reduce to the same line around grid corners.
    for _ in range(MAX_ROUTES * 4):
        path = next_path(paths, use)
        if path is None:
            break
        paths.append(path)
        use.update(zip(path, path[1:]))
        vertices = path
        if len(path) > MAX_POINTS:
            # Keep every turn. Split a long east-west run before the line
            # rasteriser would wrap it the shorter way around the planet.
            vertices = [path[0]]
            previous = None
            span = 0
            for a, b in zip(path, path[1:]):
                turn = direction(a, b)
                if previous is not None and (turn != previous or span >= width // 2 - 1):
                    vertices.append(a)
                    span = 0
                span += abs(turn[1])
                previous = turn
            vertices.append(path[-1])
            if len(vertices) > MAX_POINTS:
                continue
        points = [[place["lon"], place["lat"]] for place in
                  (_place(cell, width, height) for cell in vertices)]
        # The ordinary line rasteriser trims redundant corners. Compare the
        # actual staged footprints, and verify their descent too.
        cells = tuple(line_cells({"points": points}, width, height))
        if (cells not in shown and len(cells) >= 2 and cells[0] == source and cells[-1] == path[-1]
                and not water[list(cells[:-1])].any()
                and (target is None or target.isdisjoint(cells[:-1]))
                and np.all(np.diff(head[list(cells)]) <= 0)):
            offers.append({"points": points, "end": "join" if target is not None
                           else "lake" if water[path[-1]] == 2 else "sea"})
            shown.add(cells)
        if len(offers) == MAX_ROUTES:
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
    archive = Path(world_dir) / "world_data.npz"
    if not archive.is_file():
        raise FileNotFoundError("This world has no saved cell data")
    with np.load(archive, allow_pickle=False) as saved:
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
        head[water == 1] = 0.  # The sea surface, regardless of the seabed.
        receivers = [saved[key].ravel() for key in fields]
    height, width = land.shape
    row = min(height - 1, int((90 - lat) * height / 180))
    cell = row * width + int((lon + 180) * width / 360) % width
    target = None
    if parent is not None:
        target = set(line_cells({"points": clean_points(parent)}, width, height))
        target = {cell for cell in target if not water[cell]}
    return {"active_revision": revision,
            "routes": _routes(cell, width, head, water, receivers, target, meander)}
