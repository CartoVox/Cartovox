"""First-pass classification recovers muted map coasts without inventing heights."""
import base64
import io

import numpy as np
import pytest
from PIL import Image

from tests.coastline_import_fixtures import muted_colour_map, png_bytes, tinted_heightfield
from world import import_workshop as iw
from world.outline_detection import segment_land


DEFAULT_OPERATIONS=[{'op':'despeckle','min_cells':8}]


def mask_of(url):
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(url.split(',')[1]))).convert('L'))>=128


def iou(actual,expected):
    return np.count_nonzero(actual&expected)/max(1,np.count_nonzero(actual|expected))


@pytest.mark.parametrize('sea,land,split',[
    ((180,190,204),(172,184,158),False),
    ((180,190,204),(172,184,158),True),
    ((210,214,220),(183,192,168),False),
    ((170,170,170),(135,100,65),False),
    ((220,214,206),(160,145,124),False),
    ((240,240,240),(100,90,80),False),
])
def test_first_pass_muted_map_uses_colour_evidence_and_known_coast(sea,land,split):
    pixels,expected=muted_colour_map(sea=sea,land=land,split_shading=split)
    source=iw.read_source(png_bytes(pixels),'muted-map.png')
    detected=iw.detect_kind(source)
    assert detected['kind']=='colour-map'
    assert detected['confidence']==.55 and 'check the preview' in detected['reason']
    assert detected['chromatic_share']>.2 and detected['chroma_spread']>12/255
    # Ground truth is authored geometry, not agreement between two readers.
    result=iw.preview(source,DEFAULT_OPERATIONS,width=expected.shape[1],height=expected.shape[0])
    assert iou(result['land_mask'],expected)>.995
    assert result['interpretation']['method']=='shared coastline reader'
    automatic,_=segment_land(pixels,options={'mode':'auto','min_area':1})
    assert iou(automatic,expected)>.995


def test_inspect_trace_and_confirmed_generation_keep_working_coast():
    pixels,expected=muted_colour_map(height=512,width=1024,split_shading=True)
    raw=png_bytes(pixels)
    inspected=iw.inspect(raw,'muted-map.png',DEFAULT_OPERATIONS,complete_world=False)
    mask=mask_of(inspected['land_mask_data_url'])
    assert mask.shape==expected.shape and iou(mask,expected)>.995
    assert inspected['source']['working_shape']==[512,1024]
    assert inspected['_land'].shape==(240,480)
    prepared=iw.prepare_generation(raw,'muted-map.png',DEFAULT_OPERATIONS,kind='auto')
    foundation=np.asarray(Image.open(io.BytesIO(prepared['data'])))
    assert np.array_equal(foundation[...,0]>=128,mask)


@pytest.mark.parametrize('tint',[(0,0,0),(10,0,-10),(-10,0,10)])
def test_continuous_grayscale_and_uniformly_tinted_heights_stay_heightfields(tint):
    pixels,_=tinted_heightfield(tint=tint)
    source=iw.read_source(png_bytes(pixels),'heightmap.png')
    assert iw.detect_kind(source)['kind']=='heightfield'
    result=iw.preview(source,kind='auto',sea_level=.5,import_rivers='water',width=320,height=160)
    assert result['using_kind']=='heightfield'
    assert np.array_equal(result['land_mask'],source['field']>.5)


def test_explicit_heightfield_overrides_muted_map_guess():
    pixels,_=muted_colour_map()
    source=iw.read_source(png_bytes(pixels),'muted-map.png')
    result=iw.preview(source,kind='heightfield',sea_level=.72,import_rivers='water',width=512,height=256)
    assert result['using_kind']=='heightfield'
    assert np.array_equal(result['land_mask'],source['field']>.72)


def test_high_bit_gray_and_numeric_elevation_are_not_reclassified():
    scalar=(tinted_heightfield(tint=(0,0,0))[1]*257).astype(np.uint16)
    source=iw.read_source(png_bytes(scalar),'height16.png')
    assert source['source_precision']=='high-bit-depth grayscale'
    assert iw.detect_kind(source)['kind']=='heightfield'
    stream=io.BytesIO();np.save(stream,scalar.astype(float)-15000)
    numeric=iw.read_source(stream.getvalue(),'elevation.npy')
    assert iw.detect_kind(numeric)['kind']=='elevation-metres'
    result=iw.preview(numeric,kind='auto',import_rivers='water',width=320,height=160)
    assert np.array_equal(result['land_mask'],numeric['field']>0)


def test_isolated_coloured_label_cannot_turn_a_heightfield_into_a_map():
    pixels,_=tinted_heightfield(tint=(0,0,0))
    pixels[20:25,100:160]=(20,180,210)
    source=iw.read_source(png_bytes(pixels),'height-with-key.png')
    assert iw.detect_kind(source)['kind']=='heightfield'


@pytest.mark.parametrize('saturation',[35,45])
def test_multiplicative_single_hue_heightfield_stays_height(saturation):
    import cv2
    y,x=np.mgrid[:160,:320]
    hsv=np.empty((160,320,3),np.uint8)
    hsv[...,0]=15
    hsv[...,1]=saturation
    hsv[...,2]=np.clip(140+65*np.sin(2*np.pi*x/320)+30*np.cos(2*np.pi*y/160),0,255)
    pixels=cv2.cvtColor(hsv,cv2.COLOR_HSV2RGB)
    source=iw.read_source(png_bytes(pixels),'tinted-height.png')
    assert iw.detect_kind(source)['kind']=='heightfield'
    result=iw.preview(source,kind='auto',sea_level=.5,import_rivers='water',width=320,height=160)
    assert np.array_equal(result['land_mask'],source['field']>.5)


def test_transparency_mask_with_muted_hidden_colours_stays_exact():
    pixels,expected=muted_colour_map()
    rgba=np.dstack((pixels,expected.astype(np.uint8)*255))
    source=iw.read_source(png_bytes(rgba),'transparent-coast.png')
    result=iw.preview(source,kind='auto',import_rivers='water',width=512,height=256)
    assert result['using_kind']=='transparent-mask'
    assert np.array_equal(result['land_mask'],expected)


def test_explicit_flat_mask_keeps_seam_features_islands_lakes_and_polarity():
    expected=np.zeros((64,128),bool)
    expected[15:49,:20]=True
    expected[15:49,108:]=True
    expected[30,60]=True
    expected[30,10]=False
    source=iw.read_source(png_bytes(expected.astype(np.uint8)*255),'seam-mask.png')
    result=iw.preview(source,kind='land-water',import_rivers='water',width=128,height=64)
    assert np.array_equal(result['land_mask'],expected)
    inverted=iw.preview(source,[{'op':'invert'}],kind='land-water',sea_level=.5,
                        import_rivers='water',width=128,height=64)
    assert np.array_equal(inverted['land_mask'],~expected)


def test_confirmed_numeric_archive_keeps_authored_mask_independent_of_heights():
    expected=np.zeros((64,128),bool)
    expected[15:49,20:90]=True
    expected[30,100]=True
    expected[30,40]=False
    archive=io.BytesIO()
    heights=np.full(expected.shape,200,dtype=np.float32)
    np.savez_compressed(archive,elevation=heights,authored_land=expected.astype(np.uint8))
    raw=archive.getvalue()
    source=iw.read_source(raw,'confirmed.npz')
    result=iw.preview(source,kind='auto',import_rivers='water',width=128,height=64)
    assert result['using_kind']=='elevation-metres'
    assert np.array_equal(result['land_mask'],expected)
    prepared=iw.prepare_generation(raw,'confirmed.npz',import_rivers='water')
    with np.load(io.BytesIO(prepared['data'])) as output:
        assert np.array_equal(output['authored_land'].astype(bool),expected)
        np.testing.assert_array_equal(output['elevation'],heights)
