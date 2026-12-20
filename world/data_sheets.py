"""First-view data sheets. The export and Studio paths share the drawing recipes."""
from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace

import numpy as np

from .manifest import read_shared_json
from .publication_reuse import PublicationReuse
from .publication import _safe_path


def recipes(data_map, grid, o, land, elev, tec, clim, hyd, glacial, biome_id, aridity, resumed=False):
    from . import render
    # The plate sheet counts the plates and reads these fields of them.
    data_map('tectonics map', ['04_tectonics.png'],
             lambda: [len(tec.plates), tec.btype, tec.plate_id, tec.vel_e, tec.vel_n,
                      getattr(tec, 'primary_ridge_anchors', [])],
             lambda: ('render_plates', (SimpleNamespace(
                 plates=[None] * len(tec.plates), btype=tec.btype, plate_id=tec.plate_id,
                 vel_e=tec.vel_e, vel_n=tec.vel_n,
                 primary_ridge_anchors=list(getattr(tec, 'primary_ridge_anchors', []))),
                 land, f"{o}/04_tectonics.png"), {}), beside=True)
    data_map('biome key', ['05_biome_key.png'], lambda: [biome_id],
             lambda: render.render_biome_legend(grid, land, biome_id, f"{o}/05_biome_key.png"))
    data_map('temperature map', ['06_temperature_annual.png'], lambda: [clim.temp_annual],
             lambda: ('render_scalar', (
                 land, clim.temp_annual, f"{o}/06_temperature_annual.png",
                 "Mean annual surface temperature", "RdYlBu_r", "°C"),
                 {'vmin': -40, 'vmax': 40}), beside=True)
    data_map('precipitation maps', [render.PRECIPITATION_BANDS_FILENAME,
                                    render.PRECIPITATION_LEGACY_FILENAME],
             lambda: [clim.precip_annual],
             lambda: ('render_precipitation_products', (land, clim.precip_annual, o), {}),
             beside=True)
    data_map('seasonal range map', ['08_seasonal_range.png'],
             lambda: [clim.temp_warmest, clim.temp_coldest],
             lambda: ('render_scalar', (
                 land, clim.temp_warmest - clim.temp_coldest, f"{o}/08_seasonal_range.png",
                 "Seasonal temperature range (continentality)", "magma",
                 "°C between coldest and warmest season"),
                 {'vmin': 0, 'vmax': 55}), beside=True)
    data_map('aridity map', ['09_aridity.png'], lambda: [aridity],
             lambda: ('render_scalar', (
                 land, aridity, f"{o}/09_aridity.png",
                 "Aridity index (precipitation / Koeppen threshold; <1 is dry)",
                 "BrBG", "index"),
                 {'vmin': 0, 'vmax': 2, 'mask_ocean': True}), beside=True)
    data_map('drainage map', ['10_drainage.png'], lambda: [hyd.drainage_km2],
             lambda: ('render_scalar', (
                 land, hyd.drainage_km2, f"{o}/10_drainage.png",
                 "Drainage area (log scale)", "Blues", "log10 km²"),
                 {'mask_ocean': True, 'log': True, 'vmin': 2, 'vmax': 7}), beside=True)
    # Only the fields the sheet reads go to the worker, not the climate.
    # The currents and winds sheets are maps: their land is lit by `elev`.
    data_map('ocean currents map', ['11_ocean_currents.png'],
             lambda: [clim.current_u, clim.current_v, clim.sst_anomaly, elev],
             lambda: ('render_currents', (land, SimpleNamespace(
                 current_u=clim.current_u, current_v=clim.current_v,
                 sst_anomaly=clim.sst_anomaly), f"{o}/11_ocean_currents.png"),
                 {'elev': elev}),
             beside=True)
    def seasons_of(key):
        # The panel reads each season's declination and one field of it.
        return SimpleNamespace(seasons={
            name: {"declination_deg": season["declination_deg"], key: season[key]}
            for name, season in clim.seasons.items()})
    data_map('seasonal temperature map', ['13_seasonal_temperature.png'],
             lambda: [(name, season["declination_deg"], season["temperature"]) for name, season in clim.seasons.items()],
             lambda: ('render_season_panel', (
                 land, seasons_of("temperature"), f"{o}/13_seasonal_temperature.png",
                 "temperature", "Seasonal surface temperature", "RdYlBu_r", "°C", -50, 40), {}),
             beside=True)
    data_map('seasonal precipitation map', ['14_seasonal_precipitation.png'],
             lambda: [(name, season["declination_deg"], season["precip_mm"]) for name, season in clim.seasons.items()],
             lambda: ('render_season_panel', (
                 land, seasons_of("precip_mm"), f"{o}/14_seasonal_precipitation.png",
                 "precip_mm", "Seasonal precipitation", "YlGnBu", "mm / year rate", 0, 4000), {}),
             beside=True)
    for i, (name, data) in enumerate(clim.seasons.items() if not resumed else (), 1):
        path = f"15_winds_{i}_{name}.png"
        # The season's rain is stippled where it is heavy.
        wind_fields = ("pressure", "wind_u", "wind_v", "precip_mm")
        data_map(f'winds map {name}', [path],
                 lambda data=data: [data.get(key) for key in wind_fields] + [elev],
                 lambda name=name, data=data, path=path: ('render_winds', (
                     land, name, {key: data.get(key) for key in wind_fields}, f"{o}/{path}"),
                     {'elev': elev}),
                 beside=True)

    def tidal_map():
        tidal_values = hyd.tides.coastal_range_m[
            hyd.tides.coastal_range_m > 0]
        tidal_vmax = max(4.0, float(np.percentile(
            tidal_values, 99))) if tidal_values.size else 4.0
        return ('render_scalar', (
            land, hyd.tides.coastal_range_m, f"{o}/16_tidal_range.png",
            "Typical coastal tidal range", "viridis", "metres, low to high tide"),
            {'vmin': 0, 'vmax': tidal_vmax})
    data_map('tidal range map', ['16_tidal_range.png'], lambda: [hyd.tides.coastal_range_m],
             tidal_map, beside=True)
    data_map('glacial legacy map', ['18_glacial_legacy.png'], lambda: [glacial.intensity],
             lambda: ('render_scalar', (
                 land, glacial.intensity, f"{o}/18_glacial_legacy.png",
                 "Cold-phase glacial legacy", "Blues",
                 "maximum reconstructed ice influence (0 to 1)"),
                 {'vmin': 0, 'vmax': 1, 'mask_ocean': True}), beside=True)


_SEASONS = ('midwinter', 'spring', 'midsummer', 'autumn')
# Only these literal names can ever be written, regardless of an imported
# world's summary, the URL, or the contents of a reuse record.
FILES = frozenset((
    '01_relief.png', '02_biomes.png', '03_globes.png', '04_tectonics.png',
    '05_biome_key.png', '06_temperature_annual.png', '07_precipitation_bands_v1.png',
    '07_precipitation_annual.png', '08_seasonal_range.png', '09_aridity.png',
    '10_drainage.png', '11_ocean_currents.png', '12_civilisation.png',
    '13_seasonal_temperature.png', '14_seasonal_precipitation.png',
    *(f'15_winds_{i}_{s}.png' for i, s in enumerate(_SEASONS, 1)),
    '16_tidal_range.png', '17_soils.png', '18_glacial_legacy.png',
    '19_resources.png', '20_landmarks_routes.png',
))
CLEAN = frozenset(('01_relief.png', '02_biomes.png', '17_soils.png', '19_resources.png'))
_OUTPUTS = FILES | {'projection_sources/' + f for f in CLEAN}
# Matplotlib is process-global. Also single-flight the record read/merge/write.
_draw_lock = threading.Lock()


def managed(relative):
    return relative.replace(os.sep, '/') in _OUTPUTS


def _ridge_markers(tec):
    # render_plates reads just xyz. The simulation holds NumPy vectors,
    # which the summary writer would otherwise turn into display strings.
    return [{'xyz': list(map(float, anchor['xyz']))}
            for anchor in getattr(tec, 'primary_ridge_anchors', [])]


def plan(ctx, sim, names):
    """Compute keys without drawing. Retire stale legacy sheets at the commit
    boundary so even a consumer which checks existence can't read old pixels.
    """
    from . import stage_checkpoint
    from .publication_reuse import ground_inputs
    reuse = PublicationReuse(ctx.out_dir, name='data-maps')
    ground = ground_inputs(ctx, sim)
    ground_key = reuse.key(ground)
    previous = (ctx.previous_summary or {}).get('data_sheets') or {}
    keys = {}
    # The same simulation can be resumed without its seasonal arrays.
    if sim.resumed:
        keys.update({name: key for name, key in previous.get('keys', {}).items() if name in FILES})
    else:
        options = {k: v for k, v in ground.items() if k != 'ground'}

        def record(product, files, inputs, draw, beside=False):
            try:
                key = reuse.key({'map': product, 'render': options, 'land': sim.land, 'inputs': inputs()})
            except (TypeError, ValueError):
                # A new renderer input that cannot be fingerprinted must
                # force a miss, never fail the build or reuse stale pixels.
                import uuid
                key = uuid.uuid4().hex
            keys.update(dict.fromkeys(files, key))

        recipes(record, ctx.grid, ctx.out_dir, sim.land, sim.elev, sim.tec, sim.clim, sim.hyd,
                sim.glacial, sim.biome_id, sim.aridity)
    for name in FILES:
        keys.setdefault(name, ground_key)
    from .sheet_style import SUITABILITY_STOPS
    people = reuse.key(dict(
        ground=ground_key, names=names, palette=SUITABILITY_STOPS,
        civ={key: getattr(sim.civ, key, None) for key in ('suitability', 'towns', 'secondary', 'cradles')},
        settlement={key: getattr(sim.settle, key, None) for key in stage_checkpoint.READ['Settlements']}))
    keys['12_civilisation.png'] = people
    keys['20_landmarks_routes.png'] = reuse.key((
        people, {key: getattr(sim.fant, key, None) for key in stage_checkpoint.READ['Fantasy']}))
    keys['01_relief.png'] = keys['03_globes.png'] = reuse.key((ground_key, names.get('lake_sites')))
    for name in sorted(FILES):
        if not reuse.can_keep(name, keys[name], outputs(name)):
            for filename in outputs(name):
                _safe_path(reuse.root, filename).unlink(missing_ok=True)
    reuse.save()
    if sim.resumed and previous:
        return dict(previous, keys=keys)
    plates = getattr(sim.tec, 'plates', None)
    return dict(keys=keys, plates=len(plates) if plates is not None else ctx.cfg.n_plates,
                anchors=_ridge_markers(sim.tec),
                weights=list(map(float, sim.clim.season_weights)) if not sim.resumed and
                getattr(sim.clim, 'season_weights', None) is not None else None,
                declination={s: frame['declination_deg'] for s, frame in sim.clim.seasons.items()}
                if not sim.resumed else {})


def outputs(name):
    return [name, 'projection_sources/' + name] if name in CLEAN else [name]


@lru_cache(maxsize=32)
def _info(path, stamp):
    data = (read_shared_json(path, {}) or {}).get('data_sheets')
    return data if isinstance(data, dict) and isinstance(data.get('keys'), dict) else {}


def info(world_dir):
    path = os.path.join(world_dir, 'world_summary.json')
    try:
        st = os.stat(path)
    except OSError:
        return {}
    return _info(path, (st.st_ino, st.st_mtime_ns, st.st_size))


def available(world_dir, name):
    return name in FILES and name in info(world_dir).get('keys', {})


def ensure(world_dir, name):
    """A raw file, projection, preview or export has actually asked for a sheet."""
    if not managed(name):
        return
    name = os.path.basename(name)
    if not available(world_dir, name):
        return
    if name == '03_globes.png':
        ensure(world_dir, '01_relief.png')
    with _draw_lock:
        metadata = info(world_dir)
        key = metadata.get('keys', {}).get(name)
        if not key:
            return
        reuse = PublicationReuse(world_dir, name='data-maps')
        if reuse.can_keep(name, key, outputs(name)):
            return
        reuse.next.update(reuse.old)
        cache = _safe_path(reuse.root, '.render-cache')
        cache.mkdir(exist_ok=True)
        with TemporaryDirectory(prefix='.sheet-', dir=cache) as scratch:
            os.mkdir(os.path.join(scratch, 'projection_sources'))
            _draw(world_dir, name, metadata, scratch)
            for filename in outputs(name):
                path = _safe_path(reuse.root, filename)
                path.parent.mkdir(exist_ok=True)
                from .windows_safe import replace_file
                replace_file(os.path.join(scratch, filename), str(path))
        reuse.record(name, key, outputs(name))
        reuse.save()


class _Fields:
    """Read only fields asked for by the selected recipe, once per drawing."""
    def __init__(self, saved, **keys):
        self.saved = saved
        self.keys = keys

    def __getattr__(self, name):
        key = self.keys.get(name, name)
        value = self.saved[key]
        setattr(self, name, value)
        return value


def _draw(root, name, meta, folder):
    from . import render
    from .grid_for import grid_for
    from .upsample import load_saved_config
    if name == '03_globes.png':
        from PIL import Image
        cfg, config = load_saved_config(root)
        grid = grid_for(config, cfg.width, cfg.height, cfg.radius_km)
        with Image.open(os.path.join(root, 'projection_sources', '01_relief.png')) as relief:
            render.render_globes(grid, relief, os.path.join(folder, name))
        return
    if name in CLEAN or name in ('12_civilisation.png', '20_landmarks_routes.png'):
        _illustration(root, name, folder)
        return
    with np.load(os.path.join(root, 'world_data.npz'), allow_pickle=False) as saved:
        cfg, config = load_saved_config(root)
        land = saved['land'].astype(bool)
        grid = grid_for(config, land.shape[1], land.shape[0], cfg.radius_km)
        tec = _Fields(saved, btype='boundary_type', vel_e='plate_velocity_east',
                      vel_n='plate_velocity_north')
        tec.plates = range(max(1, min(65536, int(meta['plates']))))
        tec.primary_ridge_anchors = meta['anchors']
        clim = _Fields(saved)
        clim.seasons = {}
        if name.startswith(('13_', '14_', '15_')):
            from .grid_sampling import linear_grid

            def frame(key):
                return linear_grid(saved[key], land.shape)

            declination = meta['declination']
            for i, season in enumerate(_SEASONS):
                angle = declination.get(season, (-1, 0, 1, 0)[i] * cfg.axial_tilt_deg)
                clim.seasons[season] = dict(declination_deg=angle)
                if name.startswith('13_'):
                    clim.seasons[season]['temperature'] = frame(f'season_{season}_temperature')
                if name.startswith(f'15_winds_{i+1}_'):
                    for field in ('wind_u', 'wind_v', 'pressure'):
                        clim.seasons[season][field] = frame(f'season_{season}_{field}')
            if not name.startswith('13_'):
                from .seasonal_rainfall import precip_rates
                raw = np.stack([frame(f'season_{s}_precip_raw') for s in _SEASONS])
                for season, rate in zip(_SEASONS, precip_rates(raw, saved['precip_annual'], meta.get('weights'))):
                    clim.seasons[season]['precip_mm'] = rate

        def selected(product, files, inputs, draw, beside=False):
            if name not in files:
                return
            if beside:
                method, args, kwargs = draw()
                getattr(render, method)(grid, *args, **kwargs)
            else:
                draw()

        hyd = _Fields(saved)
        hyd.tides = _Fields(saved, coastal_range_m='coastal_tidal_range_m')
        recipes(selected, grid, folder, land,
                saved['elevation'] if name.startswith(('11_', '15_')) else None,
                tec, clim, hyd, _Fields(saved, intensity='glacial_intensity'),
                saved['biome_id'] if name.startswith('05_') else None,
                saved['aridity'] if name.startswith('09_') else None)


def _illustration(root, name, folder):
    from . import render
    from .deferred_atlas import _saved_atlas_inputs
    from .upsample import scaled_frozen_sea, scaled_ice_thickness, scaled_ground_surface
    from .canals import saved_canals
    from .dams import saved_dams, saved_reservoir_mask
    data = _saved_atlas_inputs(root)
    grid, cfg, hyd = data['grid'], data['cfg'], data['hydrology']
    elev, land, names = data['elevation'], data['land'], data['names']
    path = os.path.join(folder, name)
    with np.load(os.path.join(root, 'world_data.npz'), allow_pickle=False) as saved:
        hyd.lake_depth = hyd.lake_depth_m
        if name in ('01_relief.png', '02_biomes.png'):
            kwargs = dict(ice_thickness=scaled_ice_thickness(root), sea_ice=scaled_frozen_sea(root, land=land),
                          ground_surface=scaled_ground_surface(root))
            if name == '01_relief.png':
                image = render.render_relief(grid, cfg, elev, land, hyd, path, names=names,
                                             biome_id=data['biome_id'], canopy=data['canopy'],
                                             title='Physical relief, rivers and lakes', **kwargs)
            else:
                image = render.render_biomes(grid, cfg, elev, land, hyd, data['biome_id'], data['canopy'],
                                             path, title='Biomes and vegetation', **kwargs)
        elif name == '17_soils.png':
            surface = _Fields(saved, rockiness='soil_rockiness')
            image = render.render_soils(grid, cfg, elev, land, hyd, surface, path,
                                        title='Surface geology and soils')
        elif name == '19_resources.png':
            resources = _Fields(saved, primary_id='resource_primary_id', prospectivity='resource_prospectivity')
            image = render.render_resources(grid, cfg, elev, land, hyd, resources, path,
                                            title='Geological resource prospectivity')
        else:
            civ, settle = data['civilization'], data['settlement']
            civ.suitability = saved['suitability']
            settle.canal_points = [item['points'] for item in saved_canals(root)]
            settle.dam_points = [item['points'] for item in saved_dams(root)]
            mask = saved_reservoir_mask(root, land.shape)
            settle.reservoir_masks = [] if mask is None else [mask]
            if name == '12_civilisation.png':
                render.render_civilization(grid, land, civ, hyd, path, cfg=cfg, elev=elev,
                                           settlement=settle, names=names)
            else:
                render.render_landmarks_routes(grid, elev, land, civ, hyd, path, names=names,
                                               settlement=settle, fantasy=data['fantasy'], cfg=cfg)
            return
        clean = os.path.join(folder, 'projection_sources', name)
        if not os.path.isfile(clean):
            image.save(clean)


def retire_plates(world_dir):
    """Keep earlier drawings out of the new catalogue, including legacy PNGs."""
    from .windows_safe import replace_file
    root = Path(world_dir)
    folder = _safe_path(root, 'plates')
    retired = _safe_path(root, 'plates/retired')
    sheets = list(folder.iterdir()) if folder.is_dir() else []
    for path in [*sheets, root / '16_atlas_world.png']:
        if path.suffix.lower() in {'.webp', '.png'} and path.is_file() and not path.is_symlink():
            retired.mkdir(parents=True, exist_ok=True)
            replace_file(path, retired / path.name)
