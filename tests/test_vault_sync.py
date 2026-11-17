"""An Obsidian vault exported, edited outside CartoVox, and brought back."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import shutil
import zipfile
from pathlib import Path

import pytest

from tests.professionalization_world import build_professionalization_world
from world import vault_sync
from world.codex import pack_codex_vault
from world.lore_override import get_lore_overrides, reapply_to_world, save_lore_overrides


def _world(tmp_path):
    world = build_professionalization_world(tmp_path / "library", world_id="w1")
    reapply_to_world(str(world))
    notes = world / "codex" / "Notes"
    notes.mkdir(parents=True)
    (notes / "Heroes.md").write_text("# Heroes\n\nAda holds the bridge.\n", encoding="utf-8")
    (notes / "Rivals.md").write_text("# Rivals\n\nThe Eastmark envoy.\n", encoding="utf-8")
    return world


def _unzip(archive_path, into):
    with zipfile.ZipFile(archive_path) as bundle:
        bundle.extractall(into)
    return Path(into) / "Compendium"


def _zip(folder) -> str:
    """The vault folder zipped the way an author would: the folder itself at the top."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for path in sorted(Path(folder).rglob("*")):
            if path.is_file():
                bundle.write(path, "My vault/" + path.relative_to(folder).as_posix())
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _edit(path: Path, old: str, new: str):
    text = path.read_text(encoding="utf-8")
    assert old in text, (old, text)
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def _digest(path: Path) -> str:
    """A file's content; an archive's by its members, not its clock.

    A rebuild writes realm_handbooks.zip again, and each entry carries the
    time its page was written, to two seconds: under load an undo that
    changed nothing crossed one and the archive's bytes moved."""
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as archive:
            members = sorted((info.filename, archive.read(info)) for info in archive.infolist())
        return hashlib.sha256(repr(members).encode()).hexdigest()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _files(world) -> dict:
    return {path.relative_to(world).as_posix(): _digest(path)
            for path in sorted(Path(world).rglob("*")) if path.is_file()}


def test_an_untouched_world_exports_the_same_vault_with_its_record(tmp_path):
    world = _world(tmp_path)
    codex = world / "codex"
    # The pack as it was before the record: a sorted walk of the folder.
    expected = {}
    for root, dirs, files in os.walk(codex):
        dirs.sort()
        for name in sorted(files):
            full = Path(root) / name
            expected["Compendium/" + full.relative_to(codex).as_posix()] = full.read_bytes()
    first = pack_codex_vault(str(world), str(tmp_path / "one.zip"))
    with zipfile.ZipFile(first) as bundle:
        names = bundle.namelist()
        contents = {name: bundle.read(name) for name in names}
    # Every file as it was, in the same order, and the record last.
    assert names[-1] == vault_sync.MANIFEST_IN_ZIP
    assert names[:-1] == list(expected)
    assert {name: contents[name] for name in names[:-1]} == expected
    manifest = json.loads(contents[vault_sync.MANIFEST_IN_ZIP])
    assert manifest["format"] == "cartovox-vault-export"
    assert set(manifest["pages"]) == {name[len("Compendium/"):] for name in expected}
    # The world keeps its copy, outside the vault, and a second pack is the same record.
    records = list((codex / ".cartovox" / "exports").glob("*.json.gz"))
    assert [path.name for path in records] == [manifest["id"] + ".json.gz"]
    second = pack_codex_vault(str(world), str(tmp_path / "two.zip"))
    with zipfile.ZipFile(second) as bundle:
        assert bundle.namelist() == names
        assert all(bundle.read(name) == contents[name] for name in names)
    # Nothing to bring back from a vault nobody touched.
    body = {"archive": base64.b64encode(Path(first).read_bytes()).decode("ascii")}
    review = vault_sync.prepare(str(world), body)
    assert [item for item in review["items"] if item["status"] != "missing"] == []
    # A build with no vault edits leaves every generated page as drawn.
    before = _files(world / "codex" / "_generated")
    reapply_to_world(str(world))
    assert _files(world / "codex" / "_generated") == before
    assert not (codex / ".cartovox" / "page-edits.json").exists()


def test_the_round_trip(tmp_path):
    world = _world(tmp_path)
    archive = pack_codex_vault(str(world), str(tmp_path / "vault.zip"))
    vault = _unzip(archive, tmp_path / "unzipped")
    generated = vault / "_generated"

    # 1. An author page edited.
    _edit(vault / "Notes" / "Heroes.md", "Ada holds the bridge.", "Ada held the bridge until dawn.")
    # 2. A generated page edited: a field rewritten, a paragraph of the author's own added.
    _edit(generated / "realms" / "Westreach.md", "Controls the western harbor.",
          "Controls the western harbor and the salt road.")
    _edit(generated / "realms" / "Westreach.md", "## Foreign Relations & Diplomacy",
          "## Court Intrigue\n\nThe harbour council meets at night.\n\n## Foreign Relations & Diplomacy")
    # ... and a town's history written on its page.
    _edit(generated / "cities" / "Westhaven.md", "> *Unwritten — this page is yours.*",
          "Founded by salt traders in the first age.")
    # 3. A new page, linking the world's pages.
    (vault / "Notes" / "Villains.md").write_text(
        "# Villains\n\nThe envoy from [[Eastmark]] plots against [[Westhaven]] and [[Nowhere]].\n",
        encoding="utf-8")
    (generated / "realms" / "Salt Guild.md").write_text("# Salt Guild\n\nMerchants.\n", encoding="utf-8")
    # 4. Conflicts: the author and CartoVox both changed a page since the export.
    _edit(vault / "Notes" / "Rivals.md", "The Eastmark envoy.", "The Eastmark envoy, twice.")
    (world / "codex" / "Notes" / "Rivals.md").write_text("# Rivals\n\nChanged in CartoVox.\n", encoding="utf-8")
    _edit(generated / "realms" / "Eastmark.md", "Relies on western sea trade.", "Relies on the sea.")
    overrides = get_lore_overrides(str(world))
    overrides.setdefault("realms", {})["realm_1"] = {"motto": "Hold the pass"}
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))

    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    listed = {(item["path"], item["status"]) for item in review["items"] if item["status"] != "missing"}
    assert listed == {
        ("Notes/Heroes.md", "edited"),
        ("_generated/realms/Westreach.md", "edited"),
        ("_generated/cities/Westhaven.md", "edited"),
        ("Notes/Villains.md", "new"),
        ("_generated/realms/Salt Guild.md", "new"),
        ("Notes/Rivals.md", "conflict"),
        ("_generated/realms/Eastmark.md", "conflict"),
    }
    assert review["export"]["found"] == "vault"
    items = {item["path"]: item for item in review["items"]}
    westreach = items["_generated/realms/Westreach.md"]
    assert [change["label"] for change in westreach["changes"]] == [
        "Westreach: strategic strength", "Kept on the page"]
    assert westreach["changes"][0]["value"] == "Controls the western harbor and the salt road."
    westhaven = items["_generated/cities/Westhaven.md"]
    assert westhaven["changes"] == [{"kind": "field", "label": "Westhaven: history",
                                     "value": "Founded by salt traders in the first age."}]
    assert items["_generated/realms/Salt Guild.md"]["destination"] == "From your vault/realms/Salt Guild.md"
    links = {row["target"]: row["status"] for row in items["Notes/Villains.md"]["links"]}
    assert links == {"Eastmark": "found", "Westhaven": "found", "Nowhere": "missing"}
    # Conflicts are never overwritten unless the author says so.
    assert items["Notes/Rivals.md"]["default"] == "keep"
    assert items["Notes/Rivals.md"]["options"] == ["keep", "mine", "copy"]
    assert items["_generated/realms/Eastmark.md"]["default"] == "keep"
    assert "mine" in items["_generated/realms/Eastmark.md"]["options"]

    # A stale review is refused.
    with pytest.raises(vault_sync.Conflict):
        vault_sync.apply(str(world), {**body, "token": "0" * 32})

    decisions = {items["Notes/Rivals.md"]["id"]: "copy",
                 items["_generated/realms/Eastmark.md"]["id"]: "mine"}
    result = vault_sync.apply(str(world), {**body, "token": review["token"], "decisions": decisions})
    assert {row["path"] for row in result["applied"]} == {
        "Notes/Heroes.md", "_generated/realms/Westreach.md", "_generated/cities/Westhaven.md",
        "Notes/Villains.md", "_generated/realms/Salt Guild.md", "Notes/Rivals.md",
        "_generated/realms/Eastmark.md"}

    def check(world):
        codex = world / "codex"
        assert "until dawn" in (codex / "Notes" / "Heroes.md").read_text()
        assert (codex / "Notes" / "Rivals.md").read_text() == "# Rivals\n\nChanged in CartoVox.\n"
        assert "twice" in (codex / "Notes" / "Rivals (from vault).md").read_text()
        assert "[[Nowhere]]" in (codex / "Notes" / "Villains.md").read_text()
        assert (codex / "From your vault" / "realms" / "Salt Guild.md").is_file()
        assert not (codex / "_generated" / "realms" / "Salt Guild.md").exists()
        page = (codex / "_generated" / "realms" / "Westreach.md").read_text()
        assert "**Strength**: Controls the western harbor and the salt road." in page
        assert "## Court Intrigue\n\nThe harbour council meets at night.\n\n## Foreign Relations" in page
        assert "From your vault" not in page
        town = (codex / "_generated" / "cities" / "Westhaven.md").read_text()
        assert "## History\n\nFounded by salt traders in the first age." in town
        east = (codex / "_generated" / "realms" / "Eastmark.md").read_text()
        assert "Relies on the sea." in east and "Hold the pass" in east
        overrides = get_lore_overrides(str(world))
        assert overrides["realms"]["realm_0"]["strategic_strength"] == \
            "Controls the western harbor and the salt road."
        assert overrides["settlements"]["C1"]["history"] == "Founded by salt traders in the first age."
        assert overrides["realms"]["realm_1"] == {"motto": "Hold the pass",
                                                  "strategic_vulnerability": "Relies on the sea."}

    check(world)
    # The lore reads the author's words too, not just the page.
    lore = json.loads((world / "world_lore.json").read_text())
    assert lore["realms"][0]["strategic_strength"] == "Controls the western harbor and the salt road."
    # Regeneration keeps them.
    reapply_to_world(str(world))
    check(world)
    # And a new export carries them, with nothing left to bring back from it.
    again = pack_codex_vault(str(world), str(tmp_path / "again.zip"))
    with zipfile.ZipFile(again) as bundle:
        page = bundle.read("Compendium/_generated/realms/Westreach.md").decode()
        assert "Court Intrigue" in page and "salt road" in page
    review = vault_sync.prepare(str(world), {"archive": base64.b64encode(Path(again).read_bytes()).decode()})
    assert [item for item in review["items"] if item["status"] != "missing"] == []

    status = vault_sync.status(str(world))
    assert status["pages"] == [{"page": "realms/Westreach.md", "changes": 1, "at": status["pages"][0]["at"],
                                "waiting": False, "placed": 1, "kept": 0}]
    assert status["last_sync"]["files"] == 4     # Heroes, Villains, Salt Guild, the copy of Rivals


def test_a_renamed_realm_keeps_the_authors_lines(tmp_path):
    world = _world(tmp_path)
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    page = vault / "_generated" / "realms" / "Westreach.md"
    _edit(page, "# Westreach", "# Western Reach")
    _edit(page, "## Military & Strategic Posture", "## Old Grudges\n\nNobody forgets the flood.\n\n"
          "## Military & Strategic Posture")
    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    item = next(row for row in review["items"] if row["path"] == "_generated/realms/Westreach.md")
    assert item["changes"][0]["label"] == "Rename Westreach to Western Reach everywhere"
    vault_sync.apply(str(world), {**body, "token": review["token"]})
    renamed = world / "codex" / "_generated" / "realms" / "Western Reach.md"
    assert "Nobody forgets the flood." in renamed.read_text()
    assert not (world / "codex" / "_generated" / "realms" / "Westreach.md").exists()
    assert "[[Western Reach]]" in (world / "codex" / "_generated" / "realms" / "Eastmark.md").read_text()
    # Renamed again in the lore editor: the lines follow the page to its new name.
    overrides = get_lore_overrides(str(world))
    overrides["renames"]["realms"]["realm_0"] = "Saltmarch"
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))
    assert "Nobody forgets the flood." in \
        (world / "codex" / "_generated" / "realms" / "Saltmarch.md").read_text()
    assert vault_sync.status(str(world))["pages"][0]["page"] == "realms/Saltmarch.md"


def test_a_file_renamed_in_obsidian_is_a_rename(tmp_path):
    world = _world(tmp_path)
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    realms = vault / "_generated" / "realms"
    (realms / "Westreach.md").rename(realms / "Western Reach.md")
    # Obsidian rewrites every link to a renamed note.
    for path in vault.rglob("*.md"):
        text = path.read_text()
        if "[[Westreach]]" in text:
            path.write_text(text.replace("[[Westreach]]", "[[Western Reach]]"))
    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    changed = [item for item in review["items"] if item["status"] != "missing"]
    assert [(item["path"], item["status"]) for item in changed] == [("_generated/realms/Westreach.md", "renamed")]
    assert [change["label"] for change in changed[0]["changes"]] == ["Rename Westreach to Western Reach everywhere"]
    vault_sync.apply(str(world), {**body, "token": review["token"]})
    assert get_lore_overrides(str(world))["renames"]["realms"] == {"realm_0": "Western Reach"}
    assert not (world / "codex" / ".cartovox" / "page-edits.json").exists()


def test_lines_that_lose_their_place_are_kept_at_the_foot(tmp_path):
    world = _world(tmp_path)
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    # Generated rivalries are labelled as suggestions, not measured fact.
    _edit(vault / "_generated" / "realms" / "Eastmark.md", "- **Rivals (suggested)**: [[Westreach]]",
          "- **Rivals (suggested)**: [[Westreach]]\n- **Old friends**: the river clans")
    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    vault_sync.apply(str(world), {**body, "token": review["token"]})
    page = world / "codex" / "_generated" / "realms" / "Eastmark.md"
    assert "- **Rivals (suggested)**: [[Westreach]]\n- **Old friends**: the river clans" in page.read_text()
    # The world makes them allies: the line it was written under is gone.
    save_lore_overrides(str(world), {**get_lore_overrides(str(world)),
                                     "diplomacy": {"pairs": {"realm_0|realm_1": "alliance"}, "vassals": {}}})
    reapply_to_world(str(world))
    text = page.read_text()
    assert "- **Rivals**" not in text
    assert text.endswith(f"{vault_sync.KEPT_HEADING}\n\n{vault_sync.KEPT_NOTE}\n\n- **Old friends**: the river clans\n")
    assert vault_sync.status(str(world))["pages"][0]["kept"] == 1
    # Forgetting the page's edits draws it as the world has it.
    vault_sync.forget(str(world), "realms/Eastmark.md")
    assert "Old friends" not in page.read_text()


def test_undo_puts_everything_back(tmp_path):
    world = _world(tmp_path)
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    before = _files(world)
    overrides_before = (world / "lore_overrides.json").read_text()
    manifest_before = (world / "world.json").read_text()
    _edit(vault / "Notes" / "Heroes.md", "Ada holds the bridge.", "Ada fell.")
    _edit(vault / "_generated" / "realms" / "Westreach.md", "Controls the western harbor.", "Nothing.")
    _edit(vault / "_generated" / "realms" / "Westreach.md", "## Natural Regions", "An aside.\n\n## Natural Regions")
    (vault / "Notes" / "New.md").write_text("# New\n", encoding="utf-8")
    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    vault_sync.apply(str(world), {**body, "token": review["token"]})
    assert (world / "codex" / "Notes" / "New.md").exists()
    vault_sync.undo(str(world))
    assert not (world / "codex" / "Notes" / "New.md").exists()
    assert (world / "lore_overrides.json").read_text() == overrides_before
    after = _files(world)
    changed = {path for path in set(before) | set(after) if before.get(path) != after.get(path)}
    # The world's manifest is world.json, and the rebuild after undo stamps
    # its updated_at -- nothing else in it may move. This listed
    # "manifest.json", a name the folder does not use, so it passed only when
    # apply and undo fell in the same clock second as the world's creation
    # (6 of 24 runs failed under load).
    if "world.json" in changed:
        stamp = lambda text: {k: v for k, v in json.loads(text).items() if k != "updated_at"}
        assert stamp(manifest_before) == stamp((world / "world.json").read_text())
        changed.discard("world.json")
    # Only the sync's own bookkeeping differs. The geosites the vault's pages
    # measured are kept in a derived cache (.geosites-cache), not undone.
    assert {path for path in changed if not path.startswith(("codex/.cartovox/", ".geosites-cache/"))} <= {
        "world_summary.json", "world_lore.json"}
    assert "codex/_generated/realms/Westreach.md" not in changed
    with pytest.raises(ValueError):
        vault_sync.undo(str(world))


def test_imported_pages_and_chapters_are_saved_through_their_own_history(tmp_path):
    from world import lore_import
    from world.manuscript.books import create_book, create_chapter, read_chapter
    world = _world(tmp_path)
    book = create_book(str(world), "Salt")["id"]
    chapter = create_chapter(str(world), book, "Arrival", markdown="They came by sea.")["chapters"][0]["file"]
    source = [{"name": "people.md", "data": base64.b64encode(b"# Ada\n\nA pilot.\n").decode()}]
    review = lore_import.prepare(str(world), source)[0]
    committed = lore_import.commit(str(world), source, review["token"], [page["id"] for page in review["pages"]])
    batch = committed["id"]
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    chapter_path = next((vault / "novels").rglob("Arrival*.md"))
    _edit(chapter_path, "They came by sea.", "They came by sea, at night.")
    imported = next((vault / "Imported lore" / batch).glob("*.md"))
    _edit(imported, "A pilot.", "A pilot and a smuggler.")
    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    owners = {item["owner"] for item in review["items"] if item["status"] == "edited"}
    assert owners == {"chapter", "imported"}
    vault_sync.apply(str(world), {**body, "token": review["token"]})
    assert read_chapter(str(world), book, chapter)["markdown"] == "They came by sea, at night."
    read = lore_import.read(str(world), batch)
    assert read["edits"]["undo"] == 1
    assert "smuggler" in read["report"]["pages"][0]["markdown"]


def test_a_folder_without_a_record_is_compared_with_the_last_export(tmp_path):
    world = _world(tmp_path)
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    shutil.rmtree(vault / ".cartovox")
    _edit(vault / "Notes" / "Heroes.md", "Ada holds the bridge.", "Ada fell.")
    files = [{"path": "codex/" + path.relative_to(vault).as_posix(),
              "data": base64.b64encode(path.read_bytes()).decode()}
             for path in sorted(vault.rglob("*.md"))]
    review = vault_sync.prepare(str(world), {"files": files})
    assert review["export"]["found"] == "library"
    assert [(item["path"], item["status"]) for item in review["items"] if item["status"] != "missing"] == [
        ("Notes/Heroes.md", "edited")]


def test_uploads_are_bounded_and_checked(tmp_path):
    world = _world(tmp_path)
    with pytest.raises(ValueError):
        vault_sync.prepare(str(world), {"archive": base64.b64encode(b"not a zip").decode()})
    with pytest.raises(ValueError):
        vault_sync.prepare(str(world), {})
    bad = [{"path": "v/a.png", "data": base64.b64encode(b"GIF89a").decode()},
           {"path": "v/b.md", "data": base64.b64encode("# B\n".encode()).decode()},
           {"path": "v/../escape.md", "data": base64.b64encode(b"# E\n").decode()}]
    review = vault_sync.prepare(str(world), {"files": bad})
    assert [row["path"] for row in review["ignored"]] == ["a.png"]
    assert [item["path"] for item in review["items"] if item["status"] == "new"] == ["b.md"]
    with pytest.raises(ValueError):
        vault_sync._safe_target(str(world), "../outside.md")
    with pytest.raises(ValueError):
        vault_sync._safe_target(str(world), ".cartovox/page-edits.json")


def test_prose_fields_mirror_the_describe_sheet():
    source = Path("web/codex-bulk-describe.js").read_text(encoding="utf-8")
    block = source[source.index("const FIELDS = Object.freeze({"):source.index("const KINDS")]
    for kind, fields in vault_sync.PROSE_FIELDS.items():
        section = re.search(rf"{kind}: Object\.freeze\(\[(.*?)\]\)", block, re.S).group(1)
        # A box marked ``rename: true`` (a faith's Name) is saved as a rename,
        # and names travel as renames, never as prose fields.
        keys = tuple(re.search(r"key: '([^']+)'", entry).group(1)
                     for entry in re.findall(r"\{([^{}]*)\}", section) if "rename: true" not in entry)
        assert keys == fields, kind


def test_patch_places_changes_by_their_context():
    base = ["# A", "", "one", "two", "three", "", "---", "end"]
    text = ["# A", "", "one", "two and a half", "three", "four", "", "---", "end"]
    changes = vault_sync.hunks(base, text)
    moved = ["# A", "intro", "", "one", "two", "three", "", "---", "end"]
    lines, unplaced, placed = vault_sync.patch(moved, changes)
    assert unplaced == [] and placed == len(changes)
    assert lines == ["# A", "intro", "", "one", "two and a half", "three", "four", "", "---", "end"]
    # Laying them twice changes nothing.
    assert vault_sync.patch(lines, changes)[0] == lines


def test_a_sync_that_fails_part_way_puts_back_what_it_wrote(tmp_path, monkeypatch):
    world = _world(tmp_path)
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    overrides_before = (world / "lore_overrides.json").read_bytes()
    _edit(vault / "Notes" / "Heroes.md", "Ada holds the bridge.", "Ada fell.")
    (vault / "Notes" / "New.md").write_text("# New\n", encoding="utf-8")
    _edit(vault / "_generated" / "realms" / "Westreach.md", "Controls the western harbor.", "Nothing.")
    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    calls = []

    def failing_rebuild(world_dir):
        calls.append(world_dir)
        if len(calls) == 1:
            raise OSError("disk full")
        reapply_to_world(world_dir)

    monkeypatch.setattr(vault_sync, "_rebuild", failing_rebuild)
    with pytest.raises(OSError):
        vault_sync.apply(str(world), {**body, "token": review["token"]})
    assert (world / "codex" / "Notes" / "Heroes.md").read_text() == "# Heroes\n\nAda holds the bridge.\n"
    assert not (world / "codex" / "Notes" / "New.md").exists()
    assert (world / "lore_overrides.json").read_bytes() == overrides_before
    assert vault_sync.status(str(world)) == {"pages": [], "hidden": [], "last_sync": None}


def test_deleted_pages_are_offered_never_removed_unasked(tmp_path):
    world = _world(tmp_path)
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    (vault / "Notes" / "Rivals.md").unlink()
    (vault / "_generated" / "realms" / "Eastmark.md").unlink()
    (vault / "_generated" / "Timeline.md").unlink()
    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    items = {item["path"]: item for item in review["items"] if item["status"] == "missing"}
    assert items["Notes/Rivals.md"]["options"] == ["keep", "trash"]
    assert items["_generated/realms/Eastmark.md"]["options"] == ["keep", "hide"]
    assert items["_generated/Timeline.md"]["options"] == ["keep", "hide"]
    assert all(item["default"] == "keep" for item in items.values())
    # Brought back as offered, nothing is taken away.
    before = _files(world)
    result = vault_sync.apply(str(world), {**body, "token": review["token"]})
    assert result["applied"] == [] and _files(world) == before

    # Chosen: the author's page goes to the Codex's trash, the realm's page
    # leaves the vault and stays out of it through every rebuild.
    decisions = {items["Notes/Rivals.md"]["id"]: "trash", items["_generated/realms/Eastmark.md"]["id"]: "hide"}
    vault_sync.apply(str(world), {**body, "token": review["token"], "decisions": decisions})
    codex = world / "codex"
    assert not (codex / "Notes" / "Rivals.md").exists()
    trashed = list((codex / ".cartovox" / "trash").rglob("Rivals.md"))
    assert [path.read_text() for path in trashed] == ["# Rivals\n\nThe Eastmark envoy.\n"]
    assert not (codex / "_generated" / "realms" / "Eastmark.md").exists()
    assert (codex / "_generated" / "Timeline.md").exists()
    reapply_to_world(str(world))
    assert not (codex / "_generated" / "realms" / "Eastmark.md").exists()
    # The realm's page stays out under a new name too.
    overrides = get_lore_overrides(str(world))
    overrides.setdefault("renames", {}).setdefault("realms", {})["realm_1"] = "Dawnmark"
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))
    assert not (codex / "_generated" / "realms" / "Dawnmark.md").exists()
    with zipfile.ZipFile(pack_codex_vault(str(world), str(tmp_path / "again.zip"))) as bundle:
        assert "Compendium/_generated/realms/Dawnmark.md" not in bundle.namelist()
        assert not any(".cartovox/trash" in name or "hidden-pages" in name for name in bundle.namelist())
    status = vault_sync.status(str(world))
    assert [(row["page"], row["name"]) for row in status["hidden"]] == [("realms/Eastmark.md", "Eastmark")]
    # Shown again, it is drawn under the name it has now.
    vault_sync.unhide(str(world), "realms/Eastmark.md")
    assert (codex / "_generated" / "realms" / "Dawnmark.md").exists()
    assert vault_sync.status(str(world))["hidden"] == []


def test_undo_brings_back_a_trashed_page_and_a_hidden_one(tmp_path):
    world = _world(tmp_path)
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    before = _files(world)
    (vault / "Notes" / "Rivals.md").unlink()
    (vault / "_generated" / "realms" / "Eastmark.md").unlink()
    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    decisions = {item["id"]: {"author": "trash", "generated": "hide"}[item["owner"]]
                 for item in review["items"] if item["status"] == "missing"}
    vault_sync.apply(str(world), {**body, "token": review["token"], "decisions": decisions})
    vault_sync.undo(str(world))
    after = _files(world)
    changed = {path for path in set(before) | set(after) if before.get(path) != after.get(path)}
    assert {path for path in changed if not path.startswith("codex/.cartovox/")} == set()
    assert not (world / "codex" / ".cartovox" / "hidden-pages.json").exists()
    assert list((world / "codex" / ".cartovox" / "trash").rglob("*.md")) == []


def test_a_page_moved_in_obsidian_is_moved_not_new_and_missing(tmp_path):
    world = _world(tmp_path)
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    (vault / "People").mkdir()
    (vault / "Notes" / "Heroes.md").rename(vault / "People" / "Heroes.md")
    # A move and a rename at once is still known by its text.
    (vault / "Notes" / "Rivals.md").rename(vault / "People" / "Enemies.md")
    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    listed = [(item["path"], item["status"], item.get("destination")) for item in review["items"]
              if item["status"] != "missing" or item["path"].startswith("Notes/")]
    assert listed == [("Notes/Heroes.md", "moved", "People/Heroes.md"),
                      ("Notes/Rivals.md", "moved", "People/Enemies.md")]
    assert review["counts"] == {"moved": 2, **{key: value for key, value in review["counts"].items()
                                               if key != "moved"}}
    vault_sync.apply(str(world), {**body, "token": review["token"]})
    codex = world / "codex"
    assert (codex / "People" / "Heroes.md").read_text() == "# Heroes\n\nAda holds the bridge.\n"
    assert (codex / "People" / "Enemies.md").read_text() == "# Rivals\n\nThe Eastmark envoy.\n"
    assert not (codex / "Notes").exists()
    # Brought back again, the vault and the world agree.
    review = vault_sync.prepare(str(world), body)
    assert [item for item in review["items"] if item["status"] != "missing"] == []
    vault_sync.undo(str(world))
    assert (codex / "Notes" / "Heroes.md").exists() and not (codex / "People").exists()


def test_author_notes_written_in_obsidian_become_the_notes(tmp_path):
    world = _world(tmp_path)
    overrides = get_lore_overrides(str(world))
    overrides["notes"] = {"magic": "# Magic\n\nIt costs memory.", "tides": "The tides are late."}
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    page = vault / "_generated" / "Author_Notes.md"
    text = page.read_text()
    assert "## Magic\n\nIt costs memory." in text and "## Tides\n\nThe tides are late." in text
    _edit(page, "It costs memory.", "It costs memory, and sometimes a name.")
    _edit(page, "## Tides\n\nThe tides are late.", "## The Tides\n\nThe tides are late by a day.")
    page.write_text(page.read_text().rstrip() + "\n\n## Harbour law\n\nNo ship leaves at night.\n")
    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    item = next(row for row in review["items"] if row["path"] == "_generated/Author_Notes.md")
    assert [change["label"] for change in item["changes"]] == [
        "Author's note: Magic", "Author's note: The Tides", "New author's note: Harbour law"]
    assert "Kept on the page" not in [change["label"] for change in item["changes"]]
    assert item["changes"][2]["value"] == "No ship leaves at night."
    assert review["notes"] == []
    vault_sync.apply(str(world), {**body, "token": review["token"]})
    notes = get_lore_overrides(str(world))["notes"]
    assert notes == {"magic": "# Magic\n\nIt costs memory, and sometimes a name.",
                     "tides": "# The Tides\n\nThe tides are late by a day.",
                     "harbour-law": "# Harbour law\n\nNo ship leaves at night."}
    drawn = (world / "codex" / "_generated" / "Author_Notes.md").read_text()
    assert "## The Tides\n\nThe tides are late by a day." in drawn
    assert not (world / "codex" / ".cartovox" / "page-edits.json").exists()
    # The page drawn from them now is the page the author wrote.
    review = vault_sync.prepare(str(world), body)
    assert [row for row in review["items"] if row["status"] != "missing"] == []

    # A section deleted is that note removed; undone, it is back.
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "second.zip")), tmp_path / "second")
    page = vault / "_generated" / "Author_Notes.md"
    _edit(page, "## Harbour law\n\nNo ship leaves at night.", "")
    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    item = next(row for row in review["items"] if row["path"] == "_generated/Author_Notes.md")
    assert [change["label"] for change in item["changes"]] == ["Remove the author's note Harbour law"]
    vault_sync.apply(str(world), {**body, "token": review["token"]})
    assert "harbour-law" not in get_lore_overrides(str(world))["notes"]
    vault_sync.undo(str(world))
    assert "harbour-law" in get_lore_overrides(str(world))["notes"]


def test_a_written_notes_tags_reach_obsidian_and_come_back_from_it(tmp_path):
    world = _world(tmp_path)
    overrides = get_lore_overrides(str(world))
    overrides["notes"] = {"magic": "# Magic\n\nIt costs memory.", "tides": "The tides are late."}
    overrides["note_meta"] = {"magic": {"tags": ["lore/magic", "cost"]}}
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    page = vault / "_generated" / "Author_Notes.md"
    text = page.read_text()
    # The page's tags property, and each note's own tags inline under its heading.
    assert text.startswith('---\ntags:\n  - "lore/magic"\n  - "cost"\n---\n# Author\'s Notes')
    assert "## Magic\n\nTags: #lore/magic #cost\n\nIt costs memory." in text
    assert "## Tides\n\nThe tides are late." in text
    # Left as it was, the page brings nothing back.
    review = vault_sync.prepare(str(world), {"archive": _zip(vault)})
    assert [row for row in review["items"] if row["status"] != "missing"] == []
    # A tag changed in Obsidian is the note's tags; its text stays its own.
    _edit(page, "Tags: #lore/magic #cost", "Tags: #lore/magic #price")
    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    item = next(row for row in review["items"] if row["path"] == "_generated/Author_Notes.md")
    assert [change["label"] for change in item["changes"]] == ["Author's note: Magic"]
    vault_sync.apply(str(world), {**body, "token": review["token"]})
    saved = get_lore_overrides(str(world))
    assert saved["notes"]["magic"] == "# Magic\n\nIt costs memory."
    assert saved["note_meta"]["magic"]["tags"] == ["lore/magic", "price"]


def test_a_link_to_an_imported_alias_resolves_in_the_review_and_the_codex(tmp_path):
    from world import lore_import
    world = _world(tmp_path)
    source = [{"name": "places.md", "data": base64.b64encode(
        b"---\naliases: [the Ford]\n---\n# Ashford\n\nA crossing.\n").decode()}]
    review = lore_import.prepare(str(world), source)[0]
    batch = lore_import.commit(str(world), source, review["token"], ["1"])["id"]
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    (vault / "Notes" / "Crossings.md").write_text("# Crossings\n\nMeet at [[the Ford]].\n", encoding="utf-8")
    review = vault_sync.prepare(str(world), {"archive": _zip(vault)})
    item = next(row for row in review["items"] if row["path"] == "Notes/Crossings.md")
    assert item["links"] == [{"target": "the Ford", "status": "found",
                              "paths": [f"codex/Imported lore/{batch}/Ashford.md"]}]
    # The Codex's own alias index opens the same page.
    names = lore_import.alias_index(str(world))["aliases"]
    assert names["the ford"] == {"name": "the Ford", "title": "Ashford", "batch": batch, "page": "1",
                                 "entity": None}
    assert names["ashford"]["page"] == "1"


def test_an_answer_written_under_an_authors_question_is_its_note():
    lore = {"author_notes": {}, "author_questions": [
        {"question": "Who rules the salt?", "realm_name": "Westreach",
         "override_target": {"note_slug": "q_salt"}}]}
    page = ["# Author's Notes", "", "> Decisions.", "", "## Westreach: Who rules the salt?", "",
            vault_sync.UNANSWERED, ""]
    written = list(page)
    written[6] = "The guild, since the flood.\n\n```\n## not a heading\n```"
    written = "\n".join(written).split("\n")
    changes, mapped_a, mapped_b = vault_sync.plan_notes(page, written, lore)
    assert changes == [{"kind": "note", "bucket": "notes", "key": "q_salt",
                        "new": "The guild, since the flood.\n\n```\n## not a heading\n```",
                        "label": "Author's note: Westreach: Who rules the salt?"}]
    assert mapped_a == set(range(4, 8)) and mapped_b == set(range(4, len(written)))
    # Left unanswered, nothing is written.
    assert vault_sync.plan_notes(page, page, lore)[0] == []


class _FinderZipInfo(zipfile.ZipInfo):
    """A zip entry as Finder and ``zip`` write it: UTF-8 bytes, no UTF-8 flag."""

    def _encodeFilenameFlags(self):
        return self.filename.encode("utf-8"), self.flag_bits & ~0x800


def _finder_zip(folder, form="NFD") -> str:
    import unicodedata
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for path in sorted(Path(folder).rglob("*")):
            if path.is_file():
                name = unicodedata.normalize(form, "My vault/" + path.relative_to(folder).as_posix())
                bundle.writestr(_FinderZipInfo(name), path.read_bytes())
    return base64.b64encode(buffer.getvalue()).decode("ascii")


@pytest.mark.parametrize("form", ["NFD", "NFC"])
def test_an_accented_page_zipped_by_finder_is_an_edit_not_a_rename(tmp_path, form):
    world = _world(tmp_path)
    (world / "codex" / "Notes" / "Élan.md").write_text("# Élan\n\nThe first line.\n", encoding="utf-8")
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    _edit(vault / "Notes" / "Élan.md", "The first line.", "The first line, edited.")
    body = {"archive": _finder_zip(vault, form)}
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(body["archive"]))) as bundle:
        assert not any(info.flag_bits & 0x800 for info in bundle.infolist())
    review = vault_sync.prepare(str(world), body)
    changed = [(item["path"], item["status"]) for item in review["items"] if item["status"] != "missing"]
    assert changed == [("Notes/Élan.md", "edited")]
    vault_sync.apply(str(world), {**body, "token": review["token"]})
    notes = sorted(path.name for path in (world / "codex" / "Notes").iterdir())
    assert notes == ["Heroes.md", "Rivals.md", "Élan.md"]
    assert (world / "codex" / "Notes" / "Élan.md").read_text(encoding="utf-8") == \
        "# Élan\n\nThe first line, edited.\n"


def _form(form, text):
    import unicodedata
    return unicodedata.normalize(form, text)


def _codex_parts(world, path):
    return os.path.relpath(path, os.path.realpath(world / "codex")).split(os.sep)


@pytest.mark.parametrize("disk", ["NFD", "NFC"])
@pytest.mark.parametrize("given", ["NFD", "NFC"])
def test_a_vault_path_is_written_under_the_spelling_it_has_on_disk(tmp_path, disk, given):
    """macOS finds either spelling of an accented name; Linux and Windows
    keep the two as two files, so the path written must be the one on disk
    (the check is on the path chosen, which means the same on every system)."""
    world = tmp_path / "w"
    folder = world / "codex" / _form(disk, "Ébauches")
    folder.mkdir(parents=True)
    (folder / _form(disk, "Idée.md")).write_text("# Idée\n", encoding="utf-8")
    target = vault_sync._safe_target(str(world), _form(given, "Ébauches/Idée.md"))
    assert _codex_parts(world, target) == [_form(disk, "Ébauches"), _form(disk, "Idée.md")]
    assert vault_sync._exists(str(world), _form(given, "Ébauches/Idée.md"))
    # A new page joins the folder that is there, under the name it was given.
    fresh = vault_sync._safe_target(str(world), _form(given, "Ébauches/Café.md"))
    assert _codex_parts(world, fresh) == [_form(disk, "Ébauches"), _form(given, "Café.md")]
    assert not vault_sync._exists(str(world), _form(given, "Ébauches/Café.md"))


def test_both_spellings_on_disk_each_keep_their_own_file(monkeypatch):
    """Only Linux and Windows can hold both; their listing is simulated here."""
    nfc, nfd = _form("NFC", "Élan.md"), _form("NFD", "Élan.md")
    monkeypatch.setattr(vault_sync.os, "listdir", lambda folder: [nfd, nfc])
    assert vault_sync._spelling("/vault", nfc) == nfc
    assert vault_sync._spelling("/vault", nfd) == nfd
    monkeypatch.setattr(vault_sync.os, "listdir", lambda folder: [nfd, "Other.md"])
    assert vault_sync._spelling("/vault", nfc) == nfd
    monkeypatch.setattr(vault_sync.os, "listdir", lambda folder: [nfc])
    assert vault_sync._spelling("/vault", nfd) == nfc
    assert vault_sync._spelling("/vault", "New.md") == "New.md"

    def missing(folder):
        raise FileNotFoundError(folder)
    monkeypatch.setattr(vault_sync.os, "listdir", missing)
    assert vault_sync._spelling("/vault", nfd) == nfd


@pytest.mark.parametrize("disk", ["NFD", "NFC"])
@pytest.mark.parametrize("form", ["NFD", "NFC"])
def test_a_synced_accented_page_is_written_back_to_its_own_file(tmp_path, monkeypatch, disk, form):
    world = _world(tmp_path)
    folder = world / "codex" / _form(disk, "Ébauches")
    folder.mkdir()
    (folder / _form(disk, "Élan.md")).write_text("# Élan\n\nThe first line.\n", encoding="utf-8")
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    page = next(path for path in vault.rglob("*.md") if _form("NFC", path.name) == "Élan.md")
    _edit(page, "The first line.", "The first line, edited.")
    body = {"archive": _finder_zip(vault, form)}
    written, real = [], vault_sync._write_text

    def recording(path, text):
        written.append(path)
        return real(path, text)
    monkeypatch.setattr(vault_sync, "_write_text", recording)

    def page_writes():
        return [_codex_parts(world, path) for path in written if _form("NFC", os.path.basename(path)) == "Élan.md"]

    review = vault_sync.prepare(str(world), body)
    changed = [(item["path"], item["status"]) for item in review["items"] if item["status"] != "missing"]
    assert changed == [("Ébauches/Élan.md", "edited")]
    vault_sync.apply(str(world), {**body, "token": review["token"]})
    on_disk = [_form(disk, "Ébauches"), _form(disk, "Élan.md")]
    assert page_writes() == [on_disk]
    assert [_form("NFC", name) for name in os.listdir(folder)] == ["Élan.md"]
    assert (folder / _form(disk, "Élan.md")).read_text(encoding="utf-8") == "# Élan\n\nThe first line, edited.\n"
    # Undo finds the page it wrote (it read the composed name, which Linux
    # reports as missing, and refused) and puts it back in the same file.
    vault_sync.undo(str(world))
    assert page_writes() == [on_disk, on_disk]
    assert (folder / _form(disk, "Élan.md")).read_text(encoding="utf-8") == "# Élan\n\nThe first line.\n"


def test_a_zip_whose_names_are_not_utf8_is_still_read(tmp_path):
    world = _world(tmp_path)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        # cp437 bytes that are not UTF-8: read as the zip format says.
        info = _FinderZipInfo("v/x.md")
        info._encodeFilenameFlags = lambda: ("v/caf\x82.md".encode("latin-1"), 0)
        bundle.writestr(info, "# Café\n")
    review = vault_sync.prepare(str(world), {"archive": base64.b64encode(buffer.getvalue()).decode()})
    assert [item["path"] for item in review["items"] if item["status"] == "new"] == ["café.md"]
