"""Custom themes: constrained data, never a stylesheet.

Phase 6 lets authors create and exchange themes. That makes a theme a file
someone else can send you, so the interesting tests here are not "does a nice
theme work" but "what does a hostile file achieve". The answer has to be
nothing: every value is parsed as a six- or eight-digit hex colour and applied
through `setProperty`, so a `url()`, a `var()` reference, a selector, a
property name, a gradient and a script string all fail the same single rule
rather than a blocklist that has to anticipate each of them.

The other half is legibility. A theme that cannot be read is not a theme, so
critical text pairs are computed and block saving, and the message names the
pair to correct rather than saying "invalid".
"""

import json
import shutil
import subprocess
import textwrap
import unittest
from pathlib import Path

from conftest import code_between, strip_comments

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

#: A complete, legible dark palette to inherit from, so each test can vary one
#: thing and leave the rest valid.
BASE_TOKENS = {
    "--bg": "#131417", "--bg-sunken": "#0e0f11", "--bg-raised": "#191b1f",
    "--bg-panel": "#1e2126", "--bg-hover": "#24272d", "--bg-active": "#2b2f36",
    "--ink": "#eceef2", "--ink-2": "#a7adb9", "--ink-3": "#9299a6",
    "--ink-inverse": "#16181c", "--accent": "#d8b163", "--accent-hi": "#e8c584",
    "--danger": "#e08b86", "--warning": "#edb58c", "--info": "#8fbede",
    "--ok": "#74b98a", "--focus-ring": "#e8c584",
}

#: Every shape a value could take that is not a colour. Each must be refused.
HOSTILE_VALUES = [
    "url(https://evil.example/pixel.png)",
    "url('data:image/svg+xml,<svg onload=alert(1)>')",
    "var(--accent)",
    "expression(alert(1))",
    "red; } body { display: none } .x {",
    "linear-gradient(#000, #fff)",
    "#fff; background-image: url(//evil.example)",
    "javascript:alert(1)",
    "</style><script>alert(1)</script>",
    "rgb(0,0,0)",          # a real colour, but not the serialised form we accept
    "#abc",                # three-digit hex is not schema version 1
    "  #ffffff  extra",
    {"nested": "#ffffff"},
    ["#ffffff"],
    None,
    12345,
]


def _run(script):
    module = (WEB / "app-settings.js").as_posix()
    source = textwrap.dedent(f"""
        const settings = require({json.dumps(module)});
        const BASE = {json.dumps(BASE_TOKENS)};
        {script}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@unittest.skipUnless(NODE, "node is required to exercise the browser module")
class ThemeImportSecurityTests(unittest.TestCase):
    def test_no_value_that_is_not_a_colour_is_ever_accepted(self):
        result = _run(f"""
            const hostile = {json.dumps(HOSTILE_VALUES)};
            const accepted = [];
            hostile.forEach((value, index) => {{
                const check = settings.validateTheme(
                    {{ name: 'x', tokens: {{ '--accent': value }} }},
                    {{ baseTokens: BASE }});
                if (check.theme && check.theme.tokens['--accent'] !== BASE['--accent']) {{
                    accepted.push([index, value]);
                }}
            }});
            process.stdout.write(JSON.stringify({{ accepted }}));
        """)
        self.assertEqual(result["accepted"], [],
                         "a non-colour reached the applied token set")

    def test_a_rejected_value_blocks_the_whole_theme_rather_than_half_applying(self):
        result = _run("""
            const check = settings.validateTheme({
                name: 'Half bad',
                tokens: { '--accent': '#ffcc66', '--bg': 'url(x)' },
            }, { baseTokens: BASE });
            process.stdout.write(JSON.stringify({
                theme: check.theme, problems: check.problems }));
        """)
        self.assertIsNone(result["theme"])
        self.assertTrue(any("--bg" in p for p in result["problems"]))

    def test_what_reaches_the_document_is_pairs_of_validated_colours(self):
        # Never a CSS string: there is no point at which a value could become a
        # declaration, a selector, or anything but the second argument of
        # setProperty.
        result = _run("""
            const check = settings.validateTheme(
                { name: 'ok', tokens: { '--accent': '#ffcc66' } },
                { baseTokens: BASE });
            const props = settings.themeProperties(check.theme);
            process.stdout.write(JSON.stringify({
                props,
                shapes: [...new Set(props.map(p => Array.isArray(p) && p.length === 2))],
                allHex: props.every(([, v]) => /^#[0-9a-f]{6,8}$/.test(v)),
            }));
        """)
        self.assertEqual(result["shapes"], [True])
        self.assertTrue(result["allHex"])

    def test_prototype_keys_cannot_be_smuggled_through_tokens(self):
        result = _run("""
            const check = settings.validateTheme(JSON.stringify({
                name: 'proto',
                tokens: { '__proto__': '#ffffff', 'constructor': '#ffffff',
                          '--accent': '#ffcc66' },
            }), { baseTokens: BASE });
            process.stdout.write(JSON.stringify({
                polluted: ({}).polluted !== undefined,
                keys: Object.keys(check.theme ? check.theme.tokens : {}),
            }));
        """)
        self.assertFalse(result["polluted"])
        for key in result["keys"]:
            self.assertTrue(key.startswith("--"), key)

    def test_an_oversized_document_is_refused_before_it_is_parsed(self):
        result = _run("""
            const padding = 'a'.repeat(70 * 1024);
            const check = settings.validateTheme(
                JSON.stringify({ name: padding, tokens: {} }),
                { baseTokens: BASE });
            process.stdout.write(JSON.stringify({
                theme: check.theme, problems: check.problems }));
        """)
        self.assertIsNone(result["theme"])
        self.assertTrue(any("larger than" in p for p in result["problems"]))

    def test_more_themes_than_the_cap_cannot_be_saved(self):
        result = _run("""
            const existing = Array.from({ length: 12 }, (_, i) =>
                ({ id: `custom-${i}`, name: `t${i}`, base: 'dark', tokens: {} }));
            const check = settings.validateTheme(
                { name: 'one too many', tokens: {} },
                { existing, baseTokens: BASE });
            process.stdout.write(JSON.stringify({
                theme: check.theme, problems: check.problems,
                cap: settings.MAX_CUSTOM_THEMES }));
        """)
        self.assertIsNone(result["theme"])
        self.assertEqual(result["cap"], 12)

    def test_an_imported_id_never_overwrites_a_saved_theme(self):
        result = _run("""
            const existing = [{ id: 'custom-1', name: 'mine', base: 'dark',
                                tokens: {} }];
            const check = settings.validateTheme(
                { id: 'custom-1', name: 'theirs', tokens: {} },
                { existing, baseTokens: BASE });
            process.stdout.write(JSON.stringify({
                id: check.theme && check.theme.id, notes: check.notes }));
        """)
        self.assertNotEqual(result["id"], "custom-1")
        self.assertTrue(any("new id" in n for n in result["notes"]))

    def test_an_id_is_stripped_to_a_safe_shape(self):
        result = _run("""
            const check = settings.validateTheme(
                { id: '../../etc/passwd<script>', name: 'x', tokens: {} },
                { existing: [], baseTokens: BASE, replacing: true });
            process.stdout.write(JSON.stringify({ id: check.theme.id }));
        """)
        self.assertRegex(result["id"], r"^[a-z0-9-]+$")

    def test_a_name_is_bounded_plain_text(self):
        # The name is not escaped, because it is never inserted as markup: the
        # renderer uses text nodes. What is enforced here is that it stays a
        # single line of bounded length.
        result = _run("""
            const long = 'x'.repeat(500);
            process.stdout.write(JSON.stringify({
                bounded: settings.cleanThemeName(long).length,
                max: settings.MAX_NAME_LENGTH,
                collapsed: settings.cleanThemeName('a\\n\\n   b\\tc'),
                empty: settings.cleanThemeName(null),
            }));
        """)
        self.assertEqual(result["bounded"], result["max"])
        self.assertEqual(result["collapsed"], "a b c")
        self.assertEqual(result["empty"], "")

    def test_the_renderer_uses_text_nodes_for_every_untrusted_string(self):
        module = (WEB / "app-settings.js").read_text(encoding="utf-8")
        block = code_between(module, "function renderThemeList",
                             "function renderDraftFields")
        self.assertIn("name.textContent = theme.name", block)
        self.assertNotIn("innerHTML", block)
        report = code_between(module, "function report(", "function baseTokensFor")
        self.assertIn("createTextNode", report)
        self.assertNotIn("innerHTML", report)


class ColourPickerTests(unittest.TestCase):
    """The swatch is a control, and choosing a colour never needs the native
    dialog, which the desktop shell does not always open."""

    @unittest.skipUnless(NODE, "node is required to exercise the browser module")
    def test_hex_and_hsl_round_trip_and_every_preset_is_a_colour(self):
        result = _run("""
            const samples = ['#d8b163', '#000000', '#ffffff', '#12ab56', '#808080', '#0000ff'];
            process.stdout.write(JSON.stringify({
                back: samples.map(hex => { const c = settings.hexToHsl(hex); return settings.hslToHex(c.h, c.s, c.l); }),
                bad: settings.hexToHsl('red'),
                pure: settings.hslToHex(120, 100, 50),
                wrapped: settings.hslToHex(480, 100, 50),
                presets: settings.PICKER_PRESETS,
            }));
        """)
        for before, after in zip(['#d8b163', '#000000', '#ffffff', '#12ab56', '#808080', '#0000ff'],
                                 result["back"]):
            # HSL rounds to whole degrees and percents; a channel may drift by one step.
            for i in (1, 3, 5):
                self.assertLessEqual(abs(int(before[i:i + 2], 16) - int(after[i:i + 2], 16)), 3, (before, after))
        self.assertIsNone(result["bad"])
        self.assertEqual(result["pure"], "#00ff00")
        self.assertEqual(result["wrapped"], "#00ff00")
        self.assertEqual(len(result["presets"]), len(set(result["presets"])))
        for colour in result["presets"]:
            self.assertRegex(colour, r"^#[0-9a-f]{6}$")

    def test_the_swatch_is_a_button_that_opens_the_in_app_picker(self):
        module = (WEB / "app-settings.js").read_text(encoding="utf-8")
        block = code_between(module, "function renderDraftFields", "function openPicker")
        self.assertIn("doc.createElement('button')", block)
        self.assertIn("swatch.dataset.themePick = key", block)
        self.assertIn("data-tip", block, "the swatch says on hover what it does")
        self.assertIn("input.type = 'color'", block, "the native dialog stays as the system option")
        self.assertNotIn("innerHTML", block)
        picker = code_between(module, "function openPicker", "function pickerSliderColour")
        self.assertIn("PICKER_PRESETS.forEach", picker)
        self.assertNotIn("innerHTML", picker)
        # Every path into the draft goes through the one validated setter.
        inputs = code_between(module, "const applyDraftColour = ", "if (!input.name) return;")
        clicks = code_between(module, "const pick = event.target.closest('[data-theme-pick]')",
                              "[data-settings-copy-app-info]")
        for path in ("[data-theme-picker-slider]", "custom-theme-picker-hex"):
            self.assertIn(path, inputs, path)
        self.assertIn("[data-theme-preset]", clicks)
        self.assertEqual(inputs.count("applyDraftColour(pickerKey") + clicks.count("applyDraftColour(pickerKey"), 3)
        self.assertIn("[data-theme-picker-system]", clicks)

    def test_the_picker_markup_names_every_control_the_module_reaches_for(self):
        index = (WEB / "index.html").read_text(encoding="utf-8")
        for node_id in ("custom-theme-picker", "custom-theme-picker-token", "custom-theme-picker-preview",
                        "custom-theme-picker-hue", "custom-theme-picker-saturation",
                        "custom-theme-picker-lightness", "custom-theme-picker-presets",
                        "custom-theme-picker-hex"):
            self.assertEqual(index.count(f'id="{node_id}"'), 1, node_id)
        self.assertIn("data-theme-picker-system", index)
        self.assertIn("data-theme-picker-close", index)
        self.assertIn("Click a swatch to choose", index, "the editor says how colours are chosen")
        styles = (WEB / "survey-sheet.css").read_text(encoding="utf-8")
        self.assertIn("#app .custom-theme-swatch:hover", styles)
        # The picker hides through its hidden attribute, which the reset layer
        # in styles.css enforces for every element.
        self.assertIn("[hidden] { display: none !important; }",
                      (WEB / "styles.css").read_text(encoding="utf-8"))


@unittest.skipUnless(NODE, "node is required to exercise the browser module")
class ThemeLegibilityTests(unittest.TestCase):
    def test_an_unreadable_theme_cannot_be_saved(self):
        result = _run("""
            const check = settings.validateTheme(
                { name: 'grey on grey',
                  tokens: { '--ink': '#808080', '--bg': '#7f7f7f' } },
                { baseTokens: BASE });
            process.stdout.write(JSON.stringify({
                theme: check.theme, problems: check.problems }));
        """)
        self.assertIsNone(result["theme"])
        self.assertTrue(result["problems"])

    def test_the_message_names_the_pair_and_the_number(self):
        result = _run("""
            const check = settings.validateTheme(
                { name: 'x', tokens: { '--ink': '#808080', '--bg': '#7f7f7f' } },
                { baseTokens: BASE });
            process.stdout.write(JSON.stringify({ problems: check.problems }));
        """)
        first = result["problems"][0]
        self.assertIn("Body text on the app background", first)
        self.assertIn(":1", first)
        self.assertIn("4.5:1", first)

    def test_a_weak_focus_ring_warns_without_blocking(self):
        result = _run("""
            const check = settings.validateTheme(
                { name: 'x', tokens: { '--focus-ring': '#191b1f' } },
                { baseTokens: BASE });
            process.stdout.write(JSON.stringify({
                saved: !!check.theme, notes: check.notes }));
        """)
        self.assertTrue(result["saved"], "a weak ring should warn, not block")
        self.assertTrue(any("focus" in n.lower() for n in result["notes"]))

    def test_missing_tokens_inherit_the_declared_base(self):
        result = _run("""
            const check = settings.validateTheme(
                { name: 'x', base: 'dark', tokens: { '--accent': '#ffcc66' } },
                { baseTokens: BASE });
            process.stdout.write(JSON.stringify({
                bg: check.theme.tokens['--bg'],
                accent: check.theme.tokens['--accent'],
                complete: Object.keys(check.theme.tokens).length,
                expected: settings.CUSTOM_THEME_TOKENS.length }));
        """)
        self.assertEqual(result["bg"], BASE_TOKENS["--bg"])
        self.assertEqual(result["accent"], "#ffcc66")
        self.assertEqual(result["complete"], result["expected"])

    def test_unknown_tokens_are_ignored_and_reported(self):
        result = _run("""
            const check = settings.validateTheme(
                { name: 'x', tokens: { '--not-a-token': '#ffffff',
                                       '--map-scrim': '#ffffff' } },
                { baseTokens: BASE });
            process.stdout.write(JSON.stringify({
                saved: !!check.theme,
                keys: Object.keys(check.theme.tokens),
                notes: check.notes }));
        """)
        self.assertTrue(result["saved"])
        self.assertNotIn("--not-a-token", result["keys"])
        # Map scrims are outside the theme by section 7.3, so a theme may not
        # reach them even by naming them correctly.
        self.assertNotIn("--map-scrim", result["keys"])
        self.assertTrue(any("ignored" in n for n in result["notes"]))


@unittest.skipUnless(NODE, "node is required to exercise the browser module")
class ThemeRecoveryTests(unittest.TestCase):
    def test_a_corrupt_store_yields_no_themes_rather_than_an_exception(self):
        result = _run("""
            const cases = ['not json', '{"not":"an array"}', '[null,1,"x"]', ''];
            const out = cases.map(raw => settings.readCustomThemes(
                { getItem: () => raw }).length);
            out.push(settings.readCustomThemes(null).length);
            out.push(settings.readCustomThemes(
                { getItem() { throw new Error('denied'); } }).length);
            process.stdout.write(JSON.stringify({ out }));
        """)
        self.assertEqual(result["out"], [0, 0, 0, 0, 0, 0])

    def test_an_invalid_saved_theme_is_dropped_not_applied(self):
        result = _run("""
            const stored = JSON.stringify([
                { id: 'good', name: 'good', base: 'dark',
                  tokens: Object.assign({}, BASE) },
                { id: 'bad', name: 'bad', base: 'dark',
                  tokens: { '--ink': '#808080', '--bg': '#7f7f7f' } },
            ]);
            const themes = settings.readCustomThemes({ getItem: () => stored });
            process.stdout.write(JSON.stringify({
                ids: themes.map(t => t.id) }));
        """)
        self.assertEqual(result["ids"], ["good"],
                         "an unreadable saved theme must not survive the load")

    def test_deleting_the_theme_in_use_returns_to_atlas_dark(self):
        module = (WEB / "app-settings.js").read_text(encoding="utf-8")
        block = code_between(module, "if (action === 'delete'",
                             "if (action === 'reset-draft'")
        self.assertIn("appliedCustomId === id", block)
        self.assertIn("theme: 'cartovox-dark'", block)

    def test_a_draft_is_previewed_but_never_saved_until_applied(self):
        module = (WEB / "app-settings.js").read_text(encoding="utf-8")
        self.assertIn("function previewDraft", module)
        preview = code_between(module, "function previewDraft",
                               "function renderThemeList")
        # Preview touches the document only; persistence happens in applyDraft.
        self.assertIn("root.style.setProperty", preview)
        self.assertNotIn("writeCustomThemes", preview)
        apply_block = code_between(module, "function applyDraft",
                                   "function exportDraft")
        self.assertIn("persistThemes()", apply_block)
        self.assertIn("if (!check.theme)", apply_block)

    def test_choosing_a_file_previews_rather_than_applies(self):
        module = (WEB / "app-settings.js").read_text(encoding="utf-8")
        block = code_between(module, "custom-theme-file')?.addEventListener",
                             "dialog.addEventListener('input'")
        self.assertIn("openDraft(check.theme)", block)
        self.assertNotIn("applyDraft()", block)
        self.assertIn("MAX_THEME_BYTES", block)

    def test_an_export_carries_the_theme_and_nothing_else(self):
        module = (WEB / "app-settings.js").read_text(encoding="utf-8")
        # Assert on the payload, not the whole function: the reassuring
        # sentence shown to the author legitimately contains the words this
        # test is looking for.
        payload = code_between(module, "const payload = JSON.stringify({",
                               "}, null, 2);")
        for leaked in ("worlds", "path", "appPreferences", "layoutPreferences",
                       "testerId", "generationOptions"):
            self.assertNotIn(leaked, payload)
        for carried in ("schemaVersion", "name", "base", "tokens"):
            self.assertIn(carried, payload)
        # Exactly the documented fields, and nothing picked up by a spread.
        self.assertNotIn("...", payload)


if __name__ == "__main__":
    unittest.main()
