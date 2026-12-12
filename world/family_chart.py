"""Position character cards and their links in the generations shown on the chart."""
from collections import defaultdict

from . import family
from .map_documents import synchronized
from .manuscript.characters import list_characters


# Dashes distinguish histories even on a monochrome print.
DASHES = {"sibling": (3, 3), "birth": (), "married": (10, 2), "adopted": (6, 3), "fostered": (2, 3),
          "illegitimate": (6, 2, 2, 2), "betrothed": (6, 4, 2, 4), "lover": (1, 3),
          "consort": (10, 3, 3, 3), "widowed": (10, 5), "divorced": (3, 2, 3, 6)}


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
    first_parents = {key: i for i, key in enumerate(parents.get(chart["root"], ()))}
    rank, ordered = {}, []
    for level in sorted(rows):
        row = rows[level]
        if level == -1:
            row.sort(key=lambda n: first_parents.get(n["id"], len(first_parents)))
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
            priority = first_parents.get(key, len(first_parents)) if level == -1 else 0
            groups.append((priority, anchors or [float("inf")], order[key], group))
        keys = [key for _, _, _, group in sorted(groups) for key in group]
        rank.update((key, i) for i, key in enumerate(keys))
        ordered.append([by_id[key] for key in keys])

    card_w, card_h, gap_x, gap_y, margin = 184, 64, 54, 72, 24
    width = max(map(len, ordered)) * (card_w + gap_x) - gap_x + 2 * margin
    for row_no, row in enumerate(ordered):
        left = (width - (len(row) * (card_w + gap_x) - gap_x)) / 2
        for col, node in enumerate(row):
            node.update(x=left + col * (card_w + gap_x), y=margin + row_no * (card_h + gap_y))
    by_id = {n["id"]: n for n in chart["nodes"]}
    for edge in chart["edges"]:
        a, b = by_id[edge["from"]], by_id[edge["to"]]
        if edge["kind"] != "parent" and a["y"] == b["y"]:
            left, right = sorted((a["x"], b["x"]))
            y = a["y"] + card_h / 2
            start, end = left + card_w, right
            # Multiple partners may sit more than one card apart.
            bend = y - card_h if end - start > gap_x else y
            edge["curve"] = [[start, y], [start, bend], [end, bend], [end, y]]
        else:
            x, dest = a["x"] + card_w / 2, b["x"] + card_w / 2
            y, end = a["y"] + card_h, b["y"]
            mid = (y + end) / 2
            edge["curve"] = [[x, y], [x, mid], [dest, mid], [dest, end]]
        status = edge.get("status") or ("married" if edge["kind"] == "spouse" else "birth")
        edge["dashes"] = DASHES.get(status, (2, 2, 6, 2))
    chart.update(width=width, height=len(ordered) * (card_h + gap_y) - gap_y + 2 * margin,
                 card_width=card_w, card_height=card_h)
    return chart


@synchronized
def read(world_dir, person, up=2, down=2, *, player=False):
    from .family_edits import revision
    pages = list_characters(world_dir, snapshot=True)
    g = family.world_graph(world_dir, pages)
    if player:
        g = family.player_graph(g)
    chart = layout(family.tree(g, person, max(0, up), max(0, down), include_siblings=True))
    if not player:
        chart["revision"] = revision(world_dir, pages)
        chart["characters"] = [{key: p[key] for key in ("id", "name", "aliases")} for p in pages]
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


def export(world_dir, chart, fmt):
    """The displayed generations, with selectable names and vector lines in the PDF."""
    from io import BytesIO
    from pathlib import Path
    from matplotlib import rc_context
    from matplotlib.figure import Figure
    from matplotlib.patches import FancyBboxPatch, PathPatch
    from matplotlib.path import Path as Curve
    from PIL import Image, ImageOps

    width, height = chart["width"], chart["height"]
    # Bound the raster's memory and stay within a PDF viewer's page-size limit.
    scale = min(1.0, (7200 if fmt == "png" else 14400) / max(width, height))
    if fmt == "png":
        scale = min(scale, (16_000_000 / (width * height)) ** 0.5)
    fig = Figure(figsize=(width * scale / 72, height * scale / 72), dpi=72)
    ax = fig.add_axes((0, 0, 1, 1), xlim=(0, width), ylim=(height, 0), frameon=False)
    ax.set_axis_off()
    w, h = chart["card_width"], chart["card_height"]
    for edge in chart["edges"]:
        line = PathPatch(Curve(edge["curve"], [Curve.MOVETO] + [Curve.CURVE4] * 3),
                         fill=False, edgecolor="0.32", linewidth=1.5 * scale)
        if edge["dashes"]:
            line.set_linestyle((0, edge["dashes"]))
        ax.add_patch(line)
    for node in chart["nodes"]:
        x, y = node["x"], node["y"]
        card = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=5",
                              linewidth=(2 if node["id"] == chart["root"] else 1) * scale,
                              facecolor="white", edgecolor="0.3")
        ax.add_patch(card)
        portrait_path = node.get("portrait")
        initials = [word[0] for word in node["name"].split() if word]
        img = None
        if portrait_path:
            try:
                with Image.open(Path(world_dir) / portrait_path) as picture:
                    img = ImageOps.fit(picture.convert("RGBA"), (72, 72))
            except (OSError, Image.DecompressionBombError):
                pass
        if img is not None:
            ax.imshow(img, extent=(x + 7, x + 43, y + h/2 + 18, y + h/2 - 18), aspect="auto", zorder=3)
        else:
            mark = ''.join(initials[:1] + (initials[-1:] if len(initials) > 1 else []))
            ax.text(x + 25, y + h/2, mark, ha="center", va="center", size=10 * scale)
        info = " – ".join(s for s in (node.get("born"), node.get("died")) if s) or node.get("house")
        for line, cy, size in [(node["name"], 25 if info else 32, 11), (info, 44, 9)]:
            if line:
                label = ax.text(x + 50, y + cy, line, va="center", size=size * scale,
                                weight="bold" if size == 11 else "normal", clip_on=True, parse_math=False)
                label.set_clip_path(card)
    out = BytesIO()
    with rc_context({"pdf.fonttype": 42}):
        fig.savefig(out, format=fmt, dpi=72)
    fig.clear()
    return out.getvalue()
