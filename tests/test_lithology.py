"""Named rocks, independent cover, durable authoring and export contracts."""
import json
from io import BytesIO
import zipfile
from unittest.mock import patch

import numpy as np
from PIL import Image
import pytest

from world import lithology
from world.biomes import BIOME_INDEX
from world.surface import BEDROCK_INDEX, SOIL_INDEX, SurfaceGeology
from world.sphere import Grid
from world.tectonics import RIDGE, COLLIDE
from world.dynamic_map_controls import dynamic_map_spec
from world.dynamic_maps import render_dynamic_map
from world.dynamic_map_fields import _resampled_fields
from world.cell_inspector import inspect_world_cell
from world.map_catalog import build_map_catalog
from studio_routes.world_actions import post_geology
from studio_routes.world_reference_reads import get_geology
from studio_routes.world_read_common import _dynamic_map_options


def saved(path, stored=False):
    shape = (96,192)
    y,x = np.indices(shape)
    land = x < 96
    fields = dict(land=land, elevation=np.where(land,400.,-3000.),
                  bedrock_id=np.where(land,BEDROCK_INDEX['sedimentary_basin'],0).astype(np.int16),
                  continental_crust=land, soil_id=np.full(shape,SOIL_INDEX['alluvial'],np.int16),
                  biome_id=np.where(y<12,BIOME_INDEX['ice_cap'],BIOME_INDEX['temperate_forest']).astype(np.int16),
                  ice_fraction=np.where(y<12,1.,0.), boundary_type=np.zeros(shape,np.int16),
                  geologic_crust_age_myr=np.full(shape,60.), lake=np.zeros(shape,bool))
    fields['boundary_type'][:,150] = RIDGE
    if stored: fields.update(lithology.classify(fields,31,6371.))
    np.savez_compressed(path/'world_data.npz',**fields)
    (path/'world_config.json').write_text(json.dumps({'seed':31,'radius_km':6371.}))
    return fields


def region(**changes):
    return dict(name='White mountains', rock='marble',lat=0.,lon=-45.,radius_km=1400.,**changes)


def edit(path, action, **extra):
    return lithology.change(str(path),dict(action=action,revision=lithology.read_overrides(path)['revision'],**extra))


def test_native_rock_layer_keeps_existing_surface_and_resources_independent():
    from test_surface_geology import synthetic_surface_world
    surface=SurfaceGeology(*synthetic_surface_world()).run()
    assert all(getattr(surface,key).shape == surface.land.shape for key in lithology.FIELD_NAMES)
    assert surface.lithology_id.dtype == np.int16
    np.testing.assert_array_equal(surface.rock_family_id,lithology.FAMILY_IDS[surface.lithology_id])
    assert np.any(surface.rock_family_id[surface.land] == 1)
    assert np.any(surface.rock_family_id[surface.land] == 2)
    assert not hasattr(surface,'resource_iron')


def test_formation_context_and_cover_do_not_confuse_bedrock(tmp_path):
    fields=saved(tmp_path)
    values=lithology.classify(fields,31)
    ocean=~fields['land']
    assert np.all(values['lithology_id'][ocean] == lithology.INDEX['basalt'])
    assert np.all(values['rock_family_id'][ocean] == 1)
    assert np.all(values['surface_cover_id'][ocean & (fields['boundary_type']!=RIDGE)] == 5)
    assert not values['surface_cover_id'][:,150].any()
    assert values['present_ice_cover'][:12].all()
    assert not values['present_ice_cover'][12:].any()
    np.testing.assert_array_equal(values['lithology_id'],lithology.classify(fields,31)['lithology_id'])
    fields['bedrock_id'][fields['land']]=BEDROCK_INDEX['carbonate_platform']
    fields['boundary_type'][:,20]=COLLIDE
    values=lithology.classify(fields,31)
    assert np.all(values['lithology_id'][:,20] == lithology.INDEX['marble'])
    assert not np.any(values['lithology_id'][:,60] == lithology.INDEX['marble'])
    del fields['continental_crust']
    assert not lithology.classify(fields,31)['lithology_id'][ocean].any()


@pytest.mark.parametrize('stored',[False,True])
def test_regions_persist_overlap_undo_and_inspector_matches_map(tmp_path,stored):
    saved(tmp_path,stored)
    before=(tmp_path/'world_data.npz').read_bytes()
    initial,source,_=lithology.effective(tmp_path)
    assert ('Saved' if stored else 'older') in source
    preview=edit(tmp_path,'preview',region=region())
    assert preview['affected_cells']>0 and preview['image'].startswith('data:image/png;base64,')
    assert not (tmp_path/lithology.OVERRIDE_FILE).exists()
    first=edit(tmp_path,'add',region=region())
    second=edit(tmp_path,'add',region={**region(),'name':'Black core','rock':'basalt','radius_km':700})
    with pytest.raises(lithology.RevisionConflict):
        lithology.change(tmp_path,dict(action='delete',id=first['regions'][0]['id'],revision=first['revision']))
    values,_,_=lithology.effective(tmp_path)
    cell=inspect_world_cell(str(tmp_path),0,-45)['surface_geology']
    assert cell['rock']=='Basalt' and cell['rock_source']=='Author region'
    assert 'Chosen by the author' in cell['rock_reason']
    np.testing.assert_array_equal(values['surface_cover_id'],initial['surface_cover_id'])
    np.testing.assert_array_equal(values['present_ice_cover'],initial['present_ice_cover'])
    removed=second['regions'][0]
    edit(tmp_path,'delete',id=removed['id'])
    restored=edit(tmp_path,'restore',region=removed,position=0)
    assert restored['regions']==second['regions']
    with np.load(tmp_path/'world_data.npz') as data:
        scaled=_resampled_fields(data,'rock_types',2,str(tmp_path))
        np.testing.assert_array_equal(scaled['lithology_id'],np.repeat(np.repeat(values['lithology_id'],2,0),2,1))
        np.testing.assert_array_equal(scaled['land'],np.repeat(np.repeat(data['land'],2,0),2,1))
    assert (tmp_path/'world_data.npz').read_bytes()==before
    edit(tmp_path,'delete',id=restored['regions'][1]['id'])
    assert inspect_world_cell(str(tmp_path),0,-45)['surface_geology']['rock']=='Marble'
    edit(tmp_path,'delete',id=removed['id'])
    np.testing.assert_array_equal(lithology.effective(tmp_path)[0]['lithology_id'],initial['lithology_id'])


def test_seam_poles_and_grid_resolution_for_author_regions():
    grid=Grid(360,180,6371.)
    mask=lithology.region_mask(grid,dict(lat=0,lon=180,radius_km=300))
    assert mask[:,0].any() and mask[:,-1].any() and not mask[:,180].any()
    polar=lithology.region_mask(grid,dict(lat=90,lon=0,radius_km=300))
    assert polar[0].all() and not polar[-1].any()


def test_map_filters_cover_density_cache_and_route_options(tmp_path):
    saved(tmp_path)
    catalog=build_map_catalog('rocks',str(tmp_path))
    for key in ('rock_types','rock_families'):
        view=next(row for row in catalog['views'] if row['id']==key)
        assert view['available'] and view['inspectable']
        assert len(view['dynamic']['categories']) == (26 if key=='rock_types' else 4)
        assert 'not surveyed formations' in view['dynamic']['reading_note']
        assert view['dynamic']['reading_note'].endswith('Inferred from older saved fields; 0 authored regions.')
        # The note is one message, said whole in another language.
        said=view['dynamic']['i18n']['reading_note']
        assert said['key']=='{note} {source}; {count} authored regions.' and said['values']['count']==0
        assert said['values']['source']=={'key':'Inferred from older saved fields','values':{}}
        assert {row['key'] for row in view['dynamic']['overlays']} >= {'marine_sediments','land_deposits','ice_cover'}
    render=lambda **kw:render_dynamic_map(str(tmp_path),'rock_types',labels=False,**kw)
    plain=render(marine_sediments=False,land_deposits=False,ice_cover=False)
    assert render(marine_sediments=True,land_deposits=False,ice_cover=False)!=plain
    assert render(marine_sediments=False,land_deposits=True,ice_cover=False)!=plain
    assert render(marine_sediments=False,land_deposits=False,ice_cover=True)!=plain
    assert Image.open(BytesIO(render(scale=2))).size==(384,192)
    assert render(selected_keys=['marble'])!=plain
    before=render()
    edit(tmp_path,'add',region=region())
    assert render()!=before
    assert render()==render()
    options=_dynamic_map_options({'marine_sediments':['0'],'ice_cover':['0'],'land_deposits':['1']},dynamic_map_spec(str(tmp_path),'rock_types'))
    assert options['marine_sediments'] is False and options['ice_cover'] is False and options['land_deposits'] is True


def test_validation_corrupt_files_and_busy_routes(tmp_path):
    saved(tmp_path)
    response=post_geology('rocks',str(tmp_path),dict(action='add',revision=0,region=region()),{})
    assert response.status==200
    assert get_geology('rocks',str(tmp_path),{},{}).body['revision']==1
    assert post_geology('rocks',str(tmp_path),dict(action='delete',revision=0,id='bad'),{}).status==409
    from world.jobs import REGISTRY
    with patch.dict(REGISTRY.jobs,{'rocks':{'status':'queued'}}):
        assert post_geology('rocks',str(tmp_path),dict(action='delete',revision=1,id='bad'),{}).status==409
    for invalid in [dict(rock='made-up'),dict(radius_km=float('nan')),dict(lat=91),dict(radius_km=True)]:
        with pytest.raises(ValueError):
            lithology.validate_region({**region(),**invalid})
    (tmp_path/lithology.OVERRIDE_FILE).write_text('{')
    assert get_geology('rocks',str(tmp_path),{},{}).status==422
    assert (tmp_path/lithology.OVERRIDE_FILE).read_text()=='{'


def test_gis_exports_effective_rocks_without_private_region_names(tmp_path):
    saved(tmp_path)
    native = (tmp_path/'world_data.npz').read_bytes()
    edit(tmp_path,'add',region=region())
    from world.scientific_export import export_scientific_bundle
    with zipfile.ZipFile(export_scientific_bundle(str(tmp_path))) as bundle:
        dictionary=json.loads(bundle.read('data_dictionary.json'))
        metadata=json.loads(bundle.read('metadata/geology.json'))
        assert 'regions' not in metadata
        assert 'White mountains' not in json.dumps(metadata)
        assert len(metadata['rocks'])==26 and metadata['rocks'][21]['value']==21
        assert dictionary['fields']['lithology_id']['categories']=='metadata/geology.json::rocks'
        actual=np.asarray(Image.open(BytesIO(bundle.read('rasters/lithology_id.tif'))))
        np.testing.assert_array_equal(actual,lithology.effective(tmp_path)[0]['lithology_id'])
        assert dictionary['fields']['lithology_authored']['categories']=='metadata/geology.json::authored'
        authored=np.asarray(Image.open(BytesIO(bundle.read('rasters/lithology_authored.tif'))))
        expected=lithology.region_mask(Grid(192,96,6371.),region())
        np.testing.assert_array_equal(authored,expected)
        assert set(np.unique(authored))=={0,1}
        assert bundle.read('native/world_data.npz')==native
    assert (tmp_path/'world_data.npz').read_bytes()==native


def test_author_regions_part_of_revision_recovery(tmp_path):
    saved(tmp_path)
    from world.manifest import record_revision,restore_revision_files
    initial=record_revision(str(tmp_path),kind='generate')
    edit(tmp_path,'add',region=region())
    checkpoint=record_revision(str(tmp_path),kind='checkpoint')
    edit(tmp_path,'delete',id=lithology.read_overrides(tmp_path)['regions'][0]['id'])
    restore_revision_files(str(tmp_path),checkpoint['id'])
    assert len(lithology.read_overrides(tmp_path)['regions'])==1
    restore_revision_files(str(tmp_path),initial['id'])
    assert not lithology.read_overrides(tmp_path)['regions']


def test_invalid_saved_categories_are_reported_and_do_not_poison_cache(tmp_path):
    fields=saved(tmp_path,True)
    fields['lithology_id']=fields['lithology_id'].astype(float)
    fields['lithology_id'][30,30]=1.5
    np.savez(tmp_path/'world_data.npz',**fields)
    with pytest.raises(ValueError,match='Non-integer'):
        lithology.effective(tmp_path)
    for name in ('lithology_id','rock_family_id','surface_cover_id'):
        fields=saved(tmp_path,True)
        fields[name]=fields[name].astype(np.int64)
        fields[name][30,30]=65536
        np.savez(tmp_path/'world_data.npz',**fields)
        with pytest.raises(ValueError,match='Unknown saved geology category'):
            lithology.effective(tmp_path)
    saved(tmp_path,True)
    assert lithology.effective(tmp_path)[0]['lithology_id'].shape==(96,192)


def test_author_edits_appear_in_map_evidence_and_download_key(tmp_path):
    saved(tmp_path,True)
    edit(tmp_path,'add',region=region())
    from world.dynamic_map_controls import drawn_spec
    catalogue=build_map_catalog('rocks',str(tmp_path))
    rock_view=next(row for row in catalogue['views'] if row['id']=='rock_types')
    assert rock_view['contract']['evidence']['provenance']['author_state_included']
    spec=drawn_spec(str(tmp_path),'rock_types',dynamic_map_spec(str(tmp_path),'rock_types'))
    assert 'marble' in {row['key'] for row in spec['categories']}
    assert 'obsidian' not in {row['key'] for row in spec['categories']}


def test_an_unreadable_archive_cannot_remove_saved_author_regions(tmp_path):
    saved(tmp_path)
    edit(tmp_path,'add',region=region())
    before=(tmp_path/lithology.OVERRIDE_FILE).read_bytes()
    (tmp_path/'world_data.npz').write_bytes(b'broken archive')
    with pytest.raises(ValueError):
        edit(tmp_path,'delete',id=lithology.read_overrides(tmp_path)['regions'][0]['id'])
    assert (tmp_path/lithology.OVERRIDE_FILE).read_bytes()==before


def test_corrupt_optional_rock_regions_do_not_hide_other_cell_readings(tmp_path):
    saved(tmp_path)
    (tmp_path/lithology.OVERRIDE_FILE).write_text('{')
    cell=inspect_world_cell(str(tmp_path),0,-45)
    assert cell['surface']['elevation_m']==400.
    assert cell['surface_geology']['bedrock']
    assert cell['surface_geology']['rock_source']=='Unavailable'
    assert 'restore' in cell['surface_geology']['rock_error']


@pytest.mark.parametrize('stored', [False, True], ids=['older-world', 'native-rocks'])
def test_saved_map_route_accepts_every_optional_rock_source(tmp_path, stored):
    from studio_routes.world_reference_reads import get_maps
    from world.upsample import SCALED_VIEW_REGISTRY
    fields=saved(tmp_path,stored)
    fields.update(glacial_deposition_m=np.full(fields['land'].shape,2.),
                  salt_pan=np.zeros(fields['land'].shape,bool),
                  resource_evaporites=np.full(fields['land'].shape,.7))
    np.savez_compressed(tmp_path/'world_data.npz',**fields)
    before=(tmp_path/'world_data.npz').read_bytes()
    response=get_maps('rocks',str(tmp_path),{}, {})
    assert response.status==200, response.body
    by_id={view['id']:view for view in response.body['views']}
    for key in ('rock_types','rock_families'):
        view=by_id[key]
        assert view['available']
        sources={row['id']:row['unit'] for row in view['contract']['source']['fields']}
        expected=set(SCALED_VIEW_REGISTRY[key]['optional_fields']) & fields.keys()
        assert expected <= sources.keys()
        assert sources['glacial_deposition_m']=='m'
        assert sources['resource_evaporites']=='relative prospectivity'
    assert (tmp_path/'world_data.npz').read_bytes()==before
