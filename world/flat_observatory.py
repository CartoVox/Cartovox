"""The observatory over a sheet, using the same moving lights as its climate."""
import base64
import io
import math
from pathlib import Path

import numpy as np
from PIL import Image

from . import flat_almanac


def view(world_dir, *, day, hour, lat, lon, layer):
    from .flat_world import VOID_RGB
    from .sky_constellations import read as read_figures
    from .sky_observatory import VERSION, StaleSky, _star_chart, load, named_setup, number, revision

    stamp = revision(world_dir)
    sky = flat_almanac._setup(world_dir)
    year, hours = sky["year_days"], sky["day_hours"]
    day = number(day, 0, year - 1e-9, "day")
    hour = number(hour, 0, hours, "local hour")
    lat = number(lat, -90, 90, "frame latitude")
    lon = number(lon, -180, 180, "frame longitude")
    if layer not in {"daylight", "stars"}:
        raise ValueError("Choose daylight or the night sky on a flat world")
    grid = sky["grid"]
    x, y = grid.frame_point(lat, lon)
    local_noon = math.atan2(y, x)
    turn = local_noon + math.tau * (hour / hours - .5)
    phase = math.tau * day / year
    suns = []
    for sun in flat_almanac.suns(sky, phase) if sky["model"] not in ("central", "torus") else ():
        angle = turn + sun["offset"]
        sx, sy = sun["radius"] * math.cos(angle), sun["radius"] * math.sin(angle)
        east = grid._nearest(sx - x, grid.width_km)
        north = grid._nearest(sy - y, grid.height_km)
        distance = math.hypot(east, north)
        suns.append(dict(altitude_deg=round(math.degrees(math.atan2(sky["height_km"], distance)), 2),
                         azimuth=round(math.atan2(east, north), 6), visible=distance < sky["reach_km"]))
    # The night overlay uses the north edge's local clock. Convert the
    # observer's noon to that reference before lighting the whole map.
    north_hour = hour + (local_noon - math.pi / 2) * hours / math.tau
    if sky["model"] == "central":
        from .ringworld import clock_offset, lit_at
        north_hour = hour - clock_offset(sky["cfg"], x / grid.width_km) * hours
        suns = [dict(altitude_deg=round(math.degrees(math.atan2(grid.width_km / math.tau, abs(y))), 2),
                     azimuth=math.pi if y > 0 else 0.,
                     visible=bool(lit_at(0, hour / hours, sky["cfg"].ring_daylight)))]
    if sky["model"] == "torus":
        from .torus_world import lit_cells, local_sun
        # lit_cells takes the west edge's clock. Noon is half a spin
        # later than midnight at the observer's own longitude.
        west_hour = hour + hours * x / grid.width_km
        suns = [local_sun(grid, sky["cfg"], y, phase, hour)]
        light = (lit_cells(grid, sky["cfg"], 0, west_hour, phase=phase) > 0).astype(float)
    else:
        light = flat_almanac.light_at(sky, 12 * day / year - .5, north_hour)
    with Image.open(Path(world_dir) / "maps" / "relief.png") as source:
        ground = np.asarray(source.convert("RGB").resize((grid.w, grid.h), Image.Resampling.BOX))
    rgb = np.asarray(ground * (.22 + .78 * light[..., None]), dtype=np.uint8)
    rgb[~grid.inside] = VOID_RGB
    output = io.BytesIO()
    Image.fromarray(rgb).save(output, format="PNG")
    setup = load(world_dir)
    # Parallel verticals give the whole sheet one horizon. The authored
    # catalogue is a fixed backdrop, with its north pole at the zenith.
    points, figures, catalogue, _ = _star_chart(sky["cfg"], named_setup(world_dir, sky["cfg"], setup),
                                                0., 90., 0., edits=read_figures(world_dir))
    r, c = grid.cell_at(x, y)
    if revision(world_dir) != stamp:
        raise StaleSky("Sky inputs changed while reading; reopen the explorer")
    return dict(schema_version=VERSION, revision=stamp, setup=setup, day=day, hour=hour,
                year_days=year, day_length_hours=hours, image="data:image/png;base64," +
                base64.b64encode(output.getvalue()).decode(), stars=points, constellations=figures,
                catalogue=catalogue, moons=[], planets=[], eclipse_tracks=[], screen={"warnings": []},
                flat_sheet=dict(width_km=grid.width_km, height_km=grid.height_km,
                                inside=bool(grid.inside[r, c]), suns=suns),
                local_sun_altitude_deg=suns[0]["altitude_deg"], local_sun_azimuth=suns[0]["azimuth"],
                still_sun=sky["model"] == "fixed", local_daylight_hours=flat_almanac.sun_day(sky, x, y, phase)["daylight_hours"],
                limits=("The opposite side of the doughnut can hide the sun even when it is above the horizon."
                        if sky["model"] == "torus" else
                        "A central lamp lights the inner belt. The lighting cycle is independent of spin."
                        if sky["model"] == "central" else
                        "Sunlight follows the saved paths and reach above the sheet. The star catalogue "
                        "forms a fixed backdrop with the same horizon across the whole world."))
