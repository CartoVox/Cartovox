"""Standalone Scene Studio takes only the World Render Studio editor."""
from tools.update_scene_editor import FRAGMENT, ROOT, editor_fragment


def test_scene_editor_tracks_world_markup():
    fragment = FRAGMENT.read_text(encoding='utf-8')
    assert fragment == editor_fragment(), 'Run python tools/update_scene_editor.py'
    assert fragment.count('id="render-studio"') == 1
    assert '<script' not in fragment
    assert 'id="render-object-canvas"' in fragment
    assert len(fragment) < (ROOT / 'web/index.html').stat().st_size // 2
