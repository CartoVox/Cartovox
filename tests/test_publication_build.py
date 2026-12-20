"""Round trip through the same handoff as a generation and a live edit."""
from dataclasses import replace
import json
from types import SimpleNamespace
from zipfile import ZipFile


def test_map_before_library_then_first_view_export_and_rebuild(tmp_path, monkeypatch):
    from generate import build_world
    from world import data_sheets, publication, publication_work, stage_points
    from world.codex import pack_codex_vault
    from world.config import CONFIG
    from world.manifest import read_json
    from world.map_catalog import build_opening_map_catalog
    from world.override import resimulate_with_overrides

    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    root = tmp_path / 'worlds' / 'probe'
    cfg = replace(CONFIG, seed=7, width=96, height=48, out_dir=str(root),
                  moisture_iterations=20, current_iterations=40, erosion_passes=1,
                  n_cradles=4, n_secondary=6, n_towns=40)
    labels = []
    with publication_work.map_first(root):
        build_world(cfg, atlas_enabled=True,
                    progress_callback=lambda _fraction, label: labels.append(label),
                    atlas_plan={'include_world': True,
                    'include_continents': False, 'include_regions': False})
        assert "Preparing data maps for first use" in labels
        assert "Saving political boundaries" in labels
        assert "Rendering the atlas plates" not in labels
        assert publication.recover(root)['map_ready']
        assert build_opening_map_catalog('probe', str(root))['views'][0]['available']
        assert not (root/'codex'/'_generated').is_dir()
    assert publication_work.wait(root)
    assert publication.verify(root)['verified']
    assert stage_points._index(SimpleNamespace(out_dir=str(root)))
    summary = read_json(str(root/'world_summary.json'), {})
    assert summary['lore_presentation']['mode']
    assert summary['atlas_render']['deferred'] and not summary['atlas_plates']
    assert set(summary['data_sheets']['keys']) == data_sheets.FILES
    assert all(len(key) == 64 for key in summary['data_sheets']['keys'].values())
    assert not any((root/name).exists() for name in data_sheets.FILES)

    # A vault download specifically requests its map and biome illustrations.
    with ZipFile(pack_codex_vault(str(root))) as vault:
        assert any(name.endswith('/World map.md') for name in vault.namelist())
        assert any(name.endswith('/assets/01_relief.png') for name in vault.namelist())
    assert publication.verify(root)['verified']
    author = root/'codex'/'Author.md'
    author.write_text('Keep this page.')
    with publication_work.map_first(root):
        resimulate_with_overrides('probe', 7, 'balanced', {}, output_dir=str(root),
                                  register=False, name_continuity=True)
        assert publication.recover(root)['map_ready']
    assert publication_work.wait(root)
    assert publication.verify(root)['verified']
    assert author.read_text() == 'Keep this page.'
    assert json.loads((root/'world_summary.json').read_text())['atlas_render']['deferred']
