"""Contract tests for CartoVox's shared interaction-state language."""

from app_composition_probe import run_app_section, run_app_sections, run_workspace_boot_probe


import json
from pathlib import Path
import re
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "web" / "interaction-state.js"
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
MAP_EXPORTS = (ROOT / "web" / "map-exports.js").read_text(encoding="utf-8")
CANDIDATE_RESULTS = (ROOT / "web" / "candidate-results.js").read_text(
    encoding="utf-8")
GENERATION_JOBS = (ROOT / "web" / "generation-jobs.js").read_text(
    encoding="utf-8")
GENERATION_RUNNER = (ROOT / "web" / "generation-runner.js").read_text(
    encoding="utf-8")
WORLD_DASHBOARD = (ROOT / "web" / "world-dashboard.js").read_text(
    encoding="utf-8")
LANDS = (ROOT / "web" / "lands-browser.js").read_text(encoding="utf-8")
EDITOR = (ROOT / "web" / "editor.js").read_text(encoding="utf-8")
SETTINGS = (ROOT / "web" / "app-settings.js").read_text(encoding="utf-8")
SMOKE = (ROOT / "desktop" / "build" / "smoke_frozen_app.py").read_text(
    encoding="utf-8")


def run_node(expression):
    script = f"""
const states = require({json.dumps(str(MODULE))});
const result = (() => {{ {expression} }})();
process.stdout.write(JSON.stringify(result));
"""
    result = subprocess.run(
        ["node", "-e", script], check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


class InteractionStateModuleTests(unittest.TestCase):
    def test_notice_region_is_named_and_rows_keep_their_announcement_roles(self):
        result = run_node("""
          globalThis.AtlasInterfaceLanguage = {t:key => key === 'Remove this message from the screen.'
            ? 'Diese Meldung vom Bildschirm entfernen.' : key};
          const nodes = new Map();
          const makeNode = () => ({attrs:{}, children:[],
            setAttribute(name,value){this.attrs[name]=value;},
            appendChild(child){this.children.push(child); if(child.id)nodes.set(child.id,child);},
            querySelector(){return null;}});
          const doc={body:makeNode(), createElement:makeNode,
            getElementById:id=>nodes.get(id)};
          states.notify(doc,{kind:'completed',title:'Saved'},{duration:0});
          states.notify(doc,{kind:'failed',title:'Failed'},{duration:0});
          return {hosts:doc.body.children.length, attrs:doc.body.children[0].attrs,
            roles:doc.body.children[0].children.map(row=>row.attrs.role),
            dismissHints:doc.body.children[0].children.map(row=>row.innerHTML.includes(
              'data-tip="Diese Meldung vom Bildschirm entfernen."') && row.innerHTML.includes(
              'data-i18n-attrs="aria-label data-tip"'))};
        """)
        self.assertEqual(result, {'hosts': 1,
            'attrs': {'role': 'region', 'aria-label': 'CartoVox status messages',
                      'data-i18n-attrs': 'aria-label', 'data-i18n-aria-label': 'CartoVox status messages'},
            'roles': ['status', 'alert'], 'dismissHints': [True, True]})

    def test_all_deliberate_states_share_one_contract(self):
        kinds = run_node("return states.KINDS;")
        self.assertEqual(
            list(kinds),
            ["empty", "loading", "unavailable", "failed", "deferred",
             "retrying", "completed"],
        )
        self.assertTrue(all(row["label"] for row in kinds.values()))

    def test_markup_is_semantic_escaped_and_state_specific(self):
        rows = run_node("""
          return Object.keys(states.KINDS).map(kind => ({
            kind,
            html: states.markup({
              kind, title: '<unsafe>', detail: 'Measured & saved'
            })
          }));
        """)
        for row in rows:
            self.assertIn(
                f'data-interaction-state="{row["kind"]}"', row["html"])
            self.assertIn("&lt;unsafe&gt;", row["html"])
            self.assertNotIn("<unsafe>", row["html"])
            expected_role = "alert" if row["kind"] == "failed" else "status"
            self.assertIn(f'role="{expected_role}"', row["html"])

    def test_actions_keep_verb_copy_and_safe_dataset_attributes(self):
        html = run_node("""
          return states.markup({
            kind: 'empty', title: 'No candidates',
            action: {
              label: 'Show all candidates',
              dataset: {uiAction: 'reset-candidate-filter', openTab: 'explorer'},
            }
          });
        """)
        self.assertIn(">Show all candidates</button>", html)
        self.assertIn('data-ui-action="reset-candidate-filter"', html)
        self.assertIn('data-open-tab="explorer"', html)

    def test_estimate_confidence_is_explicit_and_conservative(self):
        result = run_node("""
          return [
            states.estimateConfidence(5, 100),
            states.estimateConfidence(30, 100),
            states.estimateConfidence(80, 100),
            states.estimateConfidence(80, null),
          ];
        """)
        self.assertEqual(result, ["low", "medium", "high", None])

    def test_disabling_a_control_explains_and_then_restores_it(self):
        result = run_node("""
          const attrs = new Map([['title', 'Original action title']]);
          const control = {
            id: 'travel-solve', disabled: false, dataset: {}, textContent: 'Calculate',
            setAttribute(name, value) { attrs.set(name, String(value)); },
            getAttribute(name) { return attrs.has(name) ? attrs.get(name) : null; },
            removeAttribute(name) { attrs.delete(name); }
          };
          states.setDisabled(control, true,
            'Open a world and choose two places first.');
          const disabled = {
            value: control.disabled,
            reason: control.dataset.disabledReason,
            title: attrs.get('title'),
            described: attrs.get('aria-description'),
          };
          states.setDisabled(control, false);
          return {disabled, enabled: {
            value: control.disabled,
            title: attrs.get('title'),
            reason: control.dataset.disabledReason || null,
          }};
        """)
        self.assertTrue(result["disabled"]["value"])
        self.assertEqual(
            result["disabled"]["reason"],
            "Open a world and choose two places first.",
        )
        self.assertEqual(
            result["disabled"]["described"], result["disabled"]["reason"])
        self.assertFalse(result["enabled"]["value"])
        self.assertEqual(result["enabled"]["title"], "Original action title")
        self.assertIsNone(result["enabled"]["reason"])

    def test_a_re_enabled_control_gets_its_own_description_back(self):
        result = run_node("""
          const make = described => {
            const attrs = new Map(described ? [['aria-description', described]] : []);
            return {attrs, control: {
              id: 'ring-inset', disabled: false, dataset: {}, textContent: '',
              setAttribute(name, value) { attrs.set(name, String(value)); },
              getAttribute(name) { return attrs.has(name) ? attrs.get(name) : null; },
              removeAttribute(name) { attrs.delete(name); }
            }};
          };
          const help = make('How far the field stands in from each edge.');
          states.setDisabled(help.control, true, 'Choose a field first.');
          const whileDisabled = help.attrs.get('aria-description');
          // The reason changes its words while the control waits.
          states.setDisabled(help.control, true, 'Pick a transparent field first.');
          states.setDisabled(help.control, false);
          const restored = help.attrs.get('aria-description');
          // Help written while the control is already disabled is kept too.
          const late = make(null);
          states.setDisabled(late.control, true, 'Choose a field first.');
          late.attrs.set('aria-description', 'Help that came later.');
          states.setDisabled(late.control, true, 'Choose a field first.');
          states.setDisabled(late.control, false);
          // A control with no description of its own has none afterwards.
          const bare = make(null);
          states.setDisabled(bare.control, true, 'Choose a field first.');
          states.setDisabled(bare.control, false);
          // Enabling a control that was never disabled keeps its description.
          const never = make('Its own words.');
          states.setDisabled(never.control, false);
          // Its own tip is its reason when it has none (reasonFor): the
          // description still comes back, word for word the same.
          const tipped = make('Stands in from each edge.');
          tipped.attrs.set('data-tip', 'Stands in from each edge.');
          states.setDisabled(tipped.control, true);
          const tippedReason = tipped.control.dataset.disabledReason;
          states.setDisabled(tipped.control, false);
          return {whileDisabled, restored, late: late.attrs.get('aria-description'),
                  tippedReason, tipped: tipped.attrs.get('aria-description'),
                  bare: bare.attrs.has('aria-description'),
                  never: never.attrs.get('aria-description'),
                  kept: help.control.dataset.originalDisabledDescription || null};
        """)
        self.assertEqual(result["whileDisabled"], "Choose a field first.")
        self.assertEqual(result["restored"], "How far the field stands in from each edge.")
        self.assertEqual(result["late"], "Help that came later.")
        self.assertFalse(result["bare"])
        self.assertEqual(result["never"], "Its own words.")
        self.assertIsNone(result["kept"])
        self.assertEqual(result["tippedReason"], "Stands in from each edge.")
        self.assertEqual(result["tipped"], "Stands in from each edge.")

    def test_name_opacity_says_it_waits_for_a_name_background(self):
        # Menu check (region maps): the slider said only "becomes available
        # when its required inputs are ready".
        result = run_node("""
          const attrs = new Map();
          const control = {
            id: 'map-name-opacity', disabled: false, dataset: {}, textContent: '',
            setAttribute(name, value) { attrs.set(name, String(value)); },
            getAttribute(name) { return attrs.has(name) ? attrs.get(name) : null; },
            removeAttribute(name) { attrs.delete(name); }
          };
          states.setDisabled(control, true);
          return {reason: control.dataset.disabledReason, described: attrs.get('aria-description')};
        """)
        self.assertEqual(result["reason"], "Set Name background to On to choose how solid it is.")
        self.assertEqual(result["described"], result["reason"])

    def test_a_book_less_manuscript_says_how_to_start_a_book(self):
        result = run_node("""
          const attrs = new Map();
          const control = {
            id: 'manuscript-new-chapter', disabled: false, dataset: {}, textContent: 'Add chapter',
            setAttribute(name, value) { attrs.set(name, String(value)); },
            getAttribute(name) { return attrs.has(name) ? attrs.get(name) : null; },
            removeAttribute(name) { attrs.delete(name); }
          };
          states.setDisabled(control, true);
          return control.dataset.disabledReason;
        """)
        self.assertEqual(result, "Start a book with New book first.")

    def test_a_busy_icon_button_shows_a_spinner_and_no_words(self):
        script = f"""
const states = require({json.dumps(str(MODULE))});
const makeNode = (tag, text = '') => {{
  const attrs = new Map(), classes = new Set();
  return {{ tag, childNodes: text ? [{{ text }}] : [], dataset: {{}}, disabled: false,
    get textContent() {{ return this.childNodes.map(node => node.text || node.textContent || '').join(''); }},
    set textContent(value) {{ this.childNodes = [{{ text: value }}]; }},
    classList: {{ add: name => classes.add(name), remove: name => classes.delete(name) }},
    setAttribute(name, value) {{ attrs.set(name, String(value)); }},
    getAttribute(name) {{ return attrs.has(name) ? attrs.get(name) : null; }},
    removeAttribute(name) {{ attrs.delete(name); }},
    replaceChildren(...nodes) {{ this.childNodes = nodes; }},
    insertBefore(node) {{ this.childNodes.unshift(node); }},
    get firstChild() {{ return this.childNodes[0]; }} }};
}};
const doc = {{ createElement: tag => makeNode(tag) }};
const icon = makeNode('button');
icon.childNodes = [{{ tag: 'svg' }}];
const worded = makeNode('button', 'Save');
let during;
states.track(doc, async () => {{
  during = {{ icon: icon.childNodes.map(node => node.className || node.tag),
             worded: worded.childNodes.map(node => node.className || node.text) }};
}}, {{ control: [icon, worded], working: 'Renaming…' }}).then(() => {{
  process.stdout.write(JSON.stringify({{ during,
    after: icon.childNodes.map(node => node.tag), word: worded.textContent }}));
}});
"""
        result = json.loads(subprocess.run(["node", "-e", script], check=True,
                                           capture_output=True, text=True).stdout)
        self.assertEqual(result["during"]["icon"], ["busy-spinner"])
        self.assertEqual(result["during"]["worded"], ["busy-spinner", "busy-label"])
        self.assertEqual(result["after"], ["svg"])
        self.assertEqual(result["word"], "Save")

    def test_a_focused_busy_button_is_held_not_disabled(self):
        """A natively disabled button drops the keyboard's focus to the page:
        the one with the focus is held by aria-disabled, its presses are
        swallowed, and both come off when the work ends."""
        script = f"""
const states = require({json.dumps(str(MODULE))});
const makeNode = (tag, text = '') => {{
  const attrs = new Map(), classes = new Set();
  return {{ tag, childNodes: text ? [{{ text }}] : [], dataset: {{}}, disabled: false,
    get textContent() {{ return this.childNodes.map(node => node.text || node.textContent || '').join(''); }},
    set textContent(value) {{ this.childNodes = [{{ text: value }}]; }},
    classList: {{ add: name => classes.add(name), remove: name => classes.delete(name) }},
    setAttribute(name, value) {{ attrs.set(name, String(value)); }},
    getAttribute(name) {{ return attrs.has(name) ? attrs.get(name) : null; }},
    removeAttribute(name) {{ attrs.delete(name); }},
    replaceChildren(...nodes) {{ this.childNodes = nodes; }},
    insertBefore(node) {{ this.childNodes.unshift(node); }},
    contains(node) {{ return node === this; }},
    closest(selector) {{ return selector === '[data-busy-held]' && this.dataset.busyHeld ? this : null; }},
    get firstChild() {{ return this.childNodes[0]; }} }};
}};
const listeners = {{}};
const doc = {{ createElement: tag => makeNode(tag), body: null,
  addEventListener(type, fn) {{ listeners[type] = fn; }} }};
const focused = makeNode('button', 'Save');
const other = makeNode('button', 'Apply');
doc.activeElement = focused;
const press = target => {{
  let stopped = false;
  listeners.click?.({{ type: 'click', target, preventDefault() {{ stopped = true; }},
    stopImmediatePropagation() {{}} }});
  return stopped;
}};
let during;
states.track(doc, async () => {{
  during = {{ disabled: focused.disabled, aria: focused.getAttribute('aria-disabled'),
    busy: focused.getAttribute('aria-busy'), swallowed: press(focused),
    other: other.disabled }};
}}, {{ control: [focused, other], working: 'Saving…' }}).then(() => {{
  process.stdout.write(JSON.stringify({{ during, after: {{
    disabled: focused.disabled, aria: focused.getAttribute('aria-disabled'),
    held: focused.dataset.busyHeld || null, swallowed: press(focused), other: other.disabled }} }}));
}});
"""
        result = json.loads(subprocess.run(["node", "-e", script], check=True,
                                           capture_output=True, text=True).stdout)
        self.assertEqual(result["during"], {
            "disabled": False, "aria": "true", "busy": "true", "swallowed": True, "other": True})
        self.assertEqual(result["after"], {
            "disabled": False, "aria": "false", "held": None, "swallowed": False, "other": False})

    def test_overlapping_work_releases_the_button_after_both_requests(self):
        script = f"""
const states = require({json.dumps(str(MODULE))});
async function overlap(firstToEnd, focused, originallyDisabled) {{
  const makeNode = (text = '') => {{
    const attrs = new Map(), classes = new Set();
    return {{
      childNodes: text ? [{{textContent: text}}] : [], disabled: false, dataset: {{}},
      get textContent() {{ return this.childNodes.map(node => node.textContent || '').join(''); }},
      set textContent(textContent) {{ this.childNodes = [{{textContent}}]; }},
      get firstChild() {{ return this.childNodes[0]; }},
      classList: {{add: value => classes.add(value), remove: value => classes.delete(value),
        contains: value => classes.has(value)}},
      getAttribute: name => attrs.get(name) ?? null,
      setAttribute: (name, value) => attrs.set(name, String(value)),
      removeAttribute: name => attrs.delete(name),
      replaceChildren(...nodes) {{ this.childNodes = nodes; }},
      insertBefore(node) {{ this.childNodes.unshift(node); }},
    }};
  }};
  const button = makeNode('Preview');
  const original = button.firstChild;
  button.disabled = originallyDisabled;
  if (originallyDisabled) button.setAttribute('aria-busy', 'false');
  const doc = {{createElement: () => makeNode(), activeElement: focused ? button : null}};
  const snapshot = () => ({{
    disabled: button.disabled,
    ariaBusy: button.getAttribute('aria-busy'),
    held: Boolean(button.dataset.busyHeld),
    busyClass: button.classList.contains('is-busy'),
    spinners: button.childNodes.filter(node => node.className === 'busy-spinner').length,
    restoredNode: button.firstChild === original,
    label: button.textContent,
  }});
  const finishes = [];
  const work = [0, 1].map(index =>
    states.track(doc, new Promise((resolve, reject) => {{ finishes[index] = {{resolve, reject}}; }}),
      {{control: button, working: 'Drawing…', notice: false}}).catch(error => error.message));
  const started = snapshot();
  finishes[firstToEnd].reject(new Error('draw failed'));
  const rejection = await work[firstToEnd];
  const waiting = snapshot();
  finishes[1 - firstToEnd].resolve();
  await work[1 - firstToEnd];
  return {{started, waiting, final: snapshot(), rejection}};
}}
(async () => {{
  const results = [];
  for (const first of [0, 1]) {{
    results.push(await overlap(first, false, false));
    results.push(await overlap(first, true, false));
    results.push(await overlap(first, false, true));
  }}
  process.stdout.write(JSON.stringify(results));
}})().catch(error => {{ console.error(error); process.exitCode = 1; }});
"""
        results = json.loads(subprocess.run(["node", "-e", script], check=True,
                                            capture_output=True, text=True).stdout)
        for index, result in enumerate(results):
            focused = index % 3 == 1
            self.assertEqual(result["rejection"], "draw failed")
            self.assertEqual(result["started"], {
                "disabled": not focused, "ariaBusy": "true", "held": focused,
                "busyClass": True, "spinners": 1, "restoredNode": False, "label": "Drawing…",
            })
            self.assertEqual(result["waiting"], result["started"])
            self.assertEqual(result["final"], {
                "disabled": index % 3 == 2, "held": False,
                "ariaBusy": "false" if index % 3 == 2 else None,
                "busyClass": False, "spinners": 0, "restoredNode": True, "label": "Preview",
            })

    def test_a_section_hint_explains_its_controls(self):
        result = run_node("""
          const attrs = new Map();
          const section = { dataset: { disabledHint: 'Import a reference map image first.' } };
          const control = {
            id: 'render-reference-x', disabled: false, dataset: {}, textContent: '',
            closest: selector => selector === '[data-disabled-hint]' ? section : null,
            setAttribute(name, value) { attrs.set(name, String(value)); },
            getAttribute(name) { return attrs.has(name) ? attrs.get(name) : null; },
            removeAttribute(name) { attrs.delete(name); }
          };
          states.setDisabled(control, true);
          return control.dataset.disabledReason;
        """)
        self.assertEqual(result, "Import a reference map image first.")

    def test_artwork_hints_identify_the_missing_inputs(self):
        expected = {
            "btn-art-place": "Choose a piece of artwork in the list first.",
            "btn-layer-up": "This layer is already at the top.",
            "btn-group-move": "Select a complete group, then choose a destination.",
            "btn-clip-objects": "Choose a saved mask and select unlocked objects.",
            "render-place-fields": "Choose a place first.",
            "render-place-x": "Choose Exact text centre under Placement to set coordinates.",
            "render-feature-label-group": "No saved feature is available in this group.",
        }
        found = {}
        for control in expected:
            match = re.search(fr'id="{control}" data-disabled-hint="([^"]+)"', INDEX)
            self.assertIsNotNone(match, control)
            found[control] = match[1]
        result = run_node(f"""
          const hints = {json.dumps(found)};
          return Object.fromEntries(Object.entries(hints).map(([id, disabledHint]) =>
            [id, states.reasonFor({{id, closest: () => ({{dataset: {{disabledHint}}}})}})]));
        """)
        self.assertEqual(result, expected)
        for language in ("de", "fr", "es", "pt", "pl"):
            locale = json.loads((ROOT / "web" / "locales" / f"{language}.json").read_text())
            for reason in expected.values():
                with self.subTest(language=language, reason=reason):
                    self.assertIn(reason, locale["messages"])
                    self.assertNotEqual(locale["messages"][reason], reason)

    def test_lore_editor_and_atlas_lettering_say_what_they_wait_for(self):
        result = run_node("""
          const stock = 'This action becomes available when its required inputs are ready.';
          const ids = ['le-arms-keep', 'le-arms-world', 'le-arms-second', 'le-arms-line',
            'le-arms-ordinary-tincture', 'le-provinces-keep', 'le-provinces-world',
            'le-regiments-keep', 'le-regiments-world', 'le-markets-keep', 'le-markets-world',
            'le-diplomacy-keep', 'atlas-lettering-named', 'atlas-lettering-unlabelled'];
          return ids.map(id => {
            const attrs = new Map();
            const control = {
              id, disabled: false, dataset: {}, textContent: 'Keep',
              setAttribute(name, value) { attrs.set(name, String(value)); },
              getAttribute(name) { return attrs.has(name) ? attrs.get(name) : null; },
              removeAttribute(name) { attrs.delete(name); }
            };
            states.setDisabled(control, true);
            return [id, control.dataset.disabledReason !== stock && Boolean(control.dataset.disabledReason)];
          });
        """)
        self.assertEqual([row[0] for row in result if not row[1]], [])

    def test_reobserving_a_control_does_not_preserve_a_generated_title(self):
        result = run_node("""
          const attrs = new Map();
          const control = {
            id: 'travel-solve', disabled: true, dataset: {}, textContent: 'Calculate',
            setAttribute(name, value) { attrs.set(name, String(value)); },
            getAttribute(name) { return attrs.has(name) ? attrs.get(name) : null; },
            removeAttribute(name) { attrs.delete(name); }
          };
          states.setDisabled(control, true, 'Choose two places first.');
          states.setDisabled(control, true);
          states.setDisabled(control, false);
          return {
            title: attrs.get('title') || null,
            original: control.dataset.originalDisabledTitle || null,
          };
        """)
        self.assertIsNone(result["title"])
        self.assertIsNone(result["original"])

    def test_native_enable_clears_the_aria_mirror_instead_of_relocking(self):
        result = run_node("""
          const attrs = new Map();
          const control = {
            id: 'travel-solve', disabled: true, dataset: {}, textContent: 'Calculate',
            setAttribute(name, value) { attrs.set(name, String(value)); },
            getAttribute(name) { return attrs.has(name) ? attrs.get(name) : null; },
            removeAttribute(name) { attrs.delete(name); }
          };
          states.setDisabled(control, true, 'Choose two places first.');
          control.disabled = false;
          const root = {querySelectorAll() { return [control]; }};
          states.explainDisabled(root);
          return {
            disabled: control.disabled,
            ariaDisabled: attrs.get('aria-disabled'),
            reason: control.dataset.disabledReason || null,
          };
        """)
        self.assertFalse(result["disabled"])
        self.assertEqual(result["ariaDisabled"], "false")
        self.assertIsNone(result["reason"])


class InteractionStateIntegrationTests(unittest.TestCase):

    def test_priority_surfaces_use_the_shared_state_renderer(self):
        result = run_app_sections({'shell': 'shell', 'candidate': 'create-candidates', 'content': 'compendium-content'}, """
          const configs=[];window.AtlasCandidateResults={create:options=>{configs.push(options);return {};}};
          window.AtlasLandsBrowser={create:options=>{configs.push(options);return {};}};
          candidate.composeCandidateResultsDomain();content.composeLandsBrowserDomain();
          const host={innerHTML:''};configs[0].renderProductState(host,{kind:'empty',title:'No worlds yet'});
          const empty=host.innerHTML;configs[1].renderProductState(host,{kind:'failed',title:'Lands could not be opened'});
          return {same:configs.every(config=>config.renderProductState===shell.renderProductState),empty,failed:host.innerHTML};
        """, initialize="environment.InteractionState=webModule('interaction-state.js');")
        self.assertTrue(result['same'])
        self.assertIn('data-interaction-state="empty"', result['empty'])
        self.assertIn('No worlds yet', result['empty'])
        self.assertIn('data-interaction-state="failed"', result['failed'])
        self.assertIn('Lands could not be opened', result['failed'])
        self.assertIn('data-interaction-state="loading"', INDEX)

    def test_disabled_actions_have_runtime_prerequisites_without_clicking(self):
        result = run_workspace_boot_probe('await boot();return explanations;', initialize="""
          const explanations=[];environment.InteractionState={setupDisabledExplanations:doc=>explanations.push(doc===document)};
        """)
        self.assertEqual(result, [True])
        module = MODULE.read_text(encoding='utf-8')
        self.assertIn('data-disabled-reason', module)
        for control_id in ('travel-solve', 'chronicle-save-event', 'campaign-present', 'btn-promote-era',
                           'region-route-finish', 'btn-apply-resimulate', 'capability-tour-back', 'travel-start', 'travel-end'):
            self.assertIn(f"'{control_id}'", module)
        self.assertIn('This revision is already active.', WORLD_DASHBOARD)


    def test_app_actions_no_longer_fall_back_to_native_alerts(self):
        for owner in (ROOT / 'web').glob('app*.js'):
            self.assertNotRegex(owner.read_text(encoding='utf-8'), r'\balert\s*\(', owner.name)
        self.assertNotRegex(MAP_EXPORTS, r'\balert\s*\(')
        result = run_app_section('shell', """
          global.alert=()=>{throw Error('Native alert reached');};
          return {notice:section.announceInteraction('failed','Could not save','Disk full','Try again'),notifications};
        """, initialize="""
          const notifications=[];environment.InteractionState={notify:(doc,notice)=>{
            notifications.push({same:doc===document,notice});return 'shown';}};
        """)
        self.assertEqual(result, {'notice': 'shown', 'notifications': [{'same': True, 'notice': {
            'kind': 'failed', 'title': 'Could not save', 'detail': 'Disk full', 'recovery': 'Try again'}}]})
        self.assertIn('Project backup was not imported', MAP_EXPORTS)
        self.assertIn('Checkpoint was not created', WORLD_DASHBOARD)


if __name__ == "__main__":
    unittest.main()
