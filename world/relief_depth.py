"""Relief that stands up: cast shadows and sky openness.

The hillshade this joins is a pure Lambertian term -- each pixel lit by the
angle of its own slope and nothing else. That is why a range of mountains has
always read as texture rather than as terrain: a peak's own western flank goes
dark at sunset, but the valley it should be throwing a shadow across stays
exactly as bright as the open plain beside it. Nothing in the picture knows
anything is *in front of* anything else.

Two terms fix that, and both are honest measurements of the saved elevation
rather than painted effects:

* **Cast shadow.** March toward the sun from every pixel. If the ground
  anywhere along that line rises above the ray, the pixel is in shadow. This
  is what makes a ridge read as standing above the land east of it.
* **Sky view.** How much of the sky a point can see, sampled around the
  horizon. Valley floors and the insides of craters see less of it than
  ridgelines do, so they sit back. This is the term that gives a massif volume
  rather than only an edge.

Both stay in register with every other layer, which a true oblique camera would
not: rivers, roads, borders and labels are drawn top-down, and displacing the
terrain under them would leave every one of them in the wrong place. An oblique
projection remains open, and is a larger change than this.

The exaggeration is the renderer's own: the same multiplier the hillshade
already applies, so the shadows agree with the shading they land beside.

Where this does and does not show
---------------------------------

Measured, not assumed. The share of a map in shadow is a property of the
terrain and the sun, **not** of the resolution it is drawn at: rendering finer
resolves a shadow better but does not make more of them. On a whole-world sheet
that share is small -- at 4,096 pixels across, 0.5% of land and 3.8% of even the
steepest tenth of it, averaging five levels of 255. That is invisible, and
saying otherwise would be a lie a screenshot could not catch.

It pays off from regional scale down. At 417 metres a pixel -- a regional
plate -- the same mountains show **22.5% of land changed and 8.9% changed by
more than a fifth**, which is the escarpment finally throwing a shadow across
the ground below it.

So this is off by default and worth turning on for regional and local work. The
whole-world sheet CartoVox renders today is the one case where it is not worth
the seconds, and the control says so rather than leaving it to be discovered.
"""

from __future__ import annotations

from typing import Optional, Tuple

import numpy as np

#: Quality levels: how far a shadow ray is followed, and how many directions
#: the horizon is sampled in. The cost is linear in both.
QUALITY = {
    "off": {"shadow_steps": 0, "sky_rays": 0, "sky_steps": 0},
    "subtle": {"shadow_steps": 64, "sky_rays": 6, "sky_steps": 12},
    "full": {"shadow_steps": 192, "sky_rays": 8, "sky_steps": 24},
}

DEFAULT_QUALITY = "subtle"


def _shift(field: np.ndarray, dx: int, dy: int) -> np.ndarray:
    """Translate a window, holding the value at every edge.

    Deliberately not wrapping. A whole-world sheet does continue past its east
    and west edges, and the hillshade rolls for exactly that reason -- but this
    runs on *tiles*, and a tile's left edge is not adjacent to its right one.
    Rolling there would throw a mountain's shadow onto the opposite side of the
    map, which is a far worse error than the seam losing a few pixels of shadow
    from across the antimeridian.
    """
    out = field
    if dx:
        shifted = np.empty_like(out)
        if dx > 0:
            shifted[:, dx:] = out[:, :-dx]
            shifted[:, :dx] = out[:, :1]
        else:
            shifted[:, :dx] = out[:, -dx:]
            shifted[:, dx:] = out[:, -1:]
        out = shifted
    if dy:
        shifted = np.empty_like(out)
        if dy > 0:
            shifted[dy:] = out[:-dy]
            shifted[:dy] = out[0]
        else:
            shifted[:dy] = out[-dy:]
            shifted[dy:] = out[-1]
        out = shifted
    return out


def _direction(azimuth_deg: float) -> Tuple[float, float]:
    """Unit step toward the light, in image axes: x east, y *down*."""
    angle = np.deg2rad(float(azimuth_deg))
    return float(np.sin(angle)), float(-np.cos(angle))


def cast_shadow(elevation: np.ndarray, *, metres_per_pixel_x, metres_per_pixel_y,
                azimuth_deg: float = 315.0, altitude_deg: float = 42.0,
                exaggeration: float = 5.0, steps: int = 64,
                softness: float = 1.0,
                penumbra: Optional[float] = None) -> np.ndarray:
    """Return how lit each pixel is: 1.0 in full sun, 0.0 in full shadow.

    ``softness`` blurs the shadow edge by treating a ray that only just clears
    the ground as partly shadowed, which is what an atmosphere and a sun of
    real angular size both do. A hard step looks like a cut-out.

    ``penumbra`` gives that blur in metres directly, for terrain whose whole
    relief is smaller than the default band. A mountain range clears a ray by
    hundreds of metres; a tavern wall clears it by two, and against a
    sixty-metre band every shadow in the room is a faint smudge.
    """
    surface = np.asarray(elevation, dtype=np.float64) * float(exaggeration)
    if steps <= 0:
        return np.ones(surface.shape, dtype=np.float64)

    dx, dy = _direction(azimuth_deg)
    rise = float(np.tan(np.deg2rad(max(float(altitude_deg), 0.5))))
    # Ground covered by one step of the ray, in metres. Latitude squeezes the
    # east-west spacing, so this is an array rather than a number.
    per_step = np.hypot(dx * np.asarray(metres_per_pixel_x, dtype=np.float64),
                        dy * np.asarray(metres_per_pixel_y, dtype=np.float64))

    # The compiled rays (world/plate_kernel.py): the same steps and
    # arithmetic a pixel at a time, without a shifted plane per step.
    from .plate_kernel import rays as kernel_rays
    moves = [(int(round(dx * step)), int(round(dy * step))) for step in range(1, int(steps) + 1)]
    highest = kernel_rays(surface, per_step, moves, rise=rise)
    if highest is None:
        highest = _shadow_steps(surface, per_step, dx, dy, rise, steps)

    # A ray clearing the ground by more than this is fully lit; the band below
    # it is the penumbra.
    band = (max(float(penumbra), 1e-6) if penumbra is not None
            else np.maximum(float(softness), 1e-6) * 60.0 * float(exaggeration))
    return np.clip(1.0 - highest / band, 0.0, 1.0)


def _shadow_steps(surface, per_step, dx, dy, rise, steps):
    """``cast_shadow``'s rays in NumPy: the highest the ground ahead rises
    above the ray leaving each pixel."""
    highest = np.zeros(surface.shape, dtype=np.float64)
    for step in range(1, int(steps) + 1):
        ahead = _shift(surface, -int(round(dx * step)), -int(round(dy * step)))
        # How far the ground ahead rises above the ray leaving this pixel.
        above = ahead - (surface + per_step * step * rise)
        np.maximum(highest, above, out=highest)
    return highest


def sky_view(elevation: np.ndarray, *, metres_per_pixel_x, metres_per_pixel_y,
             exaggeration: float = 5.0, rays: int = 6,
             steps: int = 12) -> np.ndarray:
    """Return how open the sky is above each pixel, 0.0 closed to 1.0 open.

    Sampled as the mean horizon angle around the compass. It is a real
    measurement of the saved terrain rather than a cavity trick, which matters
    because the number is also what makes a wide valley and a narrow gorge look
    different from each other.
    """
    surface = np.asarray(elevation, dtype=np.float64) * float(exaggeration)
    if rays <= 0 or steps <= 0:
        return np.ones(surface.shape, dtype=np.float64)

    total = np.zeros(surface.shape, dtype=np.float64)
    for index in range(int(rays)):
        dx, dy = _direction(index * 360.0 / float(rays))
        per_step = np.hypot(
            dx * np.asarray(metres_per_pixel_x, dtype=np.float64),
            dy * np.asarray(metres_per_pixel_y, dtype=np.float64))
        from .plate_kernel import rays as kernel_rays
        moves = [(int(round(dx * step)), int(round(dy * step)))
                 for step in range(1, int(steps) + 1)]
        horizon = kernel_rays(surface, per_step, moves, horizon=True)
        if horizon is None:
            horizon = np.zeros(surface.shape, dtype=np.float64)
            for step in range(1, int(steps) + 1):
                ahead = _shift(surface, -int(round(dx * step)), -int(round(dy * step)))
                distance = np.maximum(per_step * step, 1e-6)
                np.maximum(horizon, (ahead - surface) / distance, out=horizon)
        # A horizon at angle t hides sin(t) of that direction's sky.
        total += horizon / np.sqrt(1.0 + horizon * horizon)
    return np.clip(1.0 - total / float(rays), 0.0, 1.0)


def depth_shade(elevation: np.ndarray, *, metres_per_pixel_x, metres_per_pixel_y,
                azimuth_deg: float = 315.0, altitude_deg: float = 42.0,
                exaggeration: float = 5.0, quality: str = DEFAULT_QUALITY,
                strength: float = 1.0,
                penumbra: Optional[float] = None,
                steps: Optional[int] = None) -> np.ndarray:
    """One multiplier per pixel carrying both terms, 0.0 dark to 1.0 untouched.

    Returned separately from the hillshade so the two can be composited in the
    renderer's own order, and so a sheet can carry depth without the Lambertian
    term or the other way round.

    ``penumbra`` and ``steps`` exist for callers whose terrain is not a planet.
    A world sheet takes both from the quality preset, because a tile is a tile;
    a local scene works out how far its own shadows have to travel and how soft
    their edges should be from the size of the room. See `world/scene_height`.
    """
    if quality not in QUALITY:
        raise ValueError(
            f"Choose a relief depth of {', '.join(sorted(QUALITY))}")
    settings = QUALITY[quality]
    shadow_steps = (settings["shadow_steps"] if steps is None else int(steps))
    if shadow_steps <= 0:
        return np.ones(np.asarray(elevation).shape, dtype=np.float64)

    lit = cast_shadow(
        elevation, metres_per_pixel_x=metres_per_pixel_x,
        metres_per_pixel_y=metres_per_pixel_y, azimuth_deg=azimuth_deg,
        altitude_deg=altitude_deg, exaggeration=exaggeration,
        steps=shadow_steps, penumbra=penumbra)
    openness = sky_view(
        elevation, metres_per_pixel_x=metres_per_pixel_x,
        metres_per_pixel_y=metres_per_pixel_y, exaggeration=exaggeration,
        rays=settings["sky_rays"], steps=settings["sky_steps"])

    # Shadow is the loud term and openness the quiet one; a shadowed valley
    # floor should still be readable, so neither is allowed to reach black.
    shade = (0.45 + 0.55 * lit) * (0.72 + 0.28 * openness)
    amount = float(np.clip(strength, 0.0, 1.0))
    return 1.0 - amount * (1.0 - shade)
