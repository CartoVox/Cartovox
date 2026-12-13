"""Geographic evidence is optional, pin-scoped, fresh and read-only."""
import copy
import json
import re
from pathlib import Path

import numpy as np
import pytest

from studio_routes.place_finder import get_place_finder, post_place_shortlists
from tests.test_gazetteer import build_world, _hashes
from world import place_finder, place_shortlists
from world.gazetteer import build_gazetteer_index
from world.manifest import ensure_manifest, update_manifest
from world.project_backup import export_project_backup, import_project_backup


def test_finder_samples_pins_without_mutating_files_or_cached_gazetteer(tmp_path):
    folder = build_world(tmp_path)
    before = _hashes(folder)
    index = build_gazetteer_index(str(folder)); cached = copy.deepcopy(index)
    result = place_finder.catalog(str(folder))
    city = next(row for row in result['entries'] if row['id'] == 'cities:C1')
    assert city['facts']['elevation'] == 300  # grid, not summary's 120 m
    # To the sea's edge (0 on a cell that touches it), as the dossier says,
    # not the 12 km between cell centres the ports are placed by.
    assert city['facts']['coast'] == 0 and city['readings']['coast'] == 'on the coast'
    assert 'cells are about' in city['sources']['coast']
    assert city['facts']['port'] is True
    assert city['facts']['population'] is None  # no planner estimate
    assert city['facts']['realm']['id'] == 'C1'
    assert city['cell']['row'] == 10 and city['cell']['col'] == 20
    assert city['sources']['elevation'] == 'Saved world cell at the map pin'
    assert index == cached and _hashes(folder) == before


def test_missing_malformed_and_changed_fields_never_become_zero(tmp_path):
    folder = build_world(tmp_path)
    path = folder / 'world_data.npz'
    with np.load(path) as data:
        fields = {key: data[key] for key in data.files if key != 'temp_annual'}
    fields['precip_annual'] = np.ones((1, 1))  # a mismatched shape is not a sample
    fields['elevation'][10, 20] = np.nan
    np.savez(path, **fields)
    result = place_finder.catalog(str(folder))
    city = next(row for row in result['entries'] if row['id'] == 'cities:C1')
    assert city['facts']['temperature'] is None and city['facts']['elevation'] is None
    assert result['coverage']['rainfall'] == 0
    fields['elevation'][10, 20] = 0
    np.savez(path, **fields)
    assert next(row for row in place_finder.catalog(str(folder))['entries'] if row['id'] == city['id'])['facts']['elevation'] == 0
    path.unlink()
    assert place_finder.catalog(str(folder))['warnings']
    path.write_bytes(b'broken')
    assert get_place_finder('', str(folder), {}, {}).status == 400


def test_invalid_coordinates_and_missing_places_are_not_invented(tmp_path, monkeypatch):
    rows = [{'id': 'cities:C1', 'kind': 'cities', 'lat': None, 'lon': 0},
            {'id': 'cities:C2', 'kind': 'cities', 'lat': True, 'lon': 0},
            {'id': 'cities:C3', 'kind': 'cities', 'lat': 90, 'lon': 181}]
    monkeypatch.setattr(place_finder, 'build_gazetteer_index', lambda _: {'entries': rows})
    assert place_finder.places(str(tmp_path)) == []


def test_shortlists_backup_conflict_and_missing_references(tmp_path):
    folder = build_world(tmp_path)
    ensure_manifest(str(folder), world_id=folder.name, seed=7, name='Testland', project_status='completed')
    update_manifest(str(folder), {'active_revision': 'r0001'})
    before = _hashes(folder)
    command = {'action': 'create', 'revision': 0, 'name': 'Opening chapter',
               'criteria': {'kind': 'cities', 'port': 'yes', 'elevation_min': 0}, 'places': ['cities:C1', 'cities:t1']}
    saved = place_shortlists.change(str(folder), command)
    identifier = saved['shortlists'][0]['id']
    assert saved['shortlists'][0]['places'][0]['name']
    assert all(_hashes(folder)[name] == digest for name, digest in before.items())
    library = tmp_path / 'restored'; library.mkdir()
    restored = import_project_backup(export_project_backup(str(folder)), str(library))
    assert place_shortlists.read(str(library / restored['world_id'])) == saved
    assert post_place_shortlists('', str(folder), {**command, 'action': 'delete', 'id': identifier}, {}).status == 409
    # Remove a named settlement. Its saved identity and name remain reviewable.
    summary_path = folder / 'world_summary.json'
    summary = json.loads(summary_path.read_text()); summary['towns'] = []
    summary_path.write_text(json.dumps(summary))
    updated = place_shortlists.change(str(folder), {**command, 'action': 'update', 'revision': 1, 'id': identifier, 'name': 'First chapter'})
    assert updated['shortlists'][0]['places'][1] == saved['shortlists'][0]['places'][1]
    assert place_shortlists.change(str(folder), {'action': 'delete', 'id': identifier, 'revision': 2})['shortlists'] == []


@pytest.mark.parametrize('criteria', [None, {'danger': 'safe'}, {'elevation_min': float('nan')},
    {'elevation_min': True}, {'elevation_min': 10**500}, {'rainfall_min': -1},
    {'population_min': 20, 'population_max': 10}, {'kind': 'anything'}, {'port': 'perhaps'}])
def test_unsupported_or_invalid_criteria_rejected(criteria):
    with pytest.raises(ValueError):
        place_finder.clean_criteria(criteria)


def test_shortlist_corruption_links_and_invalid_ids_never_overwrite(tmp_path):
    folder = build_world(tmp_path)
    command = {'action': 'create', 'revision': 0, 'name': 'Towns', 'criteria': {}, 'places': ['cities:invented']}
    assert post_place_shortlists('', str(folder), command, {}).status == 400
    path = folder / place_shortlists.FILENAME
    assert not path.exists()
    command['places'] = ['cities:C1', 'cities:C1']
    assert post_place_shortlists('', str(folder), command, {}).status == 400
    path.write_text('{broken')
    assert post_place_shortlists('', str(folder), command, {}).status == 400
    assert path.read_text() == '{broken'
    path.unlink(); target = tmp_path / 'other'; target.write_text('unchanged'); path.symlink_to(target)
    assert post_place_shortlists('', str(folder), command, {}).status == 400
    assert target.read_text() == 'unchanged'


def test_a_closer_maps_find_places_follows_the_panel_dock():
    """Menu audit (1.2): on a flat world's, a ring's or a torus's continent
    map, Find places opened over the app's header. placeFind writes a top
    and left under the rail before the panel dock takes the search on the
    next frame; the dock places it by its inset, which those outweighed.
    Beside the flat world's card, already in the right dock, the map does
    not resize, so nothing cleared them. The viewer re-places the search
    whenever the dock reports a new placement (map-panel-move.js
    'atlas:map-panels-placed'), and a docked search drops its own top and
    left. The browser half is tests/e2e/test_flat_true_shapes_flow.py."""
    source = (Path(__file__).resolve().parents[1] / "web" / "continent-maps.js").read_text()
    listener = re.search(r"addEventListener\('atlas:map-panels-placed',\s*\(\)\s*=>\s*\{([^}]*)\}", source)
    assert listener and "placeFind()" in listener.group(1)
    place = source[source.index("function placeFind("):]
    place = place[:place.index("\n    }\n")]
    assert "if (search.dataset.panelDock)" in place
    assert "search.style.removeProperty('top')" in place and "search.style.removeProperty('left')" in place
    panels = (Path(__file__).resolve().parents[1] / "web" / "map-panel-move.js").read_text()
    assert "'atlas:map-panels-placed'" in panels
