"""A world's folder follows its name, and the page follows the world.

A tester could not tell which ``world_<hex>`` folder held which world. A
rename now moves the folder (world/world_move.py); the page carries what it
keeps by the world's id to the new one (web/world-folder.js) and keeps
working without a reload; the Library shows the folder and opens it.
"""

import json
import re

import pytest
from playwright.sync_api import expect

from test_write_flow import _open_lore_section

pytestmark = pytest.mark.e2e

FIXTURE = "world_professionalization"


def test_renaming_a_world_moves_its_folder_and_keeps_unsaved_work(atlas_page):
    page = atlas_page.page
    library = atlas_page.server.data_root / "worlds"
    atlas_page.open_fixture_world()
    # Unsaved work this browser keeps by the world's id.
    page.evaluate("""fixture => {
      state.nameEditDrafts[JSON.stringify([fixture,'cities:C1'])] = {selected:'Draft Haven',meaning:'a ford'};
      state.nameMeaningDrafts[JSON.stringify([fixture,'cities:s1'])] = 'draft meaning';
      state.nameBulkDrafts.set(fixture, {world:fixture, edits:new Map([['cities:C1','Bulk Haven']])});
      localStorage.setItem(`cartovox.manuscriptDraft.v1:${fixture}/b1/c1`,
        JSON.stringify({ text: 'An unsaved chapter', at: Date.now() }));
      localStorage.setItem(`fantasymap.pendingEdits.${fixture}`,
        JSON.stringify({ elevation_nudges: [{ id: 'e1', lat: 1, lon: 2 }] }));
    }""", FIXTURE)
    atlas_page.open_workspace("write", "dossier")
    _open_lore_section(page, "World name")
    page.locator("#le-world-name").fill("Ashen Reach")
    page.locator("#le-apply-world-name").click()
    expect(page.locator("#lore-editor-status")).to_contain_text("saved & reapplied")

    page.wait_for_function("fixture => state.activeWorldId !== fixture", arg=FIXTURE)
    new_id = page.evaluate("() => state.activeWorldId")
    assert re.fullmatch(r"ashen-reach-[0-9a-f]{8}", new_id), new_id
    assert (library / new_id / "world.json").is_file()
    assert not (library / FIXTURE).exists()
    manifest = json.loads((library / new_id / "world.json").read_text())
    assert manifest["id"] == new_id and manifest["former_ids"] == [FIXTURE]

    # The page went on with the world: its records moved, none were lost.
    keys = page.evaluate("() => Object.keys(localStorage)")
    assert f"cartovox.manuscriptDraft.v1:{new_id}/b1/c1" in keys
    assert f"fantasymap.pendingEdits.{new_id}" in keys
    assert not [key for key in keys if FIXTURE in key]
    assert page.evaluate("() => localStorage.getItem('fantasymap.activeWorldId')") == new_id
    draft = json.loads(page.evaluate(
        "id => localStorage.getItem(`cartovox.manuscriptDraft.v1:${id}/b1/c1`)", new_id))
    assert draft["text"] == "An unsaved chapter"
    names = page.evaluate("""id => ({
      single:state.nameEditDrafts[JSON.stringify([id,'cities:C1'])],
      meaning:state.nameMeaningDrafts[JSON.stringify([id,'cities:s1'])],
      bulk:state.nameBulkDrafts.get(id)?.edits.get('cities:C1'),
      world:state.nameBulkDrafts.get(id)?.world,
    })""", new_id)
    assert names == {'single':{'selected':'Draft Haven','meaning':'a ford'},
                     'meaning':'draft meaning','bulk':'Bulk Haven','world':new_id}
    # The canon editor still holds the rename as a step it can undo.
    expect(page.locator("#le-undo")).to_be_enabled()
    expect(page.locator("#active-world-title")).to_contain_text("Ashen Reach")
    # An old id still reaches the world (a link, another window).
    reply = page.evaluate("""fixture => fetch(`/api/worlds/${fixture}/lore_overrides`)
      .then(r => r.status)""", FIXTURE)
    assert reply == 200

    # The Library shows the folder and opens it.
    atlas_page.open_workspace("home", "archive")
    card = page.locator("#archive-grid article.world-card").filter(has_text="Ashen Reach")
    expect(card).to_have_count(1)
    page.locator('#library-continue [data-world-details]').click()
    expect(page.locator("#library-details")).to_contain_text(new_id)
    page.locator('[data-close-details]').click()
    # Show folder is one of the card's More actions.
    card.locator('[data-card-more]').click()
    card.locator('[data-ui-action="show-world-folder"]').click()
    dialog = page.locator("#text-input-modal")
    expect(dialog).to_be_visible()
    expect(page.locator("#text-input-description")).to_contain_text(str(library.resolve() / new_id))
    expect(page.locator("#text-input-title")).to_have_text("Ashen Reach is saved in")
    page.locator("#text-input-submit").click()
    expect(dialog).to_be_hidden()
