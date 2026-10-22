"""The Nations panel's browser half (web/nations.js): the realm field it
reads, the preview it draws, the words on its one Apply button, and the
places it is reached from."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    source = (
        f"const nations=require({json.dumps((WEB / 'nations.js').as_posix())});\n"
        f"const engine=require({json.dumps((WEB / 'sculpt-engine.js').as_posix())});\n"
        + script)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required")
def test_the_packed_field_reads_back_as_the_server_wrote_it(tmp_path):
    import numpy as np
    from world.nations import field_payload
    world = tmp_path / "world"
    world.mkdir()
    realm = np.arange(-1, 23, dtype=np.int16).reshape(4, 6)
    land = (realm % 3 != 0)
    np.savez(world / "world_data.npz", realm=realm, land=land)
    (world / "world_config.json").write_text(json.dumps({"radius_km": 3000.0}))
    (tmp_path / "field.bin").write_bytes(field_payload(str(world)))
    result = _run(f"""
      const bytes=require('fs').readFileSync({json.dumps(str(tmp_path / 'field.bin'))});
      const field=nations.parseField(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset+bytes.length));
      process.stdout.write(JSON.stringify({{width:field.width,height:field.height,
        radius:field.radiusKm,realm:[...field.realm],land:[...field.land]}}));
    """)
    assert (result["width"], result["height"], result["radius"]) == (6, 4, 3000.0)
    assert result["realm"] == realm.reshape(-1).tolist()
    assert result["land"] == land.reshape(-1).astype(int).tolist()


@pytest.mark.skipif(not NODE, reason="node is required")
def test_the_preview_follows_the_waiting_edits_and_spares_capitals_and_sea():
    result = _run("""
      const width=8,height=4,size=width*height;
      const realm=new Int16Array(size).fill(0); for(let i=0;i<size;i++) if(i%width>=4) realm[i]=1;
      const land=new Uint8Array(size).fill(1); land[0]=0;
      const field={width,height,realm,land};
      const lat=row=>90-(row+0.5)*180/height, lon=col=>-180+(col+0.5)*360/width;
      const list=[{value:0,capital:{lat:lat(1),lon:lon(1)}},{value:1,capital:{lat:lat(1),lon:lon(5)}}];
      // Every cell of the world, as one footprint: only land, never the other capital.
      const everything={action:'assign',domain:'settlement',feature_type:'realm',target:'C2',
        target_realm_id:1,fill:'footprint',footprint:{encoding:'x',width,height,spans:[...Array(height).keys()].map(r=>[r,0,width])}};
      const one=nations.previewField(field,list,[everything],op=>nations.footprintCells(op.footprint,width,height));
      const removed=nations.previewField(field,list,[{action:'remove',domain:'settlement',feature_type:'realm',realm_id:0}],()=>[]);
      const wild=nations.previewField(field,list,[{action:'assign',domain:'settlement',feature_type:'realm',
        target:'wilderness',fill:'footprint',footprint:everything.footprint}],op=>nations.footprintCells(op.footprint,width,height));
      process.stdout.write(JSON.stringify({one:[...one.preview],changed:[...one.changed],
        removed:[...removed.preview],wild:[...wild.preview]}));
    """)
    capital = 1 * 8 + 1
    assert result["one"][capital] == 0                      # its capital keeps its cell
    assert result["one"][0] == 0 and result["changed"][0] == 0   # the sea is not painted
    assert all(value == 1 for index, value in enumerate(result["one"]) if index not in (0, capital))
    assert [result["removed"][i] for i in range(8, 12)] == [-3, -3, -3, -3]
    assert result["wild"][capital] == 0 and result["wild"][1 * 8 + 5] == 1
    assert result["wild"].count(-1) == 32 - 3


@pytest.mark.skipif(not NODE, reason="node is required")
def test_the_tint_is_the_chosen_nation_and_the_changed_ground():
    result = _run("""
      const width=4,height=2,size=8;
      const field={width,height,realm:new Int16Array([0,0,1,1,0,0,1,1]),land:new Uint8Array(8).fill(1)};
      const changed=new Uint8Array(8); changed[3]=1;
      const pixels=nations.tintPixels(field,field.realm,changed,{selected:0,colours:new Map([[0,[10,20,30]],[1,[200,100,50]]])});
      process.stdout.write(JSON.stringify([...pixels]));
    """)
    alpha = result[3::4]
    assert alpha[0] > 0 and alpha[1] > 0              # the chosen nation
    assert alpha[2] == 0                              # another, unchanged
    assert result[3 * 4:3 * 4 + 3] == [200, 100, 50] and alpha[3] == 215


@pytest.mark.skipif(not NODE, reason="node is required")
def test_a_brush_and_a_lasso_preview_the_cells_the_rebuild_paints():
    """The browser engine's cells are world/nations.territory_mask's."""
    import numpy as np
    from world.nations import territory_mask
    from world.sphere import Grid
    stroke = {"fill": "line", "radius_km": 700,
              "path": [{"lat": 10, "lon": -20}, {"lat": 25, "lon": 15}]}
    lasso = {"fill": "polygon",
             "path": [{"lat": 40, "lon": 60}, {"lat": 40, "lon": 110}, {"lat": -5, "lon": 95}]}
    result = _run(f"""
      const grid=engine.createGrid(72,36,6371);
      process.stdout.write(JSON.stringify({{
        stroke:nations.territoryCells(engine,grid,{json.dumps(stroke)}),
        lasso:nations.territoryCells(engine,grid,{json.dumps(lasso)})}}));
    """)
    grid = Grid(72, 36, 6371.0)
    for name, operation in (("stroke", stroke), ("lasso", lasso)):
        expected = np.flatnonzero(territory_mask(grid, operation)).tolist()
        assert result[name] == expected, name


@pytest.mark.skipif(not NODE, reason="node is required")
def test_the_apply_button_says_what_it_rebuilds_and_how_long():
    result = _run("""
      const t=nations.applyText;
      process.stdout.write(JSON.stringify({
        none:t({}),
        peoples:t({nationEdits:2,waiting:1,price:{starts_at:'peoples',seconds:150}}),
        quick:t({nationEdits:1,price:{starts_at:'peoples',seconds:40}}),
        others:t({nationEdits:1,otherEdits:2,price:{starts_at:'peoples',seconds:40}}),
        terrain:t({nationEdits:1,otherEdits:1,peoplesOnly:false}),
        unsaved:t({nationEdits:1,price:{starts_at:'tectonics',reason:'it was not kept',seconds:300}}),
        peoplesEdit:[nations.peoplesEdit('feature_removals',{domain:'settlement'}),
          nations.peoplesEdit('feature_removals',{domain:'hydrology'}),
          nations.peoplesEdit('elevation_nudges',{}), nations.peoplesEdit('custom_pois',{})],
        crowded:nations.crowdedBy({lat:10,lon:10},[{founding:true,name:'A',capital:{lat:12,lon:10}},
          {founding:false,name:'B',capital:{lat:10,lon:10}}],1400,6371)?.nation.name,
        apart:nations.crowdedBy({lat:10,lon:10},[{founding:true,name:'A',capital:{lat:-40,lon:10}}],1400,6371),
      }));
    """)
    assert result["none"]["label"] == "Nothing to apply yet"
    assert result["peoples"]["label"] == "Apply 3 changes: rebuild the peoples, about 3 min"
    assert "Terrain, climate and rivers stay exactly as they are" in result["peoples"]["note"]
    assert result["quick"]["label"] == "Apply 1 change: rebuild the peoples, about 40 s"
    assert "Your 2 other Sculpt edits are applied with them" in result["others"]["note"]
    assert result["terrain"]["label"] == "Apply 2 changes and rebuild the world"
    assert "it was not kept" in result["unsaved"]["note"]
    assert result["peoplesEdit"] == [True, False, False, True]
    assert result["crowded"] == "A" and result["apart"] is None
    for words in result.values():
        if isinstance(words, dict) and words.get("label"):
            assert not words["label"].endswith(("…", "...")), words["label"]


def test_the_panel_is_placed_in_the_world_surface_and_reached_from_every_door():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="btn-nations"' in index and 'aria-controls="nations-panel"' in index
    assert 'id="nations-panel" data-panel="floating"' in index
    assert 'id="btn-close-nations"' in index and 'aria-label="Close Nations"' in index
    assert '<script src="nations.js" defer type="application/x-cartovox-workspace" data-workspace-asset="world"></script>' in index
    assert '<link rel="stylesheet" href="/nations.css">' in index
    assert 'id="nations-map-overlay"' in index
    focus = re.search(r'id="btn-focus-map"[^>]*aria-controls="([^"]+)"', index, re.S)
    assert focus and "nations-panel" in focus.group(1).split()
    shell = (WEB / "world-workspace.js").read_text(encoding="utf-8")
    assert "{ title: 'Peoples', ids: ['btn-nations', 'btn-political-hierarchy'] }" in shell
    assert "'nations-panel': 'tools'" in shell
    manager = (WEB / "world-panel-manager.js").read_text(encoding="utf-8")
    assert "'nations-panel': 'btn-nations'" in manager
    assert "'btn-nations': 'nations-panel'" in (WEB / "dashboard-shell.js").read_text(encoding="utf-8")
    assert "['btn-nations', 'Nations: rename, recolour, add or reshape'" in (
        WEB / "atlas-command.js").read_text(encoding="utf-8")
    # The Tools grid and Realms & settlements (dashboard, Sculptor, Lore
    # editor) each open it; Map appearance only changes how the map looks.
    assert "data-political-nations" not in (WEB / "map-political-layers.js").read_text(encoding="utf-8")
    realms = (WEB / "realms-control.js").read_text(encoding="utf-8")
    assert realms.count("${nationsButton()}") == 3 and "context.openNations?.()" in realms
    world = (WEB / "app-world.js").read_text(encoding="utf-8")
    assert "openNations: () => openNationsPanel()" in world
    # The Sculptor tells the panel its list changed.
    assert "cartovox:pending-edits" in (WEB / "editor.js").read_text(encoding="utf-8")


@pytest.mark.skipif(not NODE, reason="node is required")
def test_claim_parameters_read_as_the_sliders_say_them_and_the_preview_header_is_kept(tmp_path):
    from tests.test_nation_strength import _preview_world
    from world.nation_preview import payload
    world = _preview_world(tmp_path)
    (tmp_path / "preview.bin").write_bytes(payload(str(world), {"adding": {"lat": 10.0, "lon": 40.0}}))
    result = _run(f"""
      const bytes=require('fs').readFileSync({json.dumps(str(tmp_path / 'preview.bin'))});
      const field=nations.parseField(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset+bytes.length));
      process.stdout.write(JSON.stringify({{
        texts:[nations.powerText('strength',1.5),nations.powerText('naval_reach',0),nations.powerText('natural_borders',4)],
        same:nations.samePowers({{strength:1,naval_reach:1,natural_borders:1}},nations.defaultPowers()),
        differ:nations.samePowers({{strength:2}},nations.defaultPowers()),
        keys:nations.POWER_KEYS, newValue:field.preview.new_value, approximate:field.preview.approximate,
        grown:[...field.realm].filter(value=>value===field.preview.new_value).length}}));
    """)
    assert result["texts"] == ["×1.5", "none", "×4"]
    assert result["same"] and not result["differ"]
    assert result["keys"] == ["strength", "naval_reach", "natural_borders"]
    assert result["newValue"] == 3 and result["approximate"] and result["grown"] > 0
