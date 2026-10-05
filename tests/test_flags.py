import io
import json
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from PIL import Image

from world import flags
from world.lore_override import save_lore_overrides, apply_lore_overrides


def spec(**extra):
    return {**flags.options()['default'], 'pattern':'horizontal','colours':['#ff0000','#00ff00','#0000ff'],'emblem':'',**extra}


@pytest.mark.parametrize('pattern',flags.PATTERNS)
@pytest.mark.parametrize('ratio',flags.RATIOS)
def test_flag_svg_and_png_share_patterns_dimensions_and_colours(pattern,ratio):
    design=spec(pattern=pattern,ratio=ratio)
    drawing=flags.svg(design,'A & B <realm>')
    root=ET.fromstring(drawing)
    w,h=flags.RATIOS[ratio]
    assert root.get('viewBox')==f'0 0 {w} {h}'
    assert root.find('{http://www.w3.org/2000/svg}title').text=='A & B <realm>'
    with Image.open(io.BytesIO(flags.png(design,300))) as image:
        assert image.size==(300,round(h*300/w))
        assert image.mode=='RGB'
        colours=np.asarray(image)
        assert np.any(colours==255)


def test_raster_stripes_are_in_the_same_order_as_the_vector():
    design=spec()
    image=np.asarray(Image.open(io.BytesIO(flags.png(design,300))))
    assert tuple(image[20,150])==(255,0,0)
    assert tuple(image[100,150])==(0,255,0)
    assert tuple(image[180,150])==(0,0,255)
    paths=ET.fromstring(flags.svg(design)).findall('{http://www.w3.org/2000/svg}path')
    assert [p.get('fill') for p in paths]==['#00ff00','#0000ff']


@pytest.mark.parametrize('extra',[{'colours':['red','white','blue']},{'emblem':'<script>'},
                                 {'pattern':'script'}, {'size':float('nan')},{'size':10},{'ratio':'1000:1'},
                                 {'ratio':[]},{'position':{}}])
def test_invalid_flag_specs_are_refused(extra):
    with pytest.raises(ValueError):flags.clean_spec(spec(**extra))


def test_saved_flag_survives_lore_apply_export_and_removal(tmp_path):
    base={'realms':[{'id':'realm_1','name':'Reach'}]}
    ov={'realms':{'realm_1':{'flag':spec(emblem='mullet')}}}
    save_lore_overrides(str(tmp_path),ov)
    lore=apply_lore_overrides(base,ov)
    rows=flags.write(str(tmp_path),lore)
    assert rows[0]['id']=='realm_1'
    assert (tmp_path/rows[0]['path']).exists() and (tmp_path/rows[0]['png']).exists()
    stamp=(tmp_path/rows[0]['png']).stat().st_mtime_ns
    flags.write(str(tmp_path),lore)
    assert (tmp_path/rows[0]['png']).stat().st_mtime_ns==stamp
    cleared=apply_lore_overrides(base,{'realms':{'realm_1':{'flag':None}}})
    assert flags.write(str(tmp_path),cleared)==[]
    assert not (tmp_path/rows[0]['path']).exists()


def test_preview_and_png_routes_refuse_invalid_specs():
    from studio_routes.world_actions import post_flags_preview
    valid=post_flags_preview('w','',{'spec':spec()},{} )
    assert valid.status==200 and valid.body['svg'].startswith('<svg')
    picture=post_flags_preview('w','',{'spec':spec(),'format':'png'},{} )
    assert picture.content_type=='image/png' and picture.body.startswith(b'\x89PNG')
    assert post_flags_preview('w','',{'spec':spec(size=10)},{}).status==400


def test_realm_export_embeds_flag_separately_from_arms(tmp_path):
    from world.codex import _write_realm_file
    _write_realm_file(str(tmp_path),{'name':'Reach','capital':'Harbour'}, {}, {'by_id':{}},flag={'path':'../assets/flags/realm_1.svg'})
    assert '![Flag of Reach](../assets/flags/realm_1.svg)' in next(tmp_path.iterdir()).read_text()
