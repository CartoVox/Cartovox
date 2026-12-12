"""Position character cards and their links in the generations shown on the chart."""
from collections import defaultdict

from . import family
from .manuscript.characters import list_characters


def layout(chart):
    """Keep partners together and order their children by the preceding row."""
    rows, partners, parents = defaultdict(list), defaultdict(list), defaultdict(list)
    for node in chart["nodes"]:
        rows[node["generation"]].append(node)
    for edge in chart["edges"]:
        a, b = edge["from"], edge["to"]
        if edge["kind"] == "spouse":
            partners[a].append(b)
            partners[b].append(a)
        elif edge["kind"] == "parent":
            parents[b].append(a)
    rank, ordered = {}, []
    for level in sorted(rows):
        row = rows[level]
        by_id = {n["id"]: n for n in row}
        order = {key: i for i, key in enumerate(by_id)}
        groups, seen = [], set()
        for key in by_id:
            if key in seen:
                continue
            group, stack = [], [key]
            seen.add(key)
            while stack:
                current = stack.pop()
                group.append(current)
                for other in partners[current]:
                    if other in by_id and other not in seen:
                        stack.append(other)
                        seen.add(other)
            anchors = sorted({rank[p] for node in group for p in parents[node] if p in rank})
            groups.append((anchors or [float("inf")], order[key], group))
        keys = [key for _, _, group in sorted(groups) for key in group]
        rank.update((key, i) for i, key in enumerate(keys))
        ordered.append([by_id[key] for key in keys])

    card_w, card_h, gap_x, gap_y, margin = 184, 64, 54, 72, 24
    width = max(map(len, ordered)) * (card_w + gap_x) - gap_x + 2 * margin
    for row_no, row in enumerate(ordered):
        left = (width - (len(row) * (card_w + gap_x) - gap_x)) / 2
        for col, node in enumerate(row):
            node.update(x=left + col * (card_w + gap_x), y=margin + row_no * (card_h + gap_y))
    chart.update(width=width, height=len(ordered) * (card_h + gap_y) - gap_y + 2 * margin,
                 card_width=card_w, card_height=card_h)
    return chart


def read(world_dir, person, up=2, down=2):
    pages = list_characters(world_dir)
    g = family.world_graph(world_dir, pages)
    chart = layout(family.tree(g, person, max(0, up), max(0, down), include_siblings=True))
    paths = {p["id"]: p["path"] for p in pages}
    for node in chart["nodes"]:
        if node["id"] in paths:
            node["portrait"] = portrait(world_dir, paths[node["id"]])
    return chart


def portrait(world_dir, page):
    """The first local raster image embedded in a page, relative to the vault or page."""
    import re
    from pathlib import Path
    from urllib.parse import unquote

    vault = (Path(world_dir) / "codex").resolve()
    source = (Path(world_dir) / page).resolve()
    if not source.is_relative_to(vault):
        return ""
    try:
        text = source.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""
    embeds = re.finditer(r"!\[\[([^\]\n|]+)(?:\|[^\]\n]*)?\]\]|!\[[^\]\n]*\]\((?:<([^>\n]+)>|([^()\n]+))\)", text)
    for embed in embeds:
        target = unquote(next(value for value in embed.groups() if value)).strip()
        if ":" in target or "\\" in target or target.startswith("/") or "\0" in target:
            continue
        for base in (source.parent, vault, vault.parent):
            path = (base / target).resolve()
            if (path.is_relative_to(vault) and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif"}
                    and path.is_file()):
                return path.relative_to(vault.parent).as_posix()
    return ""
