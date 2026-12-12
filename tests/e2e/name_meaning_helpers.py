"""A name's meaning follows the name (Delta V1 tester: "How do you change the
meaning of names in Rename everything?").

Written own names carry the author's meaning, any meaning can be edited
without renaming, and a renamed row in Rename everything starts with an
empty meaning rather than the old name's."""
import json

from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

WORLD_ID = "world_professionalization"


def submit_name(page, button, *, expected_status=200):
    """Wait for the write before checking the refreshed Compendium."""
    with page.expect_response(lambda r: r.url.endswith("/names") and r.request.method == "PATCH") as saved:
        button.click()
    response = saved.value
    assert response.status == expected_status, (response.status, response.text())
    if expected_status == 409:
        assert response.json()["conflict"]["revision"]


def _seed_etymology(world):
    """The fixture's names carry no etymology; give its two towns one each
    and build the registry from them the way a generated world does."""
    from world.manifest import atomic_write_json
    from world.naming import write_name_registry

    summary = json.loads((world / "world_summary.json").read_text())
    names = summary["names"]
    names["etymology"] = {"cities": {
        "C1": {"name": "Westhaven", "gloss": "west + haven", "say": "WEST-hay-ven",
               "roots": [{"form": "west", "meaning": "west"},
                         {"form": "haven", "meaning": "haven"}]},
        "s1": {"name": "Eastmere", "gloss": "east + lake",
               "roots": [{"form": "east", "meaning": "east"},
                         {"form": "mere", "meaning": "lake"}]},
    }}
    summary["name_registry"] = write_name_registry(str(world), names, 20260830)
    atomic_write_json(str(world / "world_summary.json"), summary)


def _facts(page, entity):
    dossier = page.evaluate(
        f"fetch('/api/worlds/{WORLD_ID}/gazetteer/entry?id={entity}').then(r => r.json())")
    section = next(row for row in dossier["sections"] if row["id"] == "name")
    return {row["label"]: row for row in section["facts"]}


