"""Completed-result location, direction, aggregation and portable-map evidence."""
import base64
import io
import numpy as np
import pytest
from PIL import Image
from world import rebuild_change_maps as maps
from world import rebuild_drafts as drafts


def render(before, after, key="elevation", unit="m", tolerance=.01):
    return maps.change_map(before, after, before > 0, key=key, label=key, unit=unit, tolerance=tolerance)


def pixels(report):
    image = Image.open(io.BytesIO(base64.b64decode(report['png'].split(',')[1])))
    image.load()
    return image


def rgb(color): return tuple(bytes.fromhex(color[1:]))


def test_north_west_and_south_east_changes_keep_location_direction_and_counts():
    before=np.zeros((2,4));after=before.copy();after[0,0]=2;after[1,3]=-3
    result=render(before,after);image=pixels(result)
    assert result['changed_cells']==2 and result['percent']==25
    assert [item['cells'] for item in result['legend'] if 'cells' in item]==[1,1]
    assert image.getpixel((80,84+80))==rgb(maps.INCREASE)
    assert image.getpixel((560,84+240))==rgb(maps.DECREASE)
    assert image.getpixel((240,84+80))==rgb(maps.OCEAN)
    assert result['source_width']==4 and result['source_height']==2
    with Image.open(io.BytesIO(base64.b64decode(result['preview_png'].split(',')[1]))) as preview:
        assert preview.size==(4,2)
        assert preview.getpixel((0,0))==rgb(maps.INCREASE)


def test_sparse_opposite_changes_survive_reduction_without_cancellation():
    before=np.zeros((960,1920));after=before.copy()
    after[0,0]=10;after[1,1]=-10;after[-1,-1]=4
    result=render(before,after);image=pixels(result)
    assert (result['width'],result['height'])==(960,480)
    assert result['changed_cells']==3
    assert image.getpixel((0,84))==rgb(maps.MIXED)
    assert image.getpixel((959,84+479))==rgb(maps.INCREASE)
    assert 'not surface area' in result['note']


def test_non_divisible_bins_include_every_cell_without_wrapping():
    mask=np.zeros((7,11),dtype=bool)
    mask[0,0]=True;mask[-1,-1]=True
    pooled=maps._pool(mask,3,4)
    assert pooled.shape==(3,4) and pooled.sum()==2
    assert pooled[0,0] and pooled[-1,-1]
    for row in range(7):
        for col in range(11):
            one=np.zeros_like(mask);one[row,col]=True
            assert maps._pool(one,3,4).sum()==1


def test_tolerance_and_unchanged_land_context():
    before=np.ones((2,4));after=before.copy();after[0,0]+=.005
    result=render(before,after);image=pixels(result)
    assert result['changed_cells']==0
    assert image.getpixel((80,164))==rgb(maps.LAND)


@pytest.mark.parametrize('key,positive,negative',[
    ('land','Became land','Became sea'),('is_river','Added river cells','Removed river cells'),
    ('lake','Added lake cells','Removed lake cells')])
def test_binary_footprints_explain_added_and_removed_cells(key,positive,negative):
    before=np.array([[False,True]]);after=~before
    result=render(before,after,key,'',0)
    assert [item['label'] for item in result['legend'][:2]]==[positive,negative]
    assert result['changed_cells']==2


def test_biome_ids_are_classifications_without_false_increase_or_decrease():
    before=np.array([[2,7]]);after=np.array([[7,2]])
    result=render(before,after,'biome_id','',0)
    assert result['legend'][0]['label']=='Different biome' and result['legend'][0]['cells']==2
    assert all(item['color'] not in [maps.DECREASE,maps.MIXED] for item in result['legend'])


def test_comparison_only_maps_available_fields_and_retains_missing_measurements(tmp_path):
    old=tmp_path/'old';new=tmp_path/'new';old.mkdir();new.mkdir()
    np.savez(old/'world_data.npz',elevation=np.zeros((2,4)),temp_annual=np.ones((2,4)),lake=np.ones((2,4)))
    np.savez(new/'world_data.npz',elevation=np.ones((2,4)),temp_annual=np.full((2,4),np.nan))
    report=drafts.compare(old,new)
    assert [item['key'] for item in report['change_maps']]==['elevation']
    assert report['fields'][2]['available'] is False
    assert report['fields'][6]['available'] is False
    assert report['change_maps'][0]['changed_cells']==report['fields'][0]['changed_cells']


@pytest.mark.parametrize('shape',[(0,4),(4,)])
def test_non_map_grid_cannot_produce_a_misleading_png(tmp_path,shape):
    old=tmp_path/'old';new=tmp_path/'new';old.mkdir();new.mkdir()
    for folder in [old,new]: np.savez(folder/'world_data.npz',elevation=np.zeros(shape))
    with pytest.raises(ValueError,match='two-dimensional'): drafts.compare(old,new)


def test_changes_inside_protected_ground_are_counted_and_its_edge_is_drawn():
    mask=np.zeros((6,12),dtype=bool);mask[2:4,3:6]=True
    before=np.zeros((6,12));after=before.copy();after[2,4]=5;after[0,0]=5
    result=maps.change_map(before,after,before>0,key='elevation',label='Elevation',unit='m',tolerance=.01,protected=mask)
    assert result['changed_inside_protection']==1 and result['changed_cells']==2
    edge=next(item for item in result['legend'] if item['color']==maps.PROTECTED)
    assert '1 changed cells inside it' in edge['label'] and edge['cells']==6
    with Image.open(io.BytesIO(base64.b64decode(result['preview_png'].split(',')[1]))) as preview:
        assert preview.getpixel((3,2))==rgb(maps.PROTECTED)
        assert preview.getpixel((0,0))==rgb(maps.INCREASE)
    plain=render(before,after)
    assert plain['changed_inside_protection'] is None
    assert not any(item['color']==maps.PROTECTED for item in plain['legend'])


def test_the_comparison_reads_protected_ground_from_the_rebuilt_worlds_edits(tmp_path):
    import json
    old,new=tmp_path/'old',tmp_path/'new';old.mkdir();new.mkdir()
    elevation=np.full((18,36),100.)
    np.savez(old/'world_data.npz',elevation=elevation,land=elevation>0)
    changed=elevation.copy();changed[0,0]=900.;changed[9,18]=900.
    np.savez(new/'world_data.npz',elevation=changed,land=changed>0)
    (new/'world_config.json').write_text(json.dumps({'radius_km':6371.0}))
    (new/'overrides.json').write_text(json.dumps({'elevation_nudges':[
        {'mode':'protect','lat':0.0,'lon':0.0,'radius_km':800.0,'protection_scope':'terrain'}]}))
    row=next(item for item in drafts.compare(old,new)['fields'] if item['label']=='Elevation')
    assert row['changed_cells']==2 and row['protected_cells']>0
    assert row['changed_inside_protection']==1 and row['changed_outside_protection']==1
    (new/'overrides.json').write_text(json.dumps({'elevation_nudges':[]}))
    assert 'protected_cells' not in next(item for item in drafts.compare(old,new)['fields'] if item['label']=='Elevation')
