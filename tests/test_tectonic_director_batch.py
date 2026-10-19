"""Batch edits reuse the Director draft, preflight and applied-plan boundary."""

import pytest

from test_tectonic_director_module import NODE, _run


pytestmark = pytest.mark.skipif(not NODE, reason="node is required")


BOOT = """
const source = {name:'Base', plates:[
  {id:'a',name:'A',lat:0,lon:0,continental:true,speed_scale:1},
  {id:'b',name:'B',lat:20,lon:40,continental:false,speed_scale:2},
  {id:'c',name:'C',lat:-20,lon:-40,speed_scale:3}
],cratons:[],margins:[],hotspots:[]};
const controller = tectonicDirector.create({document,
  fetch:async()=>({ok:true,async json(){return {stages:[],margin_kinds:[],problems:[],intent:{plates:[]}};}})});
controller.init(); controller.replace(source);
"""


def test_batch_preserves_unselected_values_and_applied_plan_with_single_undo():
    result = _run(BOOT + """
      controller.selectPlate('a'); controller.selectPlate('b');
      const edit=controller.batchEditPlates({continental:false,drift_bearing_deg:215,speed_scale:0.7});
      const draft=controller.state(), applied=controller.payload(), pending=controller.pendingChanges();
      controller.undo(); const undone=controller.state(); controller.undo();
      process.stdout.write(JSON.stringify({edit,draft,applied,pending,undone,twice:controller.state()}));
    """)
    assert result['edit'] == {'ok': True, 'changed': True}
    for plate in result['draft']['plates'][:2]:
        assert (plate['continental'], plate['drift_bearing_deg'], plate['speed_scale']) == (False, 215, 0.7)
    assert result['draft']['plates'][2] == result['applied']['plates'][2]
    assert result['applied']['plates'][0]['continental'] is True
    assert result['pending'] == ['2 plates edited']
    assert result['undone'] == result['applied'] == result['twice']


def test_batch_validation_is_atomic_and_empty_fields_keep_existing_values():
    result = _run(BOOT + """
      controller.selectPlate('a'); controller.selectPlate('b');
      const bad=controller.batchEditPlates({continental:false,speed_scale:4.1});
      const afterBad=controller.state();
      const noFields=controller.batchEditPlates({speed_scale:'',drift_bearing_deg:''});
      const good=controller.batchEditPlates({continental:'auto',speed_scale:''});
      process.stdout.write(JSON.stringify({bad,afterBad,noFields,good,after:controller.state()}));
    """)
    assert result['bad']['ok'] is False
    assert result['afterBad']['plates'][0]['continental'] is True
    assert result['noFields']['ok'] is False
    assert result['good']['ok'] is True
    for plate, speed in zip(result['after']['plates'][:2], [1, 2]):
        assert 'continental' not in plate
        assert plate['speed_scale'] == speed


def test_selection_is_pruned_on_delete_reset_replace_and_clear():
    result = _run(BOOT + """
      controller.selectPlate('a'); controller.selectPlate('b'); controller.selectPlate('missing');
      controller.removeMapEntry('plates','a'); const afterDelete=controller.selectedPlateIds();
      controller.undo(); const afterUndo=controller.selectedPlateIds();
      controller.selectPlate('a'); controller.reset(); const afterReset=controller.selectedPlateIds();
      controller.selectPlate('b'); controller.replace(source); const afterReplace=controller.selectedPlateIds();
      controller.selectPlate('c'); controller.clear(); const afterClear=controller.selectedPlateIds();
      process.stdout.write(JSON.stringify({afterDelete,afterUndo,afterReset,afterReplace,afterClear}));
    """)
    assert result['afterDelete'] == ['b']
    assert result['afterUndo'] == ['b']
    assert result['afterReset'] == ['b', 'a']  # reset is a no-op when draft already matches
    assert result['afterReplace'] == result['afterClear'] == []


def test_only_successful_checked_apply_moves_batch_into_generation_payload():
    result = _run(BOOT + """
      controller.selectPlate('a'); controller.selectPlate('b');
      controller.batchEditPlates({speed_scale:0.5});
      const before=controller.payload();
      controller.apply().then(()=>process.stdout.write(JSON.stringify({before,after:controller.payload(),pending:controller.pendingChanges()})));
    """)
    assert [plate['speed_scale'] for plate in result['before']['plates']] == [1, 2, 3]
    assert [plate['speed_scale'] for plate in result['after']['plates']] == [0.5, 0.5, 3]
    assert result['pending'] == []


@pytest.mark.parametrize('key,value', [
    ('drift_bearing_deg', -1), ('drift_bearing_deg', 360),
    ('speed_scale', 0), ('speed_scale', 'not-a-number'),
])
def test_invalid_batch_motion_never_changes_crust_or_creates_undo(key, value):
    import json
    result = _run(BOOT + f"""
      controller.selectPlate('a');
      const result=controller.batchEditPlates({{continental:false,{key}:{json.dumps(value)}}});
      const after=controller.state(); controller.undo();
      process.stdout.write(JSON.stringify({{result,after,undone:controller.state(),pending:controller.pendingChanges()}}));
    """)
    assert result['result']['ok'] is False
    assert result['after'] == result['undone']
    assert result['after']['plates'][0]['continental'] is True
    assert result['pending'] == []


def test_reset_dirty_batch_clears_selection_and_restores_applied_document():
    result = _run(BOOT + """
      controller.selectPlate('a'); controller.batchEditPlates({speed_scale:0.5});
      controller.reset();
      process.stdout.write(JSON.stringify({selected:controller.selectedPlateIds(),draft:controller.state(),applied:controller.applied(),pending:controller.pendingChanges()}));
    """)
    assert result['selected'] == []
    assert result['draft'] == result['applied']
    assert result['pending'] == []
