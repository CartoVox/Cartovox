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

import importlib.util
import sys

#: The simulation stages above, in build order. A test holds this list to the
#: modules that exist, so the docstring cannot drift from the package.
STAGES = ("sphere", "tectonics", "climate", "glaciation", "hydrology", "tides",
          "biomes", "surface", "resources", "civilization", "fantasy", "names",
          "lore")


class _ScriptFaces:
    """Loads ``world.glyph_fallback`` with Matplotlib's font manager, whichever
    module asks for that first: some forty draw with it, and a name in any
    script must come out of all of them as letters, not as empty boxes."""

    NAME = "matplotlib.font_manager"

    def find_spec(self, name, path=None, target=None):
        if name != self.NAME or self not in sys.meta_path:
            return None
        sys.meta_path.remove(self)
        spec = importlib.util.find_spec(name)
        if spec is not None and spec.loader is not None:
            load = spec.loader.exec_module

            def load_with_scripts(module):
                load(module)
                self.install(module)

            spec.loader.exec_module = load_with_scripts
        return spec

    @staticmethod
    def install(module) -> None:
        from .glyph_fallback import install_matplotlib
        install_matplotlib(module)


if _ScriptFaces.NAME in sys.modules:
    _ScriptFaces.install(sys.modules[_ScriptFaces.NAME])
else:
    sys.meta_path.insert(0, _ScriptFaces())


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
