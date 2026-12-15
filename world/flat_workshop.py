"""Seed previews from the same terrain stage and grid as the finished flat world."""
import base64
import dataclasses
import io

#: The sheet's settings, as the config names them.
SHEET_FIELDS = ("flat_outline", "flat_width_km", "flat_height_km", "flat_edge", "flat_sun",
                "flat_sun_height_km", "flat_sun_reach", "flat_season_swing",
                "flat_wind_turn_deg", "flat_spin_gradient", "target_land_fraction",
                "craton_warp", "max_orogeny_m", "stellar_irradiance_wm2", "atmospheric_greenhouse_c",
                "year_length_days", "global_mean_precip_mm", "civilisation", "realm_source", "generated_lore", "generated_languages")


def _png(image):
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _coast_edges(grid, land):
    import numpy as np

    edges = 0
    for axis, wraps in ((0, grid.wraps_y), (1, grid.wraps)):
        neighbour = np.roll(land, 1, axis=axis)
        connected = grid.inside & np.roll(grid.inside, 1, axis=axis)
        if not wraps:
            connected.swapaxes(0, axis)[0] = False
        edges += np.count_nonzero((land != neighbour) & connected)
    return edges


def _coast_km(grid, land):
    """The coast's length, km: whole cell sides on a sheet; on a doughnut
    each side measured on the ground, a north-south step's side as long as
    its row's east-west cell and an east-west step's as long as a cell
    is tall (world/planar_grid.py ``TorusGrid``)."""
    import numpy as np

    if grid.torus is None:
        return _coast_edges(grid, land) * grid.cell_km
    across = land != np.roll(land, 1, axis=0)
    along = land != np.roll(land, 1, axis=1)
    side = 0.5 * (grid.dlon_km + np.roll(grid.dlon_km, 1, axis=0))
    return float((across * side).sum() + along.sum() * grid.dy_km)


def candidate_config(request):
    """Use the same normalised settings and seed for the card and its native ground."""
    from .composition import compose
    from .generation_quality import enforce_studio_quality

    cfg = compose(None, None, request["overrides"], preset=request["preset"])["config"]
    cfg, _ = enforce_studio_quality(dataclasses.replace(cfg, seed=request["seed"]), tier=request["tier"])
    return cfg


def prepare_ground(cfg, *, marks=()):
    """Resolve a selected card on a private copy, including the full ring floor.

    Inputs are already resolved by the studio. Never accept a client-supplied
    file path here or write into the author's source folder.
    """
    import tempfile
    from .flat_world import prepare_ground as prepare
    from .planar_grid import planar_grid_for

    if cfg.terrain_heightmap_path:
        from .terrain_import import _resolve_source
        cfg = dataclasses.replace(cfg, terrain_heightmap_path=_resolve_source(cfg))
    with tempfile.TemporaryDirectory(prefix="cartovox-workshop-") as folder:
        native = dataclasses.replace(cfg, out_dir=folder)
        return prepare(native, planar_grid_for(native), marks=marks)


def candidate(request):
    import numpy as np
    from PIL import Image
    from .flat_tectonics import build, globe_terrain
    from .flat_world import live_picture
    from .planar_grid import planar_grid_for

    cfg = candidate_config(request)
    grid = planar_grid_for(cfg)
    if grid.edge == "ring" and cfg.ring_globe:
        elevation, _, _ = globe_terrain(grid, cfg)
        land = (elevation > 0) & grid.inside
    else:
        terrain = build(grid, cfg, np.random.default_rng(cfg.seed))
        elevation, land = terrain.elevation, terrain.land
    relief = live_picture(grid, "relief", {"land": land, "elevation": elevation})
    # The workshop reuses this image in its zoomable candidate viewer.
    relief.thumbnail((2048, 2048))
    share = (float((land * grid.cell_area_km2).sum() / grid.total_area_km2) if grid.torus is not None
             else float(land[grid.inside].mean()))
    row = {"seed": cfg.seed, "land_fraction": share,
           "coast_km": round(_coast_km(grid, land)),
           "peak_m": round(float(elevation[grid.inside].max())), "image": _png(relief)}
    if grid.edge == "ring":
        from .ringworld import land_summary, portrait
        row["portrait"] = _png(portrait(relief, cfg))
        if not cfg.ring_globe:
            row["land"] = land_summary(grid, land, cfg)
    elif grid.edge == "torus":
        from .torus_world import portrait, properties
        row["portrait"] = _png(portrait(relief, cfg))
        facts = properties(cfg)
        row["torus"] = {name: facts[name] for name in (
            "spin_hours", "gravity", "sunlight_wm2", "inner_shadow_hours", "aspect", "mass_earths",
            "bead_unstable", "tube")}
    else:
        # Leave the corners of an ellipse transparent in the land/water plate.
        pixels = np.empty((*land.shape, 4), dtype=np.uint8)
        pixels[:, :, :3] = np.where(land[:, :, None], (195, 180, 134), (43, 86, 112))
        pixels[:, :, 3] = grid.inside * 255
        outline = Image.fromarray(pixels)
        outline.thumbnail((2048, 2048), Image.Resampling.NEAREST)
        row["outline"] = _png(outline)
    return row
