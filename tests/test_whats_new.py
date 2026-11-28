"""What's new in the running version, and a public release that no longer talks to testers.

What's new (web/whats-new.js) is written for one version, its edition
(first-run-tour.js WHATS_NEW_EDITION). After an update the update card offers
it with "Take the tour", once per edition; it never opens by itself, and a
newcomer gets the welcome. The card follows the welcome's rule: a close, a
skip and its own path out. And nothing the app shows still speaks of Delta
builds, testers or access codes.
"""
import csv
import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
NODE = shutil.which("node")


def _tour(script):
    """Run `script` with the welcome's module, a fake page and a fake store."""
    module = (WEB / "first-run-tour.js").as_posix()
    source = textwrap.dedent(f"""
        const tour = require({json.dumps(module)});
        const node = id => ({{ id, textContent: '', innerHTML: '', disabled: false,
          classList: {{ add() {{}}, remove() {{}}, toggle() {{}}, contains: () => false }},
          setAttribute() {{}}, getAttribute: () => null, addEventListener() {{}},
          focus() {{}}, querySelectorAll: () => [] }});
        const nodes = {{}};
        /* The title screen is up: the welcome is a card on it. */
        const attributes = new Map([['data-title-screen', 'shown']]);
        const documentElement = {{ getAttribute: name => attributes.get(name) ?? null,
          setAttribute: (name, value) => attributes.set(name, String(value)),
          hasAttribute: name => attributes.has(name), removeAttribute: name => attributes.delete(name) }};
        const document = {{ documentElement, getElementById: id => (nodes[id] ||= node(id)),
          activeElement: null, addEventListener() {{}}, querySelectorAll: () => [] }};
        const records = new Map();
        const storage = {{ getItem: key => (records.has(key) ? records.get(key) : null),
          setItem: (key, value) => records.set(key, String(value)),
          removeItem: key => records.delete(key) }};
        const shown = [];
        const make = () => tour.create({{ document, storage,
          onUpdated: (previous, version, offer) => shown.push([previous, version, offer.tour]) }});
        {script}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_update_offers_the_tour_on_its_card_and_a_newcomer_gets_the_welcome():
    result = _tour("""
      // Someone new: the welcome, never the update card.
      const fresh = make();
      const newcomer = { offered: fresh.offer('1.1'), tour: fresh.isOpen(), updates: shown.length };
      fresh.setOpen(false);
      // A Delta author, and an author who read the 1.0 tour: the card, with
      // Take the tour, and never the welcome.
      records.clear();
      records.set(tour.SEEN_KEY, '0.9.18');
      const delta = { offered: make().offer('1.1'), welcome: false };
      records.clear();
      records.set(tour.SEEN_KEY, '1.0.1');
      records.set(tour.WHATS_NEW_KEY, '1.0');
      const first = make();
      const returning = { offered: first.offer('1.1'), tour: first.isOpen() };
      const again = make().offer('1.1');
      process.stdout.write(JSON.stringify({ newcomer, delta, returning, again, shown,
        seen: records.get(tour.SEEN_KEY) }));
    """)
    assert result["newcomer"] == {"offered": True, "tour": True, "updates": 0}
    assert result["returning"] == {"offered": True, "tour": False}
    assert result["again"] is False
    assert result["shown"] == [["0.9.18", "1.1", True], ["1.0.1", "1.1", True]]
    assert result["seen"] == "1.1"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_tour_is_offered_once_per_edition():
    result = _tour("""
      const ask = (previous, version, shownEdition) => {
        records.clear();
        if (shownEdition) records.set(tour.WHATS_NEW_KEY, shownEdition);
        return tour.offersTour(previous, version, storage);
      };
      const edition = tour.WHATS_NEW_EDITION;
      // A minor edition is spelled with two numbers (1.1); its patch is 0.
      const [major, minor, patch = 0] = edition.split('.').map(Number);
      const before = patch > 0 ? `${major}.${minor}.${patch - 1}` : `${major}.${minor - 1}.9`;
      const after = `${major}.${minor}.${patch + 1}`;
      const answers = {
        update: ask(before, edition, null),
        // The 1.0 tour was keyed by release: a later edition is still unseen.
        sawOld: ask(before, edition, '1.0'),
        sawThis: ask(before, edition, edition),
        // A later version with no tour of its own offers nothing new...
        later: ask(edition, after, null),
        // ...but skipping straight past this one still offers it.
        skipped: ask(before, after, null),
        // A build older than the edition has no cards for it.
        older: ask(`${major}.${minor - 1}.0`, before, null),
        unknown: ask('unknown', edition, null),
      };
      records.clear();
      tour.markWhatsNewSeen(storage);
      process.stdout.write(JSON.stringify({ answers, edition, marked: records.get(tour.WHATS_NEW_KEY) }));
    """)
    assert result["answers"] == {"update": True, "sawOld": True, "sawThis": False, "later": False,
                                 "skipped": True, "older": False, "unknown": False}
    assert result["marked"] == result["edition"]


def test_every_label_names_the_version_the_tour_is_written_for():
    """The tour names the version its cards were written for: the update
    card's offer, Help, the palette and the desktop menu all read it. A
    smaller release may keep the last release's cards (owner 2026-11-26),
    so the edition may trail the running version but never pass it."""
    from desktop.version import APP_VERSION
    tour = (WEB / "first-run-tour.js").read_text(encoding="utf-8")
    edition = re.search(r"WHATS_NEW_EDITION = '([\d.]+)'", tour).group(1)
    as_tuple = lambda text: tuple(int(part) for part in text.split("."))  # noqa: E731
    assert as_tuple(edition) <= as_tuple(APP_VERSION)
    menu = (ROOT / "desktop" / "app_menu.py").read_text(encoding="utf-8")
    assert f'item("What’s New in CartoVox {edition}", "page:act:whats-new")' in menu
    assert "WHATS_NEW_EDITION" in (WEB / "command-actions.js").read_text(encoding="utf-8")
    assert "WHATS_NEW_EDITION" in (WEB / "app-help.js").read_text(encoding="utf-8")
    assert "#manual-modal [data-open-whats-new]" in (WEB / "app-help.js").read_text(encoding="utf-8")
    assert "What’s new in 1.0<" not in INDEX and "CartoVox 1.0\"" not in INDEX


def _whats_new():
    script = ("const w=require('./web/whats-new.js');"
              "process.stdout.write(JSON.stringify(w.FEATURES.map(f=>({id:f.id,title:f.title,"
              "text:f.text,needsWorld:f.needsWorld,art:f.art()}))));")
    result = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node loads the module")
def test_every_headline_has_a_card_a_picture_and_words_in_five_languages():
    features = _whats_new()
    assert [f["id"] for f in features] == [
        "discover", "underworld", "cataclysm", "explore3d", "city", "war", "tongues", "props",
        "canvas", "search", "focus"]
    catalogs = {lang: json.loads((WEB / "locales" / f"{lang}.json").read_text(encoding="utf-8"))["messages"]
                for lang in ("de", "fr", "es", "pt", "pl")}
    source = (WEB / "whats-new.js").read_text(encoding="utf-8")
    for feature in features:
        for key in (feature["title"], feature["text"]):
            for lang, messages in catalogs.items():
                assert key in messages and messages[key] != key, (lang, key)
        # Three plain sentences.
        assert len(re.findall(r"[.!?](?:\s|$)", feature["text"])) == 3, feature["id"]
        for src in re.findall(r'(?:src|href)="([^"$]+)"', feature["art"]):
            assert (WEB / src).is_file(), src
            assert (WEB / src).stat().st_size < 200_000, src
        assert "<svg" in feature["art"]
        # Every card has a Show me.
        assert re.search(rf"\n        async {feature['id']}\(", source), feature["id"]
    # The features that act on a world say so; the rest open without one.
    assert {f["id"] for f in features if not f["needsWorld"]} == {"discover", "city", "search", "focus"}
    # The pictures made for the tour stay small, and every one is used.
    made = sorted((WEB / "whats-new").glob("*.webp"))
    assert sum(path.stat().st_size for path in made) <= 400_000
    for path in made:
        assert f"whats-new/{path.name}" in source, path.name


def test_the_card_never_traps_and_loads_only_when_asked_for():
    modal = INDEX[INDEX.index('id="whats-new-modal"'):INDEX.index('id="manual-modal"')]
    assert 'data-panel-close' in modal and 'aria-label="Close What’s new"' in modal
    for control in ('id="whats-new-skip"', 'id="whats-new-own"', 'id="whats-new-show"',
                    'data-open-app-settings-section="releases"'):
        assert control in modal, control
    assert re.search(r'<script src="whats-new\.js" defer type="application/x-cartovox-workspace" '
                     r'data-workspace-asset="whats-new"></script>', INDEX)
    # Help, the title screen, the palette and the desktop Help menu all reach it.
    assert INDEX.count("data-open-whats-new") >= 2
    assert "act:whats-new" in (WEB / "command-actions.js").read_text(encoding="utf-8")
    assert '"page:act:whats-new"' in (ROOT / "desktop" / "app_menu.py").read_text(encoding="utf-8")


def test_the_title_screens_tips_are_a_closed_chip_off_the_planet():
    foot = INDEX[INDEX.index('<footer class="title-foot">'):INDEX.index("</footer>", INDEX.index('<footer class="title-foot">'))]
    assert 'id="title-tip-toggle"' in foot and 'aria-expanded="false"' in foot
    assert re.search(r'<p class="title-tip-line" id="title-tip-line" hidden>', foot)
    assert 'id="title-tip-hide"' in foot


# --- no tester wording in a public release ----------------------------------

RELEASE_WORDS = re.compile(r"Delta (?:V\d|build|release|tester)|access code|\btesters?\b", re.I)


def _visible_index_text():
    text = re.sub(r"<!--.*?-->", " ", INDEX, flags=re.S)
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", text, flags=re.S | re.I)
    return re.sub(r"<[^>]+>", " ", text)


def test_no_delta_or_access_code_words_in_the_shipped_interface():
    with (ROOT / "tools" / "localisation" / "messages.tsv").open(encoding="utf-8", newline="") as handle:
        english = [row[0] for row in csv.reader(handle, delimiter="\t") if row]
    said = [key for key in english if RELEASE_WORDS.search(key)]
    assert said == [], said
    page = RELEASE_WORDS.findall(_visible_index_text())
    assert page == [], page
    attributes = [value for value in re.findall(r'(?:aria-label|title|placeholder|data-tip)="([^"]*)"', INDEX)
                  if RELEASE_WORDS.search(value)]
    assert attributes == [], attributes
