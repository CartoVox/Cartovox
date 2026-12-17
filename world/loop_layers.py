"""Five weather-loop layers read from the year the world already saved.

Humidity, snowpack, sea temperature (and its circulation anomaly), cloud
cover and the deep overturning limb. Nothing here opens the world archive:
the year loader has already kept the grids, once per freshness stamp. A
frame only blends those grids. None of this is a forecast, and none of it
is a copied Earth table.
"""
from __future__ import annotations

import numpy as np

LAYERS = ("humidity", "snowpack", "sea_temperature", "cloud_cover", "overturning")


def has_moisture(year) -> bool:
    """True when every solved season kept both moisture tracers."""
    return bool(year.seasons) and all(
        "moisture" in year.frames[name] for name in year.seasons)


def ready(year, layer: str) -> bool:
    """Whether this world can show the layer without inventing a field."""
    if layer == "humidity":
        return has_moisture(year)
    if layer == "snowpack":
        return year.snowpack_mm is not None
    if layer == "cloud_cover":
        return has_moisture(year) or bool(year.rain_mm_day)
    return True


def sea_anomaly(year):
    """The saved circulation anomaly over the sea, or None when it was not saved.

    The seasonal temperature already includes this departure. The reading
    quotes it beside the temperature; it is not added a second time.
    """
    anomaly = (year.diagnostics or {}).get("sst_anomaly")
    if anomaly is None:
        return None
    anomaly = np.asarray(anomaly, dtype=np.float32)
    if anomaly.shape != year.shape:
        return None
    return np.where(year.land, np.nan, anomaly).astype(np.float32)


def overturning_limb(wind_u, wind_v, latitude_deg, land, air_density, weights=None):
    """The upper overturning limb, in Sverdrups, as a latitude profile over the sea.

    Strength is the climate model's own: ``OVERTURNING_SV`` times the
    eastward wind stress of these winds over the sea between 40° and 60°,
    divided by ``OVERTURNING_STRESS_N_M2``. The rise and the sink by
    latitude are the same edges ``Climate._overturning_stream`` uses. This
    is that profile, not a second gyre and not a measured deep current.
    ``weights`` are the seasons' residence times; without them each saved
    season counts equally.
    """
    from .climate import (
        CD, OVERTURNING_RISE_DEG, OVERTURNING_SINK_DEG, OVERTURNING_STRESS_N_M2,
        OVERTURNING_SV,
    )
    from .sphere import smoothstep

    stacked_u = np.stack([np.asarray(values, dtype=np.float64) for values in wind_u])
    stacked_v = np.stack([np.asarray(values, dtype=np.float64) for values in wind_v])
    if weights is None:
        eastward = np.mean(stacked_u, axis=0)
        northward = np.mean(stacked_v, axis=0)
    else:
        season_weights = np.asarray(weights, dtype=np.float64)
        season_weights = season_weights / np.maximum(season_weights.sum(), 1e-12)
        eastward = np.tensordot(season_weights, stacked_u, axes=(0, 0))
        northward = np.tensordot(season_weights, stacked_v, axes=(0, 0))
    speed = np.hypot(eastward, northward)
    tau_east = float(air_density) * CD * speed * eastward
    latitude = np.asarray(latitude_deg, dtype=np.float64)
    sea = ~np.asarray(land, dtype=bool)
    absolute = np.abs(latitude)
    belt = sea & (absolute[:, None] >= 40.0) & (absolute[:, None] <= 60.0)
    height, width = sea.shape
    cosine = np.maximum(np.cos(np.deg2rad(latitude)), 0.02)
    area = np.broadcast_to(
        (cosine * (np.pi / height) * (2.0 * np.pi / width))[:, None], sea.shape)
    if belt.any():
        stress = float(np.average(tau_east[belt], weights=np.asarray(area)[belt]))
    else:
        stress = 0.0
    strength = OVERTURNING_SV * stress / OVERTURNING_STRESS_N_M2
    shape = (smoothstep(0.0, OVERTURNING_RISE_DEG, absolute)
             * smoothstep(OVERTURNING_SINK_DEG[0], OVERTURNING_SINK_DEG[1], absolute))
    profile = np.sign(latitude) * shape * strength
    field = np.broadcast_to(profile.astype(np.float32)[:, None], (height, width)).copy()
    field[~sea] = np.nan
    return field, float(strength)


def _empty(year):
    return np.full(year.shape, np.nan, dtype=np.float32)


def scalar(year, layer: str, phase: float) -> np.ndarray:
    """One step of one of these layers, from grids already on ``year``."""
    from .weather_year import blended_field

    if layer == "humidity":
        if not has_moisture(year):
            return _empty(year)
        from .satellite_clouds import _humidity
        moisture = blended_field(year, "moisture", phase)
        temperature = blended_field(year, "temperature", phase)
        return np.asarray(_humidity(moisture, temperature) * 100.0, dtype=np.float32)
    if layer == "snowpack":
        if year.snowpack_mm is None:
            return _empty(year)
        return np.where(year.land, year.snowpack_mm, np.nan).astype(np.float32)
    if layer == "sea_temperature":
        temperature = blended_field(year, "temperature", phase)
        return np.where(year.land, np.nan, temperature).astype(np.float32)
    if layer == "cloud_cover":
        if has_moisture(year):
            from .satellite_clouds import layer_cover
            humidity = scalar(year, "humidity", phase) / 100.0
            return np.asarray(layer_cover(humidity) * 100.0, dtype=np.float32)
        if not year.rain_mm_day:
            return _empty(year)
        from .satellite_clouds import raining_cover
        rain = np.maximum(blended_field(year, "precip_raw", phase), 0.0) * float(year.rain_mm_day)
        return np.asarray(raining_cover(rain) * 100.0, dtype=np.float32)
    if layer == "overturning":
        if year.overturning_limb is None:
            return _empty(year)
        return year.overturning_limb
    raise ValueError(f"Unknown loop layer {layer!r}")
