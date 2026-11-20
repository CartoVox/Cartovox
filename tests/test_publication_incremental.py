"""Publication shortcuts must agree with the complete computations."""
from itertools import product
from types import SimpleNamespace
import json

import numpy as np
import pytest

from world import naming, render, species_ranges
from world.scientific_validation import _ArchiveReads
from world.sphere import Grid


def _distance(a, b):
    row = list(range(len(b) + 1))
    for i, char in enumerate(a, 1):
        previous, row = row, [i]
        for j, other in enumerate(b, 1):
            row.append(min(previous[j] + 1, row[-1] + 1, previous[j-1] + (char != other)))
    return row[-1]


def test_name_distance_agrees_with_full_dynamic_programming():
    words = [''.join(chars) for n in range(5) for chars in product('abc', repeat=n)]
    words += ['éowyn', 'a' * 70, 'a' * 64 + 'b', '', 'abc' * 40, 'abd' * 40]
    for a in words:
        for b in words:
            wanted = _distance(a, b)
            assert naming._levenshtein(a, b) == wanted
            for cutoff in (0, 1, 3):
                assert naming._levenshtein(a, b, cutoff) == min(wanted, cutoff + 1)


@pytest.mark.parametrize('with_realms', [False, True])
def test_sampled_habitat_matches_every_species_at_edges_and_inland(with_realms):
    from tests.test_species_ranges import _fields
    from world import biogeography
    fields = _fields()
    fields['ice_fraction'] = np.zeros_like(fields['elevation'])
    fields['ice_fraction'][0] = 1
    fields['current_v'] = np.sin(fields['elevation']).astype(np.float32)
    table = None
    if with_realms:
        fields['land'][:, 35:38] = False
        fields['elevation'][:, 35:38] = -2000
        realms = biogeography.build_realms(fields['land'], fields['elevation'], radius_km=6100)
        fields['bio_realm'] = realms['realm_map']
        table = biogeography.summarise(realms)
    habitat = species_ranges.Habitat(fields, realms=table)
    rr, cc = np.indices(habitat.shape)
    rr, cc = rr.ravel()[::3], cc.ravel()[::3]
    sampled = habitat.at_cells(rr, cc)
    for species in species_ranges.SPECIES:
        np.testing.assert_array_equal(sampled.native(species), habitat.native(species)[rr, cc],
                                      err_msg=species['id'])
        sampled._memo.clear()
        habitat._memo.clear()
    empty = habitat.at_cells(np.array([], dtype=int), np.array([], dtype=int))
    assert empty.native(species_ranges.SPECIES[0]).size == 0


def test_validation_archive_decodes_once_with_bounded_readonly_storage(tmp_path):
    path = tmp_path / 'data.npz'
    np.savez(path, a=np.arange(8), b=np.arange(8) + 2, c=np.arange(24))
    with np.load(path) as source:
        cached = _ArchiveReads(source, max_bytes=64)
        assert list(cached) == source.files
        a = cached['a']
        assert cached['a'] is a
        with pytest.raises(ValueError):
            a[0] = 100
        np.testing.assert_array_equal(cached['b'], source['b'])
        assert list(cached.held) == ['b']
        np.testing.assert_array_equal(cached['c'], source['c'])
        assert cached.bytes == 64 and 'c' not in cached.held
        assert cached['a'] is not a
        with pytest.raises(KeyError):
            cached['missing']
    # No result survives replacing the archive.
    np.savez(path, a=np.arange(8) + 100)
    with np.load(path) as source:
        assert _ArchiveReads(source)['a'][0] == 100


def test_season_layout_matches_tight_render_after_data_title_and_style_changes(tmp_path, monkeypatch):
    grid = Grid(48, 24, 6100)
    rng = np.random.default_rng(42)
    land = rng.random((24, 48)) > .4
    climate = SimpleNamespace(seasons={
        name: {'temperature': rng.normal(0, 20, (24, 48)), 'declination_deg': tilt}
        for name, tilt in [('winter', -23), ('spring', 0), ('summer', 23), ('autumn', 0)]})
    save = render._save_season_panel
    def plain(fig, path, layout):
        fig.savefig(path, facecolor='white', bbox_inches='tight')
    def draw(path):
        render.render_season_panel(grid, land, climate, path, 'temperature',
                                   'Seasonal temperature', 'RdYlBu_r', '°C', -50, 40)
    for step in range(6):
        if step == 1:
            climate.seasons['winter']['temperature'][3:8, 10:20] += 20
            land[5, 17] = ~land[5, 17]
        elif step == 2:
            climate.seasons['winter']['declination_deg'] = -12.5
        elif step == 3:
            path = tmp_path / '.stage-cache/season-panel-layouts.json'
            data = json.loads(path.read_text())
            for value in data.values():
                value['bounds'][2] += 1  # valid numbers, invalid receipt
            path.write_text(json.dumps(data))
        elif step == 4:
            monkeypatch.setitem(render.matplotlib.rcParams, 'font.size', 12)
        elif step == 5:
            monkeypatch.setitem(render.matplotlib.rcParams, 'savefig.dpi', 140)
        monkeypatch.setattr(render, '_save_season_panel', plain)
        draw(tmp_path / 'plain.png')
        monkeypatch.setattr(render, '_save_season_panel', save)
        draw(tmp_path / 'kept.png')
        assert (tmp_path / 'kept.png').read_bytes() == (tmp_path / 'plain.png').read_bytes()


def test_saved_output_collector_includes_unknown_files_and_archive_members(tmp_path):
    from scripts.saved_output_fingerprints import fingerprints, differences
    import zipfile
    (tmp_path / 'unknown.bin').write_bytes(b'one')
    (tmp_path / 'extra.json').write_text('{"reading": 7, "build_seconds": 1}')
    with zipfile.ZipFile(tmp_path / 'pages.zip', 'w') as archive:
        archive.writestr('chapter.md', b'Words matter')
    np.savez(tmp_path / 'data.npz', reading=np.array([1, 2]))
    first = fingerprints(tmp_path)
    assert set(first) == {'unknown.bin', 'extra.json', 'pages.zip::@members', 'pages.zip::0:chapter.md',
                          'data.npz::@members', 'data.npz::0:reading.npy'}
    (tmp_path / 'extra.json').write_text('{"reading": 7, "build_seconds": 2}')
    assert fingerprints(tmp_path) == first
    (tmp_path / 'unknown.bin').write_bytes(b'two')
    assert set(differences(first, fingerprints(tmp_path))) == {'unknown.bin'}


def test_opening_library_preserves_saved_output_fingerprints(tmp_path):
    from scripts.saved_output_fingerprints import fingerprints
    from world import kept_answers

    delivered = tmp_path / 'world_summary.json'
    delivered.write_text('{"towns": 3}')
    before = fingerprints(tmp_path)
    cached = kept_answers._path(str(tmp_path), 'catalog', {})
    key = 'a' * 64
    kept_answers._write(cached, key, '{"map_count": 12}')
    assert kept_answers._read(cached, key) == {'map_count': 12}
    (tmp_path / '.cartovox-edit-session.json').write_text('{"pid": 42}')
    jobs = tmp_path / '.atlas-jobs'
    jobs.mkdir()
    (jobs / 'checkpoint.json').write_text('{"updated_at": 123}')
    assert fingerprints(tmp_path) == before
    (jobs / 'other.json').write_text('{"unknown": true}')
    assert set(fingerprints(tmp_path)) == set(before) | {'.atlas-jobs/other.json'}

    delivered.write_text('{"towns": 4}')
    assert fingerprints(tmp_path)['world_summary.json'] != before['world_summary.json']
    delivered.write_text('unreadable')
    with pytest.raises(json.JSONDecodeError):
        fingerprints(tmp_path)
