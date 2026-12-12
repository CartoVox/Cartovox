"""Confirmed numeric coastlines reach the terrain build independently of heights."""
import base64
import io
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from studio_routes.jobs import _terrain_upload
from world.config import CONFIG
from world.dem_despike import despike
from world import import_workshop as iw
from world.reference_worlds import reviewed_numeric_coast
from world.sea_basins import lakes_are_land
from world.sphere import Grid
from world.terrain_import import import_heightfield, _resize_float


def numeric_bytes(field, extension):
    stream = io.BytesIO()
    if extension == '.npy':
        np.save(stream, field)
        return stream.getvalue()
    text = io.StringIO()
    np.savetxt(text, field, delimiter=',' if extension == '.csv' else ' ')
    header = (f'ncols {field.shape[1]}\nnrows {field.shape[0]}\n'
              'xllcorner 0\nyllcorner 0\ncellsize 1\nNODATA_value -9999\n')
    return ((header if extension == '.asc' else '') + text.getvalue()).encode()


def mask_from_url(url):
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(url.split(',')[1]))).convert('L')) >= 128


def nearest(mask, width, height):
    return np.asarray(Image.fromarray(np.asarray(mask, bool)).resize(
        (width, height), Image.Resampling.NEAREST), dtype=bool)


def build_prepared(tmp_path, prepared, width=128, height=64, *, complete=False, fill='ocean'):
    tmp_path.mkdir(parents=True, exist_ok=True)
    source = tmp_path / ('foundation' + prepared['extension'])
    source.write_bytes(prepared['data'])
    cfg = replace(CONFIG, width=width, height=height,
                  terrain_heightmap_path=str(source), out_dir=str(tmp_path / 'world'),
                  terrain_complete_world=complete, terrain_completion_fill=fill,
                  terrain_ground='as_supplied')
    return import_heightfield(cfg, Grid(width, height, cfg.radius_km),
                              reference_elevation=np.full((height, width), 250.) if complete else None)


@pytest.mark.parametrize('extension', ['.npy', '.csv', '.asc'])
@pytest.mark.parametrize('complete', [False, True])
def test_confirmed_numeric_upload_build_and_archived_rebuild_keep_reviewed_coast(tmp_path, extension, complete):
    reference = reviewed_numeric_coast()
    raw = numeric_bytes(reference.fields['elevation'], extension)
    options = dict(kind='elevation-metres', complete_world=complete, coverage_fraction=.4,
                   completion_fill='ocean', ocean_margin=1.)
    review = iw.inspect(raw, 'coast' + extension, **options)
    reviewed = mask_from_url(review['land_mask_data_url'])
    np.testing.assert_array_equal(reviewed, reference.fields['land'])
    uploaded = _terrain_upload({
        'name': 'coast' + extension,
        'data_url': 'data:application/octet-stream;base64,' + base64.b64encode(raw).decode(),
        'interpretation': {**options, 'confirmed': True, 'operations': [], 'outcome': 'as_supplied'},
    }, str(tmp_path))
    prepared = uploaded['preparation']
    assert prepared['extension'] == '.npz'
    with np.load(io.BytesIO(prepared['data'])) as archive:
        placed = archive['authored_land']
        if complete:
            expected, _, _ = iw._place_on_world_canvas(reviewed, .4, categorical=True)
        else:
            expected = reviewed
        np.testing.assert_array_equal(placed, expected)
    imported = build_prepared(tmp_path / 'first', prepared, complete=complete)
    expected = nearest(expected, 128, 64)
    # Water the sea does not reach is a lake on the land (world/sea_basins);
    # the author's own mask is kept as they confirmed it.
    np.testing.assert_array_equal(
        imported.land, lakes_are_land(Grid(128, 64, CONFIG.radius_km), expected))
    np.testing.assert_array_equal(imported.authored_land, expected)
    assert np.all(imported.elevation[expected] > 0)
    assert np.all(imported.elevation[~expected] < 0)
    archived = tmp_path / 'first' / 'world' / imported.local_source
    rebuild = build_prepared(tmp_path / 'rebuild', {
        'extension': '.npz', 'data': archived.read_bytes()}, complete=complete)
    np.testing.assert_array_equal(rebuild.land, imported.land)
    np.testing.assert_array_equal(rebuild.elevation, imported.elevation)


def test_confirmed_cleanup_is_preserved_even_when_numeric_sign_disagrees(tmp_path):
    reference = reviewed_numeric_coast()
    raw = numeric_bytes(reference.fields['elevation'], '.npy')
    operations = [{'op': 'despeckle', 'min_cells': 4}]
    review = iw.inspect(raw, 'coast.npy', operations, kind='elevation-metres')
    reviewed = mask_from_url(review['land_mask_data_url'])
    assert np.any(reference.fields['land'] & ~reviewed)
    prepared = iw.prepare_generation(raw, 'coast.npy', operations, kind='elevation-metres')
    imported = build_prepared(tmp_path, prepared, width=64, height=32)
    np.testing.assert_array_equal(imported.land, reviewed)
    changed = reference.fields['land'] & ~reviewed
    assert np.all(imported.elevation[changed] == -1.)
    filled = reviewed & ~reference.fields['land']
    assert np.all(imported.elevation[filled] == 1.)
    consistent = reviewed & reference.fields['land']
    np.testing.assert_array_equal(imported.elevation[consistent], reference.fields['elevation'][consistent])


def test_combined_main_coastline_and_numeric_height_guide_keep_tiny_water(tmp_path):
    reference = reviewed_numeric_coast()
    stream = io.BytesIO()
    Image.fromarray(np.where(reference.fields['land'], 255, 0).astype(np.uint8)).save(stream, format='PNG')
    guide = {'height': {'data': numeric_bytes(reference.fields['elevation'], '.npy'), 'filename': 'height.npy'}}
    prepared = iw.prepare_generation(stream.getvalue(), 'coast.png', kind='land-water', guides=guide)
    imported = build_prepared(tmp_path, prepared)
    np.testing.assert_array_equal(imported.land, nearest(reference.fields['land'], 128, 64))
    assert prepared['report']['guides']['layers']['height']['filename'] == 'height.npy'


def test_combined_sheets_with_numeric_guide_keep_unknown_gaps_outside_authored_coverage(tmp_path):
    from world.import_mosaic import build_mosaic
    land = reviewed_numeric_coast().fields['land']
    stream = io.BytesIO()
    Image.fromarray(np.where(land, 255, 0).astype(np.uint8)).save(stream, format='PNG')
    sections = [{'data': stream.getvalue(), 'name': f'coast-{index}.png',
                 'transform': {'x': x, 'y': 0, 'scale': 1, 'rotation': 0}}
                for index, x in enumerate((0, 88))]
    combined = build_mosaic(sections, gaps='unknown', trim=False)
    guide_field = np.linspace(1., 100., 32 * 152).reshape(32, 152)
    guides = {'height': {'data': numeric_bytes(guide_field, '.npy'), 'filename': 'heights.npy'}}
    prepared = iw.prepare_generation(combined['png'], 'combined.png', kind='land-water',
                                     guides=guides, complete_world=True, coverage_fraction=.4)
    with np.load(io.BytesIO(prepared['data'])) as saved:
        coverage = saved['coverage'].astype(bool)
        top, left, bottom, right = prepared['report']['world_completion']['placed_bounds_pixels']
        assert (~coverage[top:bottom, left:right]).any(), 'unknown gap must be generated, not fixed water'
        assert not saved['authored_land'][~coverage].any()
    imported = build_prepared(tmp_path, prepared, complete=True, fill='generated')
    assert imported.land[~nearest(coverage, 128, 64)].any()
    assert not imported.authored_land[~nearest(coverage, 128, 64)].any()


def test_legacy_bare_numeric_foundation_keeps_its_existing_bilinear_sign_read(tmp_path):
    raw = reviewed_numeric_coast().fields['elevation']
    imported = build_prepared(tmp_path, {'extension': '.npy', 'data': numeric_bytes(raw, '.npy')})
    np.testing.assert_array_equal(imported.land, _resize_float(raw, 128, 64) > 0)
    assert imported.authored_land is None


def test_reimported_npz_mask_takes_precedence_and_transforms_with_the_review(tmp_path):
    reference = reviewed_numeric_coast()
    saved = io.BytesIO()
    field = reference.fields['elevation'].copy()
    field[reference.fields['land']] = -50.  # deliberate conflicting mask, not inferred land
    np.savez_compressed(saved, elevation=field, authored_land=reference.fields['land'])
    operations = [{'op': 'crop', 'top': 2, 'left': 3, 'bottom': 30, 'right': 61},
                  {'op': 'rotate', 'quarter_turns': 1}, {'op': 'flip', 'axis': 'horizontal'},
                  {'op': 'roll', 'columns': 4}, {'op': 'invert'}]
    expected = ~np.roll(np.flip(np.rot90(reference.fields['land'][2:30, 3:61]), 1), 4, axis=1)
    review = iw.inspect(saved.getvalue(), 'reimport.npz', operations, kind='elevation-metres', import_rivers='water')
    np.testing.assert_array_equal(mask_from_url(review['land_mask_data_url']), expected)
    prepared = iw.prepare_generation(saved.getvalue(), 'reimport.npz', operations, kind='elevation-metres', import_rivers='water')
    imported = build_prepared(tmp_path, prepared)
    np.testing.assert_array_equal(imported.land, nearest(expected, 128, 64))


@pytest.mark.parametrize('operation', [{'op': 'threshold', 'at': -.5}, {'op': 'smooth', 'radius': 1}])
def test_explicit_surface_rereading_overrides_a_saved_mask(operation):
    reference = reviewed_numeric_coast()
    saved = io.BytesIO()
    np.savez_compressed(saved, elevation=reference.fields['elevation'], authored_land=~reference.fields['land'])
    source = iw.read_source(saved.getvalue(), 'reimport.npz')
    cleaned = iw.apply_operations(source, [operation])
    assert 'authored_land' not in cleaned
    land, _, _ = iw._confirmed_land(cleaned, 'elevation-metres', .5, .22, [operation])
    np.testing.assert_array_equal(land, cleaned['field'] > 0)


@pytest.mark.parametrize('mask', [np.zeros((2, 2)), np.full((32, 64), np.nan), np.full((32, 64), 2)])
def test_invalid_npz_mask_is_refused_during_review_and_build(tmp_path, mask):
    saved = io.BytesIO()
    np.savez_compressed(saved, elevation=reviewed_numeric_coast().fields['elevation'], authored_land=mask)
    with pytest.raises(ValueError, match='Invalid authored land mask'):
        iw.read_source(saved.getvalue(), 'invalid.npz')
    with pytest.raises(ValueError, match='Invalid authored land mask'):
        build_prepared(tmp_path, {'extension': '.npz', 'data': saved.getvalue()})


def test_consistent_submetre_land_and_depth_are_not_normalized(tmp_path):
    land = reviewed_numeric_coast().fields['land']
    field = np.where(land, .125, -.25).astype(np.float32)
    saved = io.BytesIO()
    np.savez_compressed(saved, elevation=field, authored_land=land)
    imported = build_prepared(tmp_path, {'extension': '.npz', 'data': saved.getvalue()}, width=64, height=32)
    np.testing.assert_array_equal(imported.elevation, field)


def test_inverting_a_flat_numeric_source_still_inverts_its_categorical_mask():
    land = reviewed_numeric_coast().fields['land']
    source = {'field': np.full(land.shape, -50.), 'authored_land': land}
    cleaned = iw.apply_operations(source, [{'op': 'invert'}])
    np.testing.assert_array_equal(cleaned['authored_land'], ~land)


def test_noop_or_rejected_cleanup_does_not_drop_the_saved_mask():
    land = reviewed_numeric_coast().fields['land']
    source = {'field': np.full(land.shape, -50.), 'authored_land': land}
    cleaned = iw.apply_operations(source, [{'op': 'smooth', 'radius': 0},
                                          {'op': 'crop', 'top': 31, 'bottom': 32}])
    np.testing.assert_array_equal(cleaned['authored_land'], land)
    assert cleaned['rejected'][0]['op'] == 'crop'


def _edited_coast():
    """File heights in metres, and the coast the review confirmed at their
    own 0 m with two author edits: a speck removed and a low hollow filled."""
    land = reviewed_numeric_coast().fields['land']
    x = np.linspace(-1, 1, land.shape[1])[None, :]
    raw = np.where(land, 60. + 240. * (x + 1), np.where(x > .5, -60., -300.)).astype(np.float32)
    raw[24, 48] = -40.             # a hollow the author filled in as land
    mask = raw > 0
    mask[24, 48] = True
    raw[2, 2] = 40.                # a speck the author removed
    mask[2, 2] = False
    return raw, mask


def _build_npz(tmp_path, raw, mask, width, height, datum=0.):
    source = tmp_path / 'foundation.npz'
    np.savez_compressed(source, elevation=raw, authored_land=mask)
    cfg = replace(CONFIG, width=width, height=height, terrain_heightmap_path=str(source),
                  terrain_source_sea_level_m=datum, out_dir=str(tmp_path / 'world'))
    return import_heightfield(cfg, Grid(width, height, cfg.radius_km))


@pytest.mark.parametrize('datum', [100., -100., 0.])
def test_a_source_sea_level_moves_the_confirmed_coast_and_keeps_the_authors_edits(tmp_path, datum):
    """The review confirms the coast at the file's own 0 m. A source sea
    level given for the build used to be overruled by that mask: land below
    the new sea stayed land at +1 m. Now the coast moves with the datum where
    the mask only restated the heights, and the author's edits stand."""
    raw, mask = _edited_coast()
    # Imports are despiked (29d8ae11a): at +100 m the removed speck is a cell
    # 340 m proud of a -400 m sea floor, a seamount spike, and takes the
    # floor's height. Islands, cells above the sea in a sea, are kept.
    relative = despike(raw.astype(np.float64) - datum, sea_level=0.0)
    result = _build_npz(tmp_path, raw, mask, 64, 32, datum)
    unedited = mask == (raw > 0)
    expected_land = np.where(unedited, relative > 0, mask)
    np.testing.assert_array_equal(result.land, expected_land)
    np.testing.assert_array_equal(result.authored_land, expected_land)
    expected = np.where(expected_land & (relative <= 0), 1.,
                        np.where(~expected_land & (relative >= 0), -1., relative))
    np.testing.assert_array_equal(result.elevation, expected.astype(np.float32))
    coastline = result.report['mapping']['coastline']
    assert result.report['mapping']['source_sea_level_m'] == datum
    assert coastline['height_reconciled_cells'] == int(np.count_nonzero(
        (expected_land & (relative <= 0)) | (~expected_land & (relative >= 0))))
    if datum == 0:
        np.testing.assert_array_equal(result.land, mask)
        assert 'moved_with_source_sea_level_cells' not in coastline
    else:
        assert coastline['moved_with_source_sea_level_cells'] == int((expected_land != mask).sum()) > 0
    assert expected_land[24, 48] and not expected_land[2, 2]


@pytest.mark.parametrize('size', [(128, 64), (256, 128), (48, 24)])
def test_an_enlarged_coast_keeps_its_cells_without_flattening_its_heights(tmp_path, size):
    """Every reviewed numeric import carries its mask, and enlarging it by
    nearest neighbour flattened every coastal cell whose interpolated height
    crossed zero to +-1 m: 14,120 cells on a smooth DEM at 2880 x 1440."""
    raw, mask = _edited_coast()
    width, height = size
    result = _build_npz(tmp_path, raw, mask, width, height)
    np.testing.assert_array_equal(result.land, nearest(mask, width, height))
    assert np.all(result.elevation[result.land] > 0) and np.all(result.elevation[~result.land] < 0)
    flattened = np.abs(result.elevation) == 1.
    # Only the author's two edits are reconciled, each over its own cells.
    edits = nearest(mask != (raw > 0), width, height)
    assert flattened.sum() == result.report['mapping']['coastline']['height_reconciled_cells']
    assert not (flattened & ~edits).any()
