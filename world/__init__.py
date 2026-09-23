"""CartoVox's world model: the simulation and everything written from it.

A world is built in stages, each its own module, in this order. `generate.py`
drives them for a new world and `world/override.py` for a re-simulation.
Importing any module of the package runs this file first, so it imports
none of them: loading one module never loads the rest.

    sphere        the grid: cells, areas and distances on the world's radius
    tectonics     plates, cratons, coasts and relief
    climate       orbit, circulation, temperature, rainfall, ocean currents
    glaciation    ice caps and the cold-phase reconstruction
    hydrology     drainage, rivers and lakes
    tides         equilibrium tides on the coasts
    biomes        the biome and Köppen classification
    surface       bedrock and soils
    resources     geological resources
    civilization  hearths, settlements, realms and routes
    fantasy       places of power, when the world has them
    names         tongues and the names they make
    lore          the written world: realms, cultures, events

`config.PlanetConfig` holds every setting and `config.CONFIG_SCHEMA_VERSION`
the shape of a saved one; `manifest` and `storage` own what is written to
disk, `manager` the library, and `jobs` the background work.
"""

# No `from __future__ import annotations` here: it would bind the name
# `annotations` on the package and shadow `world.annotations`, the module.

#: The simulation stages above, in build order. A test holds this list to the
#: modules that exist, so the docstring cannot drift from the package.
STAGES = ("sphere", "tectonics", "climate", "glaciation", "hydrology", "tides",
          "biomes", "surface", "resources", "civilization", "fantasy", "names",
          "lore")


def __getattr__(name: str):
    # The version is the app's, read on first use so that importing any
    # world module never reaches outside the package.
    if name == "__version__":
        try:
            from desktop.version import APP_VERSION
        except ImportError:
            return "source checkout"
        return APP_VERSION
    raise AttributeError(f"module 'world' has no attribute {name!r}")
