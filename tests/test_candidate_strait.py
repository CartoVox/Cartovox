import base64
import io
from types import SimpleNamespace

import numpy as np
from PIL import Image

from studio_routes.actions import post_strait_preview
from world import candidate_strait as strait
from world.generation_inputs import inputs_hash, structural_inputs


def _pixels(view):
    data = base64.b64decode(view["picture"].split(",", 1)[1])
    return np.asarray(Image.open(io.BytesIO(data)))


def test_native_cell_crops_register_rotated_seams_at_the_same_box():
    # The terrain is the same unshifted meridian stripe, rasterised at two
    # different resolutions and centred at different longitudes.
    coarse, fine = np.zeros((40, 80), bool), np.zeros((80, 160), bool)
    coarse[:, 38:42] = True
    fine[:, 76:84] = True
    coarse_shift, fine_shift = .125, .5
    coarse = np.roll(coarse, int(coarse_shift * 80), axis=1)
    fine = np.roll(fine, int(fine_shift * 160), axis=1)
    box = [.95, .35, .10, .20]  # crosses the fine grid's seam
    a = strait._registered_view(coarse, box, coarse_shift - fine_shift)
    b = strait._registered_view(fine, box, 0)
    assert a["cells"] == [8, 8] and b["cells"] == [16, 16]
    np.testing.assert_allclose(a["placement"], [0, 0, 1, 1], atol=1e-9)
    np.testing.assert_allclose(b["placement"], [0, 0, 1, 1], atol=1e-9)
    np.testing.assert_array_equal(_pixels(a).repeat(2, axis=0).repeat(2, axis=1), _pixels(b))
    assert a["water"] == b["water"] == {"west_east": False, "north_south": True}


def test_crossing_ignores_diagonal_contact_and_reports_missing_native_samples():
    diagonal_water = ~np.eye(4, dtype=bool)
    assert strait._crossings(diagonal_water) == {"west_east": False, "north_south": False}
    assert strait._crossings(np.zeros((4, 1), bool)) == {"west_east": None, "north_south": True}


def test_strait_route_reuses_native_masks_and_rejects_bad_windows(monkeypatch):
    calls = []

    def structure(cfg, seed, intent, guide, regions):
        calls.append((cfg.width, cfg.height, seed, cfg.n_plates))
        mask = np.broadcast_to(np.arange(cfg.width)[None, :] < cfg.width / 2, (cfg.height, cfg.width))
        return SimpleNamespace(w=cfg.width), SimpleNamespace(seam_shift_cells=0), None, mask

    monkeypatch.setattr(strait, "preview_structure", structure)
    strait._mask.cache_clear()
    try:
        body = {"seed": 47, "preset": "balanced", "tier": "sketch", "shortlist": [240, 120],
                "box": [.49, .4, .08, .16], "overrides": {"n_plates": 11}}
        body["inputs_hash"] = inputs_hash(structural_inputs(body))
        first = post_strait_preview(body, {}, {})
        second = post_strait_preview({**body, "box": [.97, .4, .08, .16]}, {}, {})
        assert first.status == second.status == 200
        assert first.body["shortlist"]["resolution"] == [240, 120]
        assert first.body["build"]["resolution"] == [360, 180]
        assert first.body["build"]["picture"] != second.body["build"]["picture"]
        assert calls == [(240, 120, 47, 11), (360, 180, 47, 11)]
        for update in ({"box": [.0, .0, .76, .2]}, {"box": [.0, .0, float("nan"), .2]},
                       {"shortlist": [720, 360]}, {"inputs_hash": "stale"}, {"tier": "invalid"}):
            invalid = post_strait_preview({**body, **update}, {}, {})
            assert invalid.status == 400
            assert "error" in invalid.body.get("i18n", {})
        assert len(calls) == 2
    finally:
        strait._mask.cache_clear()
