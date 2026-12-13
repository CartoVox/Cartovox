"""A sheet's map tools must operate in the saved geometry."""
import math

import pytest


@pytest.fixture(scope="module")
def torus(tmp_path_factory):
    from world import flat_world, torus_world
    from world.config import PlanetConfig

    folder = tmp_path_factory.mktemp("torus")
    cfg = PlanetConfig(**torus_world.settings({}), width=180, height=90, seed=11, out_dir=str(folder))
    flat_world.build(cfg)
    return str(folder)


def test_torus_sky_uses_local_hour_and_self_shadow(torus):
    from studio_routes.observatory import get_observatory
    from world.flat_almanac import _setup

    sky = _setup(torus)
    hours = sky["day_hours"]
    day = sky["year_days"] / 4

    def sun(lat, hour, lon=0):
        response = get_observatory("torus", torus, {k: [str(v)] for k, v in
                                   dict(lat=lat, lon=lon, hour=hour, day=day).items()}, {})
        assert response.status == 200, response.body.get("error")
        body = response.body
        assert body["image"].startswith("data:image/png")
        assert math.isfinite(body["local_sun_azimuth"])
        return body["flat_sheet"]["suns"][0]

    noon = sun(0, hours / 2)
    assert noon["visible"] and noon["altitude_deg"] > 89
    assert sun(0, hours / 2, 100) == noon
    assert not sun(0, 0)["visible"]
    inside = sun(90, 0)
    assert inside["altitude_deg"] > 89 and not inside["visible"]


def test_flat_rebuild_is_a_terrain_only_snapshot(torus):
    import numpy as np
    from pathlib import Path
    from studio_routes.world_exports import get_heightmap
    from world.world_reproduction import MEMBER

    response = get_heightmap("torus", torus, {"format": ["rebuild"]}, {})
    assert response.status == 200
    with np.load(response.path) as saved, np.load(Path(torus) / "world_data.npz") as original:
        assert MEMBER not in saved.files
        np.testing.assert_array_equal(saved["elevation"], original["elevation"])
        np.testing.assert_array_equal(saved["authored_land"], original["land"])
