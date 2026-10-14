"""Exported river facts describe exactly the hex picture's selected paths."""
import csv
import io
import json
import zipfile

import numpy as np
import pytest

from world import hexcrawl, hex_map, vtt_maps
from test_hex_map import world, REGION, _child, _refinement


def flags(sheet):
    return {(c['column'] - 1, c['row'] - 1) for c in sheet['hexes'] if c['river']}


def drawn(read):
    return {key for river in read.rivers() for key in river['hexes']}


@pytest.mark.parametrize('bounds,size', [(None, 1800), (REGION, 400),
                                        (dict(north=40, south=-20, west=170, east=250), 400)])
@pytest.mark.parametrize('players', [False, True])
@pytest.mark.parametrize('child', [False, True])
def test_world_region_and_unrefined_child_flags_are_selected_paths(world, monkeypatch, bounds, size, players, child):
    _child(monkeypatch, dict(id='north', title='North shore', pins=[]))
    read = hex_map.Reading(str(world), size, bounds, project_id='north' if child else '', players=players)
    assert flags(read.sheet) == drawn(read)
    assert read.rivers() is read._rivers
    # Raw flags describe the sampler, which is deliberately unchanged.
    raw = hexcrawl.build(str(world), size, bounds)
    first, _ = hex_map.render(str(world), size, bounds, long_side=2048, reading=read)
    raw_flags = {c['hex']: c['river'] for c in raw['hexes']}
    for cell in read.sheet['hexes']:
        cell['river'] = raw_flags[cell['hex']]
    same, _ = hex_map.render(str(world), size, bounds, long_side=2048, reading=read)
    assert first.tobytes() == same.tobytes()  # flags never change selected artwork


@pytest.mark.parametrize('size', [150, 300])
def test_refined_policy_still_uses_its_own_selected_paths(world, monkeypatch, size):
    _child(monkeypatch, dict(id='north', title='North shore', pins=[], refinement=dict(settlements={})),
           _refinement(brooks=True))
    read = hex_map.Reading(str(world), size, REGION, project_id='north')
    assert flags(read.sheet) == drawn(read)
    assert drawn(read)
    assert read.rivers() != hex_map.Reading(str(world), size, REGION).rivers()


def test_no_graph_does_not_invent_river_notes_and_archive_discloses_it(world):
    (world / 'hydrology_graph.json').unlink()
    assert flags(hexcrawl.build(str(world), 400, REGION))
    read = hex_map.Reading(str(world), 400, REGION)
    assert read.rivers() == [] and flags(read.sheet) == set()
    data, sheet = hexcrawl.archive(str(world), 400, REGION)
    assert flags(sheet) == set()
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        assert 'Without usable graph paths' in bundle.read('README.txt').decode()


def test_raw_world_flags_are_replaced_and_date_line_paths_are_not_lost(world):
    raw = hexcrawl.build(str(world), 1800)
    read = hex_map.Reading(str(world), 1800)
    assert flags(raw) != drawn(read)
    assert flags(read.sheet) == drawn(read)
    # Move the real fixture continent and graph across the date line.
    with np.load(world / 'world_data.npz') as saved:
        arrays = {key: np.roll(saved[key], 75, axis=1) for key in saved.files}
    np.savez(world / 'world_data.npz', **arrays)
    graph = json.loads((world / 'hydrology_graph.json').read_text())
    for reach in graph['river_reaches']:
        reach['cells'] = [cell//180*180 + (cell%180+75)%180 for cell in reach['cells']]
    (world / 'hydrology_graph.json').write_text(json.dumps(graph))
    bounds = dict(north=40, south=-20, west=140, east=230)
    read = hex_map.Reading(str(world), 400, bounds)
    assert drawn(read) and flags(read.sheet) == drawn(read)
    river_cells = [c for c in read.sheet['hexes'] if c['river']]
    assert any(c['longitude'] < 0 for c in river_cells)
    assert any(c['longitude'] > 0 for c in river_cells)


@pytest.mark.parametrize('child', ['world', 'unrefined', 'refined'])
def test_sheet_csv_svg_png_and_vtt_share_paths_without_source_writes(world, monkeypatch, child):
    _child(monkeypatch, dict(id='north', title='North shore', pins=[], refinement=dict(settlements={})),
           _refinement(brooks=True) if child == 'refined' else None)
    project = 'north' if child != 'world' else ''
    sources = {p.name: p.read_bytes() for p in world.iterdir()}
    read = hex_map.Reading(str(world), 400, REGION, project_id=project)
    wanted = drawn(read)
    sheet_data, sheet = hexcrawl.archive(str(world), 400, REGION, project_id=project)
    assert flags(sheet) == wanted
    with zipfile.ZipFile(io.BytesIO(sheet_data)) as bundle:
        assert flags(json.loads(bundle.read('hexes.json'))) == wanted
        rows = list(csv.DictReader(io.StringIO(bundle.read('hexes.csv').decode())))
        assert {(int(c['column'])-1, int(c['row'])-1) for c in rows if c['river'] == 'True'} == wanted
        assert bundle.read('hexmap.svg').count(b'stroke="#2f6fa3"') == len(wanted)
    # VTT's actual renderer consumes this Reading and serializes its notes.
    seen = []
    original = hex_map.render
    def render(*args, **kwargs):
        seen.append(kwargs['reading'])
        return original(*args, **kwargs)
    monkeypatch.setattr(hex_map, 'render', render)
    _png, _meta, journals, _pins, vtt_sheet = vtt_maps._hexes(world, 400, REGION,
        dict(long_side=2048, project_id=project, players=True), 'foundry')
    assert flags(vtt_sheet) == wanted == drawn(seen[0])
    assert {j['name'].split(' · ')[0] for j in journals if '<dt>river</dt><dd>True</dd>' in j['pages'][0]['text']['content']} == \
        {c['hex'] for c in sheet['hexes'] if c['river']}
    assert {p.name: p.read_bytes() for p in world.iterdir()} == sources
