"""Keep map writes out of Chromium's page-wide relational invalidation sets."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / 'web'

# Only short, local structures may inspect their children. Check the subject
# immediately before :has, not the ancestors scoping a rule to one workspace.
LOCAL = set("""
#map-layer-legend #map-projection-select #tabletop-token-list .atlas-pdf-fields .brief-actions .brief-thesis-tools .candidate-card-tools .celestial-field .cell-inspector-actions
.cell-inspector-head .chronicle-event-actions .chronicle-undo-controls .climate-actions
.codex-nav-group .compendium-era-choice .create-build-foot .create-describe-foot .create-make-art .create-make-option .create-plate .explorer-panel-head .export-item .gallery-card-open .library-continue-media .lore-marker .map-browse-group .map-detail-control .map-dock-resolution .map-filter-chip .map-grid-card .map-layer-entry .map-satellite-controls
.nation-realm-row .object-panel-actions .pin-icon-choice .project-finding .region-choice
.render-preview-dock .render-row .render-scope .render-showcase-card .scene-search-popover
.setting-row .settings-option .sky-moon-set .slider .tabletop-status-row .theme-choice
.thesis-cue .voxel-setting-pair .world-canvas-slider .world-tool-section details i label
label.side-note li p summary summary.btn
""".split())


def subjects(css):
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    for selector in re.split('[{}]', css):
        if ':has(' not in selector:
            continue
        # Collapse complete functions to their name so a second :has on
        # the same subject sees the same anchor. Keep an unmatched wrapper
        # for :not(:has(...)) and :is(:has(...), :has(...)).
        selector = ' '.join(selector.split())
        while ':has(' in selector:
            start = selector.index(':has(')
            prefix = selector[:start]
            prefix = re.sub(r':(?:not|is|where)\([^()]*$', '', prefix)
            group = re.search(r':(?:is|where)\(([^()]+)\)$', prefix)
            if group:
                yield from (option.strip() for option in group[1].split(','))
            else:
                yield re.split(r'[ >+~,]', prefix)[-1].split(':')[0]
            depth = 1
            end = start + 5
            while depth and end < len(selector):
                depth += (selector[end] == '(') - (selector[end] == ')')
                end += 1
            selector = selector[:start] + selector[end:]


def test_has_is_scoped_to_local_controls():
    unknown = {}
    for sheet in WEB.glob('*.css'):
        extra = set(subjects(sheet.read_text(encoding='utf-8'))) - LOCAL
        if extra:
            unknown[sheet.name] = sorted(extra)
    assert not unknown, unknown


def test_page_and_workspace_subjects_are_rejected_even_in_groups():
    examples = ['body:has(.dialog)', '#tab-studio:not(:has(.drawer))',
                '.studio-layout:is(:has([open]), :has(.open))',
                ':is(.create-plate, .future-workspace):has(> button)']
    for example in examples:
        assert set(subjects(example)) - LOCAL, example
