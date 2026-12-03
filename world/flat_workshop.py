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


def candidate(request):
    import numpy as np
    from PIL import Image
    from .composition import compose
    from .flat_tectonics import build
    from .flat_world import live_picture
    from .generation_quality import enforce_studio_quality
    from .planar_grid import planar_grid_for

    cfg = compose(None, None, request["overrides"], preset=request["preset"])["config"]
    cfg, _ = enforce_studio_quality(dataclasses.replace(cfg, seed=request["seed"]), tier=request["tier"])
    grid = planar_grid_for(cfg)
    terrain = build(grid, cfg, np.random.default_rng(cfg.seed))
    land = terrain.land
    relief = live_picture(grid, "relief", {"land": land, "elevation": terrain.elevation})
    # The workshop reuses this image in its zoomable candidate viewer.
    relief.thumbnail((2048, 2048))
    row = {"seed": cfg.seed, "land_fraction": float(land[grid.inside].mean()),
           "coast_km": round(_coast_edges(grid, land) * grid.cell_km),
           "peak_m": round(float(terrain.elevation[grid.inside].max())), "image": _png(relief)}
    if grid.edge == "ring":
        from .ringworld import portrait
        row["portrait"] = _png(portrait(relief, cfg))
    else:
        # Leave the corners of an ellipse transparent in the land/water plate.
        pixels = np.empty((*land.shape, 4), dtype=np.uint8)
        pixels[:, :, :3] = np.where(land[:, :, None], (195, 180, 134), (43, 86, 112))
        pixels[:, :, 3] = grid.inside * 255
        outline = Image.fromarray(pixels)
        outline.thumbnail((2048, 2048), Image.Resampling.NEAREST)
        row["outline"] = _png(outline)
    return row
