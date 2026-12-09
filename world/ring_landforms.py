"""Volcanic island chains and dissected mountain belts on a periodic floor."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


LAYOUTS = ("archipelago", "isles", "spine", "belt")


@dataclass
class Province:
    crust: np.ndarray
    uplift: np.ndarray
    shelf: np.ndarray
    trench: np.ndarray


def _island(grid, province, coast_noise, rng, centre, length, width, heading, age, reef):
    """A curved ridge or volcanic edifice on a wider submerged bank."""
    # Work only around this island. The nearest image puts features crossing
    # the seam in both edge strips, including the outlying submerged bank.
    dx = grid.x_km - centre[0]
    dx -= grid.width_km * np.round(dx / grid.width_km)
    cols = np.flatnonzero(np.abs(dx) < 4 * (length + width))
    dy = grid.y_km[:, None] - centre[1]
    cs, sn = math.cos(heading), math.sin(heading)
    u = (cs * dx[cols] + sn * dy) / length
    v = (-sn * dx[cols] + cs * dy) / width
    phase = rng.uniform(-math.pi, math.pi)
    warp = coast_noise[:, cols]
    v = v - rng.uniform(.23, .67) * np.sin(2.7 * u + phase) - .40 * warp
    angle = np.arctan2(v, u)
    # Irregular promontories and an embayment on a different flank of each
    # island. The same bent coordinates carry the ridge and coastal shelf.
    shore = (1 + .18 * np.sin(3 * angle + phase) + .11 * np.cos(5 * angle - phase)
             + .19 * warp - .26 * np.maximum(0, np.cos(angle - phase)) ** 6)
    if not reef:
        # Narrow inlets cut across the main headlands on exposed shores.
        shore -= .28 * np.maximum(0, np.cos(3 * angle - 2 * phase)) ** 8
    r = np.hypot(u, v) / np.maximum(.20, shore)
    crust = 1 - r
    if reef:
        # Subsidence drowns the volcanic centre and leaves a broken reef rim.
        crust = .63 - 1.8 * np.abs(r - .83) + .14 * np.sin(angle + phase)
        crest = .025 * np.maximum(crust, 0)
    elif rng.random() < .42:
        crest = (1 - .73 * age) * np.exp(-3.5 * ((u - .18 * np.sin(phase)) ** 2 + v ** 2))
    else:
        crest = ((1 - .55 * age) * np.exp(-1.7 * u ** 2 - 4.5 * v ** 2)
                 * (.67 + .33 * np.cos(4 * u + phase) ** 2))
    province.crust[:, cols] = np.maximum(province.crust[:, cols], crust)
    province.uplift[:, cols] = np.maximum(province.uplift[:, cols], crest)
    province.shelf[:, cols] = np.maximum(province.shelf[:, cols], np.clip((2.25 - r) / .95, 0, 1))


def province_for(grid, cfg, coast_noise):
    """Unequal sectors hold arcs, aging hotspot trails, or a dissected upland."""
    rng = np.random.default_rng(int(cfg.seed) + 63211)
    count = cfg.ring_sectors
    spine = cfg.ring_landform in ("spine", "belt")
    scattered = cfg.ring_landform == "isles"
    lengths = rng.uniform(.55, 1.45, count)
    lengths *= grid.width_km / lengths.sum()
    shape = grid.inside.shape
    fields = Province(np.full(shape, -3.), np.zeros(shape), np.zeros(shape), np.zeros(shape))
    passages = np.zeros(shape)
    start = rng.uniform(-grid.width_km / 2, grid.width_km / 2)
    height = grid.height_km
    for group, span in enumerate(lengths):
        # An arc follows a bent trench. A hotspot trail grows away from an
        # active end; its older cones shrink and can subside into reef banks.
        trail = not spine and (group + cfg.seed) % 3 == 0
        link_range = (3, 6) if spine else (6, 12) if scattered else (4, 9)
        links = rng.integers(*link_range)
        gaps = rng.uniform(.48, 1.55, links - 1)
        along = np.r_[0., gaps.cumsum()] / gaps.sum()
        ranks = np.arange(1, links + 1)
        if not trail:
            rng.shuffle(ranks)
        scales = ranks ** (-.48 if spine else -.64)
        mid = rng.uniform(-.23, .23) * height
        bend = rng.uniform(.12, .37) * height * rng.choice((-1, 1))
        tilt = rng.uniform(-.35, .35) * height
        direction = rng.choice((-1, 1))
        reach = span * (.76 if spine else rng.uniform(.48, .83))
        start_x = start + .5 * (span - reach)
        # The trench lies seaward of the convex side of an island arc. Its
        # depth fades at the tips; a hotspot trail has no subduction trench.
        dx = grid.x_km - (start_x + .5 * reach)
        dx -= grid.width_km * np.round(dx / grid.width_km)
        if not (spine or trail):
            cols = np.flatnonzero(np.abs(dx) < .5 * reach)
            t_arc = .5 + direction * dx[cols] / reach
            arc_y = mid + tilt * (t_arc - .5) + bend * (4 * t_arc * (1 - t_arc) - .5)
            trench_y = arc_y + np.sign(bend) * height * .18
            trench = np.sin(np.pi * t_arc) ** 2 * np.exp(-((grid.y_km[:, None] - trench_y) / (.06 * height)) ** 2)
            fields.trench[:, cols] = np.maximum(fields.trench[:, cols], trench)
        # A sound between neighbouring provinces follows an oblique fault.
        # Give its banks a bend and relief-dependent notches.
        across = grid.y_km[:, None] / height
        gap_offset = span * (.22 * across + .09 * np.sin(5 * across + group))
        gap_dx = grid.x_km - start
        gap_dx -= grid.width_km * np.round(gap_dx / grid.width_km)
        cols = np.flatnonzero(np.abs(gap_dx) < .40 * span)
        distance = gap_dx[cols] - gap_offset - .055 * span * coast_noise[:, cols]
        channel = np.exp(-(distance / (.047 * span)) ** 2)
        passages[:, cols] = np.maximum(passages[:, cols], channel)
        for j, t in enumerate(along):
            x = start_x + reach * (t if direction == 1 else 1 - t)
            y = mid + tilt * (t - .5) + bend * (4 * t * (1 - t) - .5)
            slope = (tilt + 4 * bend * (1 - 2 * t)) / reach
            heading = math.atan(direction * slope) + rng.uniform(-.45, .45)
            scale = scales[j]
            age = t if trail else rng.uniform(.05, .9)
            width = height * (rng.uniform(.25, .42) if spine else rng.uniform(.15, .32)) * scale
            if spine:
                # Overlapping spurs make ragged ends. The belt keeps wider
                # lowland connections between massifs than the spine does.
                length = span * (.38 if cfg.ring_landform == "belt" else .29) * scale
            else:
                length = min(span * .32, height * rng.uniform(.35, .73)) * scale
            if scattered:
                width *= .72
                length *= .76
            jitter = .27 if scattered else .055
            y += rng.uniform(-jitter, jitter) * height
            reef = not spine and ((trail and age > .74) or (scattered and rng.random() < .16))
            _island(grid, fields, coast_noise, rng, (x, y), length, width, heading, age, reef)
        if not spine:
            # A second shallow bank lies offshore of the arc. Small volcanic
            # islets and occasional reef crescents interrupt the crossing.
            side = -1 if mid + bend > 0 else 1
            bank_y = side * height * rng.uniform(.22, .35)
            bank_x = start + span * rng.uniform(.52, .92)
            for j in range(5 if scattered else 3):
                drift = rng.normal(0, .15)
                x = bank_x + span * drift
                y = bank_y + height * (drift * .25 + rng.normal(0, .045))
                radius = min(.18 * span, height * rng.uniform(.05, .16))
                _island(grid, fields, coast_noise, rng, (x, y), radius, radius * rng.uniform(.45, .8),
                        rng.uniform(-1, 1), .70, j == 0)
        start += span
    fields.crust -= (1.9 if spine else 1.3) * passages
    return fields
