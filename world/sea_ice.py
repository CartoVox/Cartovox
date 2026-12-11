"""Annual sea-ice cover and cold-season freezing extent for saved worlds.

The climate solver saves an annual ice-cover fraction and the locally coldest
temperature from twelve orbital phases.  They answer different questions, so
this view keeps them separate: annual ice is shown at explicit cover thresholds
and the outer winter fringe means freezing-temperature exposure, not simulated
seasonal ice dynamics.

The two also differ in shape, and the difference is worth stating because it
is visible and easy to misread in either direction.

``ice_fraction`` is solved from the baseline latitudinal temperature, before
ocean heat transport exists in the solve; over sea the elevation term is
exactly zero, so the field has no zonal variation whatsoever and the annual
classes are a latitude band interrupted only by coastlines.  It is albedo
bookkeeping, not an ice-extent model, and it is the small inner cap here.

``temp_coldest`` is the opposite, and it is what the outer fringe is drawn
from.  The SST anomaly is added to all twelve phases before the minimum is
taken, so the coldest-phase temperature carries the full ocean-current signal
and the freezing boundary bends with warm and cold currents -- 28 degrees of
latitude on the reference world, against roughly 15 to 20 on Earth.  A reader
who sees straight edges is looking at the inner cap, or at a downsampled
image: at 1440x720 the bend is about 110 rows, and a 800 px preview crushes
it to 35.

So the ice edge already responds to currents.  Making ``ice_fraction`` itself
current-aware would mean feeding SST back into a field that the currents
depend on through the albedo term -- a fixed-point iteration on a positive
feedback, changing every generated world, to move a cap that is already
labelled for what it is.
"""

from __future__ import annotations

from functools import lru_cache
import os

import numpy as np

from .climate import ocean_freezing_onset_c
from .manifest import saved_world_stamp


REQUIRED_FIELDS = frozenset({
    "elevation", "land", "ice_fraction", "temp_coldest",
})

# Key, label, colour, and stable field value. Zero remains open water/land and
# is deliberately not painted as a selectable category.
SEA_ICE_CLASSES = (
    ("winter_fringe", "Winter freezing potential only", (67, 151, 195), 1),
    ("annual_partial", "Annual sea ice · 5% to under 50% cover", (142, 211, 229), 2),
    ("annual_heavy", "Annual sea ice · at least 50% cover", (230, 247, 250), 3),
)
SEA_ICE_BY_VALUE = {row[3]: row for row in SEA_ICE_CLASSES}


def classify_arrays(*, land: np.ndarray, ice_fraction: np.ndarray,
                    temp_coldest: np.ndarray,
                    freezing_onset_c: float) -> np.ndarray:
    """Return non-overlapping sea-ice display classes on the saved grid."""
    land = np.asarray(land, dtype=bool)
    ice = np.clip(np.asarray(ice_fraction, dtype=float), 0.0, 1.0)
    coldest = np.asarray(temp_coldest, dtype=float)
    if ice.shape != land.shape or coldest.shape != land.shape:
        raise ValueError("saved sea-ice fields do not share a grid")

    ocean = ~land
    annual = ocean & (ice >= 0.05)
    heavy = ocean & (ice >= 0.50)
    winter_freezing = ocean & (coldest <= float(freezing_onset_c))

    out = np.zeros(land.shape, dtype=np.int8)
    out[winter_freezing & ~annual] = 1
    out[annual & ~heavy] = 2
    out[heavy] = 3
    return out


def _freezing_onset(world_dir: str) -> float:
    from .field_source import WorldFieldSource
    return freezing_onset_from(WorldFieldSource(world_dir))


def freezing_onset_from(source) -> float:
    """The sea's freezing point, from the salinity in a source's world config."""
    try:
        from .config import load_saved_config
        from .manifest import read_json
        saved = read_json(source.path("world_config.json"), {}) or {}
        cfg, _report = load_saved_config(saved)
        return ocean_freezing_onset_c(cfg.ocean_salinity_ppt)
    except (OSError, TypeError, ValueError):
        # The default salinity is 35 ppt and therefore a 0 C onset. This keeps
        # an old archive readable while making the fallback physically clear.
        return 0.0


def classify_source(source) -> np.ndarray:
    """Sea-ice display classes for every cell of a field source's frame."""
    data = source.fields(REQUIRED_FIELDS)
    if not REQUIRED_FIELDS.issubset(data.files):
        missing = sorted(REQUIRED_FIELDS - set(data.files))
        raise ValueError(
            "saved sea-ice fields missing: " + ", ".join(missing))
    return classify_arrays(
        land=np.asarray(data["land"], dtype=bool),
        ice_fraction=np.asarray(data["ice_fraction"], dtype=float),
        temp_coldest=np.asarray(data["temp_coldest"], dtype=float),
        freezing_onset_c=freezing_onset_from(source),
    )


@lru_cache(maxsize=8)
def _classify_saved_cached(world_dir: str, stamp: tuple) -> np.ndarray:
    del stamp
    from .field_source import WorldFieldSource
    return classify_source(WorldFieldSource(world_dir))


def classify_saved_world(world_dir: str) -> np.ndarray:
    real = os.path.realpath(world_dir)
    return _classify_saved_cached(real, saved_world_stamp(real))


def class_row(value: int):
    """Return the display contract for one classified cell, if any."""
    return SEA_ICE_BY_VALUE.get(int(value))


#: A sea whose warmest month stays this far under its freezing onset never
#: thaws: it is drawn as ice all through. The cover eases in over the margin,
#: so the pack's edge follows the summer isotherm, currents and all.
FROZEN_SEA_MARGIN_C = 3.0


def frozen_sea_cover(land, temp_warmest, freezing_onset_c: float) -> np.ndarray:
    """How much of each sea cell the map draws as standing ice, 0 to 1.

    The general maps drew every sea as open water, so a snowball's -50 C
    oceans were blue on the relief and biome sheets and ice only on the sea
    ice layer (world sweep, 2026-12-11). Only the sea that does not thaw in
    its warmest month is drawn: perennial pack, not the winter fringe."""
    land = np.asarray(land, dtype=bool)
    warmest = np.asarray(temp_warmest, dtype=float)
    below = np.clip((float(freezing_onset_c) - warmest) / FROZEN_SEA_MARGIN_C, 0.0, 1.0)
    cover = below * below * (3.0 - 2.0 * below)
    return np.where(land, 0.0, cover).astype(np.float32)


def frozen_sea_of(data, salinity_ppt=None) -> np.ndarray | None:
    """``frozen_sea_cover`` from saved fields (an npz or a mapping), or None
    for a world saved without its warmest month."""
    files = getattr(data, "files", None) or list(data)
    if "temp_warmest" not in files or "land" not in files:
        return None
    onset = ocean_freezing_onset_c(35.0 if salinity_ppt is None else salinity_ppt)
    return frozen_sea_cover(data["land"], data["temp_warmest"], onset)


def frozen_sea_saved(world_dir: str) -> np.ndarray | None:
    """``frozen_sea_of`` a saved world folder, at its saved salinity."""
    from .config import load_saved_config
    from .manifest import read_json
    try:
        cfg, _report = load_saved_config(
            read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
        salinity = cfg.ocean_salinity_ppt
    except (OSError, TypeError, ValueError):
        salinity = None
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        return frozen_sea_of(data, salinity)


def wash_frozen_sea(rgb, cover):
    """Wash the drawn sea toward the ice sheets' white where it stays frozen,
    a band of rows at a time, in place; ``rgb`` is returned."""
    if cover is None:
        return rgb
    from .ice_sheets import ICE_SHEET_WASH, ICE_SHEET_WHITE, WASH_BAND_ROWS
    cover = np.asarray(cover)
    if not cover.any():
        return rgb
    for top in range(0, rgb.shape[0], WASH_BAND_ROWS):
        rows = slice(top, top + WASH_BAND_ROWS)
        wash = ICE_SHEET_WASH * cover[rows]
        keep = 1.0 - wash
        for channel, white in enumerate(ICE_SHEET_WHITE):
            rgb[rows, :, channel] *= keep
            rgb[rows, :, channel] += white * wash
    return rgb
