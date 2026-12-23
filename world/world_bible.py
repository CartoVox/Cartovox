"""Bind saved plates, gazetteer, chronology and reference chapters for reading."""
from __future__ import annotations

import html
import io
import json
import os
from pathlib import Path
import re
import tempfile
import textwrap
import uuid
import zipfile
from dataclasses import dataclass

from PIL import Image

from .manifest import read_json
from .offline_web_map import _asset, _layers, _places, _raster, _seen, _timeline, LAYERS
from .player_handout import _campaign
from .ui_text import Text, say as translate
from .web_assets import WebAssets
from .windows_safe import replace_file


def _saved_handbooks(world_dir):
    path = Path(world_dir) / "realm_handbooks.zip"
    if not path.is_file() or not path.resolve().is_relative_to(Path(world_dir).resolve()):
        return []
    rows = []
    with zipfile.ZipFile(path) as source:
        for item in source.infolist():
            local = Path(item.filename)
            if local.parts[:-1] != ("handbooks",) or local.suffix.lower() != ".md" or local.name == "README.md":
                continue
            text = source.read(item).decode("utf-8", errors="replace")
            title = next((line[2:].strip() for line in text.splitlines()
                          if line.startswith("# ")), local.stem)
            rows.append((title, text))
    return rows


@dataclass(frozen=True)
class _Calendar:
    summary: tuple[str, ...] = ()
    months: tuple[tuple[str, str], ...] = ()
    festivals: tuple[tuple[str, str], ...] = ()

    def tables(self):
        return ((("Month", "Days"), self.months),
                (("Date", "Festivals"), self.festivals))


def _days(value, lang):
    rounded = round(float(value), 3)
    return translate(int(rounded) if rounded.is_integer() else rounded, lang)


def _month_name(design, index, lang):
    if index is None:
        name = (design.get("intercalation") or {}).get("name") or "Days outside"
        return translate(Text("Days outside"), lang) if name == "Days outside" else name
    months = design.get("months") or []
    if index < len(months) and months[index].get("name"):
        return months[index]["name"]
    return translate(Text("Month {number}", number=index + 1), lang)


def _culture_calendar(design, world, lang, *, players=False, summary=()):
    from .calendar_designer import layout, leap_month

    shape = layout(world, (design.get("intercalation") or {}).get("rule"))
    count, length = shape["months"], shape["month_days"]
    leap = leap_month(design, shape)
    months = []
    for index in range(count):
        days = length
        if not leap:
            remaining = shape["year_days"] - index * length
            if remaining <= 0:
                break
            if shape["rule"] == "last_month" and index == count - 1:
                days = remaining
            else:
                days = min(length, remaining)
        months.append((_month_name(design, index, lang), _days(days, lang)))
        if leap and index == leap["after"]:
            label = leap["name"]
            if label == "Leap month":
                label = translate(Text("Leap month"), lang)
            months.append((label, _days(leap["days"], lang)))
    if shape["outside_days"] and not leap:
        months.append((_month_name(design, None, lang), _days(shape["outside_days"], lang)))
    festivals = []
    for row in design.get("festivals", ()):
        # A generated founding festival can name a GM-only Chronicle event.
        # An old saved design may retain only its provenance-bearing id.
        if players and (row.get("player_visible") is False or row.get("source_event_id")
                        or str(row.get("id", "")).startswith("festival_founding_")):
            continue
        month = _month_name(design, row["month_index"], lang)
        date = Text("{day} {month}", day=row["day_of_month"], month=month)
        name = translate(row["name"], lang)
        if row.get("recurrence") == "monthly" and world.get("month"):
            name += " · " + translate(Text("Every month"), lang)
        festivals.append((translate(date, lang), name))
    return _Calendar(summary=summary, months=tuple(months), festivals=tuple(festivals))


def _world_calendar(summary, month, lang):
    # The astronomical calendar has numbered lunar months when a moon sets
    # their length. Cultural calendars below supply named months and feasts.
    months = ()
    if month:
        count = month["whole_months_in_a_year"]
        # Very long orbital years can contain thousands of lunar months.
        # Their duration is constant, so a single row is enough.
        if count > 0:
            name = translate(Text("Month {number}", number="1" if count == 1 else f"1–{count}"), lang)
            months = ((name, _days(month["synodic_days"], lang)),)
    return _Calendar(summary=tuple(summary), months=months)


def _author_sections(world_dir, lang):
    from .calendar_designer import list_calendars, world_calendar
    from .gazetteer import build_gazetteer_index
    from .reader_packet import _timeline as chronicle

    places, peoples, tongues = [], [], []
    root = (Path(world_dir) / "codex" / "_generated").resolve()
    here = set()  # The host realms a region world's region holds, by name.
    for row in build_gazetteer_index(world_dir, write_cache=False).get("entries", ()):
        kind = row.get("kind")
        if kind in {"world", "characters", "manuscript"} or row.get("in_region") is False:
            continue
        if kind == "realms":
            here.add(str(row["name"]))
        text = row.get("subtitle") or ""
        if row.get("page"):
            path = (Path(world_dir) / row["page"]).resolve()
            if path.is_relative_to(root) and path.suffix.lower() == ".md" and path.is_file():
                text = path.read_text(encoding="utf-8", errors="replace")
        if kind == "tongues":
            # The author's grammar and imagined daughters (world/tongue_studio.py).
            from .tongue_studio import bible_text
            extra = bible_text(world_dir, str(row.get("id") or "").partition(":")[2], lang)
            text = f"{text}\n\n{extra}" if extra else text
        group = peoples if kind in {"realms", "cultures", "religions"} else tongues if kind == "tongues" else places
        group.append((str(row["name"]), text))
    # The handbook pipeline saves its compiled prose apart from the
    # Compendium pages. Bind those records too when they exist.
    handbooks = _saved_handbooks(world_dir)
    history = "\n".join(chronicle(world_dir))
    if not history:
        history = "\n".join(" · ".join(part for part in (row["date"], row["title"]) if part)
                            for row in _timeline(world_dir, None))
    calendars = []
    try:
        saved = list_calendars(world_dir)
    except LookupError:
        saved = {}
    if world := saved.get("world"):
        calendars.append((translate(Text("World calendar"), lang),
                          _world_calendar(world["summary"], world.get("month"), lang)))
    if saved.get("calendars") and (world := world_calendar(world_dir)):
        for row in saved["calendars"]:
            name = row.get("name") or row.get("id")
            if name:
                calendars.append((translate(name, lang), _culture_calendar(row, world, lang)))
    author_lore = []
    try:
        from .lore_scope import catalog as lore_catalog
        for row in lore_catalog(world_dir, text=True).get("entries") or ():
            body = str(row.get("text") or row.get("excerpt") or "").strip()
            if body:
                author_lore.append((str(row["title"]), body))
    except (OSError, ValueError, TypeError):
        pass
    # Each saved city's streets, places and addresses (web/city-gazetteer.js).
    from .city_document import gazetteers
    try:
        cities = gazetteers(world_dir)
    except (OSError, ValueError):
        cities = []
    # What each realm eats, burns, wears and builds with (world/foodways.py).
    from .foodways import bible_rows
    try:
        cuisine = bible_rows(world_dir, lang)
    except (OSError, ValueError, KeyError):
        cuisine = []
    # Each realm's people, harvest and arms, and trade (world/realm_dashboard.py).
    from .realm_dashboard import bible_rows as dashboard_rows
    try:
        dashboards = dashboard_rows(world_dir, lang)
    except (OSError, ValueError, KeyError):
        dashboards = []
    from .region_share import home_map
    if home_map(world_dir) is not None:
        cuisine = [row for row in cuisine if str(row[0]) in here]
        dashboards = [row for row in dashboards if str(row[0]) in here]
        handbooks = [row for row in handbooks if row[0].split(" — ", 1)[-1] in here]
    return [("Compendium", places), ("Timeline", [("", history)] if history else []),
            ("Peoples", peoples), ("Realm dashboards", dashboards), ("Cuisine and material culture", cuisine),
            ("Cities", cities), ("Realm handbooks", handbooks),
            ("Your lore", author_lore),
            ("Tongues", tongues), ("Calendars", calendars)]


def _player_sections(world_dir, campaign, lang):
    from .calendar import describe
    from .campaign import campaign_calendar, world_calendar
    places, radius = _places(world_dir, campaign)
    sections = [("Compendium", [(row["name"], str(row.get("kind_label") or "")) for row in places]),
                ("Timeline", [(row["title"], "") for row in _timeline(world_dir, campaign)])]
    clock = translate(campaign.get("clock_label"), lang)
    summary = (clock,) if clock else ()
    if world := world_calendar(world_dir):
        if design := campaign_calendar(world_dir, campaign, world):
            name = translate(design["name"], lang)
            calendar = _culture_calendar(design, world, lang, players=True, summary=summary)
        else:
            name = translate(Text("World calendar"), lang)
            calendar = _world_calendar((*summary, *describe(world)), world.get("month"), lang)
        sections.append(("Calendars", [(name, calendar)]))
    elif clock:
        sections.append(("Calendars", [("", clock)]))
    return sections, radius


def _picture(source, max_size=2400):
    with Image.open(source) as opened:
        image = opened.convert("RGB")
        image.thumbnail((max_size, max_size))
        file = io.BytesIO()
        image.save(file, "JPEG", quality=88, optimize=True)
        return file.getvalue()


def _atlas(world_dir, campaign, radius):
    from . import map_tiles
    from .pdf_atlas import atlas_plan, plate_caption, plate_sequence

    if campaign is None:
        plates = plate_sequence(world_dir)
        if (plates and all(os.path.isfile(plate["path"]) for plate in plates)
                and atlas_plan(world_dir)["ready"]):
            world = Path(world_dir).resolve()
            for plate in plates:
                path = Path(plate["path"]).resolve()
                if path.is_relative_to(world):
                    title, subtitle = plate_caption(plate)
                    yield " · ".join(part for part in (title, subtitle) if part), _picture(path)
            return
    layers = _layers(world_dir, campaign)
    # Use saved globe pixels with no labels when binding a fallback, or as
    # the only atlas source in a player copy. The player never gets an
    # author plate, depending on an overlay to hide its names or ink.
    if campaign is None:
        layers = {"relief": layers["relief"]}
    fog = campaign["fog"] if campaign is not None and campaign["fog"].get("enabled") else None
    size = map_tiles.TILE_SIZE
    from .region_share import home_map
    home = home_map(world_dir)
    if home is not None:
        # A region world's own map, as its other shared copies show it.
        marks = home.marks(campaign)
        for layer in layers:
            picture = home.picture(layer, 2048, marks)
            if fog:
                picture = home.concealed(picture, fog, radius)
            file = io.BytesIO()
            picture.save(file, "JPEG", quality=88, optimize=True)
            yield LAYERS[layer][0], file.getvalue()
        return
    for layer, revision in layers.items():
        picture = Image.new("RGB", (2 * size, size))
        for x in range(2):
            path = map_tiles.render_tile(world_dir, layer, 0, x, 0, expected_revision=revision)
            with Image.open(io.BytesIO(_raster(path, _seen(0, x, 0, fog, radius)))) as tile:
                picture.paste(tile, (x * size, 0))
        file = io.BytesIO()
        picture.save(file, "JPEG", quality=88, optimize=True)
        yield LAYERS[layer][0], file.getvalue()


def _lines(text, width):
    for line in str(text).splitlines():
        # Generated Compendium pages are text and wiki links. Keep the
        # text readable without embedding vault paths or live hyperlinks.
        line = line.strip()
        if line.startswith("#"):
            line = line.lstrip("#").strip()
        line = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", line)
        line = re.sub(r"\[\[([^\]]+)\]\]", r"\1", line)
        yield from textwrap.wrap(line, width) or [""]


def _text_pages(title, rows, first, index):
    sheets, page = [], []
    for name, text in rows:
        heading = list(_lines(name, 54))
        if len(page) + len(heading) + 2 > 42:
            sheets.append((title, page, None))
            page = []
        if name:
            index.append((name, first + len(sheets)))
            page.extend((True, line) for line in heading)
        for line in _lines(text, 78):
            if len(page) == 42:
                sheets.append((title, page, None))
                page = []
            page.append((False, line))
        if len(page) < 42:
            page.append((False, ""))
    if page:
        sheets.append((title, page, None))
    return sheets


def _calendar_pages(title, rows, first, index, say):
    sheets = []
    for name, calendar in rows:
        if not isinstance(calendar, _Calendar):
            sheets.extend(_text_pages(title, [(name, calendar)], first + len(sheets), index))
            continue
        index.append((name, first + len(sheets)))
        heading = [(True, line) for line in _lines(name, 54)]
        page = heading + [(False, line) for line in _lines("\n".join(calendar.summary), 78)]
        for (left, right), pairs in calendar.tables():
            if not pairs:
                continue
            header = (True, say(left), say(right))
            for ordinal, (left, right) in enumerate(pairs):
                a, b = list(_lines(left, 24)), list(_lines(right, 20))
                span = max(len(a), len(b))
                if len(page) + span + (2 if ordinal == 0 else 0) > 42:
                    sheets.append((title, page, None))
                    page = heading + [header]
                elif ordinal == 0:
                    page.extend(((False, ""), header))
                page.extend((False, a[i] if i < len(a) else "", b[i] if i < len(b) else "")
                            for i in range(span))
        sheets.append((title, page, None))
    return sheets


def _pdf(path, title, atlas, sections, say):
    import matplotlib
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D
    from .pdf_atlas import _font_properties

    faces = _font_properties()
    index = []
    contents = [(say("Atlas plates"), 3)]
    pages = [(say("Atlas plates"), [(True, line) for line in _lines(say(caption), 65)], picture)
             for caption, picture in atlas]
    for label, rows in sections:
        contents.append((say(label), len(pages) + 3))
        if label == "Calendars":
            pages.extend(_calendar_pages(say(label), rows, len(pages) + 3, index, say))
        else:
            pages.extend(_text_pages(say(label), rows, len(pages) + 3, index))
    if index:
        label = say("Index")
        contents.append((label, len(pages) + 3))
        pairs = [("", f"{name}  ·  {number}") for name, number in sorted(index, key=lambda row: row[0].casefold())]
        pages.extend(_text_pages(label, pairs, len(pages) + 3, []))
    pages[:0] = [(say("World Bible"), [(True, line) for line in _lines(title, 44)], None),
                 (say("Contents"), [(False, f"{name}  ·  {number}") for name, number in contents], None)]
    with matplotlib.rc_context({"pdf.fonttype": 42}), PdfPages(path, metadata={"Title": title, "Author": "CartoVox"}) as pdf:
        for number, (heading, lines, picture) in enumerate(pages, 1):
            figure = Figure(figsize=(8.27, 11.69), facecolor="#fffdf8")
            figure.text(.10, .925, heading, size=23, fontproperties=faces["display"], color="#172932")
            figure.text(.10, .055, "CartoVox", size=9, fontproperties=faces["body"], color="#405560")
            figure.text(.90, .055, str(number), size=9, ha="right", fontproperties=faces["body"])
            y = .865
            for bold, *cells in lines:
                for x, line in zip((.10, .55), cells):
                    figure.text(x, y, line, size=12 if bold else 10.5,
                                fontproperties=faces["display"] if bold else faces["body"],
                                color="#172932", parse_math=False)
                if bold and len(cells) == 2:
                    figure.add_artist(Line2D([.10, .90], [y - .005, y - .005],
                                             transform=figure.transFigure, color="#a9a38f"))
                y -= .018
            if picture:
                axis = figure.add_axes((.10, .13, .80, max(.15, y - .15)))
                with Image.open(io.BytesIO(picture)) as image:
                    axis.imshow(image)
                axis.set_axis_off()
            pdf.savefig(figure)

    from pypdf import PdfWriter
    from pypdf.annotations import Link

    writer = PdfWriter(clone_from=path)
    width, height = 8.27 * 72, 11.69 * 72
    for row, (label, number) in enumerate(contents):
        y = (.865 - .018 * row) * height
        writer.add_outline_item(label, number - 1)
        writer.add_annotation(1, Link(rect=(.10 * width, y - 4, .90 * width, y + 10),
                                      target_page_index=number - 1))
    temporary = path + ".linked"
    try:
        with open(temporary, "wb") as output:
            writer.write(output)
        replace_file(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _calendar_xhtml(calendar, say):
    paragraphs = [f"<p>{html.escape(line)}</p>" for line in calendar.summary]
    for (left, right), rows in calendar.tables():
        if not rows:
            continue
        headers = "".join(f'<th scope="col">{html.escape(say(label))}</th>' for label in (left, right))
        body = "".join(f'<tr><th scope="row">{html.escape(label)}</th><td>{html.escape(value)}</td></tr>'
                       for label, value in rows)
        paragraphs.append(f"<table><thead><tr>{headers}</tr></thead><tbody>{body}</tbody></table>")
    return "".join(paragraphs)


def _epub(path, title, atlas, sections, lang, say):
    from .manuscript.ebook import _Package, _ncx, _nav_body, _opf, _page

    book_id = "urn:uuid:" + str(uuid.uuid5(uuid.NAMESPACE_URL, "cartovox:world-bible:" + title))
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        archive.writestr("META-INF/container.xml",
            '<?xml version="1.0" encoding="UTF-8"?><container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
            '</rootfiles></container>')
        book = _Package(archive, lang)
        book.add("style.css", "body{line-height:1.5} figure{margin:1em 0} img{max-width:100%;height:auto}"
                 " table{margin:1em 0;border-collapse:collapse} td,th{padding:.3em .8em;text-align:left}"
                 " thead th{border-bottom:1px solid}",
                 "text/css", "css")

        def chapter(slug, heading, body):
            name = f"{slug}.xhtml"
            book.page(name, html.escape(heading), f"<h1>{html.escape(heading)}</h1>" + body)
            book.toc.append({"label": heading, "href": name, "children": []})
            return name

        chapter("title", title, f"<p>{html.escape(say('World Bible'))}</p>")
        plates = []
        for i, (caption, bits) in enumerate(atlas):
            ref = book.add(f"plate-{i}.jpg", bits, "image/jpeg", f"image-{i}")
            label = html.escape(say(caption), quote=True)
            plates.append(f'<figure><img src="{ref}" alt="{label}"/><figcaption>{label}</figcaption></figure>')
        chapter("atlas", say("Atlas plates"), "".join(plates))
        index = []
        for section, (label, rows) in enumerate(sections):
            slug = f"section-{section}"
            body = []
            for ordinal, (name, text) in enumerate(rows):
                anchor = f"entry-{ordinal}"
                if name:
                    body.append(f'<h2 id="{anchor}">{html.escape(name)}</h2>')
                    index.append((name, f"{slug}.xhtml#{anchor}"))
                if isinstance(text, _Calendar):
                    body.append(_calendar_xhtml(text, say))
                else:
                    for raw_line in str(text).splitlines():
                        clean_line = raw_line.strip()
                        if not clean_line:
                            continue
                        if clean_line.startswith("#"):
                            clean_line = clean_line.lstrip("#").strip()
                        clean_line = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", clean_line)
                        clean_line = re.sub(r"\[\[([^\]]+)\]\]", r"\1", clean_line)
                        body.append(f"<p>{html.escape(clean_line)}</p>")
            chapter(slug, say(label), "".join(body))
        if index:
            chapter("index", say("Index"), "<ul>" + "".join(
                f'<li><a href="{href}">{html.escape(name)}</a></li>'
                for name, href in sorted(index, key=lambda row: row[0].casefold())) + "</ul>")
        contents = say("Contents")
        book.add("nav.xhtml", _page(lang, html.escape(contents), _nav_body(book, contents)),
                 "application/xhtml+xml", "nav", "nav")
        book.add("toc.ncx", _ncx(book, book_id, title), "application/x-dtbncx+xml", "ncx")
        archive.writestr("OEBPS/content.opf", _opf({"title": title}, {}, lang, book_id, book, False, bool(atlas)))


def contents(world_dir, *, players=False, campaign_id=None, language="en"):
    """Use the edition's own sections, never an author index filtered in the browser."""
    lang = language if language in {"de", "fr", "es", "pt", "pl"} else "en"
    campaign = _campaign(world_dir, campaign_id) if players else None
    if players:
        if not campaign:
            raise KeyError("campaign")
        sections, _ = _player_sections(world_dir, campaign, lang)
    else:
        sections = _author_sections(world_dir, lang)
    return {"sections": [{"name": name, "count": len(rows),
                          "sample": [str(title) for title, _ in rows[:4] if title]}
                         for name, rows in sections if rows]}


def build(world_dir, *, format="pdf", players=False, campaign_id=None, language="en"):
    from .map_furniture import world_title
    from types import SimpleNamespace

    if format not in {"pdf", "epub"}:
        raise ValueError(Text("Choose PDF or EPUB."))
    lang = language if language in {"de", "fr", "es", "pt", "pl"} else "en"
    words = json.loads(_asset(WebAssets.default(), f"locales/{lang}.json"))["messages"]
    campaign = _campaign(world_dir, campaign_id) if players else None
    if campaign is None:
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        title = world_title(SimpleNamespace(summary=summary, world_dir=world_dir))
        sections, radius = _author_sections(world_dir, lang), 6371.0
    else:
        title = campaign["player_title"]
        sections, radius = _player_sections(world_dir, campaign, lang)
    sections = [(label, rows) for label, rows in sections if rows]
    atlas = list(_atlas(world_dir, campaign, radius))
    fd, path = tempfile.mkstemp(suffix=f".{format}")
    os.close(fd)
    try:
        if format == "pdf":
            _pdf(path, title, atlas, sections, lambda key: words.get(key, key))
        else:
            _epub(path, title, atlas, sections, lang, lambda key: words.get(key, key))
        if campaign is not None:
            current = _campaign(world_dir, campaign["id"])
            now = [(label, rows) for label, rows in _player_sections(world_dir, current, lang)[0] if rows]
            if campaign != current or now != sections:
                raise ValueError(Text("Player visibility changed during export. Try again."))
        return path
    except BaseException:
        Path(path).unlink(missing_ok=True)
        raise
