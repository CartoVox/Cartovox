"""Regional art uses the same measured ground and travels with the child map."""
from __future__ import annotations

import hashlib
import io
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image

from test_regional_refinement import parent, _project, _digest
from world import regional_art as art
from world import regional_refinement as rr
from world.regional_projects import load_regional_projects, update_regional_projects
from world.regional_refinement_render import render_sheet
from world.regions import render_regional_image


def digest(body):
    return hashlib.sha256(body).hexdigest()


def test_parent_art_families_draw_distinct_sheets_without_writing_world(parent):
    world, fields, town = parent
    before = _digest(world)
    images = [render_regional_image(str(world), 12, 22, 900, view) for view in art.ART_VIEWS]
    assert {'art_adventure', 'art_engraved', 'art_tabletop'} <= art.ART_VIEWS.keys()
    assert len({digest(image) for image in images}) == len(art.ART_VIEWS)
    for body in images:
        image = Image.open(io.BytesIO(body))
        assert image.width == 1800 and image.height > 400
        assert np.asarray(image).std() > 10
    assert _digest(world) == before


@pytest.mark.parametrize('bounds', [(-14, 18, 160, 204), (68, 90, -180, 180), (-90, -70, 170, 205)])
def test_sampling_and_receivers_wrap_without_jumping_across_sheet(parent, bounds):
    world, fields, _ = parent
    result = art.parent_data(str(world), bounds)
    win = result['window']
    rows = np.arange(win['row0'], win['row1'])
    cols = np.arange(win['col0'], win['col1']) % fields['elevation'].shape[1]
    assert np.array_equal(result['elevation'], fields['elevation'][np.ix_(rows, cols)])
    receivers = result['receiver']
    valid = receivers >= 0
    assert (receivers[valid] < receivers.size).all()
    r, c = np.indices(receivers.shape)
    # The fixture's D8 links stay local across a wrapped crop.
    assert (np.abs(receivers[valid] // receivers.shape[1] - r[valid]) <= 1).all()
    assert (np.abs(receivers[valid] % receivers.shape[1] - c[valid]) <= 1).all()
    for view in art.ART_VIEWS:
        image = Image.open(io.BytesIO(render_sheet(result, bounds, view, 360)))
        assert image.width == 360 and image.height >= 2


def test_art_view_keeps_rivers_when_legacy_archive_has_no_receivers(tmp_path):
    z = np.full((36, 72), 500, dtype=np.float32)
    river = np.zeros(z.shape, bool); river[12:24, 36] = True
    np.savez_compressed(tmp_path / 'world_data.npz', elevation=z, is_river=river)
    data = art.parent_data(str(tmp_path), (-30, 30, -30, 30))
    before = digest(render_sheet(data, (-30, 30, -30, 30), 'art_adventure', 360))
    data['river_drawn'][:] = False
    after = digest(render_sheet(data, (-30, 30, -30, 30), 'art_adventure', 360))
    assert before != after


def test_refined_art_preserves_ground_annotations_freshness_and_portable_selection(parent):
    from studio_routes.world_read import dispatch_world_read_route
    world, _, town = parent
    project = _project(world, town['lat'], town['lon'])
    data = update_regional_projects(str(world), {'action':'refine','project_id':project['id'],'factor':2})
    project = next(row for row in data['projects'] if row['id'] == project['id'])
    # Keep actual authored colours and positions in the owner store.
    data = update_regional_projects(str(world), {'action':'save_pin','project_id':project['id'],
        'pin':{'title':'Copper gate','lat':town['lat'],'lon':town['lon'],'colour':'#ff00ff'}})
    data = update_regional_projects(str(world), {'action':'save_route','project_id':project['id'],
        'route':{'title':'Ink road','colour':'#c344dd','coordinates':[
            [town['lon'], town['lat']], [town['lon'] + .3, town['lat'] + .2]]}})
    before_project = next(row for row in data['projects'] if row['id'] == project['id'])
    assert before_project['pins'][0]['colour'] == '#ff00ff'
    assert before_project['routes'][0]['colour'] == '#c344dd'
    before = _digest(world)
    scientific = {view:digest(rr.refined_sheet(str(world), before_project, view))
                  for view in ('relief','biomes','realms','precipitation')}
    rendered = set()
    for view in art.ART_VIEWS:
        updated = update_regional_projects(str(world), {'action':'update','project_id':project['id'],'updates':{'view':view}})
        chosen = next(row for row in updated['projects'] if row['id'] == project['id'])
        assert chosen['pins'] == before_project['pins']
        assert chosen['routes'] == before_project['routes']
        assert chosen['refinement'] == before_project['refinement']
        assert rr.is_fresh(str(world), chosen)
        # A cached refinement must not regenerate merely for a palette choice.
        with patch.object(rr, '_run_project', side_effect=AssertionError('style regenerated terrain')):
            body = rr.refined_sheet(str(world), chosen, view)
            assert body and body == rr.refined_sheet(str(world), chosen, view)
            # The displayed/exported base PNG must use the same refined cells.
            response = dispatch_world_read_route(f'/api/worlds/{world.name}/region/image',
                query={'project_id':[chosen['id']], 'view':[view],
                       'lat':[str(chosen['center']['lat'])], 'lon':[str(chosen['center']['lon'])],
                       'radius_km':[str(chosen['radius_km'])]}, worlds_root=str(world.parent))
            assert response.status == 200 and response.body == body
        rendered.add(digest(body))
        reopened = load_regional_projects(str(world), decorate=False)
        assert next(row for row in reopened['projects'] if row['id'] == project['id'])['view'] == view
    assert len(rendered) == len(art.ART_VIEWS)
    assert scientific == {view:digest(rr.refined_sheet(str(world), before_project, view)) for view in scientific}
    assert _digest(world) == before


def test_art_cache_tracks_palette_and_legacy_world_keeps_its_original_views(tmp_path):
    from world.regions import regional_view_options
    assert [row['id'] for row in regional_view_options(str(tmp_path))] == ['relief','biomes','realms','precipitation']
    first = art.cache_name('art_engraved')
    from copy import deepcopy
    changed = deepcopy(art.ART_VIEWS['art_engraved'])
    changed['world']['appearance']['layer_styles']['rivers']['color'] = '#abcdef'
    with patch.dict(art.ART_VIEWS, {'art_engraved':changed}):
        assert art.cache_name('art_engraved') != first


@pytest.mark.parametrize('row,col,target_col,bounds', [
    (0, 71, 0, (75, 90, 170, 190)),
    (35, 0, 71, (-90, -75, -190, -170)),
])
def test_parent_art_draws_saved_dominant_branch_at_pole_and_seam(tmp_path, row, col, target_col, bounds):
    from world.regional_refinement_hydrology import _channel_receivers
    z = np.full((36, 72), 500, dtype=np.float32)
    rivers = np.zeros(z.shape, bool)
    rivers[row, col] = True
    a = np.full(z.shape, -1, dtype=np.int32)
    b = a.copy()
    a[row, col] = row * 72 + (col - 1) % 72
    b[row, col] = row * 72 + target_col
    fa = np.ones(z.shape, dtype=np.float32)
    fb = np.zeros(z.shape, dtype=np.float32)
    fa[row, col], fb[row, col] = .2, .8
    fields = dict(elevation=z, is_river=rivers, flow_receiver_a=a,
                  flow_receiver_b=b, flow_fraction_a=fa, flow_fraction_b=fb)
    np.savez_compressed(tmp_path / 'world_data.npz', **fields)
    before = _digest(tmp_path)
    result = art.parent_data(str(tmp_path), bounds)
    win = result['window']
    local_row = row - win['row0']
    local_col = (col - win['col0']) % 72
    target_local_col = local_col + ((target_col - col + 36) % 72 - 36)
    assert _channel_receivers(fields)[row, col] == b[row, col]
    assert result['receiver'][local_row, local_col] == local_row * result['receiver'].shape[1] + target_local_col
    body = render_sheet(result, bounds, 'art_adventure', 360)
    assert Image.open(io.BytesIO(body)).size[0] == 360
    # A fresh read must retain the saved source branch and identical artwork.
    assert render_sheet(art.parent_data(str(tmp_path), bounds), bounds, 'art_adventure', 360) == body
    assert _digest(tmp_path) == before


def test_old_art_cache_is_not_served_by_view_or_export(parent):
    from pathlib import Path
    from world.foundry_module import region_image
    world, _, town = parent
    project = _project(world, town['lat'], town['lon'])
    data = update_regional_projects(str(world), {'action': 'refine', 'project_id': project['id'], 'factor': 2})
    project = next(row for row in data['projects'] if row['id'] == project['id'])
    view = 'art_adventure'
    project = {**project, 'view': view}
    folder = Path(rr.refinement_dir(str(world), project['id'], project['refinement']['input_digest']))
    with patch.object(art, 'RENDER_VERSION', 1):
        old_name = art.cache_name(view)
    new_name = art.cache_name(view)
    assert old_name != new_name
    stale = b'old render cache sentinel'
    (folder / old_name).write_bytes(stale)
    expected = render_sheet(rr._load_arrays(str(folder)), project['bounds'], view)
    before = _digest(world)
    with patch.object(rr, '_run_project', side_effect=AssertionError('style regenerated terrain')):
        # Export must bypass the old key even before a fresh sheet is cached.
        assert region_image(world, project) == expected
        assert rr.refined_sheet(str(world), project, view) == expected
        assert (folder / new_name).read_bytes() == expected
        assert region_image(world, project) == expected
    assert (folder / old_name).read_bytes() == stale
    assert _digest(world) == before
