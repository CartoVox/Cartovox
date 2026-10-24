"""The real command palette: names, search ranking, grouping and wrapping."""
from pathlib import Path
import pytest
from command_palette_helpers import open_palette

ROOT = Path(__file__).resolve().parents[1]
PALETTE = (ROOT / 'web' / 'atlas-command.js').read_text()


@pytest.fixture
def palette(playwright_browser):
    page = open_palette(playwright_browser)
    try:
        yield page
    finally:
        page.close()


def test_a_controls_name_never_carries_the_hint_mark(palette):
    labels = palette.evaluate('AtlasCommand.instance.catalogue().map(row => row.label)')
    assert 'Annual cycle' in labels
    assert not any('Extra explanation' in label or 'Option text' in label for label in labels)


def test_results_are_grouped_once_each_in_order_of_best_match(palette):
    palette.locator('.cmdk-input').fill('relief')
    groups = palette.locator('.cmdk-group').all_text_contents()
    assert groups[:2] == ['Open world', 'Map view']
    assert len(groups) == len(set(groups))
    rows = palette.locator('.cmdk-list').evaluate("el => {\n      let group; return [...el.querySelectorAll('.cmdk-group, .cmdk-row')].flatMap(node => {\n        if (node.classList.contains('cmdk-group')) {group=node.textContent;return [];}\n        return [[group,node.querySelector('.cmdk-label')?.textContent]];\n      });\n    }")
    assert [label for group, label in rows if group == 'Open world'] == ['Relief', 'Relief coast']
    assert [label for group, label in rows if group == 'Map view'] == ['Relief', 'Relief profiles']
    assert [group for group, _ in rows][:4] == ['Open world']*2 + ['Map view']*2


def test_the_compendium_still_answers_to_its_old_name(palette):
    palette.locator('.cmdk-input').fill('codex')
    assert 'Write · Compendium' in palette.locator('.cmdk-label').all_text_contents()


@pytest.mark.parametrize('width', [390, 1280])
def test_the_name_keeps_its_share_of_the_row_and_neither_is_cut_off(playwright_browser, width):
    page = open_palette(playwright_browser, width=width)
    try:
        row = page.locator('.cmdk-row').first
        row.locator('.cmdk-label').evaluate("e => e.textContent = 'Verylongworldname'.repeat(8)")
        row.locator('.cmdk-hint').evaluate("e => e.textContent = 'A long explanation of this command '.repeat(4)")
        assert row.evaluate('el => [...el.children].every(child => {\n          const r=child.getBoundingClientRect(), box=el.getBoundingClientRect();\n          return child.scrollWidth<=child.clientWidth+1 && child.scrollHeight<=child.clientHeight+1\n            && r.left>=box.left && r.right<=box.right && r.bottom<=box.bottom;\n        })')
    finally:
        page.close()


def test_map_measurement_has_one_persistent_owner():
    """Resolution belongs to the map dock, including in fullscreen.

    The context row used to copy the same long sentence above the map, so the
    author saw an identical measurement at both the top and bottom edge.
    """
    body = PALETTE[PALETTE.index("function syncMeta()"):
                   PALETTE.index("function tick()")]
    assert "map-resolution-summary" not in body
    assert "tab-studio" not in body
    assert "tab-archive" in body


def test_world_chip_names_the_world_without_repeating_its_revision():
    body = PALETTE[PALETTE.index("function syncChip()"):
                   PALETTE.index("/* --- keys")]
    assert "active_revision" not in body
    assert "world-chip-rev" not in PALETTE
