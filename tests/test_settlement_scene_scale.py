"""A settlement saved as a scene measures in its own ground, not a battle map's.

The tabletop's ruler and area circle read distance as a fraction of the sheet
times ``columns * cell_size``. A settlement scene used to keep a blank scene's
40 columns of 5 ft, so a 1,200 m town measured 200 ft across.
"""
import base64
import io
import math
from uuid import uuid4

import pytest
from PIL import Image

from world import map_documents as docs, map_scene, scene_projects as scenes
from world import settlement_source as source, tabletop as table

FOOT = 0.3048


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    return tmp_path


def settlement(width, height=None, box_x=0.0):
    height = width if height is None else height
    return {'format': source.FORMAT, 'version': 1,
            'svg': (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{box_x} 0 {width} {height}">'
                    f'<rect x="{box_x}" width="{width}" height="{height}" fill="#879955"/></svg>'),
            'geojson': {'type': 'FeatureCollection',
                        'metadata': {'schema_version': 1, 'generator': {'id': 'cartovox-native', 'version': '1.0.0'},
                                     'coordinate_system': 'local_metres_y_down', 'coordinate_units': 'metres'},
                        'features': []}}


def picture():
    data = io.BytesIO()
    Image.new('RGB', (2048, 2048), '#879955').save(data, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(data.getvalue()).decode()


def saved(identifier):
    return docs.read_document(scenes.resolve(identifier), 'composition')['settings']['appearance']


def measured_across(appearance):
    """What the tabletop's ruler reads from the picture's left edge to its right.

    web/tabletop.js measure(): a drag of d per cent of the sheet is
    ``d / 100 * columns * cell_size`` in the scene's unit; the picture spans
    ``width_percent`` of the sheet.
    """
    scene, reference = appearance['scene'], appearance['reference']
    return reference['width_percent'] / 100 * scene['columns'] * scene['cell_size']


def test_a_1200_metre_town_measures_about_3937_feet_across(library):
    made = scenes.create('Ashford', settlement_source=settlement(1200), image=picture(), request_id=uuid4().hex)
    appearance = saved(made['id'])
    scene = appearance['scene']
    assert scene['unit'] == 'ft' and scene['grid'] == 'none'
    # Whole feet a cell, so the scale reads as a number an author would pick.
    assert scene['cell_size'] == int(scene['cell_size'])
    assert measured_across(appearance) == pytest.approx(1200 / FOOT, rel=1e-6)
    assert measured_across(appearance) == pytest.approx(3937, abs=1)
    # The picture fills the sheet but for under one cell's rounding.
    assert 100 - 100 / scene['columns'] < appearance['reference']['width_percent'] <= 100
    # The tabletop reads the same scale the scene saved.
    grid = table.read(made['id'])['grid']
    assert (grid['columns'], grid['cell_size'], grid['unit']) == (scene['columns'], scene['cell_size'], 'ft')


def test_an_area_circle_the_size_of_the_town_reads_its_radius(library):
    made = scenes.create('Ashford', settlement_source=settlement(1200), image=picture(), request_id=uuid4().hex)
    appearance = saved(made['id'])
    scene, reference = appearance['scene'], appearance['reference']
    across = scene['columns'] * scene['cell_size']
    # A circle from the centre of the plan to its east edge, in sheet per cent
    # (direct distance, as the area tool measures).
    radius_percent = reference['width_percent'] / 2
    assert radius_percent / 100 * across == pytest.approx(600 / FOOT, rel=1e-6)


def test_a_wide_plan_is_drawn_in_the_square_of_its_longer_side(library):
    made = scenes.create('Riverside', settlement_source=settlement(2000, 800, box_x=-1000), image=picture(),
                         request_id=uuid4().hex)
    assert measured_across(saved(made['id'])) == pytest.approx(2000 / FOOT, rel=1e-6)
    assert source.sheet_metres(settlement(2000, 800)) == 2000
    assert source.sheet_metres(settlement(300, 900)) == 900


def test_the_largest_planned_city_fits_and_an_absurd_one_is_refused():
    # The planner's biggest city with the deepest countryside is about 15.8 km.
    scale, sheet = map_scene.fitted_scale(15822)
    assert scale['columns'] <= map_scene.MAX_COLUMNS and scale['cell_size'] <= map_scene.MAX_CELL_SIZE
    assert 15822 <= sheet < 15822 + scale['cell_size'] * FOOT
    assert map_scene.clean({'canvas': 'square', **scale})['cell_size'] == scale['cell_size']
    # Past a forty-column sheet of 1,000 ft cells the sheet takes more columns.
    scale, sheet = map_scene.fitted_scale(20000)
    assert scale['columns'] > 40 and sheet >= 20000
    with pytest.raises(ValueError):
        map_scene.fitted_scale(100 * 1000 * FOOT + 1)
    with pytest.raises(ValueError):
        map_scene.fitted_scale(0)
    with pytest.raises(ValueError):
        map_scene.clean({'cell_size': map_scene.MAX_CELL_SIZE + 1})


def test_a_tiny_plan_still_gets_a_whole_foot_scale():
    scale, sheet = map_scene.fitted_scale(3)
    assert scale == {'columns': 40, 'cell_size': 1, 'unit': 'ft'}
    assert sheet == pytest.approx(40 * FOOT)


def test_other_scenes_keep_their_battle_map_grid(library):
    # A blank scene is still forty five-foot squares: one square measures 5 ft.
    blank = saved(scenes.create('Arena')['id'])['scene']
    assert (blank['columns'], blank['cell_size'], blank['unit']) == (40, 5, 'ft')
    one_square = 100 / blank['columns']
    assert one_square / 100 * blank['columns'] * blank['cell_size'] == 5
    # An imported picture has no known size, so it keeps the blank scene's scale.
    data = io.BytesIO()
    Image.new('RGB', (300, 200), '#555555').save(data, format='PNG')
    imported = saved(scenes.create('Cave map', image='data:image/png;base64,' + base64.b64encode(data.getvalue()).decode())['id'])
    assert (imported['scene']['columns'], imported['scene']['cell_size']) == (40, 5)
    assert math.isclose(imported['reference']['width_percent'], 100)
