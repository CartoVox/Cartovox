"""Trade preview jobs never checkpoint or publish into the world."""
from types import SimpleNamespace

import pytest

from studio_routes.jobs import post_living_history
from studio_routes.world_mutations import patch_trade_preview
from studio_routes.world_reference_reads import get_trade_preview
from tests.test_trade_history import richer_world, snapshot
from world import trade_preview as preview
from world.jobs import GenerationCancelled


def test_background_job_is_private_and_discard_checks_identity(tmp_path):
    root = richer_world(tmp_path)
    (root/"world_config.json").write_text('{"seed": 424242}')
    saved = snapshot(root)
    jobs = []
    def launch(spec):
        jobs.append(spec)
        return {"status": "started"}, 200
    opts = dict(mode="trade", span=100, run_seed=0, focus=[179, 42])
    post_living_history("id", str(root), opts, dict(launch=launch))
    job, = jobs
    assert job.kind == "trade_history" and job.cancellable and job.world_dir is None
    def progress(fraction, label):
        assert 0 <= fraction <= 1 and isinstance(label, str)
    handle = SimpleNamespace(progress=progress, stop_requested=lambda: False,
                             complete=lambda *a, **kw: None, fail=lambda exc, *_: pytest.fail(str(exc)))
    job.runner(handle)
    def read():
        return get_trade_preview("id", str(root), {}, {}).body["preview"]
    result = read()
    assert result["focus"] == opts["focus"] and not result["stale"]
    assert preview.load(tmp_path/"other") is None
    assert not preview.discard(root, "older") and read() == result
    handle.progress = lambda *_: (_ for _ in ()).throw(GenerationCancelled("stop"))
    stopped = []
    handle.cancelled = lambda *_: stopped.append(True)
    job.runner(handle)
    assert stopped and read() == result
    assert patch_trade_preview("id", str(root), dict(action="discard", run_id=result["run_id"]), {}).status == 200
    assert read() is None and not preview._slot(root).exists()
    assert snapshot(root) == saved


@pytest.mark.parametrize("invalid", [dict(run_seed=-1), dict(run_seed=True), dict(focus=[1, 95]),
                                      dict(region=["../out", "standard"]), dict(region=["r0123456789", ".."])])
def test_rejects_bad_scope_before_launch(invalid):
    with pytest.raises(ValueError):
        preview.request({"run_seed": 1, **invalid})
