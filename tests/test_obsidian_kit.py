"""The Obsidian fantasy kit (world/obsidian_kit.py): a Leaflet map note, the
cultures' calendars as Calendarium imports them, and the bestiary's
creatures with Fantasy Statblocks blocks, each in the shape its plugin
reads."""
import json
import os
import re
import zipfile

import numpy as np
import pytest

from world import bestiary
from world import calendar as cal
from world import calendar_export as ce
from world import obsidian_kit as kit


def _block(text: str, language: str) -> dict:
    """The ``key: value`` lines of a fenced block, each value read as YAML
    flow (written as JSON, which is YAML); a repeated key collects a list."""
    body = re.search(rf"```{language}\n(.*?)\n```", text, re.S).group(1)
    out: dict = {}
    for line in body.splitlines():
        if line.startswith("    - "):
            # A key's list in the plugin's documented form (``bounds:``).
            out[key] = (out[key] or []) + [json.loads(line[6:])]
            continue
        if line.endswith(":"):
            key = line[:-1]
            out[key] = None
            continue
        key, _, value = line.partition(": ")
        try:
            value = json.loads(value)
        except ValueError:
            pass
        if key in out:
            out[key] = (out[key] if isinstance(out[key], list) and key.startswith("marker")
                        else [out[key]]) + [value]
        else:
            out[key] = value
    return out


def test_a_creatures_statblock_carries_its_own_stat_line():
    creature = bestiary.clean({"name": 'Marsh: "wyrm"', "description": "Long.", "danger": 4,
                               "lair": "water", "stats": [{"name": "Armour", "value": "14"},
                                                          {"name": "Moves", "value": "swim 40 ft."}]})
    page = bestiary.vault_page({**creature, "range_share": 0.25, "realms": ["Aux"]})
    block = _block(page, "statblock")
    assert block["name"] == 'Marsh: "wyrm"' and block["type"] == "creature, danger 4 of 5"
    assert block["traits"][:2] == [{"name": "Armour", "desc": "14"}, {"name": "Moves", "desc": "swim 40 ft."}]
    assert {"name": "Lair", "desc": "Rivers and lakes"} in block["traits"]
    assert block["traits"][-1] == {"name": "Range", "desc": "25.0% of the land; met in Aux"}
    assert page.startswith("---\ntype: \"creature\"") and "\n# Marsh: \"wyrm\"\n" in page
    plain = bestiary.statblock(bestiary.clean({"name": "Hare", "danger": 1}))
    assert "traits" not in _block(plain, "statblock")
    with pytest.raises(ValueError):
        bestiary.clean({"name": "Too many", "stats": [{"name": f"S{n}", "value": "1"} for n in range(25)]})
    with pytest.raises(ValueError):
        bestiary.clean({"name": "No name", "stats": [{"name": "", "value": "1"}]})


def test_a_calendar_exports_as_calendarium_imports_it():
    earth = cal.build_calendar(year_length_days=365.2422, day_length_hours=24.0,
                               moon_orbital_period_days=27.3217, axial_tilt_deg=23.44)
    design = {"id": "C1", "name": "Crown Reckoning",
              "months": [{"name": f"M{index + 1}"} for index in range(12)],
              "weekdays": [{"name": f"W{index + 1}"} for index in range(7)],
              "era": {"name": "Crown", "short": "AC", "start_year": 412},
              "intercalation": {"rule": "outside_days", "name": "Hollow Days"},
              "festivals": [{"id": "a", "name": "Year's Turning", "day_of_year": 0, "recurrence": "yearly"},
                            {"id": "b", "name": "Moonfeast", "day_of_year": 3, "recurrence": "monthly"}]}
    exported = json.loads(json.dumps(ce.fantasy_calendar(design, earth, "Test")))
    year = exported["static_data"]["year_data"]
    assert exported["name"] == "Crown Reckoning"
    assert sum(span["length"] for span in year["timespans"]) == 365
    assert year["timespans"][-1] == {"name": "Hollow Days", "type": "intercalary", "interval": 1,
                                     "offset": 0, "length": year["timespans"][-1]["length"]}
    assert all(span["type"] == "month" for span in year["timespans"][:12])
    assert year["global_week"] == [f"W{index + 1}" for index in range(7)]
    assert year["leap_days"][0]["interval"] == "4" and year["leap_days"][0]["timespan"] == 12
    assert exported["static_data"]["moons"][0]["cycle"] == pytest.approx(29.5306, abs=1e-3)
    assert exported["static_data"]["eras"][0]["abbreviation"] == "AC"
    assert exported["dynamic_data"]["year"] == 412
    turning, feast = exported["events"]
    assert turning["data"]["conditions"] == [["Month", "0", ["0"]], ["&&"], ["Day", "0", ["1"]]]
    assert feast["data"]["conditions"] == [] and feast["description"].startswith("Every full moon")


@pytest.fixture
def world(tmp_path):
    """A world with a relief in its vault, two cultures' calendars and a creature."""
    height, width = 45, 90
    lat = 90.0 - (np.arange(height) + 0.5) * 4.0
    land = np.broadcast_to(lat[:, None] > -200, (height, width)).copy()
    temp = np.full((height, width), 15.0, np.float32)
    np.savez(tmp_path / "world_data.npz", elevation=np.where(land, 200.0, -3000.0), land=land,
             temp_annual=temp, temp_warmest=temp + 8, temp_coldest=temp - 8,
             precip_annual=np.full((height, width), 900.0), canopy=np.full((height, width), 0.5),
             is_river=np.zeros_like(land), lake=np.zeros_like(land), biome_id=np.full((height, width), 14))
    (tmp_path / "world_config.json").write_text(json.dumps(
        {"radius_km": 6000.0, "year_length_days": 402.0, "day_length_hours": 26.0}))
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "planet": {"seed": 7, "radius_km": 6000.0},
        "names": {"world": "Testmark", "cultures": {"C1": "The Celen", "C2": "The Orenen"},
                  "languages": {"C1": "aeloria", "C2": "aeloria"},
                  "cities": {"C1": "Celebion", "C2": "Orenedor"}},
        "cradles": [{"lat": 23.5, "lon": -46.5}, {"lat": -12.0, "lon": 8.0}]}))
    assets = tmp_path / "codex" / "_generated" / "assets"
    assets.mkdir(parents=True)
    (assets / "01_relief.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    bestiary.update(str(tmp_path), {"revision": 0, "action": "save", "creature": {
        "name": "Fen hound", "danger": 3, "stats": [{"name": "Bite", "value": "1d8"}]}})
    return tmp_path


def test_the_kit_writes_the_map_calendars_and_creatures_into_the_vault(world):
    result = kit.write_kit(str(world), fresh=True)
    generated = world / "codex" / "_generated"
    assert kit.MAP_PAGE in result["written"]
    page = (generated / kit.MAP_PAGE).read_text()
    leaflet = _block(page, "leaflet")
    assert leaflet["image"] == "[[01_relief.png]]"
    assert leaflet["bounds"] == [[90, -180], [-90, 180]]
    assert leaflet["markerTag"] == list(kit.MARKER_TAGS)
    assert leaflet["scale"] == pytest.approx(2 * np.pi * 6000.0 / 360.0, rel=1e-4)
    calendars = sorted(os.listdir(generated / kit.CALENDAR_DIR))
    assert len(calendars) == 2 and all(name.endswith(".fantasy-calendar.json") for name in calendars)
    body = json.loads((generated / kit.CALENDAR_DIR / calendars[0]).read_text())
    assert sum(span["length"] for span in body["static_data"]["year_data"]["timespans"]) == 402
    creature = (generated / kit.BESTIARY_DIR / "Fen hound.md").read_text()
    assert _block(creature, "statblock")["traits"][0] == {"name": "Bite", "desc": "1d8"}

    # Packed again with nothing changed: nothing is drawn again, so an edit
    # the author's vault laid on a page holds.
    with open(generated / kit.BESTIARY_DIR / "Fen hound.md", "a") as handle:
        handle.write("\nMy own note.\n")
    assert kit.write_kit(str(world))["written"] == []
    assert "My own note." in (generated / kit.BESTIARY_DIR / "Fen hound.md").read_text()
    # The creature deleted: its page goes with it.
    bestiary.update(str(world), {"revision": 1, "action": "delete",
                                 "id": bestiary.read(str(world))["creatures"][0]["id"]})
    assert kit.write_kit(str(world))["removed"] == [f"{kit.BESTIARY_DIR}/Fen hound.md"]
    assert not (generated / kit.BESTIARY_DIR / "Fen hound.md").exists()


def test_the_calendarium_route_sends_the_file(world):
    from studio_routes.calendars import get_calendar_calendarium
    response = get_calendar_calendarium("w", str(world), {"calendar": ["C1"]}, {})
    assert response.status == 200 and response.content_type == "application/json"
    assert json.loads(response.body)["static_data"]["year_data"]["timespans"]
    missing = get_calendar_calendarium("w", str(world), {"calendar": ["nope"]}, {})
    assert missing.status == 404


def test_the_vault_zip_carries_the_kit(world):
    from world.codex import pack_codex_vault
    (world / "world_lore.json").write_text(json.dumps({"world_name": "Testmark"}))
    path = pack_codex_vault(str(world), str(world / "vault.zip"))
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
    assert "Compendium/_generated/World map.md" in names
    assert "Compendium/_generated/Bestiary/Fen hound.md" in names
    assert sum(name.startswith("Compendium/_generated/Calendars/") for name in names) == 2


def _lore(world):
    (world / "world_lore.json").write_text(json.dumps({
        "world_name": "Testmark",
        "cultures": [{"id": "culture_1", "name": "The Celen"}, {"id": "culture_2", "name": "The Orenen"}],
        "realms": [{"id": "realm_1", "name": "Celenmark", "culture_name": "The Celen",
                    "description": "An old hold."}],
        "religions": [{"id": "faith_1", "name": "The Celenmark Rite", "sacred_site": "Celebion"}]}))


def test_the_kit_reads_only_what_its_key_holds(world, monkeypatch):
    """Every file a drawing reads is a stamp in the kit's key, and every part
    of the summary and lore it reads is in ``summary_part``/``lore_part``:
    else a lore save would be handed a stale drawing."""
    from world import manifest
    _lore(world)
    read_files, read_keys = set(), set()

    class Recorded(dict):
        def __init__(self, data, prefix):
            super().__init__(data)
            self.prefix = prefix

        def _note(self, key, value):
            path = f"{self.prefix}/{key}"
            read_keys.add(path)
            return Recorded(value, path) if isinstance(value, dict) and path.count("/") < 2 else value

        def __getitem__(self, key):
            return self._note(key, dict.__getitem__(self, key))

        def get(self, key, default=None):
            return self._note(key, dict.__getitem__(self, key)) if key in self else default

    real_load = manifest.load_json

    def load(path):
        name = os.path.basename(str(path))
        read_files.add(name)
        value = real_load(path)
        return Recorded(value, name) if name in ("world_summary.json", "world_lore.json") else value
    monkeypatch.setattr(manifest, "load_json", load)
    real_np_load = np.load
    monkeypatch.setattr(np, "load", lambda path, *a, **k: read_files.add(os.path.basename(str(path)))
                        or real_np_load(path, *a, **k))
    files = kit._draw_kit(str(world), str(world / "codex" / "_generated"))
    assert any(name.startswith(kit.CALENDAR_DIR) for name in files)
    assert read_files <= set(kit.KIT_INPUTS) | {"world_summary.json", "world_lore.json"}, read_files
    # Whole parts, and the summary's names by kind (each kind's rows whole).
    whole = {f"world_summary.json/{key}" for key in kit.summary_part({}) if key != "names"}
    whole |= {f"world_lore.json/{key}" for key in kit.lore_part({})}
    names = {f"world_summary.json/names/{key}" for key in kit.SUMMARY_NAMES}
    for path in read_keys:
        assert ("/".join(path.split("/")[:2]) in whole or "/".join(path.split("/")[:3]) in names
                or path == "world_summary.json/names"), path


def test_a_lore_save_that_changes_nothing_the_kit_reads_keeps_its_drawing(world, monkeypatch):
    _lore(world)
    generated = str(world / "codex" / "_generated")
    summary_path, lore_path = world / "world_summary.json", world / "world_lore.json"
    summary, lore = json.loads(summary_path.read_text()), json.loads(lore_path.read_text())
    drawn = []
    real = kit._draw_kit
    monkeypatch.setattr(kit, "_draw_kit", lambda *a: drawn.append(1) or real(*a))
    kit._DRAWN.clear()

    def saved(new_summary, new_lore):
        summary_path.write_text(json.dumps(new_summary))
        lore_path.write_text(json.dumps(new_lore))
        kit.document_written(str(summary_path), new_summary)
        kit.document_written(str(lore_path), new_lore)
    saved(summary, lore)
    first = kit.kit_files(str(world), generated)
    assert kit.kit_files(str(world), generated) == first and len(drawn) == 1
    # A new description and a summary carrying its lore: the same drawing.
    lore["realms"][0]["description"] = "A hold rebuilt."
    saved({**summary, "lore": lore}, lore)
    assert kit.kit_files(str(world), generated) == first and len(drawn) == 1
    # A people renamed is drawn again, as is any file the kit reads.
    saved({**summary, "names": {**summary["names"], "cultures": {"C1": "The Celmen", "C2": "The Orenen"}}}, lore)
    assert kit.kit_files(str(world), generated) != first and len(drawn) == 2
    (world / "calendars.json").write_text(json.dumps({"schema_version": 1, "calendars": []}))
    kit.kit_files(str(world), generated)
    assert len(drawn) == 3
    # A summary written by anyone else is not known without reading it.
    summary_path.write_text(json.dumps(summary))
    kit.kit_files(str(world), generated)
    kit.kit_files(str(world), generated)
    assert len(drawn) == 5


def test_first_save_reuses_a_verified_kit_but_redraws_changed_references(world, monkeypatch):
    _lore(world)
    root = str(world)
    generated = world / "codex" / "_generated"
    files = kit.write_kit(root, fresh=True)["files"]
    assert files and kit.MAP_PAGE in files
    drew = []
    draw = kit._draw_kit
    monkeypatch.setattr(kit, "_draw_kit", lambda *args: drew.append(True) or draw(*args))

    def reset():
        kit._DRAWN.clear()
        kit._WRITTEN.clear()

    lore_path = world / "world_lore.json"
    lore = json.loads(lore_path.read_text())
    lore["realms"][0]["description"] = "A crossing rebuilt."
    lore_path.write_text(json.dumps(lore))
    reset()
    assert kit.write_kit(root, fresh=True)["files"] == files
    assert not drew

    lore["religions"][0]["name"] = "A different rite"
    lore_path.write_text(json.dumps(lore))
    reset()
    kit.write_kit(root, fresh=True)
    assert len(drew) == 1

    page = generated / kit.MAP_PAGE
    original = page.read_bytes()
    page.write_bytes(original + b"edited")
    reset()
    assert kit.MAP_PAGE in kit.write_kit(root, fresh=True)["written"]
    assert page.read_bytes() == original
    assert len(drew) == 2
