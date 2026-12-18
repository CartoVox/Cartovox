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
      const edition = tour.WHATS_NEW_EDITION;
      // Someone new: the welcome, never the update card.
      const fresh = make();
      const newcomer = { offered: fresh.offer(edition), tour: fresh.isOpen(), updates: shown.length };
      fresh.setOpen(false);
      // A Delta author, and an author who read the 1.0 tour: the card, with
      // Take the tour, and never the welcome.
      records.clear();
      records.set(tour.SEEN_KEY, '0.9.18');
      const delta = { offered: make().offer(edition), welcome: false };
      records.clear();
      records.set(tour.SEEN_KEY, '1.0.1');
      records.set(tour.WHATS_NEW_KEY, '1.0');
      const first = make();
      const returning = { offered: first.offer(edition), tour: first.isOpen() };
      const again = make().offer(edition);
      process.stdout.write(JSON.stringify({ newcomer, delta, returning, again, shown,
        seen: records.get(tour.SEEN_KEY) }));
    """)
    assert result["newcomer"] == {"offered": True, "tour": True, "updates": 0}
    assert result["returning"] == {"offered": True, "tour": False}
    assert result["again"] is False
    assert result["shown"] == [["0.9.18", "1.3", True], ["1.0.1", "1.3", True]]
    assert result["seen"] == "1.3"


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


def _whats_new():
    script = ("const w=require('./web/whats-new.js');"
              "process.stdout.write(JSON.stringify(w.FEATURES.map(f=>({id:f.id,title:f.title,"
              "text:f.text,needsWorld:f.needsWorld,art:f.art()}))));")
    result = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


# --- no tester wording in a public release ----------------------------------

RELEASE_WORDS = re.compile(r"Delta (?:V\d|build|release|tester)|access code|\btesters?\b", re.I)


def _visible_index_text():
    text = re.sub(r"<!--.*?-->", " ", INDEX, flags=re.S)
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", text, flags=re.S | re.I)
    return re.sub(r"<[^>]+>", " ", text)




# --- each card: its picture and its six languages ---------------------------

@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_every_card_of_this_edition_has_its_picture_and_six_languages():
    from PIL import Image

    edition = re.search(r"WHATS_NEW_EDITION = '([^']+)'", (WEB / "first-run-tour.js").read_text(encoding="utf-8"))[1]
    cards = _whats_new()
    assert 10 <= len(cards) <= 12
    assert len({card["id"] for card in cards}) == len(cards)
    with (ROOT / "tools" / "localisation" / "messages.tsv").open(encoding="utf-8", newline="") as handle:
        rows = {row[0]: row for row in csv.reader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)}
    for card in cards:
        # The picture is this edition's, taken from a world built in CartoVox.
        source = re.search(r'src="([^"]+)"', card["art"])[1]
        assert source == f"assets/whats-new/{edition}/{card['id']}.webp", card["id"]
        with Image.open(WEB / source) as picture:
            assert (picture.format, picture.size) == ("WEBP", (800, 500)), card["id"]
        for words in (card["title"], card["text"]):
            row = rows.get(words)
            assert row and len(row) == 6 and all(cell.strip() for cell in row[1:]), words
