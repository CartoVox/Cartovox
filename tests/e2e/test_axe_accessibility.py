"""WCAG A/AA accessibility of the actual workspace surfaces, without waivers."""
from __future__ import annotations

import os
from pathlib import Path
import re

import pytest

from axe_probe import audit

pytestmark = pytest.mark.e2e
SURFACES = ('library', 'create', 'map', 'codex', 'travel', 'campaign',
            'chronicle', 'manuscript', 'settings')


def _open(atlas_page, surface):
    page = atlas_page.page
    if surface == 'library':
        return
    if surface == 'create':
        atlas_page.open_workspace('create', 'explorer')
    elif surface == 'settings':
        page.evaluate("openAdvancedSettings()")
        page.locator('#tab-explorer.active').wait_for(state='visible')
        page.locator('#brief-section-advanced').wait_for(state='visible')
    elif surface == 'manuscript':
        atlas_page.open_fixture_world()
        page.evaluate("switchTab('manuscript')")
        page.locator('#tab-manuscript.active').wait_for(state='visible')
    else:
        atlas_page.open_fixture_world()
        tabs = {'map': 'studio', 'codex': 'dossier', 'travel': 'travel',
                'campaign': 'campaign', 'chronicle': 'chronicle'}
        page.evaluate('tab=>switchTab(tab)', tabs[surface])
        page.locator(f'#tab-{tabs[surface]}.active').wait_for(state='visible')
    page.evaluate('() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')


@pytest.mark.parametrize('surface', SURFACES)
@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_workspaces_have_no_wcag_aa_axe_violations(atlas_page, surface, theme, request):
    atlas_page.page.evaluate('theme=>atlasAppSettings.set({appearance:{theme}})', theme)
    _open(atlas_page, surface)
    directory = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', 'out/test-artifacts/e2e'))
    name = re.sub(r'[^a-zA-Z0-9_.-]+', '-', request.node.nodeid)
    audit(atlas_page.page, directory / name / 'axe.json')
