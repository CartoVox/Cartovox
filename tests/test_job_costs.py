from world.job_costs import MIB, cost, history_work, refinement_cost, render_cost
from world.ui_text import Text


def test_refinement_grows_with_the_fine_grid():
    small = refinement_cost(60_000, 720 * 360)
    large = refinement_cost(240_000, 720 * 360)
    assert large[0] > small[0] and large[1] > small[1]


def test_history_grows_with_resolution_and_the_number_of_eras():
    small = history_work(240, 120, 420, 5, 20)
    detailed = history_work(360, 180, 420, 5, 20)
    extended = history_work(240, 120, 620, 5, 20)
    for larger in (detailed, extended):
        assert larger[0] > small[0] and larger[1] > small[1]


def test_refused_job_offers_the_largest_smaller_option_that_fits():
    result = cost(600 * MIB, 45, room=(300 * MIB, 8192 * MIB), reserve=32 * MIB,
                  smaller=[(Text("Large"), 280 * MIB), (Text("Small"), 200 * MIB)],
                  fallback=Text("Free some memory."))
    assert result["fits"] is False
    assert result["smaller"] == "Small"
    assert all(size in result["error"] for size in ("600 MiB", "32 MiB", "300 MiB"))
    assert result["i18n"]["error"]["values"]["option"]["key"] == "Small"


def test_a_job_fits_at_the_limit_and_unknown_ram_is_reported():
    args = (512 * MIB, 20)
    known = cost(*args, room=(512 * MIB, 8192 * MIB), fallback=Text("Free some memory."))
    assert known["fits"] is True and known["error"] is None
    assert "On this machine, about" in known["text"]
    assert cost(*args, room=(0, 8192 * MIB), fallback=Text("Free some memory."))["fits"] is False
    unknown = cost(*args, room=(0, 0), fallback=Text("Free some memory."))
    assert unknown["fits"] is None and "could not be read" in unknown["text"]


def test_render_estimate_prices_the_working_tile_and_a_smaller_canvas():
    plan = {"resolution": {"width": 8192, "height": 4096}, "tile_size": 2048,
            "honesty": {"simulation": None}, "layer_ids": ["scene"], "detail": 0}
    forecast = render_cost(plan, room=(380 * MIB, 8192 * MIB))
    assert forecast["fits"] is False and "2048 × 1024" in forecast["smaller"]
    tiled = render_cost({**plan, "resolution": {"width": 16384, "height": 8192}},
                        room=(1024 * MIB, 8192 * MIB))
    assert tiled["peak_bytes"] < forecast["peak_bytes"]
    assert tiled["seconds"] > forecast["seconds"]


def test_deep_time_quotes_work_without_launching_and_refuses_before_the_solver(tmp_path, monkeypatch):
    from studio_routes.geologic_history import dispatch_history_route
    from world.geologic_history_jobs import launch_history

    def submit(**request):
        return dispatch_history_route("POST", "/api/geologic-history/run",
                                      worlds_root=str(tmp_path), body=request)

    def unexpected_launch(_spec):
        raise AssertionError(f"{launch_history.__name__} must not run")

    monkeypatch.setattr("world.geologic_history_jobs.launch_history", unexpected_launch)
    monkeypatch.setattr("world.plate_memory.machine_memory", lambda: (1024 * MIB, 8192 * MIB))
    forecast = submit(height=180, duration_myr=600, estimate_only=True)
    assert forecast.status == 200 and forecast.body["cost"]["fits"]

    monkeypatch.setattr("world.plate_memory.machine_memory", lambda: (500 * MIB, 8192 * MIB))
    refused = submit(height=180, duration_myr=600)
    assert refused.status == 409 and refused.body["refused"]
    assert refused.body["cost"]["smaller"] == "Choose 420 million years."
    assert list(tmp_path.iterdir()) == []
