"""CPU fallback, machine preferences, and optional actual Metal topology/parity."""
import json
import os
import numpy as np
import pytest
from world import gpu_acceleration as gpu,performance
from world.sphere import Grid
from world.render import _hillshade_cpu


@pytest.fixture(autouse=True)
def reset_choice(monkeypatch):
    monkeypatch.setenv(gpu.ENV,'cpu');gpu._decisions.clear()
    yield
    gpu._decisions.clear()


def test_cpu_default_never_loads_or_changes_the_cpu_result(monkeypatch):
    monkeypatch.setattr(gpu,'_load',lambda:pytest.fail('CPU must not load Metal'))
    grid=Grid(37,19,6100);field=np.random.default_rng(3).normal(size=(19,37));before=field.copy()
    actual=grid.smooth(field,3,.5);expected=grid._smooth_cpu(field,3,.5)
    assert actual.dtype==expected.dtype and actual.tobytes()==expected.tobytes()
    assert field.tobytes()==before.tobytes()


def test_low_memory_grid_and_failed_gpu_keep_cpu(monkeypatch):
    monkeypatch.setenv(gpu.ENV,'metal');grid=Grid(720,360,6100);field=np.ones((360,720))
    monkeypatch.setattr(gpu,'_load',lambda:pytest.fail('Low memory must skip GPU allocation'))
    assert gpu.smooth(grid,field,3,.5) is None
    monkeypatch.setattr(gpu,'MIN_CELLS',1);monkeypatch.setattr(gpu,'_load',lambda:object())
    monkeypatch.setattr(gpu,'raw_smooth',lambda *a:(_ for _ in ()).throw(MemoryError('device exhausted')))
    actual=grid.smooth(field,1,.5)
    assert actual.tobytes()==grid._smooth_cpu(field,1,.5).tobytes()


def test_wrong_precision_does_not_become_an_acceleration(monkeypatch):
    monkeypatch.setenv(gpu.ENV,'metal');monkeypatch.setattr(gpu,'MIN_CELLS',1);monkeypatch.setattr(gpu,'_load',lambda:object())
    grid=Grid(17,9,6100);field=np.ones((9,17))
    monkeypatch.setattr(gpu,'raw_smooth',lambda *a:np.full_like(field,3.))
    actual=grid.smooth(field,1,.5)
    assert actual.tobytes()==grid._smooth_cpu(field,1,.5).tobytes()
    assert list(gpu._decisions.values())==[False]


def test_gpu_preferences_preserve_memory_and_refuse_unavailable_hardware(monkeypatch,tmp_path):
    monkeypatch.delenv(gpu.ENV);monkeypatch.setenv('CARTOVOX_DATA_DIR',str(tmp_path));gpu.configure('cpu')
    monkeypatch.setattr('world.plate_memory.machine_memory',lambda:(32*performance.GB,48*performance.GB))
    monkeypatch.setattr(gpu,'status',lambda:{'available':False,'environment_override':False})
    performance.save({'memory_allowance_gb':8})
    before=(tmp_path/'performance.json').read_bytes()
    with pytest.raises(ValueError,match='unavailable'):performance.save({'gpu_backend':'metal'})
    assert (tmp_path/'performance.json').read_bytes()==before
    monkeypatch.setattr(gpu,'status',lambda:{'available':True,'environment_override':False})
    performance.save({'gpu_backend':'metal'});performance.save({'memory_allowance_gb':12})
    assert json.loads((tmp_path / "performance.json").read_text()) == {
        "memory_allowance_gb": 12, "gpu_backend": "metal",
        "build_cores": None, "build_priority": "normal",
    }
    performance.save({'gpu_backend':'cpu'});assert gpu.choice()=='cpu'


@pytest.mark.skipif(os.environ.get('ATLAS_METAL_TESTS')!='1',reason='optional native Metal qualification')
@pytest.mark.parametrize('shape',[(1,2),(9,17),(19,40),(48,96)])
@pytest.mark.parametrize('passes',[1,3,20])
def test_actual_gpu_smoothing_and_shading_preserve_poles_seam_and_bounds(shape,passes):
    grid=Grid(shape[1],shape[0],6100);field=np.random.default_rng(43).normal(300,1800,shape)
    before=field.copy();actual=gpu.raw_smooth(field,passes,.5);expected=grid._stencil_cpu(field,passes,.5)
    assert np.allclose(actual,expected,rtol=3e-6,atol=2e-4)
    assert np.isfinite(actual).all() and field.tobytes()==before.tobytes()
    assert actual.min()>=field.min()-1e-3 and actual.max()<=field.max()+1e-3
    shade=gpu.raw_hillshade(grid,field,5,315,42)
    assert np.allclose(shade,_hillshade_cpu(grid,field),rtol=3e-6,atol=2e-4)
    assert shade.min()>=0 and shade.max()<=1


@pytest.mark.skipif(os.environ.get('ATLAS_METAL_TESTS')!='1',reason='optional native Metal qualification')
def test_actual_measured_dispatch_and_variable_projection_fallback(monkeypatch):
    monkeypatch.setenv(gpu.ENV,'metal')
    grid=Grid(1024,512,6100);field=np.random.default_rng(5).normal(300,1800,(512,1024))
    # The dispatch must record its measured decision and preserve the error
    # envelope, whichever processor is faster on this particular device.
    actual=grid.smooth(field,20,.5);expected=grid._smooth_cpu(field,20,.5)
    assert np.allclose(actual,expected,rtol=3e-6,atol=2e-4)
    assert ('smooth',field.shape,(20,.5,True)) in gpu._decisions
    grid.dlon_km[:,1]*=2
    assert gpu.hillshade(grid,field,5,315,42,lambda:_hillshade_cpu(grid,field)) is None


def test_existing_grid_keeps_its_processor_choice_when_preferences_change(monkeypatch):
    first=Grid(17,9,6100);assert first.gpu_backend=='cpu'
    monkeypatch.setenv(gpu.ENV,'metal')
    second=Grid(17,9,6100)
    assert first.gpu_backend=='cpu' and second.gpu_backend=='metal'


def test_optional_world_provenance_does_not_change_default_cpu_summary(monkeypatch):
    grid=Grid(17,9,6100);assert gpu.world_provenance(grid) is None
    grid.gpu_backend='metal'
    monkeypatch.setattr(gpu,'status',lambda:{'available':False,'device':None})
    record=gpu.world_provenance(grid)
    assert record['requested']=='metal' and not record['available']
    assert 'fall back' in record['scope']
