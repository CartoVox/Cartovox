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


def test_a_small_edifice_has_no_summital_pit():
    small = _shape(800.0)
    centre = small[ROW, COL]
    assert centre > 0.95


N = 241
_LOCAL = 1200.0
_LOCAL_X = np.linspace(-_LOCAL, _LOCAL, N)
_LOCAL_Y = np.linspace(_LOCAL, -_LOCAL, N)
_LX, _LY = np.meshgrid(_LOCAL_X, _LOCAL_Y)
LOCAL_LAT = _LY / 6371.0
LOCAL_LON = _LX / 6371.0


def _orientation_energy(profile):
    """FFT power on the 0/90 wedges and the 45/135 wedges.

    A radial window keeps the square array from inventing an axis bias: a
    plain two-dimensional Hann window gave a circular Gaussian a 1.6 ratio.
    """
    p = profile.astype(float)
    p = p - p.mean()
    h, w = p.shape
    yy = np.linspace(-1.0, 1.0, h)
    xx = np.linspace(-1.0, 1.0, w)
    yg, xg = np.meshgrid(yy, xx, indexing="ij")
    radius = np.hypot(xg, yg)
    window = np.where(radius < 1.0,
                      0.5 + 0.5 * np.cos(np.pi * np.clip(radius, 0.0, 1.0)), 0.0)
    power = np.abs(np.fft.fftshift(np.fft.fft2(p * window))) ** 2
    ky, kx = np.mgrid[-h // 2:h // 2, -w // 2:w // 2]
    ky, kx = ky / h, kx / w
    angle = np.degrees(np.arctan2(ky, kx)) % 180.0
    near = lambda a: np.minimum(np.abs(angle - a), np.abs(angle - a - 180.0)) <= 22.5
    usable = np.hypot(kx, ky) > 0.01
    axis = (near(0.0) | near(90.0)) & usable
    diagonal = (near(45.0) | near(135.0)) & usable
    return float(power[axis].sum()), float(power[diagonal].sum())


def test_edifices_have_no_grid_axis_bias():
    axis = diagonal = 0.0
    for seed in range(1, 17):
        shape = edifice(LOCAL_LAT, LOCAL_LON, centre_lat=0.0, centre_lon=0.0,
                        radius_km=300.0, planet_radius_km=6371.0,
                        height_m=3000.0, rng=np.random.default_rng(seed))
        a, d = _orientation_energy(shape)
        axis += a
        diagonal += d
    assert 0.75 <= axis / diagonal <= 1.33, (axis, diagonal, axis / diagonal)
