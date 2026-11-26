"""What's new in 1.0, and a first public release that no longer talks to testers.

A returning author's first launch of 1.0 opens What's new (web/whats-new.js)
in place of the welcome, once; a newcomer gets the welcome. The card follows
the welcome's rule: a close, a skip and its own path out. And nothing the
app shows still speaks of Delta builds, testers or access codes.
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
          onWhatsNew: version => shown.push(version) }});
        {script}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_whats_new_shows_once_after_an_earlier_build_and_not_to_a_newcomer():
    result = _tour("""
      // Someone new: the welcome, never What's new.
      const fresh = make();
      const newcomer = { offered: fresh.offer('1.0.0'), tour: fresh.isOpen(), whatsNew: shown.length };
      fresh.setOpen(false);
      // A Delta author: What's new instead of the welcome, once.
      records.clear();
      records.set(tour.SEEN_KEY, '0.9.18');
      const first = make();
      const returning = { offered: first.offer('1.0.0'), tour: first.isOpen(), whatsNew: shown.slice() };
      const again = make().offer('1.0.0');
      const later = { welcome: tour.welcomeFor('1.0.1', storage) };
      process.stdout.write(JSON.stringify({ newcomer, returning, again, later, shown,
        seen: records.get(tour.SEEN_KEY), whatsNewSeen: records.get(tour.WHATS_NEW_KEY) }));
    """)
    assert result["newcomer"] == {"offered": True, "tour": True, "whatsNew": 0}
    assert result["returning"] == {"offered": True, "tour": False, "whatsNew": ["1.0.0"]}
    assert result["again"] is False
    assert result["shown"] == ["1.0.0"]
    assert result["seen"] == "1.0.0" and result["whatsNewSeen"] == "1.0"
    # A later 1.0 build is the same release: its What's new has been seen,
    # and an author who has opened CartoVox before never gets the newcomer's
    # welcome again (1.0.1 showed it to everyone updating from 1.0); the
    # update's own small card says what it brought (update-card.js).
    assert result["later"] == {"welcome": "updated"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_welcome_chooses_by_release_not_by_build():
    result = _tour("""
      const ask = (seen, whatsNew, version) => {
        records.clear();
        if (seen) records.set(tour.SEEN_KEY, seen);
        if (whatsNew) records.set(tour.WHATS_NEW_KEY, whatsNew);
        return tour.welcomeFor(version, storage);
      };
      process.stdout.write(JSON.stringify({
        releases: ['1.0.0', '1.0.7', '1.0', '0.9.18', '', 'x'].map(tour.releaseOf),
        newcomer: ask(null, null, '1.0.0'),
        delta: ask('0.9.17', null, '1.0.0'),
        same: ask('1.0.0', '1.0', '1.0.0'),
        blank: ask('0.9.17', null, ''),
        noRelease: ask('0.9.16', null, '0.9.17'),
      }));
    """)
    assert result["releases"] == ["1.0", "1.0", "1.0", "0.9", "", ""]
    assert result["newcomer"] == "tour"
    assert result["delta"] == "whats-new"
    assert result["same"] is None
    assert result["blank"] is None
    # A release without a What's new shows a returning author its update
    # card, not the big What's new.
    assert result["noRelease"] == "updated"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_whats_new_waits_for_the_title_screen_and_the_welcome_is_on_it():
    """What's new is a card over the app, so it waits for the title screen
    to go. The welcome (1.0) is a card on the title screen itself: it opens
    at once, with nothing held back."""
    result = _tour("""
      let release = null;
      const hold = open => { release = open; };
      const welcome = tour.create({ document, storage, whenClear: hold });
      const offered = welcome.offer('1.0.0');
      const welcomeOpen = welcome.isOpen();
      const heldWelcome = release !== null;
      welcome.setOpen(false);
      records.clear();
      records.set(tour.SEEN_KEY, '0.9.18');
      const seenNews = [];
      const news = tour.create({ document, storage, whenClear: hold,
        onWhatsNew: version => seenNews.push(version) });
      news.offer('1.0.0');
      const before = seenNews.length;
      release();
      process.stdout.write(JSON.stringify({ offered, welcomeOpen, heldWelcome, before,
        after: seenNews.length }));
    """)
    assert result == {"offered": True, "welcomeOpen": True, "heldWelcome": False,
                      "before": 0, "after": 1}


def _whats_new():
    script = ("const w=require('./web/whats-new.js');"
              "process.stdout.write(JSON.stringify(w.FEATURES.map(f=>({id:f.id,title:f.title,"
              "text:f.text,needsWorld:f.needsWorld,art:f.art()}))));")
    result = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node loads the module")
def test_every_headline_of_1_0_has_a_card_a_picture_and_words_in_five_languages():
    features = _whats_new()
    assert [f["id"] for f in features] == [
        "constellations", "atlas", "regions", "biomes", "city", "disc", "flat", "streets"]
    catalogs = {lang: json.loads((WEB / "locales" / f"{lang}.json").read_text(encoding="utf-8"))["messages"]
                for lang in ("de", "fr", "es", "pt", "pl")}
    for feature in features:
        for key in (feature["title"], feature["text"]):
            for lang, messages in catalogs.items():
                assert key in messages, (lang, key)
        for src in re.findall(r'src="([^"]+)"', feature["art"]):
            assert (WEB / src).is_file(), src
            assert (WEB / src).stat().st_size < 200_000, src
        assert "<svg" in feature["art"] or "<img" in feature["art"]
    # The features that act on a world say so; the rest open without one.
    assert {f["id"] for f in features if f["needsWorld"]} == {"constellations", "atlas", "regions", "streets"}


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
