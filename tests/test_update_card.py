"""After an update: "Updated to CartoVox {version}" (web/update-card.js).

Who gets it is first-run-tour.js's welcomeFor: someone new gets the welcome,
an author who last ran an earlier build gets the update card (with "Take the
tour" when this version's What's new has not been seen), the same build
again gets nothing.
What it lists is every bundled notes file since the build last run, and its
highlights are the "## Highlights" section kept at the top of those notes.
"""

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from desktop import release_notes as notes
from desktop.version import APP_VERSION, version_tuple


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
NOTES = ROOT / ".github" / "release-notes"
needs_node = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


def _node(script):
    source = textwrap.dedent(f"""
        const tour = require({json.dumps((WEB / 'first-run-tour.js').as_posix())});
        const card = require({json.dumps((WEB / 'update-card.js').as_posix())});
        const records = new Map();
        const storage = {{ getItem: key => (records.has(key) ? records.get(key) : null),
          setItem: (key, value) => records.set(key, String(value)),
          removeItem: key => records.delete(key) }};
        const root = {{ attributes: new Map([['data-title-screen', 'shown']]),
          getAttribute(name) {{ return this.attributes.get(name) ?? null; }},
          setAttribute(name, value) {{ this.attributes.set(name, String(value)); }},
          hasAttribute(name) {{ return this.attributes.has(name); }},
          removeAttribute(name) {{ this.attributes.delete(name); }} }};
        const document = {{ documentElement: root, getElementById: () => null,
          activeElement: null, addEventListener() {{}}, querySelectorAll: () => [] }};
        const updates = [];
        const make = () => tour.create({{ document, storage,
          onUpdated: (previous, version, offer) => updates.push([previous, version, offer.tour]) }});
        {script}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@needs_node
def test_who_gets_the_card():
    result = _node("""
      const ask = (seen, version, whatsNewSeen = '1.0') => {
        records.clear();
        if (seen) records.set(tour.SEEN_KEY, seen);
        if (whatsNewSeen) records.set(tour.WHATS_NEW_KEY, whatsNewSeen);
        return tour.welcomeFor(version, storage);
      };
      process.stdout.write(JSON.stringify({
        newcomer: ask(null, '1.1', null),
        same: ask('1.1', '1.1'),
        older: ask('1.0.1', '1.1'),
        minor: ask('1.0.1', '1.1'), patch: ask('1.1', '1.1.1'),
        skipped: ask('1.0.0', '1.1'),
        tenth: ask('1.0.9', '1.0.10'),
        // An older build opened again is not an update.
        downgrade: ask('1.1', '1.0.1'),
        // Nothing to compare against: nothing to say.
        unknown: ask('unknown', '1.1'),
        // A Delta author updating gets the card too: the tour is offered on it.
        delta: ask('0.9.18', '1.1', null),
      }));
    """)
    assert result == {"newcomer": "tour", "same": None, "older": "updated",
                      "skipped": "updated", "tenth": "updated", "minor": "updated", "patch": "updated",
                      "downgrade": "returning", "unknown": "returning",
                      "delta": "updated"}


@needs_node
def test_it_is_offered_once_per_version_and_never_with_the_welcome():
    result = _node("""
      records.set(tour.SEEN_KEY, '1.0.0');
      records.set(tour.WHATS_NEW_KEY, '1.0');
      const first = make();
      const offered = first.offer(tour.WHATS_NEW_EDITION);
      const welcome = first.isOpen() || root.hasAttribute(tour.WELCOME_ATTRIBUTE);
      const again = make().offer(tour.WHATS_NEW_EDITION);
      // Someone new is welcomed and never told about an update.
      records.clear();
      const fresh = make();
      const newcomer = fresh.offer(tour.WHATS_NEW_EDITION);
      process.stdout.write(JSON.stringify({ offered, welcome, again, updates, edition: tour.WHATS_NEW_EDITION,
        newcomer, newcomerOpen: fresh.isOpen() }));
    """)
    assert result["offered"] is True
    assert result["welcome"] is False
    assert result["again"] is False
    # The card is told the build last run, so it can list what came since,
    # and that it offers the tour: the 1.0 tour was seen, this edition's was not.
    assert result["updates"] == [["1.0.0", result["edition"], True]]
    assert result["newcomer"] is True and result["newcomerOpen"] is True


@needs_node
def test_without_the_card_an_update_is_quiet_and_counted_seen():
    result = _node("""
      records.set(tour.SEEN_KEY, '1.0.1');
      records.set(tour.WHATS_NEW_KEY, '1.0');
      const quiet = tour.create({ document, storage });
      const offered = quiet.offer('1.1');
      process.stdout.write(JSON.stringify({ offered, seen: records.get(tour.SEEN_KEY) }));
    """)
    assert result == {"offered": False, "seen": "1.1"}


@needs_node
def test_skipped_versions_list_every_notes_file_between():
    """From 0.9.16 to the current build: every bundled notes file after the
    one last run, up to this build, newest first; upcoming notes are not a
    release."""
    history = notes.release_history()
    shipped = json.dumps([{"version": note["version"]} for note in history["releases"]])
    result = _node(f"""
      const releases = {shipped};
      process.stdout.write(JSON.stringify({{
        since: card.releasesSince(releases, '0.9.16', {json.dumps(APP_VERSION)}).map(n => n.version),
        one: card.releasesSince(releases, '1.0.1', '1.1').map(n => n.version),
        none: card.releasesSince(releases, {json.dumps(APP_VERSION)}, {json.dumps(APP_VERSION)}).length,
        order: ['1.0.10', '1.0.9', '1.0.9', '0.9.18'].map((v, i, all) => card.compareVersions(v, all[(i + 1) % 4])),
      }}));
    """)
    current = version_tuple(APP_VERSION)
    files = sorted((path.stem.removeprefix("v") for path in NOTES.glob("v*.txt")
                    if (0, 9, 16) < version_tuple(path.stem) <= current), key=version_tuple, reverse=True)
    assert result["since"] == files
    assert len(result["since"]) >= 4
    assert result["one"] == ["1.1"]
    assert result["none"] == 0
    assert result["order"] == [1, 0, 1, -1]


@needs_node
def test_highlights_come_from_the_newest_version_that_has_them():
    result = _node("""
      const list = [{ version: '1.0.3', highlights: [] },
                    { version: '1.1', highlights: ['a', 'b', 'c', 'd', 'e', 'f'] },
                    { version: '1.0.1', highlights: ['old'] }];
      process.stdout.write(JSON.stringify({
        borrowed: card.highlightsFor(list),
        none: card.highlightsFor([{ version: '1.0.1' }]),
      }));
    """)
    assert result == {"borrowed": ["a", "b", "c", "d", "e"], "none": []}


@needs_node
def test_card_keeps_short_headlines_and_leaves_long_details_in_the_reader():
    result = _node("""
      const detail = 'This is a full release note. '.repeat(8);
      const highlights = ['Planet and ring: ' + detail, detail, 'Import: keep your maps', 'New maps.'];
      process.stdout.write(JSON.stringify({shown:card.highlightsFor([{highlights}]), source:highlights.length}));
    """)
    assert result == {"shown": ["Planet and ring", "Import: keep your maps", "New maps."], "source": 4}


def test_the_highlights_are_read_from_their_section_of_the_notes():
    body = textwrap.dedent("""\
        Intro.

        ## Highlights

        - One short line.
        - A highlight that wraps
          onto a second line.

        ## Create

        - Not a highlight.
    """)
    assert notes.release_highlights(body) == [
        "One short line.", "A highlight that wraps onto a second line."]
    assert notes.release_highlights("## Create\n\n- a") == []


def test_this_release_has_three_to_five_translated_highlights():
    note = next(note for note in notes.release_history()["releases"]
                if note["version"] == APP_VERSION)
    assert 3 <= len(note["highlights"]) <= 5
    catalog = json.loads((WEB / "locales" / "de.json").read_text(encoding="utf-8"))["messages"]
    for line in note["highlights"]:
        # One line each: a card of five, not a page.
        assert len(line) <= 80, line
        assert catalog.get(line) and catalog[line] != line, line


def test_the_card_is_loaded_on_demand_and_says_everything_through_t():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert re.search(r'<script src="update-card.js" defer type="application/x-cartovox-workspace"'
                     r' data-workspace-asset="update-card"></script>', index)
    shell = (WEB / "app-shell.js").read_text(encoding="utf-8")
    assert "ensure('update-card')" in shell and "onUpdated:" in shell
    # The tour is offered on the card and never opened by itself after an update.
    assert "onTour: tour ?" in shell and "onWhatsNew" not in shell
    source = (WEB / "update-card.js").read_text(encoding="utf-8")
    assert "data-panel-close" in source and "t('Close update card')" in source
    assert "data-update-card-tour" in source and "t('Take the tour')" in source
    # A column sized by a picture is what clipped the welcome on WebKit.
    css = (WEB / "title-screen.css").read_text(encoding="utf-8")
    block = css[css.index(".update-card {"):]
    assert "<img" not in source and "grid-template-columns: auto" not in block
