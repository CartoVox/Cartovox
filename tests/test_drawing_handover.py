"""What the author draws on the blank canvas is what the build is handed, and
what a recipe or a Reseed of that world hands on again."""
import json

import numpy as np

from test_world_canvas_module import _run
from world import map_intent
from world import world_recipe as wr
from world.drawn_rivers import (COVER_CLASSES, normalise_cities, normalise_realms,
                                normalise_rivers, normalise_roads, normalise_sources)
from world.route_kinds import RAIL_KINDS, ROAD_KINDS


def handed_over():
    return _run("""
      const state={terrainImportUpload:null,settingsValues:{}};
      const controller=workshopModule.create({document,state,updateOverrideCount(){},
        setTimeout:base.setTimeout,clearTimeout:base.clearTimeout,escapeHtml:value=>String(value),
        fetch:async()=>({ok:false,json:async()=>({error:'offline'})})});
      const line=(k,n=3)=>Array.from({length:n},(_,i)=>[k/10+i/100,i/50]);
      const many=(n,make)=>Array.from({length:n},(_,k)=>make(k));
      const kinds=KINDS;
      controller.applyDrawing({name:'d.png',data_url:'data:image/png;base64,AAAA',width:1024,height:512,
        land_share:.3,strokes:1,tools:['land'],rivers_mode:'generated',
        river_sources:[{id:'s1',kind:'spring',regime:'perennial',strength_m3s:400,lon:4,lat:5,points:[[4,5]]}],
        rivers:many(200,k=>({geo:line(k)})),
        labels:many(500,k=>({text:`Place ${k}`,kind:'place',lon:k/10,lat:1})),
        realms:many(40,k=>({name:`Realm ${k}`,colour:'#112233',geo:line(k,400)})),
        cities:many(500,k=>({name:`Town ${k}`,kind:'town',lon:k/10,lat:2})),
        roads:many(300,k=>({geo:line(k),name:`Road ${k}`,road_class:kinds[k%kinds.length]})),
        sea_lanes:many(100,k=>({geo:line(k)})),
        cover:{data_url:'data:image/png;base64,COVER',classes:['forest']},
        biome_paint:{data_url:'data:image/png;base64,BIOME'}});
      process.stdout.write(JSON.stringify(state.terrainImportUpload.drawn));
    """.replace("KINDS", json.dumps(ROAD_KINDS + RAIL_KINDS)))


def test_a_full_drawing_reaches_the_build_uncut():
    drawn = handed_over()
    assert len(normalise_rivers(drawn["rivers"])) == 200
    assert len(drawn["labels"]) == 500
    assert len(normalise_cities(drawn["cities"])) == 500
    assert len(normalise_realms(drawn["realms"])) == 40
    roads = normalise_roads(drawn["roads"])
    assert len(roads) == 300 and len(normalise_roads(drawn["sea_lanes"])) == 100
    assert {road["road_class"] for road in roads} == set(ROAD_KINDS + RAIL_KINDS)
    # Whose rivers, the springs and the painted biomes used to be left behind.
    assert drawn["rivers_mode"] == "generated"
    assert normalise_sources(drawn["river_sources"])[0]["id"] == "s1"
    assert drawn["biome_paint"] == {"data_url": "data:image/png;base64,BIOME"}
    assert drawn["cover"]["data_url"].endswith("COVER")


def painted_world(directory, completion=None):
    """A drawn world's folder with a forest and a painted biome in it."""
    classes = np.full((40, 80), map_intent.NO_READING, np.uint8)
    classes[10:20, 10:30] = map_intent.CLASS_IDS.index("forest")
    biomes = np.full((40, 80), map_intent.NO_READING, np.uint8)
    biomes[22:26, 40:50] = 6
    (directory / "source_heightfield.png").write_bytes(b"heights")
    (directory / "source_map_original.png").write_bytes(b"drawing")
    map_intent.write_sidecar(map_intent.sidecar_path(str(directory / "source_heightfield.png")),
                             classes, biome_author=biomes)
    report = {"using_kind": "heightfield", "sea_level": .5, "source_filename": "drawn-world.png",
              "world_completion": completion or {"enabled": False},
              "drawn_canvas": {"canvas_width": 80, "canvas_height": 40, "rivers": [], "labels": [],
                               "cover": {"painted_share": .06}, "biomes": {"painted_share": .01}}}
    (directory / "terrain_import_recipe.json").write_text(json.dumps(report))
    return classes, biomes


def test_painted_cover_and_biomes_come_back_from_a_recipe(tmp_path):
    from studio_routes.jobs import _drawn_biomes, _drawn_cover
    classes, biomes = painted_world(tmp_path)
    drawn = wr._terrain_from_world(str(tmp_path), {}, [], embed=False)["drawn"]
    assert drawn["cover"]["classes"] == list(COVER_CLASSES)
    again = {"report": {}}
    assert _drawn_cover(drawn["cover"], again) and _drawn_biomes(drawn["biome_paint"], again)
    np.testing.assert_array_equal(again["class_index"], classes)
    np.testing.assert_array_equal(again["biome_author"], biomes)


def test_a_placed_drawing_gives_back_only_its_own_part(tmp_path):
    placed = {"enabled": True, "placed_bounds_pixels": [10, 10, 30, 50], "canvas_shape": [40, 80]}
    _classes, biomes = painted_world(tmp_path, placed)
    from studio_routes.jobs import _drawn_biomes
    drawn = wr._terrain_from_world(str(tmp_path), {}, [], embed=False)["drawn"]
    again = {"report": {"world_completion": placed}}
    _drawn_biomes(drawn["biome_paint"], again)
    np.testing.assert_array_equal(again["biome_author"], biomes)


def test_a_reseed_keeps_painted_biomes(tmp_path):
    from world import reseed
    _classes, biomes = painted_world(tmp_path)
    kept = reseed._terrain_from_world(str(tmp_path), {"terrain_heightmap_path": "source_heightfield.png"})
    np.testing.assert_array_equal(kept["preparation"]["biome_author"], biomes)
