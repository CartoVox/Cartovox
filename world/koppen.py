"""Köppen-Geiger climate codes reconstructed from a saved CartoVox world.

CartoVox keeps annual temperature and precipitation, twelve-phase temperature
extremes, the exact Köppen aridity ratio used by the biome model, and four
solved seasonal climate frames.  That is enough for the familiar codes while
remaining honest about resolution: rainfall season letters come from four
seasons, not invented monthly observations.

The frames are half-resolution box means, so each season is read as every
season reader reads it (decision_maps.growing_season_temperatures: the frame
with the annual mean's fine detail, seasonal_temperature.py). Grown from the
frame alone, a valley beside a range took the box's average height, and on
the compact and Dim Star 576601 worlds 120 and 127 land cells took a
different code than the solved full-resolution seasons give; moved to the
cell's height by the lapse rate, 29 and 28 (42 on compact 60613); with the
annual mean's detail, 16 and 9 (26).
"""

from __future__ import annotations

from functools import lru_cache
import os

import numpy as np

from .manifest import saved_world_stamp


SEASONS = ("midwinter", "spring", "midsummer", "autumn")
SEASONAL_TEMPERATURE_FIELDS = tuple(
    f"season_{season}_temperature" for season in SEASONS)
SEASONAL_PRECIPITATION_FIELDS = tuple(
    f"season_{season}_precip_raw" for season in SEASONS)
REQUIRED_FIELDS = frozenset({
    "elevation", "land", "temp_annual", "temp_warmest", "temp_coldest",
    "precip_annual", "aridity", *SEASONAL_TEMPERATURE_FIELDS,
    *SEASONAL_PRECIPITATION_FIELDS,
})


# Code, descriptive name and physical-atlas colour, graded by the active look.  Integer values
# are stable because saved-field views and inspector responses share them.
KOPPEN_CLASSES = (
    ("Af", "Tropical rainforest", (0, 95, 82)),
    ("Am", "Tropical monsoon", (47, 147, 111)),
    ("Aw", "Tropical savanna, dry winter", (100, 133, 70)),
    ("As", "Tropical savanna, dry summer", (164, 211, 128)),
    ("BWh", "Hot desert", (187, 107, 63)),
    ("BWk", "Cold desert", (186, 155, 134)),
    ("BSh", "Hot semi-arid", (200, 143, 63)),
    ("BSk", "Cold semi-arid", (235, 208, 163)),
    ("Csa", "Hot-summer Mediterranean", (150, 132, 27)),
    ("Csb", "Warm-summer Mediterranean", (160, 156, 126)),
    ("Csc", "Cool-summer Mediterranean", (95, 99, 61)),
    ("Cwa", "Monsoon-influenced humid subtropical", (190, 177, 75)),
    ("Cwb", "Subtropical highland, dry winter", (126, 190, 158)),
    ("Cwc", "Cold subtropical highland, dry winter", (82, 120, 93)),
    ("Cfa", "Humid subtropical", (129, 154, 139)),
    ("Cfb", "Temperate oceanic", (86, 173, 168)),
    ("Cfc", "Subpolar oceanic", (55, 110, 112)),
    ("Dsa", "Hot-summer continental, dry summer", (193, 175, 177)),
    ("Dsb", "Warm-summer continental, dry summer", (177, 128, 124)),
    ("Dsc", "Subarctic, dry summer", (123, 95, 107)),
    ("Dsd", "Severe subarctic, dry summer", (98, 78, 96)),
    ("Dwa", "Hot-summer continental, dry winter", (151, 145, 205)),
    ("Dwb", "Warm-summer continental, dry winter", (146, 124, 149)),
    ("Dwc", "Subarctic, dry winter", (108, 106, 155)),
    ("Dwd", "Severe subarctic, dry winter", (88, 84, 119)),
    ("Dfa", "Hot-summer humid continental", (177, 194, 201)),
    ("Dfb", "Warm-summer humid continental", (100, 153, 174)),
    ("Dfc", "Subarctic", (79, 101, 116)),
    ("Dfd", "Severe subarctic", (54, 80, 122)),
    ("ET", "Tundra", (163, 168, 181)),
    ("EF", "Ice cap", (243, 250, 253)),
)
KOPPEN_INDEX = {row[0]: index for index, row in enumerate(KOPPEN_CLASSES)}


def _resize_continuous(field: np.ndarray,
                       shape: tuple[int, int]) -> np.ndarray:
    source = np.asarray(field, dtype=float)
    if source.ndim != 2 or not source.size or len(shape) != 2 or min(shape) < 1:
        raise ValueError("Climate resampling requires nonempty two-dimensional grids")
    if source.shape == shape:
        return source
    if (shape[0] % source.shape[0] == 0
            and shape[1] % source.shape[1] == 0
            and shape[0] // source.shape[0] == shape[1] // source.shape[1]):
        from .upsample import upsample_continuous
        return upsample_continuous(source, shape[0] // source.shape[0])
    from PIL import Image
    image = Image.fromarray(source.astype(np.float32), mode="F")
    return np.asarray(image.resize(
        (shape[1], shape[0]), Image.Resampling.BICUBIC), dtype=float)


def _season_weights(world_dir: str) -> np.ndarray:
    from .field_source import WorldFieldSource
    return season_weights_from(WorldFieldSource(world_dir))


def season_weights_from(source) -> np.ndarray:
    """The four seasons' weights in the year of the orbit the climate ran
    under, from a field source's world config and orbital forcing."""
    try:
        from .config import load_saved_config
        from .manifest import read_json
        from .orbit import fixed_orbital_state, orbital_time_weights
        cfg, _report = load_saved_config(
            read_json(source.path("world_config.json"), {}) or {})
        # The orbit the climate ran under. A deep-time era brings its own
        # (eccentricity, precession), which the config does not carry; read
        # from the config alone, a world built on one disagreed with its own
        # population reference and failed publication validation.
        forcing = read_json(source.path("orbital_forcing.json"), {})
        saved = forcing.get("orbital_state") if isinstance(forcing, dict) else None
        orbit = fixed_orbital_state(cfg, saved if isinstance(saved, dict) else None)
        phases = np.linspace(0.0, 1.0, len(SEASONS), endpoint=False)
        return np.asarray(orbital_time_weights(orbit, phases), dtype=float)
    except (OSError, TypeError, ValueError):
        return np.full(len(SEASONS), 1.0 / len(SEASONS))


def classify_arrays(*, land: np.ndarray, temp_annual: np.ndarray,
                    temp_warmest: np.ndarray, temp_coldest: np.ndarray,
                    precip_annual: np.ndarray, aridity: np.ndarray,
                    seasonal_temperature: np.ndarray,
                    seasonal_precip_raw: np.ndarray,
                    season_weights: np.ndarray) -> np.ndarray:
    """Return stable integer Köppen codes from saved climate measurements."""
    land = np.asarray(land, dtype=bool)
    shape = land.shape
    t_ann = np.asarray(temp_annual, dtype=float)
    t_hot = np.asarray(temp_warmest, dtype=float)
    t_cold = np.asarray(temp_coldest, dtype=float)
    p_ann = np.maximum(np.asarray(precip_annual, dtype=float), 0.0)
    dry_ratio = np.asarray(aridity, dtype=float)
    seasonal_t = np.asarray(seasonal_temperature, dtype=float)
    seasonal_raw = np.maximum(
        np.asarray(seasonal_precip_raw, dtype=float), 0.0)
    if any(field.shape != shape for field in (
            t_ann, t_hot, t_cold, p_ann, dry_ratio)):
        raise ValueError("saved annual Köppen fields do not share a grid")
    if seasonal_t.shape != (4,) + shape or seasonal_raw.shape != (4,) + shape:
        raise ValueError("saved Köppen season fields do not share a grid")

    from .seasonal_rainfall import precip_rates
    seasonal_p = precip_rates(seasonal_raw, p_ann, season_weights)

    # The two locally warmest seasons define summer, so opposite hemispheres
    # and high-obliquity worlds do not need calendar assumptions.
    order = np.argsort(seasonal_t, axis=0)
    jj, ii = np.indices(shape)
    cold0, cold1, warm0, warm1 = (
        order[index, jj, ii] for index in range(4))
    p_cold_min = np.minimum(
        seasonal_p[cold0, jj, ii], seasonal_p[cold1, jj, ii])
    p_cold_max = np.maximum(
        seasonal_p[cold0, jj, ii], seasonal_p[cold1, jj, ii])
    p_warm_min = np.minimum(
        seasonal_p[warm0, jj, ii], seasonal_p[warm1, jj, ii])
    p_warm_max = np.maximum(
        seasonal_p[warm0, jj, ii], seasonal_p[warm1, jj, ii])
    driest_index = np.argmin(seasonal_p, axis=0)
    dry_in_warm_half = ((driest_index == warm0) | (driest_index == warm1))

    # Interpolate the four solved seasonal temperatures into twelve positions
    # solely for Köppen's count of months above 10 C. No rainfall month is
    # invented: precipitation tests retain the four-season resolution above.
    monthly_t = []
    for month in range(12):
        quarter = month // 3
        fraction = (month % 3) / 3.0
        monthly_t.append(
            seasonal_t[quarter] * (1.0 - fraction)
            + seasonal_t[(quarter + 1) % 4] * fraction)
    months_above_10 = np.maximum(
        1, (np.stack(monthly_t) > 10.0).sum(axis=0))

    out = np.full(shape, -1, dtype=np.int16)
    polar = land & (t_hot < 10.0)
    out[polar & (t_hot < 0.0)] = KOPPEN_INDEX["EF"]
    out[polar & (t_hot >= 0.0)] = KOPPEN_INDEX["ET"]

    unresolved = land & ~polar
    dry = unresolved & (dry_ratio < 1.0)
    desert = dry & (dry_ratio < 0.5)
    hot_dry = t_ann >= 18.0
    out[desert & hot_dry] = KOPPEN_INDEX["BWh"]
    out[desert & ~hot_dry] = KOPPEN_INDEX["BWk"]
    out[(dry & ~desert) & hot_dry] = KOPPEN_INDEX["BSh"]
    out[(dry & ~desert) & ~hot_dry] = KOPPEN_INDEX["BSk"]

    humid = unresolved & ~dry
    tropical = humid & (t_cold >= 18.0)
    p_dry_month = np.min(seasonal_p, axis=0) / 12.0
    rainforest = tropical & (p_dry_month >= 60.0)
    monsoon_floor = 100.0 - p_ann / 25.0
    monsoon = tropical & ~rainforest & (p_dry_month >= monsoon_floor)
    savanna = tropical & ~rainforest & ~monsoon
    out[rainforest] = KOPPEN_INDEX["Af"]
    out[monsoon] = KOPPEN_INDEX["Am"]
    out[savanna & ~dry_in_warm_half] = KOPPEN_INDEX["Aw"]
    out[savanna & dry_in_warm_half] = KOPPEN_INDEX["As"]

    temperate = humid & ~tropical & (t_cold > 0.0)
    continental = humid & ~tropical & ~temperate
    # Kottek et al. (2006): a dry summer is drier than the driest winter
    # season, and a dry winter drier than the driest summer one. With four
    # seasons the summer half includes an equinox season, so the summer
    # itself (the warmest season) must also be drier than the winter (the
    # coldest), and the reverse for a dry winter. Without both, a monsoon
    # summer with one dry shoulder season read as "Mediterranean
    # (summer-dry)", and the two letters could both apply.
    p_summer = seasonal_p[warm1, jj, ii]
    p_winter = seasonal_p[cold0, jj, ii]
    summer_dry = ((p_warm_min < 480.0) & (p_warm_min * 3.0 < p_cold_max)
                  & (p_warm_min < p_cold_min) & (p_summer < p_winter))
    winter_dry = ((p_cold_min * 10.0 < p_warm_max) & (p_cold_min < p_warm_min)
                  & (p_winter < p_summer))
    moisture_letter = np.full(shape, "f", dtype="U1")
    moisture_letter[summer_dry] = "s"
    moisture_letter[~summer_dry & winter_dry] = "w"
    thermal_letter = np.full(shape, "c", dtype="U1")
    thermal_letter[(t_hot >= 22.0)] = "a"
    thermal_letter[(t_hot < 22.0) & (months_above_10 >= 4)] = "b"
    severe = continental & (t_cold <= -38.0) & (thermal_letter == "c")
    thermal_letter[severe] = "d"

    for prefix, mask in (("C", temperate), ("D", continental)):
        for moisture in ("s", "w", "f"):
            for thermal in ("a", "b", "c", "d"):
                code = prefix + moisture + thermal
                if code not in KOPPEN_INDEX:
                    continue
                chosen = mask & (moisture_letter == moisture) \
                    & (thermal_letter == thermal)
                out[chosen] = KOPPEN_INDEX[code]
    return out


def classify_source(source) -> np.ndarray:
    """Köppen codes for every cell of a field source's frame.

    A flat world (world/flat_climate.py) saves its classes from its twelve
    real months as ``flat_koppen``. An Observed Earth globe saves the
    cell-centred Beck classification as ``observed_koppen``."""
    data = source.fields(REQUIRED_FIELDS | {"flat_koppen", "observed_koppen"})
    if "observed_koppen" in data.files:
        return np.asarray(data["observed_koppen"], dtype=np.int16)
    if "flat_koppen" in data.files:
        return np.asarray(data["flat_koppen"], dtype=np.int16)
    if not REQUIRED_FIELDS.issubset(data.files):
        missing = sorted(REQUIRED_FIELDS - set(data.files))
        raise ValueError("saved Köppen fields missing: " + ", ".join(missing))
    from .seasonal_inputs import validate_seasonal_fields
    validate_seasonal_fields(data, REQUIRED_FIELDS)
    shape = np.asarray(data["elevation"]).shape
    from .decision_maps import growing_season_temperatures
    seasonal_t = np.stack(growing_season_temperatures(
        {name: data[name] for name in ("temp_annual", *SEASONAL_TEMPERATURE_FIELDS)},
        shape))
    from .grid_sampling import linear_grid
    seasonal_p = np.stack([
        linear_grid(data[name], shape)
        for name in SEASONAL_PRECIPITATION_FIELDS
    ])
    return classify_arrays(
        land=np.asarray(data["land"], dtype=bool),
        temp_annual=np.asarray(data["temp_annual"], dtype=float),
        temp_warmest=np.asarray(data["temp_warmest"], dtype=float),
        temp_coldest=np.asarray(data["temp_coldest"], dtype=float),
        precip_annual=np.asarray(data["precip_annual"], dtype=float),
        aridity=np.asarray(data["aridity"], dtype=float),
        seasonal_temperature=seasonal_t,
        seasonal_precip_raw=seasonal_p,
        season_weights=season_weights_from(source),
    )


@lru_cache(maxsize=8)
def _classify_saved_cached(world_dir: str, stamp: tuple) -> np.ndarray:
    del stamp
    from .field_source import WorldFieldSource
    return classify_source(WorldFieldSource(world_dir))


def classify_saved_world(world_dir: str) -> np.ndarray:
    real = os.path.realpath(world_dir)
    return _classify_saved_cached(real, saved_world_stamp(real))


def class_row(value: int) -> tuple[str, str, tuple[int, int, int]] | None:
    return KOPPEN_CLASSES[value] if 0 <= int(value) < len(KOPPEN_CLASSES) else None
