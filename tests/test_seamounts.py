"""Volcanic edifices are irregular, and big ones hold a caldera."""
import numpy as np

from world.seamounts import edifice

H, W = 128, 256
LAT = np.repeat(np.deg2rad(90.0 - (np.arange(H) + 0.5) * (180.0 / H))[:, None], W, axis=1)
LON = np.repeat(np.deg2rad(-180.0 + (np.arange(W) + 0.5) * (360.0 / W))[None, :], H, axis=0)
ROW, COL = H // 2, W // 2
CENTRE_LAT, CENTRE_LON = float(LAT[ROW, 0]), float(LON[0, COL])


def _shape(height, radius=900.0):
    return edifice(LAT, LON, centre_lat=CENTRE_LAT, centre_lon=CENTRE_LON,
                   radius_km=radius, planet_radius_km=6371.0,
                   height_m=height, rng=np.random.default_rng(7))


def test_profile_is_not_a_radial_dome():
    profile = _shape(2500.0)
    assert profile.max() == 1.0
    ring = []
    for degrees in range(0, 360, 15):
        angle = np.deg2rad(degrees)
        row = int(round(ROW - 3 * np.cos(angle)))
        col = int(round(COL + 3 * np.sin(angle)))
        ring.append(profile[row, col])
    assert np.std(ring) / max(np.mean(ring), 1e-9) > 0.04


def test_a_big_edifice_has_a_summit_caldera():
    profile = _shape(3000.0)
    centre = profile[ROW, COL]
    rim = max(profile[ROW + 1, COL], profile[ROW + 2, COL])
    assert centre < rim


def test_a_small_edifice_keeps_a_summital_crater_not_a_caldera():
    small = _shape(800.0)
    centre = small[ROW, COL]
    assert 0.55 < centre < 0.95
