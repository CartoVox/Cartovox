"""First-run routing and a real approximate preview."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect


pytestmark = pytest.mark.e2e


def _open_advanced(atlas_page):
    """Describe's Advanced section: the brief's eighth, under Limits."""
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    if not page.locator("#brief-tab-advanced").is_visible():
        page.get_by_role("button", name="Generate a new world").click()
        page.get_by_role(
            "button", name="Writing and world building").click()
        page.locator("#brief-tab-advanced").wait_for(state="visible")
    page.locator("#brief-tab-advanced").click()
    page.locator("#brief-section-advanced").wait_for(state="visible")
    page.locator("#settings-body [data-setting-row]").first.wait_for(state="attached")
    return page


def test_builtin_preset_shows_only_deliberate_recipe_actions(atlas_page):
    page = _open_advanced(atlas_page)
    # A desk lists the groups; a phone picks one from a select.
    recipes = page.locator('#settings-group-nav [data-settings-group-link="recipes"]')
    if recipes.is_visible():
        recipes.click()
    else:
        page.locator('#settings-group-select').select_option('recipes')

    assert page.locator("#btn-settings-save-recipe").is_visible()
    assert page.locator("#btn-settings-import-recipe").is_visible()
    assert not page.locator("#btn-settings-delete-recipe").is_visible()
    assert not page.locator("#btn-settings-export-recipe").is_visible()


@pytest.mark.parametrize('theme,density,text_scale', [
    ('cartovox-dark', 'comfortable', 1), ('parchment-light', 'compact', 1.25),
])
def test_brief_sections_and_alternate_starts_stay_direct(atlas_page, tmp_path, theme, density, text_scale):
    page = atlas_page.page
    page.evaluate("""([theme, density, textScale]) => {
      localStorage.setItem('cartovox.appPreferences.v1', JSON.stringify({version: 1,
        appearance: {theme, density, textScale, motion: 'reduced'}}));
    }""", [theme, density, text_scale])
    atlas_page.reload()
    atlas_page.open_workspace('create', 'explorer')
    page.get_by_role('button', name='Generate a new world').click()
    page.get_by_role('button', name='Writing and world building').click()
    idea = 'A temperate inner sea links rival ports beneath a glaciated north.'
    page.locator('#brief-thesis').fill(idea)
    page.locator('#brief-reading .thesis-reading-head').wait_for(state='visible')
    assert page.locator('.brief-index-heading').all_text_contents() == ['Start here', 'Refine as needed']
    assert page.locator('.brief-index-state:visible').count() == 0
    story = page.locator('#brief-tab-story')
    story.hover()
    page.locator('.ui-tip').filter(has_text='Story:').wait_for(state='visible')
    # Each section is an icon and its name (3ba9ff7f), both inside the tab:
    # side by side and level, or (in the phone's strip) the icon centred
    # above the name.
    for button in page.locator('.brief-index-tab').all():
        assert button.evaluate('''el => {
          const box = el.getBoundingClientRect();
          const icon = el.querySelector('.brief-index-icon').getBoundingClientRect();
          const text = el.querySelector('.brief-index-name').getBoundingClientRect();
          const inside = r => r.left >= box.left - 1 && r.right <= box.right + 1
            && r.top >= box.top - 1 && r.bottom <= box.bottom + 1;
          const beside = icon.right <= text.left + 1
            && Math.abs((icon.top + icon.bottom) - (text.top + text.bottom)) < 6;
          const above = icon.bottom <= text.top + 1
            && Math.abs((icon.left + icon.right) - (text.left + text.right)) < 4;
          return inside(icon) && inside(text) && (beside || above);
        }''')
    if page.viewport_size['width'] >= 1100:
        geometry = page.evaluate("""() => {
          const index = document.querySelector('#brief-index');
          const panel = document.querySelector('.brief-panel').getBoundingClientRect();
          return {allSectionsFit: index.scrollHeight <= index.clientHeight + 1,
            editorHeight: panel.height,
            find: document.querySelector('#btn-create-to-candidates').getBoundingClientRect().bottom <= innerHeight};
        }""")
        assert geometry['allSectionsFit'] and geometry['find'], geometry
        assert geometry['editorHeight'] >= 280, geometry
    page.screenshot(path=str(tmp_path / 'create-hierarchy.png'), full_page=True)
    for section, control in [
        ('planet', '#brief-temperature'), ('land', '#brief-coasts'),
        ('peoples', '#brief-density'), ('tongues', '#brief-tongues'),
        ('tectonics', '#director-map'), ('limits', '#brief-must-have'),
        ('advanced', '#settings-search'),
    ]:
        page.locator(f'#brief-tab-{section}').click()
        assert page.locator(control).is_visible(), section
    page.locator('#brief-tab-advanced').press('Home')
    assert page.locator('#brief-tab-story').evaluate('el => el === document.activeElement')
    assert page.locator('#brief-thesis').input_value() == idea
    page.get_by_role('button', name='Import/Draw', exact=True).click()
    assert page.locator('#heightfield-drop').is_visible()
    assert page.locator('#btn-draw-world').is_visible()
    page.get_by_role('button', name='Generate', exact=True).click()
    assert page.locator('#brief-thesis').input_value() == idea
    page.locator('#create-step-build').click()
    assert page.locator('#header-seed-input').evaluate('el => el === document.activeElement')
    page.locator('#create-step-describe').click()
    assert page.locator('#btn-open-checklist').count() == 0
    page.locator('.tab-btn[data-tab="history"]').click()
    page.locator('#tab-history.active').wait_for(state='visible')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')


def test_first_run_routes_to_a_deliberate_preview(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")

    page.locator("#create-start-question").filter(
        has_text="How do you want to begin?").wait_for(state="visible")
    page.get_by_role(
        "button", name="Generate a new world").click()
    page.locator("#create-start-question").filter(
        has_text="What is this world for?").wait_for(
            state="visible")
    page.get_by_role(
        "button", name="Writing and world building").click()

    page.locator("#create-route-title").filter(
        has_text="Generate a new world · Writing and world building").wait_for(
            state="visible")
    assert page.locator("#header-tier-quick").is_checked()
    assert not page.locator("#header-atlas").is_checked()
    # The realms and the crops choice stand in the brief's Peoples section.
    page.locator("#brief-tab-peoples").click()
    assert page.locator("#nation-brief-panel").is_visible()
    assert page.locator("#domestication-intent").is_visible()
    page.locator("#brief-tab-story").click()
    # The route's steps are the main road: search, then build. One known
    # seed is the "I have a seed" shortcut beside the search, not a step.
    assert page.locator(
        '#create-route-steps [aria-label="Go to Preview this seed"]').count() == 0
    assert page.locator(
        '#create-route-steps [aria-label="Go to Find 12 strong matches"]').count() == 1
    assert page.locator(
        '#create-route-steps [aria-label="Go to Create Quick world"]').count() == 1
    # The header is the route and the step bar, and nothing else: the seed
    # appears beside the preview and build options in the final step.
    contract = page.locator("#create-contract")
    assert contract.is_visible()
    expected_position = (
        "relative" if atlas_page.viewport["name"] == "compact" else "sticky")
    assert contract.evaluate(
        "element => getComputedStyle(element).position") == expected_position
    for moved in ("header-seed-input", "composer-options", "create-make",
                  "create-cost-details", "btn-generate-full"):
        assert page.locator(f"#create-contract #{moved}").count() == 0, moved
    assert not page.locator("#header-seed-input").is_visible()

    def current():
        return page.locator(
            '#create-steps [aria-current="step"] .create-step-name').inner_text()

    def stage(step):
        return page.locator(atlas_page.CREATE_STAGES[step])

    # Describe is current; Build can open directly to enter a known seed.
    assert current() == "Describe"
    for step in ("build",):
        assert page.locator(f"#create-step-{step}").get_attribute(
            "aria-disabled") == "false", step
    # Depth choices carry their times without repeating the chosen estimate.
    assert page.locator("#candidate-search-consequence").count() == 0
    assert page.locator('#brief-budget option[data-time]').count() == 6
    assert page.locator("#btn-roll-batch").get_attribute("aria-describedby") is None
    assert page.locator("#btn-create-deep-time").count() == 0
    # Candidates can open before the first search, and owns all depth choices.
    assert page.locator('#create-step-candidates').get_attribute('aria-disabled') == 'false'
    assert page.locator('.create-describe-foot #brief-budget-choices').count() == 0
    # Every depth says how long it takes, not how many seeds it tries.
    depths = page.locator('#candidate-search-depth option').all_text_contents()
    assert len(depths) == 6
    assert all(re.fullmatch(r'[^·]+ · (?:under 2 s|about [1-9]\d* (?:s|min))', depth)
               for depth in depths), depths
    # Results-only controls wait for results, on their own stage.
    assert not page.locator("#btn-roll-similar").is_visible()
    assert not page.locator("#btn-toggle-shortlist-filters").is_visible()
    assert page.locator("#seed-grid button").count() == 0
    # The compact Describe column puts this picture below the form. The
    # live map can wait for its visibility observer before drawing.
    land_picture = page.locator('#brief-reading-land-img')
    land_picture.scroll_into_view_if_needed()
    expect(land_picture).to_be_in_viewport()
    live = page.locator('#brief-reading-live-note[data-state="ready"]')
    live.wait_for(state='visible')
    assert 'drawn from your brief' in live.inner_text()
    page.wait_for_function("""() => {
      const image = document.querySelector('#brief-reading-land-img[data-live="1"]');
      return image?.complete && image.naturalWidth > 0;
    }""")
    page.locator('#create-step-candidates').click()
    stage('candidates').wait_for(state='visible')
    page.locator('#seed-grid .interaction-state-label').filter(has_text='Ready to search').wait_for(state='visible')
    assert 'Nothing here yet' not in page.locator('#seed-grid').inner_text()
    page.locator('#create-step-describe').click()
    stage('describe').wait_for(state='visible')

    page.locator("#brief-thesis").fill(
        "A warm inner sea connects rival ports beneath a glaciated north.")
    # With a brief, the search is the one brass action; the step bar stays
    # on Describe until the author moves, and its model says the search is
    # next.
    assert "btn-primary" in (page.locator(
        "#btn-roll-batch").get_attribute("class") or "")
    assert "btn-primary" not in (page.locator(
        "#btn-quick-preview").get_attribute("class") or "")
    assert "btn-primary" not in (page.locator(
        "#btn-generate-full").get_attribute("class") or "")
    assert current() == "Describe"
    assert page.locator("#create-steps").get_attribute(
        "data-create-step") == "candidates"
    # The reading stands beside the brief.
    page.locator("#brief-reading .thesis-reading-head").wait_for(state="visible")

    # "I have a seed" opens the merged Build view with the seed field.
    page.locator("#create-step-build").click()
    stage("build").wait_for(state="visible")
    assert current() == "Build"
    assert page.locator("#header-seed-input").evaluate(
        "element => document.activeElement === element")
    assert page.locator("#create-seed-path").is_visible()
    page.locator("#header-seed-input").fill("")
    page.locator("#create-seed-hint").filter(
        has_text="Enter a whole-number seed").wait_for(state="visible")
    assert page.locator("#header-seed-input").get_attribute(
        "aria-invalid") == "true"
    # The merged Build view keeps the invalid seed reachable for correction.
    assert page.locator("#create-step-build").get_attribute("aria-disabled") == "false"
    page.get_by_role("button", name="Preview this seed", exact=True).click()
    assert page.locator("#header-seed-input").evaluate(
        "element => document.activeElement === element")
    page.locator("#header-seed-input").fill("0")
    page.locator("#create-seed-hint").filter(has_text="Enter").wait_for(state="hidden")
    assert page.locator("#header-seed-input").get_attribute(
        "aria-invalid") == "false"
    assert page.locator("#create-step-build").get_attribute("aria-disabled") == "false"
    page.locator("#header-seed-input").fill("60613")
    page.get_by_role("button", name="Preview this seed", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    # Preview generation now includes the graphical physical-map pass.  Eight
    # release-gate shards can keep every performance core busy, so keep this a
    # bounded product wait without treating the old 30-second machine timing
    # as part of the user-facing contract.
    page.locator("#candidate-preview-status").filter(
        has_text="Approximate preview ready.").wait_for(
            state="visible", timeout=90_000)
    assert page.locator("#candidate-preview-title").inner_text() == (
        "Candidate #60613 · not saved")
    assert page.locator("#active-world-badge").inner_text() == (
        "Approximate Preview")
    # The old map header that carried this badge is gone from the map-first
    # shell; the candidate context above already says the preview is unsaved.
    assert page.locator("#btn-open-sculptor").is_disabled()
    assert page.locator("#candidate-preview-generate").is_enabled()

    page.locator(
        '#candidate-preview-context [data-open-tab="explorer"]').click()
    page.locator("#tab-explorer.active").wait_for(state="visible")
    # Back on the step the author left, with the seed they previewed.
    stage("build").wait_for(state="visible")
    assert current() == "Build"
    # Previewing one seed is the known-seed path: building that seed is next,
    # and the Build sheet is one statement of what it builds, what it makes
    # and costs, and where it is saved.
    assert "btn-primary" in (page.locator(
        "#btn-generate-full").get_attribute("class") or "")
    assert "btn-primary" not in (page.locator(
        "#btn-quick-preview").get_attribute("class") or "")
    assert not page.locator("#btn-roll-batch").is_visible()
    stage("build").wait_for(state="visible")
    assert current() == "Build"
    assert page.locator("#create-build-details").is_visible()
    assert page.locator("#create-build-lead").inner_text() == "Your world"
    assert page.locator("#header-seed-input").input_value() == "60613"
    assert page.locator("#create-contract-inputs").inner_text().startswith(
        "“A warm inner sea connects rival ports")
    page.locator("#create-build-location").filter(
        has_text="worlds").wait_for(state="visible")
    # What to make is one choice; the purpose chose Quick, and each choice
    # carries its own measured time and memory.
    assert page.locator("#create-make-quick").is_checked()
    assert "is-selected" in (page.locator(
        ".create-make-option:has(#create-make-quick)").get_attribute("class") or "")
    page.locator('[data-make-memory="quick"]').filter(
        has_text="memory").wait_for(state="visible")
    for choice in ("sketch", "quick", "full", "atlas"):
        assert page.locator(f'[data-make-cost="{choice}"]').inner_text().strip()
    page.locator("#create-build-output").filter(
        has_text="Saved half-resolution world").wait_for(state="visible")
    page.locator("#create-build-cost").filter(has_text="free").wait_for(
        state="visible")
    assert page.locator("#btn-generate-full").inner_text().strip() == "Create Quick world"
    # Atlas settings remain reachable in the merged options pane, and
    # switching output leaves the world preview where it was.
    # Where the preview sits in the page, not on screen: on a phone the click
    # and the scroll to the atlas options move the view, not the preview.
    placed = '''el => {
      const box = el.getBoundingClientRect();
      let x = box.left + scrollX, y = box.top + scrollY;
      for (let node = el.parentElement; node; node = node.parentElement) {
        x += node.scrollLeft; y += node.scrollTop;
      }
      return {x, y, width: box.width, height: box.height};
    }'''
    picture = page.locator('.create-choose-map').evaluate(placed)
    page.locator('.create-make-option:has(#create-make-atlas)').click()
    assert page.locator('#header-atlas-options').is_visible()
    page.locator('#header-atlas-edition').scroll_into_view_if_needed()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert page.locator('.create-choose-map').evaluate(placed) == picture
    page.locator('.create-make-option:has(#create-make-quick)').click()
    assert not page.locator('#header-atlas-options').is_visible()
    typography = page.evaluate("""() => Object.fromEntries(Object.entries({
      route:'.create-route-context',
      field:'.create-seed-field > span',
      lead:'#create-build-lead',
      make:'.create-make-option > strong',
      cost:'[data-make-cost="quick"]',
      facts:'#create-build-output',
    }).map(([name, selector]) => [name,
      parseFloat(getComputedStyle(document.querySelector(selector)).fontSize)]))""")
    assert typography["route"] >= 11
    assert typography["field"] >= 11
    assert typography["lead"] >= 18
    assert typography["make"] >= 12
    assert typography["cost"] >= 11
    assert typography["facts"] >= 12
    # The run's details fold; it opens in place.
    assert not page.locator("#create-cost-details").evaluate(
        "element => element.open")
    page.locator("#create-cost-details > summary").click()
    # The run's check is filled in when /api/creation-checklist answers,
    # which on a loaded machine is after the click returns.
    from playwright.sync_api import expect
    expect(page.locator("#create-generation-preflight")).to_be_visible()
    expect(page.locator("#create-primary-note").filter(
        has_text="720 × 360 grid")).to_be_visible()
    # Choosing the atlas writes the switch the run reads, and its plates
    # and world detail join the generation options, open in place.
    page.locator(".create-make-option:has(#create-make-atlas)").click()
    assert page.locator("#header-atlas").is_checked()
    assert page.locator("#btn-generate-full").inner_text().strip() == "Generate publication atlas"
    page.locator("#composer-options > summary").click()
    assert page.locator("#header-tier-full").is_visible()
    assert page.locator("#header-atlas-world").is_visible()
    page.locator(".create-make-option:has(#create-make-quick)").click()
    assert not page.locator("#header-atlas").is_checked()
    assert page.locator("#header-tier-quick").is_checked()
    assert not page.locator("#header-tier-quick").is_visible()
    assert not page.locator("#header-atlas-world").is_visible()
    assert page.locator("#header-lake-display-profile").is_visible()
    # Generate stays on screen at the step's foot.
    assert page.locator("#btn-generate-full").evaluate("""el => {
      const r = el.getBoundingClientRect();
      return r.top >= 0 && r.bottom <= innerHeight; }""")

    # A reload lands on the same step, with the seed path it was on.
    atlas_page.reload()
    atlas_page.open_workspace("create", "explorer")
    stage("build").wait_for(state="visible")
    assert current() == "Build"

    # Back returns directly to Describe, and the seed path can reopen Build.
    page.locator("#btn-create-back-build").click()
    stage("describe").wait_for(state="visible")
    assert page.locator("#brief-thesis").input_value().startswith("A warm inner sea")
    atlas_page.open_create_step("build")
    page.locator("#btn-create-seed-exit").click()
    stage("describe").wait_for(state="visible")
    assert "btn-primary" in (page.locator(
        "#btn-roll-batch").get_attribute("class") or "")
    assert not page.locator("#create-build-details").is_visible()
    assert page.locator("#create-step-build").get_attribute("aria-disabled") == "false"
    assert page.locator("#create-route-title").inner_text().endswith(
        "Writing and world building")


def test_a_library_start_card_opens_create_on_its_route(atlas_page):
    """Choosing how to begin in the Library is the answer, so Create does
    not ask it again: a first visit is asked only what the world is for, and
    an author who has answered that lands straight on the route."""
    page = atlas_page.page
    atlas_page.open_workspace("home", "archive")
    page.locator("#tab-archive [data-open-import]").click()
    page.locator("#tab-explorer.active").wait_for(state="visible")
    page.locator("#create-start-question").filter(
        has_text="What is this world for?").wait_for(state="visible")
    assert page.locator("#create-start-note").inner_text().startswith(
        "Import my existing map.")
    page.get_by_role("button", name="Running a game").click()
    page.locator("#tab-explorer[data-create-path='import']").wait_for(
        state="attached")
    page.locator("#heightfield-drop").wait_for(state="visible")
    assert page.locator(
        '#create-steps [aria-current="step"] .create-step-name').inner_text() == (
        "Import or draw")

    atlas_page.open_workspace("home", "archive")
    page.locator('#tab-archive [data-create-choice="generate"]').click()
    page.locator("#tab-explorer[data-create-path='generate']").wait_for(
        state="attached")
    assert not page.locator("#create-start").is_visible()
    assert page.locator("#create-route-title").inner_text() == (
        "Generate a new world · Running a game")

    atlas_page.open_workspace("home", "archive")
    page.locator('#tab-archive [data-open-draw]').click()
    page.locator('#world-canvas-canvas').wait_for(state='visible')
    page.locator('#world-canvas-close').click()
    atlas_page.open_workspace("home", "archive")
    page.locator('.home-start-card[data-open-tab="history"]').click()
    page.locator('#tab-history.active').wait_for(state='visible')


def test_two_custom_tongues_survive_reload_and_the_next_brief_collection(atlas_page):
    page = atlas_page.page
    page.evaluate("""() => {
      const brief = JSON.parse(localStorage.getItem('fantasymap.worldBrief') || '{}');
      brief.topology = brief.topology || {archetype:'balanced'};
      brief.naming = {...(brief.naming || {}), family_count:[2,2], tongues:[
        {id:'valric',name:'Valric',flavours:{french:2,latin:1},samples:[]},
        {id:'skeldic',name:'Skeldic',flavours:{norse:2,old_english:1},samples:[]}],
        allowed_families:['tongue:valric','tongue:skeldic'],forbidden_families:[]};
      localStorage.setItem('fantasymap.worldBrief', JSON.stringify(brief));
    }""")
    atlas_page.reload()
    page.wait_for_function("document.querySelectorAll('#brief-family-allowed option[data-tongue]').length === 2")
    selected = page.locator("#brief-family-allowed").evaluate(
        "el => Array.from(el.selectedOptions, option => option.value)")
    assert selected == ["tongue:valric", "tongue:skeldic"]
    # This is the same collector used by search and generation requests.
    brief = page.evaluate("collectBrief()")
    assert brief["naming"]["allowed_families"] == selected
    atlas_page.reload()
    page.wait_for_function("document.querySelectorAll('#brief-family-allowed option[data-tongue]').length === 2")
    assert page.locator("#brief-family-allowed").evaluate(
        "el => Array.from(el.selectedOptions, option => option.value)") == selected


def test_a_tongue_spelled_in_its_own_sounds_previews_names_in_them(atlas_page):
    """"Specify the letters used and syllable construction; 'str' would be
    one consonant and 'ei' one vowel." The card takes the letters and shapes
    as typed, says what it cannot use, and names places in nothing else."""
    import re
    page = atlas_page.page
    page.evaluate("switchTab('explorer')")
    page.locator('#tab-explorer.active').wait_for(state='visible')
    page.evaluate("tonguesDomain.add({name: 'Strakish', flavours: {norse: 2}})")
    card = page.locator('.tongue-card').last
    card.scroll_into_view_if_needed()
    sounds = card.locator('details.tongue-sounds')
    if not sounds.evaluate('el => el.open'):
        sounds.locator('summary').click()
    card.locator('[data-tongue-sound="consonants"]').fill('k t str sh r l v n')
    card.locator('[data-tongue-sound="vowels"]').fill('a e i o ei')
    card.locator('[data-tongue-sound="groups"]').fill('N = m n')
    card.locator('[data-tongue-sound="syllables"]').fill('CV CVC (C)V(N) CVQ')
    card.locator('.tongue-warnings em').filter(has_text='uses Q').wait_for()
    page.wait_for_function("""() => {
      const card = [...document.querySelectorAll('.tongue-card')].at(-1);
      return card.querySelectorAll('.tongue-names strong').length >= 6;
    }""")
    from world import names, tongues
    scaffolding = {word.lower() for words in list(tongues._GENERIC_DEFAULT.values())
                   + list(names.Language.POSSESSIVE_HEADS.values()) for word in words}
    scaffolding |= {"the", "of", "s"}
    spelled = re.compile(r'^(str|sh|ei|[ktrlvnmaeio])+$')
    for name in card.locator('.tongue-names strong').all_inner_texts():
        invented = [word for word in re.findall(r"[A-Za-z]+", name)
                    if word.lower() not in scaffolding]
        assert invented, name
        for word in invented:
            assert spelled.match(word.lower()), name
    stored = page.evaluate(
        "JSON.parse(localStorage.getItem('fantasymap.worldBrief')).naming.tongues.at(-1).sounds")
    assert stored['consonants'] == 'k t str sh r l v n'


def _own_step(page):
    # An optional step says so under its name; read it as one line.
    return " ".join(page.locator(
        '#create-steps [aria-current="step"] .create-step-name').inner_text().split())


def _attach_relief(page):
    from pathlib import Path

    page.get_by_role('button', name='Generate a new world').click()
    page.get_by_role('button', name='Writing and world building').click()
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    source = Path(__file__).resolve().parents[2] / 'docs' / 'screenshots' / 'world-relief.png'
    page.locator('#terrain-heightfield-file').set_input_files(source)
    page.locator('[data-confirm-import]').wait_for(timeout=30_000)


def test_an_attached_map_is_named_in_create_and_leaves_from_there(atlas_page):
    """Import or draw, confirm the coastline, build: the map is named on the
    Build sheet where the seed would be, Build waits for its coastline, going
    back keeps it, and Remove map returns to the first step.

    The map survives the run it was brought in for, so a later Generate either
    rebuilt the same imported world or refused to start -- and the only
    control that could drop it sat on the settings panel, hidden behind the
    view switch while the map review was on screen.
    """
    page = atlas_page.page
    atlas_page.open_workspace('create', 'explorer')
    _attach_relief(page)
    # Attaching a map is step 2: its coastline. Build waits for it.
    assert _own_step(page) == 'Coastline'
    build = page.locator('#create-step-own-build')
    assert build.get_attribute('aria-disabled') == 'true'
    # The review carries its own way out, and nothing that generates.
    assert page.locator('[data-import-remove]').is_visible()
    assert page.locator('#btn-import-generate').count() == 0
    assert not page.locator('[data-import-continue]').is_visible()

    # Step 1 again: the doors, with the map and its reading kept. The choice
    # has no step bar; its own Continue goes back to the coastline.
    atlas_page.open_create_step('map')
    assert page.locator('#heightfield-drop').is_visible()
    assert not page.locator('[data-confirm-import]').is_visible()
    assert page.evaluate('state.terrainImportUpload.name') == 'world-relief.png'
    assert page.locator('#create-steps').is_hidden()
    page.locator('#btn-create-doors-next').click()
    page.locator('[data-confirm-import]').wait_for(state='visible')
    assert page.locator('#create-steps').is_visible()

    # Confirming is the step's answer: the next page opens, and from there
    # (or any page after it) Build, which names the map.
    page.locator('[data-confirm-import]').click()
    page.locator('#create-steps [data-create-step="placement"][data-step-state="current"]').wait_for()
    assert _own_step(page) == 'On the planet'
    page.locator('[data-import-continue]').click()
    page.locator('#create-stage-build').wait_for(state='visible')
    assert _own_step(page) == 'Build'
    row = page.locator('#create-foundation-map')
    row.wait_for(state='visible')
    assert page.locator('#create-build-lead').inner_text() == 'Your map'
    assert page.locator('#create-foundation-name').inner_text() == 'world-relief.png'
    assert page.locator('#create-foundation-state').inner_text() == 'coastline confirmed'
    assert not page.locator('#create-world-seed').is_visible()
    assert 'world-relief' not in page.locator('#create-contract-inputs').inner_text()
    assert page.locator('#btn-create-back-build').inner_text() == "← Candidates"

    # Back is the step before Build: the versions of the world the map
    # could become, which the author may pass by.
    page.locator('#btn-create-back-build').click()
    page.locator('#create-stage-choices').wait_for(state='visible')
    # The current step drops "optional" on a phone so the seven steps fit
    # (f2f56d01); a wider window names it whole.
    compact = atlas_page.viewport['name'] == 'compact'
    assert _own_step(page) == ("Candidates" if compact else "Candidates optional")
    atlas_page.open_create_step('review')
    assert page.locator('[data-confirm-import]').is_disabled()
    page.locator('[data-import-continue]').click()
    page.locator('#create-stage-build').wait_for(state='visible')

    # Remove map, from Build: back to step 1, with nothing attached.
    page.locator('#btn-create-remove-map').click()
    page.locator('#text-input-submit').click()
    page.locator('#heightfield-drop').wait_for(state='visible')
    assert page.evaluate('state.terrainImportUpload') is None
    assert _own_step(page) == 'Import or draw'
    assert page.locator('#create-steps').is_hidden()
    assert build.get_attribute('aria-disabled') == 'true'
    assert page.locator('#create-step-review').get_attribute('aria-disabled') == 'true'


def test_confirmed_import_returns_to_the_generation_controls(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace('create', 'explorer')
    _attach_relief(page)
    # Removing it from the review returns to step 1 as well.
    page.locator('[data-import-remove]').click()
    page.locator('#text-input-submit').click()
    page.locator('#heightfield-drop').wait_for(state='visible')
    assert _own_step(page) == 'Import or draw'
    from pathlib import Path
    source = Path(__file__).resolve().parents[2] / 'docs' / 'screenshots' / 'world-relief.png'
    page.locator('#terrain-heightfield-file').set_input_files(source)
    page.locator('[data-confirm-import]').wait_for(state='visible', timeout=30_000)
    assert _own_step(page) == 'Coastline'
    page.locator('[data-confirm-import]').click()
    page.locator('#tab-explorer.active').wait_for(state='visible')
    # The coastline's answer opens the next page; Build is one click on.
    page.locator('[data-import-continue]').click()
    page.locator('#create-stage-build').wait_for(state='visible')
    generate = page.get_by_role('button', name='Create Quick world', exact=True)
    assert generate.is_enabled()
    assert 'btn-primary' in (generate.get_attribute('class') or '')
    assert page.evaluate('state.terrainImportUpload.interpretation.confirmed')


def test_advanced_settings_edits_undo_redo_and_survive_a_reset(atlas_page):
    page = _open_advanced(atlas_page)
    # The group on screen; the list beside it opens the others.
    control = page.locator(
        '#settings-body [data-settings-group]:not([hidden]) input[type="number"][data-setting]').first
    control.wait_for(state="attached")
    name = control.get_attribute("data-setting")
    undo, redo = page.locator("#btn-settings-undo"), page.locator("#btn-settings-redo")
    assert undo.is_disabled() and redo.is_disabled()
    original = control.input_value()
    changed = str(int(float(control.get_attribute("min") or 0)) + 1) if original != str(
        int(float(control.get_attribute("min") or 0)) + 1) else str(int(float(original)) + 1)
    control.scroll_into_view_if_needed()
    control.fill(changed)
    control.dispatch_event("change")
    page.wait_for_function("() => !document.getElementById('btn-settings-undo').disabled")
    assert undo.get_attribute("aria-description").startswith("Undo changing ")
    undo.click()
    page.wait_for_function(
        "name => String(state.settingsValues[name]) === String(state.settingsBaseline[name])", arg=name)
    fresh = page.locator(f'#settings-body [data-setting="{name}"]')
    assert float(fresh.input_value()) == float(original)
    assert redo.is_enabled()
    redo.click()
    page.wait_for_function(
        "([name, value]) => Number(state.settingsValues[name]) === Number(value)", arg=[name, changed])
    # Reset to preset is one more step, and Undo brings the changes back.
    page.locator("#btn-settings-reset").scroll_into_view_if_needed()
    page.locator("#btn-settings-reset").click()
    confirm = page.get_by_role("button", name="Discard changes", exact=True)
    confirm.wait_for(state="visible")
    confirm.click()
    page.wait_for_function(
        "name => String(state.settingsValues[name]) === String(state.settingsBaseline[name])", arg=name)
    assert undo.get_attribute("aria-description") == "Undo returning to the starting values"
    undo.click()
    page.wait_for_function(
        "([name, value]) => Number(state.settingsValues[name]) === Number(value)", arg=[name, changed])



@pytest.mark.parametrize("group, attribute, value", [
    ("#preset-pills", "data-preset", "pangaea"),
    ("#planet-pills", "data-profile", "high_obliquity"),
])
def test_every_world_shape_pill_explains_itself_on_hover(
        atlas_page, group, attribute, value):
    """A tester found the geography row had no word on what each type makes.

    Every pill in both rows carries a hover line from its preset's own entry,
    and it reaches the screen through the one shared tooltip: ui-hints moves
    the native title into data-tip, so the browser's own tooltip never shows,
    and the disabled-reason surface stays silent beside it.
    """
    from world.planet_classes import catalog

    shapes = catalog()
    tips = {row["id"]: row["tip"] for row in shapes["geographies"]}
    tips.update({row["profile_id"]: row["tip"]
                 for row in shapes["planet_profiles"]})

    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    pills = page.locator(f"{group} .pill-btn")
    pills.first.wait_for(state="attached")
    # Every pill, not just the one hovered: a row where one type explains
    # itself and its neighbours do not is the report this answers.
    described = dict(pills.evaluate_all(
        f"els => els.map(el => [el.getAttribute('{attribute}'),"
        " el.dataset.tip || el.title || ''])"))
    assert described == {key: tips[key] for key in described}, described
    assert value in described

    # Each row stands in its own brief section (Land, Planet).
    page.evaluate("id => window.AtlasCreateWorkspaceController.revealStageOf("
                  "document.getElementById(id))", group[1:])
    pill = page.locator(f'{group} .pill-btn[{attribute}="{value}"]')
    pill.scroll_into_view_if_needed()
    pill.hover()
    page.wait_for_function("""tip => {
      const hint = document.getElementById('ui-tip');
      return hint?.classList.contains('is-visible') && hint.textContent.includes(tip);
    }""", arg=tips[value])
    shown = page.evaluate("""() => {
      const hint = document.getElementById('ui-tip');
      const reason = document.getElementById('disabled-action-tooltip');
      return {
        hint: hint && hint.classList.contains('is-visible') ? hint.textContent : null,
        reason: reason && !reason.classList.contains('hidden') ? reason.textContent : null,
      };
    }""")
    assert shown["hint"] and tips[value] in shown["hint"], shown
    assert shown["reason"] is None, shown
    assert pill.get_attribute("title") is None, (
        "the native title must be handed to ui-hints, or two tooltips stack")
