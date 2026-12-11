"""What the neighbours call it, in each neighbour's own sounds.

A worldbuilder with a Vahlen port and a Motu island asked what the islanders
call Steinhav. The dossier said "Outsiders call it Steinhav": the same word,
for every neighbour. Each tongue the world speaks now says the name with its
own sounds, the tongue's page says how it takes in other tongues' names, and
the gazetteer finds a place by what a neighbour calls it.
"""
import json

import pytest
from playwright.sync_api import expect

from compendium_helpers import open_compendium_section

pytestmark = pytest.mark.e2e


def _seed_two_tongues(world):
    from world.manifest import atomic_write_json
    from world.naming import write_name_registry

    summary = json.loads((world / "world_summary.json").read_text())
    names = summary["names"]
    names["cities"] = {"C1": "Steinhav", "s1": "Wairua"}
    names["languages"] = {"C1": "vahlen", "s1": "motu"}
    names["tongues"] = {"vahlen": {"label": "Vahlen", "hearth_names": ["Steinhav"], "loans": []},
                        "motu": {"label": "Motu", "hearth_names": ["Wairua"], "loans": []}}
    names["etymology"] = {"cities": {
        "C1": {"name": "Steinhav", "stem": "Steinhav", "kind": "city", "lang": "vahlen",
               "exonym": "Steinhav", "gloss": "open sea of the stone",
               "roots": [{"form": "Stein", "meaning": "stone"}, {"form": "Hav", "meaning": "the open sea"}]},
        "s1": {"name": "Wairua", "stem": "Wairua", "kind": "city", "lang": "motu",
               "gloss": "spirit of the water",
               "roots": [{"form": "Wai", "meaning": "water"}, {"form": "Rua", "meaning": "spirit"}]},
    }}
    summary["name_registry"] = write_name_registry(str(world), names, 20261211)
    atomic_write_json(str(world / "world_summary.json"), summary)


def test_a_place_reads_what_each_other_tongue_calls_it(atlas_page):
    from world.borrowing import adapt, profile
    from world.names import FAMILIES

    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / "world_professionalization"
    _seed_two_tongues(world)
    in_motu = adapt("Steinhav", profile(FAMILIES["motu"]))
    in_vahlen = adapt("Wairua", profile(FAMILIES["vahlen"]))
    assert in_motu != "Steinhav"

    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    # Found by the islanders' word for it.
    page.locator("#gazetteer-search").fill(in_motu)
    page.locator('#gazetteer-results [data-gazetteer-id="cities:C1"]').first.click()
    article = page.locator(".gazetteer-article")
    expect(article).to_contain_text("In other tongues")
    expect(article).to_contain_text(f"Motu: {in_motu}")
    expect(article).not_to_contain_text("Outsiders call it")

    # The tongue's page says how it takes in a neighbour's name.
    page.locator("#gazetteer-search").fill("Vahlen")
    page.locator('#gazetteer-results [data-gazetteer-id="tongues:vahlen"]').first.click()
    article = page.locator(".gazetteer-article")
    expect(article).to_contain_text("Other tongues' names in its mouth")
    expect(article).to_contain_text("Words end in")
    if in_vahlen.casefold() != "wairua":
        expect(article).to_contain_text(f"Wairua (Motu) becomes {in_vahlen}")
