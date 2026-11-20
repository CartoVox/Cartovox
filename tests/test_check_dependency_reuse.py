"""Cold Checks reuse and cross-reference invalidation."""
import json
import os

from world.manuscript import create_book, create_chapter
from world.manuscript.check_coverage import input_fingerprint
from world.manuscript import continuity_checks


def test_generated_page_in_place_invalidates_saved_vocabulary(tmp_path, monkeypatch):
    world = tmp_path / "world"
    page = world / "codex" / "_generated" / "Lands" / "Ford.md"
    page.parent.mkdir(parents=True)
    page.write_text("morrow")
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "app-data"))
    world = str(world)
    original = continuity_checks._read_vault_vocabulary
    scans = []

    def scan(*args):
        scans.append(True)
        return original(*args)

    monkeypatch.setattr(continuity_checks, "_read_vault_vocabulary", scan)
    assert continuity_checks.vault_vocabulary(world) == {"morrow"}
    continuity_checks._VAULT_WORDS.clear()
    assert continuity_checks.vault_vocabulary(world) == {"morrow"}
    assert len(scans) == 1
    assert sorted(p for p in (tmp_path / "world").rglob("*") if p.is_file()) == [page]

    before = page.stat()
    page.write_text("harrow")
    os.utime(page, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert page.stat().st_size == before.st_size
    assert continuity_checks.vault_vocabulary(world) == {"harrow"}
    assert len(scans) == 2


def test_checks_follow_only_linked_figures_and_read_other_books(tmp_path):
    world = str(tmp_path)
    create_book(world, "Prior Book")
    create_chapter(world, "Prior Book", "A lost crossing", markdown="Onward.")
    create_book(world, "Sequel")
    create_chapter(world, "Sequel", "Begin",
                   markdown="Read [[A lost crossing]] or ![[01_relief.png]].")
    fingerprint = input_fingerprint(world, "Sequel")

    (tmp_path / "02_biomes.png").write_bytes(b"unrelated render")
    assert input_fingerprint(world, "Sequel") == fingerprint
    (tmp_path / "01_relief.png").write_bytes(b"linked render")
    linked = input_fingerprint(world, "Sequel")
    assert linked != fingerprint

    previous = tmp_path / "codex" / "novels" / "Prior Book"
    (previous / "A lost crossing.md").rename(previous / "A named crossing.md")
    assert input_fingerprint(world, "Sequel") != linked


def test_checks_fingerprint_includes_standing_facts_from_the_previous_book(tmp_path):
    world = str(tmp_path)
    create_book(world, "Prior Book")
    create_chapter(world, "Prior Book", "Begin", markdown="Before.")
    create_book(world, "Sequel")
    books = tmp_path / "codex" / "novels"
    earlier_path = books / "Prior Book" / "manuscript.json"
    sequel_path = books / "Sequel" / "manuscript.json"
    earlier = json.loads(earlier_path.read_text())
    sequel = json.loads(sequel_path.read_text())
    sequel["series_follows"] = "Prior Book"
    sequel_path.write_text(json.dumps(sequel))
    earlier["character_facts"] = [{"character": "Asha", "fact": "home", "value": "Ford", "from": "Begin"}]
    earlier_path.write_text(json.dumps(earlier))
    old = input_fingerprint(world, "Sequel")
    stamp = earlier_path.stat()
    earlier_path.write_text(earlier_path.read_text().replace('"Ford"', '"Vale"'))
    os.utime(earlier_path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert input_fingerprint(world, "Sequel") != old
