"""One look and one vocabulary per meaning across the working screens.

The hands-on review of 24 October 2026 (Session 5) found the same meaning
drawn several ways from one workspace to the next: a selected tab as a gold
underline, a filled tile or a green card edge; an enabled secondary button in
the same grey as a disabled one; Move to trash the widest outlined button
beside Open and Play; headings swinging between a 30px serif and a 14px
sans; four different save lines. These hold the shared answer in place:
tokens in styles.css, the components that read them, and the surfaces the
review named.
"""
import re
from pathlib import Path

import pytest

from node_helpers import run_commonjs
from test_theme_tokens import (SURFACE_TOKENS, THEME_SELECTORS, _contrast, _rgb,
                               _tokens, _without_comments)

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def source(name):
    return (WEB / name).read_text(encoding="utf-8")


def css(name):
    return _without_comments(source(name))


def rule(sheet, selector):
    """The body of the first rule whose selector list contains `selector`."""
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css(sheet)):
        if selector in " ".join(match.group(1).split()):
            return match.group(2)
    raise AssertionError(f"{selector} not found in {sheet}")


# --- state language (U10) ------------------------------------------------

STATE_TOKENS = ("--state-selected-ink", "--state-selected-edge", "--state-selected-tint",
                "--state-selected-line", "--state-edge-width", "--state-available-ink",
                "--state-disabled-ink", "--state-disabled-fill", "--state-expand-mark")


@pytest.mark.parametrize("theme", sorted(THEME_SELECTORS))
def test_enabled_secondary_controls_never_read_as_disabled(theme):
    tokens = _tokens(theme)
    for name in STATE_TOKENS:
        assert name in tokens, name
    available = _rgb(tokens["--state-available-ink"], tokens)
    disabled = _rgb(tokens["--state-disabled-ink"], tokens)
    for surface in SURFACE_TOKENS:
        # An enabled secondary control is ordinary text: AA on every surface.
        assert _contrast(available, _rgb(tokens[surface], tokens)) >= 4.5, surface
    # The grey a secondary control used to wear (--ink-2) sat 1.2-1.6:1 from
    # the disabled ink; the two must now be told apart at a glance.
    assert _contrast(available, disabled) >= 1.75, theme
    assert tokens["--state-disabled-fill"] != "transparent"


def test_secondary_buttons_and_the_disabled_look_read_the_state_tokens():
    # One grammar (design-system.css): the secondary tone, its ghost and
    # secondary names, inside the studio and on the standalone pages.
    assert "var(--state-available-ink)" in rule("design-system.css", ".btn-ghost, #app .btn-ghost")
    disabled = css("styles.css")[css("styles.css").index(":is(button, select, textarea):disabled"):]
    disabled = disabled[:disabled.index("}")]
    assert "var(--state-disabled-ink)" in disabled
    # Disabled is the quieter look: it never adds an edge or a fill a
    # control did not have (it used to give every disabled control a
    # bordered box, louder than its enabled neighbours).
    assert "border:" not in disabled and "background" not in disabled
    filled = rule("styles.css", '.btn-primary[aria-disabled="true"]')
    assert "var(--state-disabled-fill)" in filled and "border-color: transparent" in filled
    quiet = rule("styles.css", '.text-btn[aria-disabled="true"]')
    assert "background-color: transparent" in quiet


def test_a_disabled_select_keeps_the_shared_chevron():
    # Only the fill colour changes, so the field recipe's chevron survives
    # (a disabled select used to draw a solid gradient triangle instead).
    body = css("styles.css")
    assert "linear-gradient(45deg, transparent 50%, var(--state-disabled-ink)" not in body


@pytest.mark.parametrize("sheet,selector", [
    ("design-system.css", '#app .btn[aria-pressed="true"]'),
    ("survey-sheet.css", "#app .context-nav-row .tab-btn.active"),
    ("survey-sheet.css", "#app .workspace-btn.active,"),
    ("scene-studio.css", '.scene-inspector-tab[aria-selected="true"]'),
    ("scene-studio.css", '.scene-tool-button[aria-pressed="true"]'),
    ("tabletop.css", ".tabletop-page button[aria-pressed=true]"),
    ("make-guides.css", '#make-guides .make-choice[aria-pressed="true"]'),
])
def test_every_named_selected_state_is_drawn_from_the_state_tokens(sheet, selector):
    body = rule(sheet, selector)
    assert "--state-selected" in body, (sheet, selector)
    # No surface keeps a selection colour of its own (the green card edge,
    # the filled brown tab).
    assert "--guide-ink" not in body and "var(--bg-active)" not in body


def test_expandable_sections_share_one_chevron_mark():
    for sheet in ("survey-sheet.css", "studio-page.css", "tabletop.css"):
        assert re.search(r"details\s*>\s*summary::before\s*\{[^}]*var\(--state-expand-mark\)", css(sheet)), sheet


def test_campaign_section_links_read_as_links_not_tabs():
    index = source("index.html")
    nav = index[index.index('<nav class="campaign-section-nav"'):]
    nav = nav[:nav.index("</nav>")]
    assert 'data-i18n="Jump to"' in nav and "role=\"tab" not in nav
    body = rule("campaign.css", ".campaign-section-nav a")
    assert "underline" in body and "flex: 1" not in body


# --- action priority (U09) -----------------------------------------------

def test_removal_has_one_style_read_from_the_removal_tokens():
    # Written once (design-system.css) for the studio and the standalone pages.
    assert "var(--remove-ink)" in rule("design-system.css", ".btn-danger, #app .btn-danger")
    assert "var(--remove-line)" in rule("design-system.css", ".btn-danger, #app .btn-danger")
    assert "var(--remove-ink)" in rule("design-system.css", ".icon-btn.btn-danger")
    assert "margin-inline-start" in rule("design-system.css", ".action-apart")


@pytest.mark.parametrize("name,pattern", [
    # Scene library cards, Library cards, Campaign, Settlement Studio, Create,
    # Tabletop, Manuscript -- every removal the review's surfaces offer.
    ("scene-studio.js", r"trash\.classList\.replace\('btn-ghost', 'btn-danger'\)"),
    ("library.js", r'class="icon-btn btn-danger action-apart"[^>]*\n?[^>]*data-ui-action="delete-world"'),
    ("index.html", r'id="campaign-delete" class="btn btn-danger'),
    ("index.html", r'id="btn-clear-heightfield" class="btn btn-danger'),
    ("index.html", r'id="btn-settings-delete-recipe" class="btn btn-danger'),
    ("index.html", r'id="manuscript-delete-book" class="btn btn-danger'),
    ("index.html", r'id="manuscript-delete-chapter" class="btn btn-danger'),
    pytest.param("campaign-table.js", r'class="btn btn-danger btn-sm action-apart"[^>]*\sdata-token-delete=',
                 id='campaign-table.js-class="btn btn-danger btn-sm action-apart" data-token-delete='),
    pytest.param("campaign-table.js", r'class="btn btn-danger btn-sm action-apart"[^>]*\sdata-quest-delete=',
                 id='campaign-table.js-class="btn btn-danger btn-sm action-apart" data-quest-delete='),
    ("campaign-battle.js", r'class="btn btn-danger btn-sm action-apart" data-battle-delete='),
    ("campaign-board.js", r'class="btn btn-danger btn-sm action-apart" data-ui-action="board-lane-remove"'),
    ("campaign.js", r'class="icon-btn btn-danger" data-template-delete='),
    ("tabletop.html", r'id="tabletop-token-remove" class="btn btn-danger'),
])
def test_each_removal_takes_the_removal_style(name, pattern):
    assert re.search(pattern, source(name)), (name, pattern)


def test_each_surface_keeps_one_main_action_in_brass():
    index = source("index.html")
    # Campaign: Present player view leads; a new campaign and saving the
    # profile are routine alternatives.
    assert re.search(r'id="campaign-new"\s+class="btn btn-secondary', index)
    assert 'id="campaign-save" class="btn btn-secondary' in index
    assert re.search(r'id="campaign-present"[^>]*class="[^"]*btn-primary|class="[^"]*btn-primary[^"]*"[^>]*id="campaign-present"', index)
    # Scene editor: Preview composition is the one brass action.
    assert "previewButton.classList.replace('btn-ghost', 'btn-primary')" in source("scene-workspace.js")


# --- heading scale (U11) -------------------------------------------------

HEADING_TOKENS = ("--heading-page", "--heading-panel", "--heading-section",
                  "--heading-item", "--heading-work")


def test_the_heading_scale_is_drawn_from_the_type_steps():
    tokens = _tokens()
    steps = {name for name in tokens if re.fullmatch(r"--text-(2xs|xs|sm|base|md|lg|\dxl|xl)", name)}
    for name in HEADING_TOKENS:
        assert re.fullmatch(r"var\((--text-[\w]+)\)", tokens[name]), name
        assert tokens[name][4:-1] in steps, name
    assert tokens["--heading-face"] == "var(--sans)"
    # The Library's own name is expressive but capped: never above the
    # largest step, and smaller than that at laptop width (2.2vw of 1280px).
    hero = tokens["--heading-hero"]
    assert hero.startswith("clamp(var(--text-4xl),") and hero.endswith("var(--text-6xl))")
    assert float(re.search(r"([\d.]+)vw", hero).group(1)) * 12.8 <= 30


@pytest.mark.parametrize("sheet,selector,token", [
    ("studio-page.css", ":where(.scene-page, .settlement-page) h1", "--heading-page"),
    ("studio-page.css", ":where(.scene-page, .settlement-page) h2", "--heading-panel"),
    ("studio-page.css", ":where(.scene-page, .settlement-page) h3", "--heading-section"),
    ("scene-studio.css", ".scene-card-identity h3", "--heading-work"),
    ("survey-sheet.css", "#app .card-title", "--heading-work"),
    ("survey-sheet.css", "#app .side-panel .side-head h2", "--heading-panel"),
    ("survey-sheet.css", "#app .page-head.compact h1", "--heading-page"),
    ("manuscript-insights.css", ".ms-insights-section h3", "--heading-section"),
    ("library-workspace.css", "#app .library-continue-body h2", "--heading-hero"),
    ("library-workspace.css", "#app .trash-summary h2", "--heading-panel"),
])
def test_named_surfaces_take_their_heading_step(sheet, selector, token):
    assert f"var({token})" in rule(sheet, selector), (sheet, selector)


# --- save-state vocabulary (U08) -----------------------------------------

@pytest.mark.parametrize("name,phrases,retired", [
    ("manuscript-text.js", ("Saved with this book", "Changes not saved yet", "recovery draft kept"),
     ("'Unsaved changes'",)),
    ("tabletop.js", ("Saved with this table · version {version}", "Changes not saved yet"),
     ("Unsaved form edits", "Saved · revision")),
    ("map-documents.js", ("Saved with this scene · version {version}", "Changes not saved yet · saving…"),
     ("Unsaved changes · saving…",)),
])
def test_each_workspace_says_its_save_state_in_the_shared_words(name, phrases, retired):
    text = source(name)
    for phrase in phrases:
        assert phrase in text, (name, phrase)
    for phrase in retired:
        assert phrase not in text, (name, phrase)


def test_the_save_lines_wear_the_shared_component():
    assert 'id="tabletop-save-state" class="save-state"' in source("tabletop.html")
    index = source("index.html")
    assert 'class="manuscript-save-state save-state" id="manuscript-status"' in index
    assert 'id="map-document-status" class="side-note save-state"' in index
    assert "var(--save-pending)" in css("styles.css")


# --- Campaign overview names (U12) ---------------------------------------

def test_overview_names_never_collide_and_the_journey_is_named_first():
    result = run_commonjs(WEB / "campaign-labels.js", """
      // Forty places in a tight archipelago, as the review's overview had.
      const items = [];
      for (let i = 0; i < 40; i += 1) {
        items.push({id: 'p' + i, x: 300 + (i % 8) * 14, y: 200 + Math.floor(i / 8) * 9,
          label: 'Harbour of ' + i, radius: 4.8, priority: i === 37 ? 5 : i % 3 === 0 ? 2 : 0});
      }
      const unit = 1000 / 900;
      const everything = new Set(items.map(item => item.id));
      const before = api.collisions(items, everything, {unit});
      const {shown, clusters} = api.thin(items, {unit});
      const folded = clusters.flatMap(cluster => cluster.members);
      return {before, after: api.collisions(items, shown, {unit}), shown: [...shown],
        folded, journey: shown.has('p37'),
        everyPlaceAccounted: shown.size + folded.length === items.length,
        wider: api.thin(items, {unit: 1000 / 1800}).shown.size};
    """)
    assert result["before"] > 100
    assert result["after"] == 0
    assert result["journey"] is True
    assert result["everyPlaceAccounted"] is True
    # A larger map (Fullscreen) has room for more names at the same size.
    assert result["wider"] > len(result["shown"])


def test_priority_orders_journey_party_quest_then_kind():
    result = run_commonjs(WEB / "campaign-labels.js", """
      const context = {journey: new Set(['a']), party: new Set(['b']), quest: new Set(['c'])};
      return ['a', 'b', 'c', 'd', 'e'].map(id => api.priority(
        {id, category: id === 'd' ? 'capitals' : 'story_pins'}, context));
    """)
    assert result == sorted(result, reverse=True) and len(set(result)) == 5


# --- Continuity summary (U14) --------------------------------------------

def test_a_missing_dated_map_state_names_the_year_to_establish():
    from world.manuscript.check_coverage import Coverage, aggregate_coverage
    coverage = Coverage()
    coverage.add("historical_state", "unavailable", 2, "No established state for 412",
                 context={"year": 412, "branch": "canon"})
    coverage.add("text", "checked", 1)
    rows = aggregate_coverage([{"file": "one.md", "complete": False, "coverage": coverage.rows}])["checks"]
    history = next(row for row in rows if row["id"] == "historical_state")
    assert history["context"] == {"year": 412, "branch": "canon"}
    assert "context" not in next(row for row in rows if row["id"] == "text")


def test_the_report_leads_with_its_summary():
    panels = source("manuscript-panels.js")
    body = panels[panels.index("function renderChecks()"):]
    summary = body.index("parts.push(nextActionsHtml(")
    assert summary < body.index("Checks completed") < body.index("Check coverage")
    # The coverage detail no longer opens itself.
    assert '<details class="manuscript-checks-kept"><summary data-i18n="Check coverage">' in body
    index = source("index.html")
    assert index.index('id="manuscript-side-checks"') < index.index('id="manuscript-insights-body"')
