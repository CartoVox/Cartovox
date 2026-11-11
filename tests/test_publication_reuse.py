"""Output verification, selective town reuse and disposable-cache recovery."""
import json
from pathlib import Path

import numpy as np
import pytest

from world.publication_reuse import PublicationReuse, fingerprint


def test_a_matching_key_requires_every_original_output_byte(tmp_path):
    sheet = tmp_path / 'map.png'; sheet.write_bytes(b'first sheet')
    reuse = PublicationReuse(tmp_path)
    key = reuse.key({'ground':np.arange(12).reshape(3,4)})
    reuse.record('sheet',key,['map.png']); reuse.save()
    reopened = PublicationReuse(tmp_path)
    assert reopened.can_keep('sheet',key,['map.png'])
    assert not reopened.can_keep('sheet','different ground',['map.png'])
    sheet.write_bytes(b'externally redrawn')
    assert not reopened.can_keep('sheet',key,['map.png'])
    sheet.unlink()
    assert not reopened.can_keep('sheet',key,['map.png'])


def test_a_first_build_does_not_explain_drawing_each_product(tmp_path):
    said = []
    first = PublicationReuse(tmp_path, log=said.append)
    assert not first.can_keep('sheet', 'key', ['map.png'])
    assert said == []
    (tmp_path / 'map.png').write_bytes(b'sheet')
    first.record('sheet', 'key', ['map.png']); first.save()
    again = PublicationReuse(tmp_path, log=said.append)
    assert not again.can_keep('sheet', 'other key', ['map.png'])
    assert said == ['  drawing sheet: its inputs or renderer changed']


@pytest.mark.parametrize('payload', ['broken json', '[]', '{"schema":1,"products":[]}',
                                         '{"schema":1,"products":{"sheet":{"files":null}}}'])
def test_damaged_cache_is_a_miss(tmp_path,payload):
    path = tmp_path / '.stage-cache' / 'products.json'
    path.parent.mkdir(); path.write_text(payload)
    assert not PublicationReuse(tmp_path).can_keep('sheet','key',['map.png'])


def test_keys_keep_array_shape_type_and_values():
    array = np.arange(12,dtype=np.float32).reshape(3,4)
    assert fingerprint({'x':array}) == fingerprint({'x':array.copy()})
    assert fingerprint(array) != fingerprint(array.reshape(2,6))
    assert fingerprint(array) != fingerprint(array.astype(np.float64))
    changed = array.copy(); changed[0,0] += 1
    assert fingerprint(array) != fingerprint(changed)


def test_product_records_do_not_escape_or_leave_backups(tmp_path):
    from world.storage import backup_excludes, classify_path
    assert backup_excludes('.stage-cache/products.json')
    assert classify_path('.stage-cache/city-products.json') == 'derived_cache'
    with pytest.raises(ValueError):
        PublicationReuse(tmp_path).record('sheet','key',['../outside.png'])


def test_only_changed_town_plans_redraw_and_cache_loss_recovers(tmp_path,monkeypatch):
    from world import city_plans
    names = {'cities':{'C1':'First','C2':'Second'}}
    cradles = [{'row':3,'col':3,'lat':0,'lon':0}, {'row':7,'col':7,'lat':-20,'lon':20}]
    fields = {'land':np.ones((12,24),bool),'elevation':np.zeros((12,24)),
              'canopy':np.zeros((12,24)), 'radius_km':6100}
    calls = []
    # Drawn on the main thread and finished on a writer since 1f643424e.
    original = city_plans.draw_city_plan
    def draw(plan,**kwargs):
        calls.append(plan['name']); return original(plan,**kwargs)
    monkeypatch.setattr(city_plans,'draw_city_plan',draw)
    def build():
        return city_plans.build_city_plans(str(tmp_path),names=names,cradles=cradles,
            secondary=[],realms=[],fields=fields,seed=7,width_px=300)
    records = build(); assert calls == ['First','Second']
    second = tmp_path / records[1]['path']
    unchanged = (second.read_bytes(),second.stat().st_mtime_ns)
    calls.clear(); names['cities']['C1'] = 'Renamed'
    build(); assert calls == ['Renamed']
    assert (second.read_bytes(),second.stat().st_mtime_ns) == unchanged
    assert not (tmp_path / records[0]['path']).exists()
    calls.clear(); second.unlink(); build(); assert calls == ['Second']
    calls.clear(); (tmp_path / '.stage-cache/city-products.json').unlink()
    build(); assert calls == ['Renamed','Second']


def test_a_failed_town_render_keeps_its_previous_sheet(tmp_path,monkeypatch):
    from world import city_plans
    arguments = dict(names={'cities':{'C1':'First'}},cradles=[{'row':3,'col':3}],secondary=[],realms=[],
        fields={'land':np.ones((12,24),bool),'elevation':np.zeros((12,24))},seed=7,width_px=300)
    row = city_plans.build_city_plans(str(tmp_path),**arguments)[0]
    original = (tmp_path / row['path']).read_bytes()
    def fail(_sheet,_size,path):
        Path(path).write_bytes(b'incomplete'); raise OSError('Disk full')
    monkeypatch.setattr(city_plans,'finish_city_plan',fail)
    arguments['width_px'] = 400
    with pytest.raises(OSError,match='Disk full'):
        city_plans.build_city_plans(str(tmp_path),**arguments)
    assert (tmp_path / row['path']).read_bytes() == original
