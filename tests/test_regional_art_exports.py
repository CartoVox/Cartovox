"""Saved regional art survives exports without generating or altering terrain."""
import base64
import io
import json
from pathlib import Path
from unittest.mock import patch
import zipfile

import pytest

from test_foundry_module import saved, content
from world import foundry_module, vtt_maps, regional_refinement as rr
from world.regional_art import ART_VIEWS, cache_name, render_parent
from world.regional_projects import update_regional_projects
from world.regional_refinement_render import render_sheet


# Every view unrefined, and one refined: refinement does not depend on the view.
@pytest.mark.parametrize('view,refined', [*[(view, False) for view in ART_VIEWS], (next(iter(ART_VIEWS)), True)])
def test_saved_art_in_world_and_single_map_bundles_keeps_exact_pixels(saved, view, refined):
    data = update_regional_projects(str(saved), {'action':'create', 'title':'Ink coast',
        'view':view, 'lat':0, 'lon':-40, 'radius_km':1200})
    identity = data['active_id']
    if refined:
        data = update_regional_projects(str(saved), {'action':'refine','project_id':identity,'factor':2})
    project = next(row for row in data['projects'] if row['id'] == identity)
    assert project['view'] == view
    if refined:
        folder = Path(rr.refinement_dir(str(saved), identity, project['refinement']['input_digest']))
        expected = render_sheet(rr._load_arrays(str(folder)), project['bounds'], view)
        assert not (folder / cache_name(view)).exists()
    else:
        expected = render_parent(str(saved), project['bounds'], view)
    original = foundry_module._world_stamp(saved)
    with patch.object(rr, '_run_project', side_effect=AssertionError('export regenerated terrain')):
        archive, value = content(foundry_module.build(saved))
        scene = next(row for row in value['scenes'] if row['key'] == 'region:' + identity)
        assert scene['view'] == view
        assert archive.read(scene['document']['background']['src'].removeprefix('modules/')) == expected
        for kind in ('dd2vtt', 'foundry', 'atlas'):
            body, metadata = vtt_maps.build(saved, kind, project_id=identity, reference=True)
            assert metadata['view'] == view and metadata['bounds'] == project['bounds']
            with zipfile.ZipFile(io.BytesIO(body)) as output:
                images = [name for name in output.namelist() if name.endswith('.png')]
                assert images and expected in [output.read(name) for name in images]
                if kind == 'dd2vtt':
                    portable = json.loads(output.read('map.dd2vtt'))
                    assert base64.b64decode(portable['image']) == expected
    assert foundry_module._world_stamp(saved) == original
    if refined:
        # An already drawn art sheet is also usable after its arrays are cleared.
        assert rr.refined_sheet(str(saved), project, view) == expected
        (folder / 'refinement.npz').unlink()
        with patch.object(rr, '_run_project', side_effect=AssertionError('export regenerated terrain')):
            assert foundry_module.region_image(saved, project) == expected
            (folder / cache_name(view)).unlink()
            with pytest.raises(foundry_module.NotReady, match='restore its saved refinement'):
                foundry_module.region_image(saved, project)
