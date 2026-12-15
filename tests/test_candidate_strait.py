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
    assert strait._opposite_edges(~diagonal_water) == {"west_east": False, "north_south": False}
    assert strait._opposite_edges(np.ones((4, 1), bool)) == {"west_east": None, "north_south": True}


def test_subcell_crossings_distinguish_shallow_water_land_bridges_and_point_contacts():
    box = [.25, .25, .5, .5]  # Native cell centres bound the test square.
    height = np.array([[-3, 1], [1, -3]], dtype=np.float32)
    none = {"west_east": False, "north_south": False}
    passes = {"west_east": True, "north_south": True}
    # Same native water count and the same isolated diagonals in both cases.
    assert strait._opposite_edges(height < 0) == strait._opposite_edges(height > 0) == none
    water_path = strait._traced_view(height, box)
    land_path = strait._traced_view(-height, box)
    assert water_path["water"] == land_path["land"] == passes
    assert water_path["land"] == land_path["water"] == none
    touching = strait._traced_view(np.sign(height), box)
    assert touching["water"] == touching["land"] == none


def test_subcell_trace_withholds_a_crossing_that_depends_on_sample_spacing():
    height = np.array([[18, 0, 14], [-11, -6, 7], [-11, -14, -3]], dtype=np.float32)
    answer = strait._traced_view(height, [.18, .19, .51, .56])
    assert answer["water"] == {"west_east": True, "north_south": None}


def test_subcell_wrap_uses_the_same_contour_inside_the_box():
    height = np.broadcast_to(np.array([-3, 2, -1, 5, 3, -1, 4, 2], dtype=np.float32), (4, 8))
    seam = strait._subcell_surface(height, [.875, 0, .25, .25])
    interior = strait._subcell_surface(np.roll(height, -4, axis=1), [.375, 0, .25, .25])
    np.testing.assert_array_equal(seam, interior)
    assert np.all(seam[:, 4] == 2) and np.all(seam[:, 12] == -3)


def test_strait_route_reuses_native_masks_and_rejects_bad_windows(monkeypatch):
    calls = []

    def structure(cfg, seed, intent, guide, regions):
        calls.append((cfg.width, cfg.height, seed, cfg.n_plates))
        mask = np.broadcast_to(np.arange(cfg.width)[None, :] < cfg.width / 2, (cfg.height, cfg.width))
        elevation = np.where(mask, 3, -1).astype(np.float32)
        return SimpleNamespace(w=cfg.width), SimpleNamespace(seam_shift_cells=0), elevation, mask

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
        assert first.body["trace"]["picture"] != first.body["build"]["picture"]
        assert first.body["trace"]["placement"] == [0, 0, 1, 1]
        assert calls == [(240, 120, 47, 11), (360, 180, 47, 11)]
        for update in ({"box": [.0, .0, .76, .2]}, {"box": [.0, .0, float("nan"), .2]},
                       {"shortlist": [720, 360]}, {"inputs_hash": "stale"}, {"tier": "invalid"}):
            invalid = post_strait_preview({**body, **update}, {}, {})
            assert invalid.status == 400
            assert "error" in invalid.body.get("i18n", {})
        assert len(calls) == 2
    finally:
        strait._mask.cache_clear()


def test_accepted_cut_is_measured_on_the_new_native_mask(monkeypatch):
    from world import candidate_build, candidate_shape
    from tests.test_candidate_build import cut
    from tests.test_candidate_selection import _open
    card = _open()["recipe"]
    source, spec = candidate_shape.recipe(card)
    base = candidate_shape._prepare(source, spec)
    monkeypatch.setattr(candidate_shape, "_prepare", lambda *_: base)
    accepted = candidate_build.accept(dict(version=1, source=source, frame=base.frame,
                                           operations=[cut()]), 2)
    body = dict(card, size=dict(tier=card["tier"]), choice_id=card["seed"], candidate_shape=accepted,
                shortlist=[60, 30], box=[.48, .42, .04, .16])
    view = strait.inspect(card["seed"], body)
    assert view["build"]["water"]["north_south"]
    changed, _, surface = strait._edited(card["seed"], body, card["inputs_hash"], structural_inputs(card))
    assert np.any(changed != (base.index.labels > 0))
    np.testing.assert_array_equal(surface > 0, changed)
    body["candidate_shape"]["digest"] = "bad"
    assert post_strait_preview(body, {}, None).status == 400
