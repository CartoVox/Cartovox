"""The lore and pins wiki (FK-11): linked Markdown pages in a zip.

A small world with a Living History run in its Chronicle, an accepted trade
run, story pins, map pins and history pins becomes one page per era, realm,
settlement, trade run and pin. Every link reaches a page (and an event's
block id where it names one), file names are safe on every system whatever
the author called things, the zip is the same bytes every time, headings
follow the reader's language, years follow the world calendar (FK-12), and
the world is not touched.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import living_history_world as fixture  # noqa: E402

from world import calendar_eras, lore_wiki  # noqa: E402
from world import living_history as lh  # noqa: E402

LINK = re.compile(r"\[\[([^\]|#]+)(?:#\^([a-z0-9-]+))?\|[^\]]*\]\]")
EVIL = "../../etc/pass:wd*?"


def _hashes(folder: Path):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def base_world(tmp_path_factory):
    from tests.test_trade_history import PARAMS, SEED, richer_world
    from world.history_pins import save_pins
    from world.trade_history import simulate
    root = tmp_path_factory.mktemp("wiki")
    world = fixture.build(root / "world")
    # A realm and a town called things no file system keeps.
    lore = json.loads((world / "world_lore.json").read_text())
    lore["realms"][0]["name"] = EVIL
    lore["realms"][1]["name"] = "CON"
    (world / "world_lore.json").write_text(json.dumps(lore))
    lh.run_history(str(world), {"span": 100})
    # An accepted trade run, as publication files it.
    run = simulate(richer_world(root / "trade"), PARAMS, SEED)
    run["run_id"] = "a" * 32
    (world / "history" / "trade").mkdir(parents=True)
    (world / "history" / "trade" / f"{run['run_id']}.json").write_text(json.dumps(run))
    # Story pins (one a great work), map pins and history pins.
    overrides = {"custom_pois": [
        {"id": "edit_story_1", "name": "The Drowned Bell", "lat": 12.5, "lon": -40.25, "kind": "shrine",
         "description": "# not a heading\nBells under the sea.", "magical": True},
        {"id": "edit_story_2", "name": "the drowned bell", "lat": 1, "lon": 2, "kind": "landmark"},
        {"id": "edit_story_3", "name": "x" * 300, "lat": 0, "lon": 0}]}
    (world / "overrides.json").write_text(json.dumps(overrides))
    (world / "world_hotspots.json").write_text(json.dumps({"version": 1, "revision": 1, "pins": [
        {"id": "h1", "label": "AUX", "lat": 3, "lon": 4, "note": "Opens the harbour scene.",
         "target": {"kind": "article", "title": "Harbour", "name": "Harbour"}}]}))
    save_pins(str(world), [{"kind": "realm_endures", "realm": lore["realms"][2]["id"], "note": "the book needs it"},
                           {"kind": "realm_ends", "realm": lore["realms"][3]["id"], "year": 60}])
    return world


@pytest.fixture
def world(base_world, tmp_path):
    target = tmp_path / "world"
    shutil.copytree(base_world, target)
    return target


def _zip_pages(body: bytes):
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        return {info.filename: archive.read(info).decode("utf-8") for info in archive.infolist()}, archive.infolist()


def test_the_wiki_is_the_same_bytes_every_time_and_touches_nothing(world):
    before = _hashes(world)
    first = lore_wiki.wiki_zip(str(world))
    assert lore_wiki.wiki_zip(str(world)) == first
    assert _hashes(world) == before
    pages, infos = _zip_pages(first)
    assert [info.filename for info in infos] == sorted(pages)
    assert {info.date_time for info in infos} == {lore_wiki.ZIP_DATE}


def test_one_page_per_era_realm_settlement_trade_run_and_pin(world):
    pages = lore_wiki.pages(str(world))
    folders = {path.split("/")[0] for path in pages if "/" in path}
    assert folders == {"Eras", "Realms", "Settlements", "Trade runs", "Pins"}
    assert "Index.md" in pages
    eras = json.loads((world / "historical_map.json").read_text())["eras"]
    assert sum(path.startswith("Eras/") for path in pages) == len(eras) >= 1
    run = json.loads((world / "history_run.json").read_text())
    realm_pages = {path for path in pages if path.startswith("Realms/")}
    assert len(realm_pages) >= len(run["realms"])
    assert sum(path.startswith("Trade runs/") for path in pages) == 1
    trade = next(text for path, text in pages.items() if path.startswith("Trade runs/"))
    assert "type: \"trade-run\"" in trade and "## Great works" in trade
    # Great works and ruins land on their settlements' pages.
    assert any("## Great works" in text for path, text in pages.items() if path.startswith("Settlements/"))
    # Two story pins whose names differ only in case get two pages.
    pins = sorted(path for path in pages if path.startswith("Pins/"))
    assert "Pins/The Drowned Bell.md" in pins and "Pins/the drowned bell (2).md" in pins
    bell = pages["Pins/The Drowned Bell.md"]
    assert "location: [12.5, -40.25]" in bell and "magical: true" in bell
    # Author text never becomes a heading or front matter.
    assert "\\# not a heading" in bell
    history = next(text for path, text in pages.items() if path.startswith("Pins/History pins"))
    assert "never falls (the book needs it)" in history and "ends in year 60" in history


def test_every_link_reaches_a_page_and_every_block_it_names(world):
    pages = lore_wiki.pages(str(world))
    links = 0
    for path, text in pages.items():
        for target, block in LINK.findall(text):
            links += 1
            assert f"{target}.md" in pages, (path, target)
            if block:
                assert f"^{block}" in pages[f"{target}.md"], (path, target, block)
    assert links > 50
    # Each realm the run knew links to the events it took part in.
    realm = next(text for path, text in pages.items() if path.startswith("Realms/") and "## Events" in text)
    assert "#^ev-" in realm


@pytest.mark.parametrize("name, expected", [
    ("../../etc/passwd", "etc passwd"),
    ("..", "Untitled"),
    (" . ", "Untitled"),
    ("CON", "CON (page)"),
    ("nul.txt", "nul (page).txt"),
    ("a/b\\c:d*e?f\"g<h>i|j", "a b c d e f g h i j"),
    ("[[Link]] #tag ^block", "Link tag block"),
    ("Cafe\u0301 ", "Caf\u00e9"),
    ("tab\tand\nnewline", "tab and newline"),
])
def test_names_are_safe_on_every_system(name, expected):
    assert lore_wiki.safe_name(name) == expected


def test_long_names_are_cut_and_every_zip_entry_is_a_safe_relative_path(world):
    assert len(lore_wiki.safe_name("y" * 500)) == lore_wiki.MAX_NAME
    pages, infos = _zip_pages(lore_wiki.wiki_zip(str(world)))
    for info in infos:
        name = info.filename
        assert not name.startswith(("/", "\\")) and ":" not in name and "\\" not in name
        parts = name.split("/")
        assert len(parts) <= 2 and all(part not in ("", ".", "..") for part in parts)
        assert all(len(part) <= lore_wiki.MAX_NAME + 3 for part in parts)
    # The realms named "../../etc/pass:wd*?" and "CON" got pages of their own.
    assert "Realms/etc pass wd.md" in pages and "Realms/CON (page).md" in pages
    assert "# ../../etc/pass:wd*?" in pages["Realms/etc pass wd.md"]
    with pytest.raises(ValueError):
        lore_wiki._check_path("../x.md")
    with pytest.raises(ValueError):
        lore_wiki._check_path("a/b/c.md")


def test_headings_and_folders_follow_the_readers_language(world):
    seen = {}
    for lang in ("en", "de", "fr", "es", "pt", "pl"):
        pages = lore_wiki.pages(str(world), lang)
        folders = sorted({path.split("/")[0] for path in pages if "/" in path})
        index = next(text for path, text in pages.items() if "/" not in path)
        seen[lang] = (tuple(folders), index.split("\n## ")[1].split("\n")[0])
        # The same pages, whatever the language.
        assert len(pages) == len(lore_wiki.pages(str(world)))
    assert len({row for row in seen.values()}) == 6, seen
    assert seen["de"][1] == "Epochen" and "Reiche" in seen["de"][0]
    assert seen["pt"][1] == "Épocas"


def test_years_follow_the_world_calendar_and_keep_their_numbers(world):
    plain = lore_wiki.pages(str(world))
    era = next(text for path, text in plain.items() if path.startswith("Eras/"))
    assert 'years: "0–99"' in era and "start_year: 0" in era
    calendar_eras.save(str(world), {"eras": [{"name": "the Third Age", "short": "TA", "start": 0, "first": 1204}]})
    reckoned = lore_wiki.pages(str(world))
    era = next(text for path, text in reckoned.items() if path.startswith("Eras/"))
    assert 'years: "1204–1303 TA"' in era and "start_year: 0" in era
    assert "# Years 1204–1303 TA:" in era
    index = next(text for path, text in reckoned.items() if "/" not in path)
    assert "history year 0 is 1204 TA" in index and 'calendar: "the Third Age from history year 0' in index
    history = next(text for path, text in reckoned.items() if path.startswith("Pins/History pins"))
    assert "ends in year 1264 TA" in history


def test_a_world_with_no_history_still_has_an_index(tmp_path):
    world = tmp_path / "empty"
    world.mkdir()
    pages = lore_wiki.pages(str(world))
    assert set(pages) == {"Index.md", "Pins/History pins.md"}
    assert "None yet." in pages["Index.md"]


def test_the_route_answers_a_zip_and_no_pin_cap_was_raised(world, tmp_path):
    from studio_routes.parsers import BinaryResponse
    from studio_routes.world_exports import get_lore_wiki
    from world import history_pins, world_hotspots
    answer = get_lore_wiki("w", str(world), {"lang": ["fr"]}, {})
    assert isinstance(answer, BinaryResponse) and answer.content_type == "application/zip"
    assert answer.download_name.endswith("_lore_wiki.zip")
    pages, _infos = _zip_pages(answer.body)
    assert any(path.startswith("Royaumes/") for path in pages)
    # The wiki raised no cap; hotspots went to 25,000 with view culling
    # (a2c6c35c6), on their own.
    assert history_pins.MAX_PINS == 200 and world_hotspots.MAX_PINS == 25000
