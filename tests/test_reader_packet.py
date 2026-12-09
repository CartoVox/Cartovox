"""The reader's companion (F-7): the author's chosen pages, the map, the names and the history."""
import io
import json
import zipfile

import pytest

from world.reader_packet import build


def test_a_companion_holds_what_the_author_chose_and_nothing_secret(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.historical_maps import update_historical_map, load_historical_map
    from world.lore_override import reapply_to_world, save_lore_overrides
    world = str(build_professionalization_world(tmp_path))
    save_lore_overrides(world, {"notes": {"secret-plan": "The council will betray Eastmark."}})
    reapply_to_world(world)
    era = load_historical_map(world)["eras"][0]["id"]
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": {
        "id": "event_charter", "title": "The charter signed", "year": 12, "end_year": 13,
        "description": "The ports agree.", "geometry": {"type": "point", "coordinates": [1, 1]}}})
    # end_year is exclusive: a three-year siege from year 20 ends before 23.
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": {
        "id": "event_siege", "title": "The long siege", "year": 20, "end_year": 23,
        "geometry": {"type": "point", "coordinates": [1, 1]}}})
    built = build(world, ["realms:C1", "cities:C1", "realms:C1", "nonsense:9"], "The Meridian Companion")
    archive = zipfile.ZipFile(io.BytesIO(built["zip"]))
    names = sorted(archive.namelist())
    root = "The Meridian Companion"
    assert f"{root}/Companion.md" in names and f"{root}/Realms/Westreach.md" in names
    assert f"{root}/Places/Westhaven.md" in names and built["pages"] == 2
    assert f"{root}/History.md" in names
    history = archive.read(f"{root}/History.md").decode()
    assert "Year 12 — **The charter signed**: The ports agree." in history
    assert "Year 20–22 — **The long siege**" in history
    everything = "".join(archive.read(name).decode("utf-8", "ignore") for name in names if name.endswith(".md"))
    assert "betray" not in everything and "Story" not in everything
    contents = archive.read(f"{root}/Companion.md").decode()
    assert "- [[Westreach]]" in contents and "- [[History]]" in contents
    only_pages = build(world, ["realms:C2"], "", parts=[])
    assert any(name.endswith("Realms/Eastmark.md") for name in zipfile.ZipFile(io.BytesIO(only_pages["zip"])).namelist())
    assert not only_pages["history"] and not only_pages["map"]
    with pytest.raises(ValueError):
        build(world, [], "", parts=[])


def test_the_browser_starts_with_realms_peoples_characters_and_capitals():
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "web" / "reader-packet.js"
    script = f"""const r=require({json.dumps(str(module))});
const rows=[{{id:'realms:C1',kind:'realms'}},{{id:'cities:C1',kind:'cities',subtitle:'Capital · A'}},{{id:'cities:t1',kind:'cities',subtitle:'Town'}},{{id:'characters:Mara',kind:'characters'}},{{id:'rivers:R1',kind:'rivers'}}];
process.stdout.write(JSON.stringify([[...r.defaults(rows)],r.query(new Set(['realms:C1','cities:C1']),new Set(['map']),'A book')]));"""
    chosen, query = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert chosen == ["realms:C1", "cities:C1", "characters:Mara"]
    assert query == "entries=realms%3AC1%2Ccities%3AC1&parts=map&title=A+book"


def test_many_pages_are_shown_ranged_and_chosen_together():
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "web" / "reader-packet.js"
    script = f"""const r=require({json.dumps(str(module))});
const rows=[{{id:'realms:C1',name:'Westreach',kind:'realms'}},{{id:'cities:C1',name:'Westhaven',kind:'cities'}},
  {{id:'rivers:R1',name:'The Rill',kind:'rivers'}},{{id:'characters:Mara',name:'Mara',kind:'characters'}},
  {{id:'realms:C2',name:'Eastmark',kind:'realms'}}];
const shown=r.shown(rows,'');
process.stdout.write(JSON.stringify({{
  shown:shown.map(row=>row.id),
  west:r.shown(rows,'west').map(row=>row.id),
  range:r.between(shown,'realms:C1','cities:C1'),
  back:r.between(shown,'cities:C1','realms:C1'),
  lost:r.between(shown,'nonsense:1','cities:C1'),
  gone:r.between(shown,'realms:C1','nonsense:1'),
  added:[...r.withChosen(new Set(['realms:C1']),['cities:C1','characters:Mara'],true)],
  cleared:[...r.withChosen(new Set(['realms:C1','cities:C1','characters:Mara']),
    ['realms:C1','cities:C1'],false)],
}}));"""
    out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    # Groups keep their order; within a group the index order holds.
    assert out["shown"] == ["realms:C1", "realms:C2", "characters:Mara", "cities:C1", "rivers:R1"]
    assert out["west"] == ["realms:C1", "cities:C1"]
    # A range is inclusive and works from either end; a hidden anchor
    # chooses what was clicked rather than nothing.
    assert out["range"] == ["realms:C1", "realms:C2", "characters:Mara", "cities:C1"]
    assert out["back"] == out["range"]
    assert out["lost"] == ["cities:C1"]
    assert out["gone"] == []
    assert out["added"] == ["realms:C1", "cities:C1", "characters:Mara"]
    assert out["cleared"] == ["characters:Mara"]
