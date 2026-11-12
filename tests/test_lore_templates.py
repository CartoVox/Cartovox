"""Portable author templates, conflicts, and retained vault edits."""
import base64
import zipfile

import pytest

from professionalization_world import build_professionalization_world
from world import lore_templates as templates, vault_sync
from world.codex import pack_codex_vault
from world.lore_import import Conflict
from world.lore_override import reapply_to_world
from world.storage import classify_path


def save(world, **values):
    return templates.change(world, templates.library(world)["revision"], name="A guild", category="faction",
                            text="## Purpose\n\nKeep the roads open.\n", **values)


def test_templates_are_authored_pages_carried_through_regeneration_and_vault_return(tmp_path):
    world = build_professionalization_world(tmp_path)
    saved = save(world)
    path = world / templates.FOLDER / f"{saved['saved']}.md"
    assert classify_path(path.relative_to(world).as_posix()) == "authored"
    before = path.read_bytes()
    reapply_to_world(str(world))
    assert path.read_bytes() == before
    archive = pack_codex_vault(str(world))
    with zipfile.ZipFile(archive) as bundle:
        entry = "Compendium/" + path.relative_to(world / "codex").as_posix()
        assert bundle.read(entry) == before
        files = [{"path": name, "data": base64.b64encode(bundle.read(name).replace(
            b"Keep the roads open.", b"Guard the northern passes.") if name == entry else bundle.read(name)).decode()}
                 for name in bundle.namelist() if not name.endswith("/")]
    body = {"files": files}
    review = vault_sync.prepare(str(world), body)
    vault_sync.apply(str(world), dict(body, token=review["token"]))
    assert "Guard the northern passes." in templates.library(world)["templates"][-1]["text"]
    assert "scope" not in templates.library(world)["templates"][-1]


def test_an_authors_template_names_its_own_infobox_fields(tmp_path):
    saved = save(tmp_path, fields=["Leader", " Seat ", "leader", "Tags", "Toll on the road"])
    [mine] = [row for row in saved["templates"] if row["custom"]]
    # In order, each once; the tags are a page's tags, never a field.
    assert mine["fields"] == ["Leader", "Seat", "Toll on the road"]
    # Saved without naming any, it is written with its kind's, as a built-in is.
    plain = templates.change(tmp_path, saved["revision"], name="Plain", category="faction", text="## Aims\n")
    assert [row for row in plain["templates"] if row["name"] == "Plain"][0]["fields"] == templates.kind_fields("faction")
    with pytest.raises(ValueError, match="list of names"):
        save(tmp_path, fields="Leader")


def test_stale_save_and_delete_preserve_newer_templates(tmp_path):
    revision = templates.library(tmp_path)["revision"]
    saved = save(tmp_path)
    with pytest.raises(Conflict):
        templates.change(tmp_path, revision, operation="delete", identifier=saved["saved"])
    assert templates.library(tmp_path) == {key: value for key, value in saved.items() if key != "saved"}
    deleted = templates.change(tmp_path, saved["revision"], operation="delete", identifier=saved["saved"])
    assert not any(row["custom"] for row in deleted["templates"])
    with pytest.raises(ValueError, match="own templates"):
        templates.change(tmp_path, deleted["revision"], operation="delete", identifier="builtin-place")


def test_damaged_or_linked_templates_are_never_overwritten(tmp_path):
    saved = save(tmp_path)
    path = tmp_path / templates.FOLDER / f"{saved['saved']}.md"
    path.write_text("damaged")
    with pytest.raises(ValueError, match="damaged"):
        save(tmp_path)
    assert path.read_text() == "damaged"
    path.unlink()
    outside = tmp_path / "outside.md"
    outside.write_text("keep me")
    path.symlink_to(outside)
    with pytest.raises(ValueError, match="symbolic"):
        save(tmp_path)
    assert outside.read_text() == "keep me"


@pytest.mark.parametrize("name,category,text", [
    ("", "note", "x"), ("x\ninvalid", "note", "x"), ("x", "bogus", "x"),
    ("x", "note", ""), ("x", "note", "é" * 32769), ("x", "note", "\x00"),
])
def test_invalid_template_does_not_publish_a_file(tmp_path, name, category, text):
    with pytest.raises(ValueError):
        templates.change(tmp_path, templates.library(tmp_path)["revision"], name=name, category=category, text=text)
    assert not list(tmp_path.rglob("cartovox-template-*.md"))


def test_every_lore_category_has_a_built_in_template(tmp_path):
    """A faith, a creature, an item, an era and a phenomenon start from
    headings of their own, as a character or a place does."""
    from world.lore_scope import CATEGORY_LABELS
    built_in = {row["category"]: row for row in templates.library(tmp_path)["templates"] if not row["custom"]}
    assert set(built_in) == set(CATEGORY_LABELS) - {"note"}
    assert built_in["faith"]["text"].startswith("## What is worshipped\n")
    assert not list(tmp_path.rglob("cartovox-template-*.md"))
