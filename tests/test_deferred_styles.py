"""First-use styles publish coherent pictures once and survive a failed redraw."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pytest
from PIL import Image
from world import styles
from world.map_catalog import build_map_catalog
from test_render_studio import _synthetic_fields


@pytest.fixture
def world(tmp_path):
    fields=_synthetic_fields();fields["land"]=fields["elevation"]>0
    np.savez_compressed(tmp_path/"world_data.npz",**fields)
    (tmp_path/"world_config.json").write_text(json.dumps({"radius_km":6100.0}))
    (tmp_path/"world_summary.json").write_text(json.dumps({"names":{}}))
    return str(tmp_path)


def test_every_style_is_visible_deferred_then_ready_without_changing_world_fields(world):
    root=Path(world);before=(root/'world_data.npz').read_bytes()
    catalog={v['id']:v for v in build_map_catalog('test',world)['views']}
    for key in styles.STYLE_RENDERERS:
        assert catalog['style_'+key]['available']
        assert catalog['style_'+key]['render_state']=='deferred'
        expected=styles.draw_saved_derived_style(world,key,256)
        output=styles.render_saved_derived_style(world,key,256)
        assert np.array_equal(np.asarray(Image.open(output)),np.asarray(expected)),key
        assert not styles.saved_derived_style_needs_refresh(world,key)
    ready={v['id']:v for v in build_map_catalog('test',world)['views']}
    assert all(ready['style_'+key]['render_state']=='ready' for key in styles.STYLE_RENDERERS)
    assert (root/'world_data.npz').read_bytes()==before


def test_duplicate_requests_draw_once_and_failed_source_change_preserves_finished_file(world):
    root=Path(world)
    original=styles.draw_saved_derived_style
    with patch.object(styles,'draw_saved_derived_style',wraps=original) as drawing:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:styles.render_saved_derived_style(world,'modern',256),range(2)))
        assert results[0]==results[1] and drawing.call_count==1
    output=Path(results[0]);previous=output.read_bytes()
    output.write_bytes(b'broken PNG')
    assert styles.saved_derived_style_needs_refresh(world,'modern')
    styles.render_saved_derived_style(world,'modern',256)
    assert output.read_bytes()==previous
    (root/'world_summary.json').write_text(json.dumps({'names':{'continents':{'L1':'After rename'}}}))
    assert styles.saved_derived_style_needs_refresh(world,'modern')
    def change_during_draw(*args,**kwargs):
        result=original(*args,**kwargs)
        (root/'world_summary.json').write_text(json.dumps({'names':{'continents':{'L1':'Changed again'}}}))
        return result
    with patch.object(styles,'draw_saved_derived_style',side_effect=change_during_draw):
        with pytest.raises(ValueError,match='changed while drawing'):
            styles.render_saved_derived_style(world,'modern',256)
    assert output.read_bytes()==previous
    assert not list(output.parent.glob('.style-draw-*'))
    assert styles.saved_derived_style_needs_refresh(world,'modern')
    styles.render_saved_derived_style(world,'modern',256)
    assert not styles.saved_derived_style_needs_refresh(world,'modern')


def test_the_next_style_starts_from_the_last_ones_sheet_only_for_the_same_world(world, monkeypatch):
    monkeypatch.setattr(styles,'_LAST_SHEET',[None])
    styles.draw_saved_derived_style(world,'political',256)
    kept=styles._LAST_SHEET[0]
    assert kept is not None
    reused=styles.draw_saved_derived_style(world,'imhof',256)
    assert styles._LAST_SHEET[0] is kept or styles._LAST_SHEET[0][0]==kept[0]
    styles._LAST_SHEET[0]=None
    assert reused.tobytes()==styles.draw_saved_derived_style(world,'imhof',256).tobytes()
    # Another world's fields are never taken for this one's.
    fields=dict(np.load(Path(world)/'world_data.npz'));fields['elevation']=fields['elevation']+900.0
    fields['land']=fields['elevation']>0
    np.savez_compressed(Path(world)/'world_data.npz',**fields)
    changed=styles.draw_saved_derived_style(world,'imhof',256)
    styles._LAST_SHEET[0]=None
    assert changed.tobytes()==styles.draw_saved_derived_style(world,'imhof',256).tobytes()
    # A denser drawing keeps nothing.
    styles._LAST_SHEET[0]=None
    styles.draw_saved_derived_style(world,'imhof',2048)
    assert styles._LAST_SHEET[0] is None


def test_legacy_cached_style_without_archive_stays_usable(tmp_path):
    directory=tmp_path/'styles';directory.mkdir()
    output=directory/'style_tolkien.png';Image.new('RGB',(8,4),'red').save(output)
    before=output.read_bytes()
    assert styles.render_saved_derived_style(str(tmp_path),'tolkien')==str(output)
    assert output.read_bytes()==before
