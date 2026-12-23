"""The saved world's runoff sources, worked out ahead of a local rebuild's last solve.

What the lakes and rivers are fed (``Hydrology._prepare_sources``: the snow
year, the soil's year, the glaciers' melt and the groundwater) is read cell
by cell: no cell reads another. A local rebuild solves all the planet's
lakes and rivers again, but its climate, ice and slopes are the saved ones to
the bit outside the edit's own window, so their sources are the saved world's.

The rebuild waits a second or two for the edit's climate window. While it
does, :class:`SavedSources` draws the saved world's sources, and the last
solve then draws them only where an input differs (:meth:`SavedSources.laid_on`).
The set of cells is found by comparing the inputs bit by bit, never from the
edit's size or place. Whatever cannot be compared, or differs over more than
a crop's share of the planet, is drawn whole: None always means "the solver".
"""

from __future__ import annotations

import dataclasses
from typing import Any, Dict, Optional

import numpy as np

from .local_crop import Crop
from .sphere import Grid

#: The largest world drawn ahead: some forty planes of float64 are held
#: until the last solve, 80 MB at Quick.
MAX_CELLS = 1024 * 1024
#: The season fields the snow and the soil read.
_SEASON_FIELDS = ("precip_mm", "temperature")
_SEASON_NUMBERS = ("declination_deg", "stellar_flux_wm2")
_ICE_FIELDS = ("intensity", "deposition_m", "erosion_m")
_SOIL_FIELDS = ("pet_mm", "aet_mm", "deficit_mm", "surplus_mm", "quick_mm",
                "storage_fraction", "warmest_season", "coldest_season")


def _same(a, b) -> bool:
    return a is b or (a is not None and b is not None and np.array_equal(a, b))


class SavedSources:
    """The sources of ``water``, a Hydrology on the saved ground, not yet settled."""

    def __init__(self, water):
        before = set(vars(water))
        water.flow_directions()
        slope = set(vars(water)) - before
        water._prepare_sources()
        self.water = water
        self.inputs = self._inputs(water)
        self.scale = self._shield_scale(water)
        self.published = [name for name in vars(water)
                          if name not in before and name not in slope and name != "soil_water"]

    @staticmethod
    def refuses(water) -> bool:
        """Sources that are not each cell's own reading of these inputs."""
        climate = water.climate
        return bool(type(water.g) is not Grid or water.land.size > MAX_CELLS
                    or not getattr(climate, "seasons", None)
                    or getattr(climate, "ring_shadow", None) is not None
                    or getattr(water, "author_river_sources", None)
                    or getattr(water, "observations", None) is not None)

    @staticmethod
    def _shield_scale(water):
        from .hydrology import shield_scale
        if getattr(water.tectonics, "craton_field", None) is None:
            return None
        return shield_scale(water.tectonics, water.land)

    @staticmethod
    def _inputs(water) -> Dict[str, np.ndarray]:
        """Every field of the world a source is read from, by name."""
        climate, ice = water.climate, water.glaciation
        fields = {"land": water.land, "slope": water.max_slope,
                  "precip": water.precip, "temp": water.temp}
        if water.sealed is not None:
            fields["sealed"] = water.sealed
        for name in _ICE_FIELDS:
            if getattr(ice, name, None) is not None:
                fields[name] = getattr(ice, name)
        for season in tuple(climate.seasons):
            for name in _SEASON_FIELDS:
                fields[f"{season}.{name}"] = climate.seasons[season][name]
        return {name: np.asarray(values) for name, values in fields.items()}

    def _changed(self, water, inputs) -> Optional[np.ndarray]:
        """The cells an input of ``water`` differs on, or None when the two
        worlds cannot be compared cell by cell."""
        mine = self.water
        names = tuple(mine.climate.seasons)
        if (self.refuses(water) or water.g is not mine.g or water.cfg is not mine.cfg
                or water.tectonics is not mine.tectonics
                or getattr(water, "sealed_runoff_schema", None)
                != getattr(mine, "sealed_runoff_schema", None)
                or tuple(water.climate.seasons) != names or set(inputs) != set(self.inputs)
                or not _same(water.climate.season_weights, mine.climate.season_weights)
                or getattr(water.climate, "orbital_state", None)
                is not getattr(mine.climate, "orbital_state", None)
                or self._shield_scale(water) != self.scale):
            return None
        for season in names:
            for name in _SEASON_NUMBERS:
                if (water.climate.seasons[season].get(name)
                        != mine.climate.seasons[season].get(name)):
                    return None
        changed = np.zeros(water.land.shape, dtype=bool)
        for name, values in inputs.items():
            kept = self.inputs[name]
            if values.shape != changed.shape or kept.shape != changed.shape:
                return None
            changed |= values != kept
        return changed

    def laid_on(self, water):
        """The sources of ``water`` (its slopes measured), published on it as
        ``Hydrology._seasonal_runoff`` publishes them: the saved world's, and
        its own on the cells where an input differs. Returns what that method
        returns, or None when they must be drawn whole."""
        changed = self._changed(water, self._inputs(water))
        if changed is None:
            return None
        mine = self.water
        if not changed.any():
            crop = cut = None
        else:
            crop = Crop.around(water.g, changed, halo=1)
            if crop is None:
                return None
            cut = self._on_crop(crop, water)
        soil = self._soil(crop, cut, water.land)
        if soil is None:
            return None
        shape = water.land.shape
        laid = {}
        for name in self.published:
            value = getattr(mine, name)
            if isinstance(value, np.ndarray) and value.shape[-2:] == shape:
                value = value.copy()
                if crop is not None:
                    rows = slice(crop.row0, crop.row1)
                    value[..., rows, crop.cols] = getattr(cut, name)
            laid[name] = value
        for name, value in laid.items():
            setattr(water, name, value)
        water.soil_water = soil
        return water.runoff_seasonal_mm, water.discharge_season_names, water.discharge_season_weights

    def _on_crop(self, crop, water):
        from .hydrology import Hydrology
        cut = Hydrology(
            crop.grid, water.cfg, crop.cut(water.elev), crop.cut(water.land),
            crop.cut(water.precip), crop.cut(water.temp), climate=crop.view(water.climate),
            glaciation=crop.view(water.glaciation), tectonics=crop.view(water.tectonics),
            sealed=None if water.sealed is None else crop.cut(water.sealed))
        cut.max_slope = crop.cut(water.max_slope)
        if getattr(water, "sealed_runoff_schema", None) is not None:
            # Whether any of the world is built over, not only the crop.
            cut.sealed_runoff_schema = water.sealed_runoff_schema
        if self.scale is not None:
            cut.shield_scale = self.scale
        cut._prepare_sources()
        return cut

    def _soil(self, crop, cut, land) -> Optional[Any]:
        """The soil's year on ``land``'s cells (world/soil_water.SoilWater)."""
        mine = self.water.soil_water
        if crop is None:
            return dataclasses.replace(
                mine, land=np.asarray(land, dtype=bool),
                **{name: getattr(mine, name).copy() for name in _SOIL_FIELDS})
        own = cut.soil_water
        years = max(mine.years, own.years)
        if own.years < mine.years:
            # The saved year's length is its slowest cell's: is that cell
            # still in the world? Only the crop's cells are not kept.
            if self._on_crop(crop, self.water).soil_water.years == mine.years:
                return None
        land = np.asarray(land, dtype=bool)
        where = np.cumsum(land.ravel()) - 1
        kept = land & np.asarray(mine.land, dtype=bool)
        block = np.zeros(land.shape, dtype=bool)
        block[crop.row0:crop.row1, crop.cols] = True
        kept &= ~block
        source = (np.cumsum(np.asarray(mine.land).ravel()) - 1)[kept.ravel()]
        target = where[kept.ravel()]
        fresh = where[crop.flat[np.asarray(own.land, dtype=bool).ravel()]]
        values = {}
        for name in _SOIL_FIELDS:
            old, new = getattr(mine, name), getattr(own, name)
            out = np.empty((*old.shape[:-1], int(land.sum())), dtype=old.dtype)
            out[..., target] = old[..., source]
            out[..., fresh] = new
            values[name] = out
        return dataclasses.replace(mine, land=land, years=years, **values)
