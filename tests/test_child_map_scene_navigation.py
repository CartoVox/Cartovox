"""A scene return saves its regional selection without stealing later navigation."""
import pytest
from app_composition_probe import run_app_section


@pytest.mark.parametrize('new_navigation', [False, True])
def test_scene_return_activates_saved_map_and_respects_newer_navigation(new_navigation):
    result = run_app_section('world', """
      state.activeWorldId='world'; state.primaryNavigationRevision=0;
      state.regionalProjectData={projects:[{id:'child'}],active_id:'parent'};
      const calls=[];
      actions.switchTab=id=>{calls.push(id);state.primaryNavigationRevision++;};
      services.regionalProjectsDomain={command:async command=>{
        calls.push(command);state.regionalProjectData.active_id=command.project_id;
        if (NEW_NAVIGATION) state.primaryNavigationRevision++;
      }};
      const followed=await section.followSceneLink(new URLSearchParams({scene_world:'world',scene_region:'child'}));
      return {followed,calls,selected:state.regionalProjectData.active_id};
    """.replace('NEW_NAVIGATION', str(new_navigation).lower()))
    assert result['selected'] == 'child'
    assert result['followed'] is (not new_navigation)
    assert result['calls'] == ['studio', {'action':'activate','project_id':'child'}] + ([] if new_navigation else ['region-project'])
