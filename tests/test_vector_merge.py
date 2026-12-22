"""Several GeoJSON files and shapefiles make one import (world/vector_merge.py)."""
from __future__ import annotations

import base64
import json

import numpy as np
import pytest

from test_terrain_imports import _polygon_record, _ring, shapefile, zipped
from world import import_workshop as iw
from world import vector_merge as vm
from world.geojson_geometry import carried, read_bytes
from world.terrain_interchange import geojson_land

WGS84_PRJ = ('GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],'
             'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]]')


def collection(features, crs=None):
    return json.dumps({"type": "FeatureCollection", **({"crs": {"type": "name", "properties": {"name": crs}}}
                                                         if crs else {}), "features": features}).encode()


def polygon(ring, **properties):
    return {"type": "Feature", "properties": properties,
            "geometry": {"type": "Polygon", "coordinates": [ring]}}


def west():
    return collection([
        polygon([[-60, -20], [-20, -25], [-15, 30], [-55, 35], [-60, -20]], name="Aster"),
        {"type": "Feature", "properties": {"kind": "river", "name": "Lune"},
         "geometry": {"type": "LineString", "coordinates": [[-50, 0], [-30, 5], [-20, 8]]}},
        {"type": "Feature", "properties": {"kind": "town", "name": "Vel"},
         "geometry": {"type": "Point", "coordinates": [-40, 10]}}])


def east_mercator():
    return collection([polygon([[2_000_000, -2_000_000], [6_000_000, -2_000_000],
                                [6_000_000, 3_000_000], [2_000_000, 3_000_000],
                                [2_000_000, -2_000_000]])], crs="EPSG:3857")


def islands_zip():
    shp = shapefile([_polygon_record(1, [_ring([(70, -30), (70, 10), (100, 10), (100, -30)])])])
    return zipped({"islands.shp": shp, "islands.prj": WGS84_PRJ})


def files():
    return [{"data": west(), "filename": "west.geojson"},
            {"data": east_mercator(), "filename": "east.geojson"},
            {"data": islands_zip(), "filename": "islands.zip"}]


def test_land_is_the_union_of_each_file_read_alone_and_features_are_kept():
    merged = vm.merge(files())
    alone = [iw.read_source(entry["data"], entry["filename"])["field"] > .5 for entry in files()]
    together = iw.read_source(merged["data"], merged["filename"])["field"] > .5
    np.testing.assert_array_equal(together, np.logical_or.reduce(alone))
    assert all(part.any() for part in alone)
    counts = carried(read_bytes(merged["data"]))
    assert counts["rivers"] == 1 and counts["cities"] == 1
    by_name = {record["filename"]: record for record in merged["files"]}
    assert by_name["east.geojson"]["reprojected"] and "3857" in by_name["east.geojson"]["crs"]
    assert not by_name["west.geojson"]["reprojected"]
    assert by_name["islands.zip"]["source"] == "shapefile"
    assert by_name["west.geojson"]["carried"]["rivers"] == 1
    assert merged["bounds"][0] == -60 and merged["bounds"][2] == 100
    assert "3 files combined" in merged["summary"]


def test_combined_file_is_a_whole_planet_and_its_review_lists_each_file():
    merged = vm.merge(files())
    review = iw.inspect(merged["data"], merged["filename"])
    assert review["world_extent"]["suggested"] == "planet"
    rows = {row["what"]: row["detail"] for row in review["report"]["transformed"]}
    assert "west.geojson" in rows["Files combined"] and "islands.zip" in rows["Files combined"]
    assert review["geojson_geometry"]["merged_from"][1]["filename"] == "east.geojson"
    prepared = iw.prepare_generation(merged["data"], merged["filename"])
    saved = {row["what"] for row in prepared["report"]["import_report"]["transformed"]}
    assert "Files combined" in saved


@pytest.mark.parametrize("case", ["unsupported", "not-degrees", "picture", "azgaar", "one"])
def test_files_that_cannot_be_placed_together_are_refused_by_name(case):
    rows = files()
    if case == "unsupported":
        rows.append({"data": collection([polygon([[0, 0], [1, 0], [1, 1], [0, 0]])], crs="EPSG:999999"),
                     "filename": "odd.geojson"})
    elif case == "not-degrees":
        rows.append({"data": collection([polygon([[300000, 5e6], [7e5, 5e6], [7e5, 5.6e6], [300000, 5e6]])]),
                     "filename": "metres.geojson"})
    elif case == "picture":
        rows.append({"data": b"\x89PNG", "filename": "sketch.png"})
    elif case == "azgaar":
        rows.append({"data": json.dumps({"info": {"version": "1.9"}, "pack": {"cells": {}},
                                         "grid": {}, "settings": {}}).encode(),
                     "filename": "fmg.json"})
    else:
        rows = rows[:1]
    with pytest.raises(ValueError) as refused:
        vm.merge(rows)
    message = str(refused.value)
    expected = {"unsupported": "odd.geojson", "not-degrees": "metres.geojson",
                "picture": "sketch.png", "azgaar": "fmg.json", "one": "two or more"}.get(case)
    if expected:
        assert expected in message
    if case in ("unsupported", "not-degrees"):
        assert "cannot be placed with the other files" in message


def test_route_returns_the_combined_geojson_as_a_data_url(tmp_path):
    from studio_routes.actions import post_import_workshop_merge_vectors
    body = {"files": [{"name": entry["filename"], "data_url": "data:application/octet-stream;base64,"
                       + base64.b64encode(entry["data"]).decode()} for entry in files()]}
    response = post_import_workshop_merge_vectors(body, {}, {"worlds_root": lambda: tmp_path})
    assert response.status == 200, response.body
    data = base64.b64decode(response.body["data_url"].split(",", 1)[1])
    assert response.body["name"] == "combined-map.geojson" and len(response.body["files"]) == 3
    assert vm.merged_from(data)[2]["filename"] == "islands.zip"
    mask, meta = geojson_land(data)
    assert mask.any() and meta["crs"] is None
    bad = post_import_workshop_merge_vectors({"files": body["files"][:1]}, {}, {"worlds_root": lambda: tmp_path})
    assert bad.status == 400 and "two or more" in bad.body["error"]


def test_several_vector_files_are_merged_not_sent_to_the_picture_mosaic():
    import shutil
    import subprocess
    import textwrap
    from pathlib import Path
    node_binary = shutil.which("node")
    if node_binary is None:
        pytest.skip("node is not installed")
    workshop = (Path(__file__).resolve().parents[1] / "web" / "import-workshop.js").as_posix()
    source = textwrap.dedent(f"""
      const W=require({json.dumps(workshop)});
      function node(id){{return {{id,value:'',textContent:'',innerHTML:'',dataset:{{}},
        classList:{{add(){{}},remove(){{}},toggle(){{}},contains(){{return false;}}}},
        addEventListener(){{}},removeEventListener(){{}},querySelector:()=>null,setAttribute(){{}}}};}}
      const nodes={{}};
      ['import-workshop','terrain-heightfield-status','terrain-heightfield-file','btn-clear-heightfield',
       'btn-generate-full'].forEach(id=>nodes[id]=node(id));
      const calls=[];let opened=null;
      const state={{terrainImportUpload:null}};
      class FileReader {{ readAsDataURL(file){{ this.result='data:x;base64,AA'; setTimeout(()=>this.onload(),0); }} }}
      const w=W.create({{document:{{getElementById:id=>nodes[id]||null}}, state, FileReader,
        fetch: async (url, init)=>{{calls.push({{url, body: JSON.parse(init.body)}});
          if (url.endsWith('merge-vectors')) return {{ok:true, json: async()=>({{name:'combined-map.geojson',
            size:4, data_url:'data:application/geo+json;base64,e30=', files:[], summary:'2 files combined.'}})}};
          return {{ok:false, json: async()=>({{error:'offline'}})}};}},
        openMosaic: options=>{{opened=options;}}}});
      const mixed=w.readImportFiles([{{name:'a.geojson',size:1}},{{name:'b.png',size:1}}]);
      const mixedStatus=nodes['terrain-heightfield-status'].textContent;
      const vectors=w.readImportFiles([{{name:'a.geojson',size:1}},{{name:'islands.zip',size:1}}]);
      setTimeout(()=>{{ w.readImportFiles(['towns.shp','towns.shx','towns.dbf','towns.shp.xml']
        .map(name=>({{name,size:1}}))); }}, 30);
      setTimeout(()=>{{
        const parts=calls.filter(c=>c.url.endsWith('merge-vectors'))[1];
        console.log(JSON.stringify({{mixed, parts: parts && parts.body.files.map(f=>f.name), mixedStatus, vectors, opened,
          merge: calls[0] && {{url: calls[0].url, names: calls[0].body.files.map(f=>f.name)}},
          upload: state.terrainImportUpload && state.terrainImportUpload.name,
          inspect: calls[1] && calls[1].body.filename}}));
      }}, 80);""")
    done = subprocess.run([node_binary, "-e", source], capture_output=True, text=True, check=True)
    result = json.loads(done.stdout)
    assert result["mixed"] is False and "Choose either map pictures" in result["mixedStatus"]
    assert result["vectors"] is True and result["opened"] is None
    assert result["merge"] == {"url": "/api/import-workshop/merge-vectors",
                               "names": ["a.geojson", "islands.zip"]}
    assert result["upload"] == "combined-map.geojson"
    assert result["inspect"] == "combined-map.geojson"
    # A shapefile's parts go together; its indexes stay behind.
    assert result["parts"] == ["towns.shp", "towns.dbf"]
