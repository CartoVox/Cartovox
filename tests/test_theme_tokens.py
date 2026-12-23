"""The CartoVox Dark token set, and the contrast it is required to meet.

Phase 2 of the App settings plan made the interface themeable without adding a
theme: semantic tokens, a relative type scale, and density-bearing spacing, all
landed against the existing appearance so the refactor could be reviewed on its
own. These tests hold the three things that would otherwise rot quietly.

1. Every token a theme must define is defined. A second theme that omits one
   inherits CartoVox Dark's value and looks nearly right, which is worse than
   looking wrong.
2. Every text colour clears WCAG AA against every surface it can sit on. The
   contrast is computed here rather than asserted as a remembered number.
3. No app-chrome type or colour is written as a literal that a theme cannot
   reach. Map and data colours are exempt and are named explicitly, so the
   exemption is a decision rather than whatever the sweep happened to miss.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
STYLES = (WEB / "styles.css").read_text(encoding="utf-8")
#: The design system (1.0): every token, both themes and the built-in moods,
#: the type roles, the button grammar and motion live here.
DESIGN = (WEB / "design-system.css").read_text(encoding="utf-8")
CHROME_SHEETS = ("design-system.css", "styles.css", "dashboard-shell.css",
                 "creation-checklist.css", "generation-dock.css",
                 "settings-help.css", "survey-sheet.css")

#: Files that may declare a custom property. A token can be introduced by a
#: stylesheet, by the inline theme bootstrap in index.html, or at runtime by
#: the custom-theme code in app-settings.js — so all three are consulted
#: before a reference is called undeclared.
TOKEN_SOURCES = ("*.css", "*.js", "*.html")


def _declared_tokens():
    """Every custom property this app defines, from any source."""
    declared = set()
    for pattern in TOKEN_SOURCES:
        for path in sorted(WEB.glob(pattern)):
            text = path.read_text(encoding="utf-8")
            # A page that loads none of the shared sheets keeps its tokens to
            # itself: free-reader.html's own `--border` hid that the brief's
            # Place your key features box had no border at all.
            if path.suffix == ".html" and not re.search(
                    r"(styles|design-system)\.css", text):
                continue
            if path.suffix == ".css":
                text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
            declared |= set(re.findall(r"(--[A-Za-z0-9_-]+)\s*:", text))
            # Custom themes are applied with setProperty, never as CSS text.
            declared |= set(re.findall(
                r"setProperty\(\s*['\"](--[A-Za-z0-9_-]+)", text))
    return declared


def _token_references():
    """Every `var(--token)` in the stylesheets, with where it was found."""
    found = []
    for path in sorted(WEB.glob("*.css")):
        text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"),
                      flags=re.S)
        for line_no, line in enumerate(text.splitlines(), start=1):
            for match in re.finditer(r"var\(\s*(--[A-Za-z0-9_-]+)", line):
                found.append((match.group(1), path.name, line_no))
    return found


class DeclaredTokenTests(unittest.TestCase):
    """A `var()` on a token nobody defines is silent.

    This has now happened three times. `var(--success, …)` was written in four
    rules against a token that never existed, and each quietly used its
    literal fallback — so a second theme could not have reached them. Then
    `--ink-1` appeared in two rules with no fallback at all, where `color`
    resolved to unset and the text inherited instead. A sweep found three
    more: `--bg-deep` on three form controls that were rendering with no
    background, `--ink-muted`, `--panel-2`, `--shadow` and `--shadow-lg`.

    None of these fail a build, a linter, or the eye of someone who only
    looks at the dark theme. Only a scan catches them.
    """

    def test_every_referenced_token_is_declared_somewhere(self):
        declared = _declared_tokens()
        orphans = sorted({
            f"{token} ({name}:{line})"
            for token, name, line in _token_references()
            if token not in declared
        })
        self.assertEqual(orphans, [], "these `var()` references name a custom "
                         "property that is declared nowhere in web/, so they "
                         "silently resolve to their fallback — or, with no "
                         "fallback, to unset")

    def test_every_token_a_script_writes_is_declared_somewhere(self):
        # The lore editor coloured its saved and failed messages with
        # `--accent-green` and `--accent-red`, which nothing declared, so both
        # silently came out in the default text colour. Scripts write
        # `var(--x)` into inline styles too, and the stylesheet scan never saw
        # them.
        declared = _declared_tokens()
        orphans = sorted({
            f"{token} ({path.name}:{line_no})"
            for path in sorted(WEB.glob("*.js"))
            for line_no, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), start=1)
            for token in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", line)
            if token not in declared
        })
        self.assertEqual(orphans, [], "scripts write `var()` references to "
                         "custom properties that are declared nowhere in web/")

    def test_the_scan_would_notice_a_new_orphan(self):
        # A guard that cannot fail is not a guard. This proves the scanner
        # reads the real files rather than a cached or empty set.
        declared = _declared_tokens()
        self.assertIn("--ink", declared)
        self.assertIn("--shadow-2", declared)
        self.assertNotIn("--ink-1", declared)
        self.assertNotIn("--shadow-lg", declared)
        # And that it is actually looking at a meaningful number of rules.
        self.assertGreater(len(_token_references()), 200)

    def test_runtime_only_tokens_are_still_counted_as_declared(self):
        # Custom themes set their values with setProperty and never appear in
        # a stylesheet. Missing that would make the scan cry wolf.
        sources = (WEB / "app-settings.js").read_text(encoding="utf-8")
        self.assertIn("setProperty", sources)
        self.assertTrue(
            _declared_tokens() >= set(re.findall(
                r"setProperty\(\s*['\"](--[A-Za-z0-9_-]+)", sources)))


#: Groups from section 7.1 of the plan. A theme must define all of these.
REQUIRED_TOKENS = {
    "canvas": ["--bg", "--bg-sunken"],
    "surfaces": ["--bg-raised", "--bg-panel", "--bg-hover", "--bg-active"],
    "lines": ["--line", "--line-strong"],
    "text": ["--ink", "--ink-2", "--ink-3", "--ink-inverse"],
    "accent": ["--accent", "--accent-hi", "--accent-dim", "--accent-line"],
    "status": ["--danger", "--warning", "--info", "--ok", "--success"],
    "focus": ["--focus-ring", "--focus-width", "--focus-offset"],
    "controls": ["--control-bg", "--control-bg-disabled",
                 "--control-bg-selected", "--control-ink",
                 "--control-ink-muted", "--control-border",
                 "--control-focus"],
    "elevation": ["--shadow-1", "--shadow-2", "--shadow-3"],
    "typography": ["--sans", "--serif", "--display", "--mono", "--text-scale"],
    "geometry": ["--r-sm", "--r", "--r-lg", "--r-pill", "--header-h",
                 "--control-h", "--control-h-sm",
                 "--space-1", "--space-2", "--space-3", "--space-4", "--space-5"],
}

#: Text tokens that must clear AA against every surface below.
TEXT_TOKENS = ["--ink", "--ink-2", "--ink-3", "--accent", "--accent-hi",
               "--danger", "--warning", "--info", "--ok"]
SURFACE_TOKENS = ["--bg", "--bg-sunken", "--bg-raised", "--bg-panel",
                  "--bg-hover", "--bg-active", "--well"]

#: Fixed pixel type that belongs to rendered output, not to dashboard chrome,
#: and must therefore not move with the reader's text-size preference.
TYPE_EXEMPTIONS = ("director-map-label", "measure-leg-label", "measure-tag-text")

#: The one custom property that is legitimately allowed a literal fallback: it
#: is not a theme token but an author-chosen pin colour, written as an inline
#: style per pin by app.js, with a default for pins that have none.
FALLBACK_EXEMPTIONS = ("--pin-colour",)


def _without_comments(source):
    """CSS with /* … */ stripped, so prose about a pattern is not the pattern."""
    return re.sub(r"/\*.*?\*/", "", source, flags=re.S)


def _root_block(source):
    """The sheet's top-level `:root {` token block (not one inside @media)."""
    start = re.search(r"^:root \{", source, re.M).start()
    return source[start:source.index("\n}", start)]


#: Every built-in theme, as the selector that switches it on. Delta Dark
#: (cartovox-dark) is the base `:root`; anything else layers over it,
#: including Atlas, the 1.0 default pair.
THEME_SELECTORS = {
    "cartovox-dark": ":root {",
    "parchment-light": ':root[data-app-theme="parchment-light"]',
    "abyssal-cartographer": ':root[data-app-theme="abyssal-cartographer"]',
    "ember-forge": ':root[data-app-theme="ember-forge"]',
    "sage-observatory": ':root[data-app-theme="sage-observatory"]',
    "atlas-dark": ':root[data-app-theme="atlas-dark"]',
    "atlas-light": ':root[data-app-theme="atlas-light"]',
}

#: Theme pairs that share one block -- their type, geometry and
#: instruments -- which every measurement of either theme reads after the
#: theme's own block.
DIRECTIONS = {
    "atlas": ("atlas-dark", "atlas-light"),
}


def _direction_marker(theme):
    for dark, light in DIRECTIONS.values():
        if theme in (dark, light):
            return (f':root:is([data-app-theme="{dark}"], '
                    f'[data-app-theme="{light}"]) {{')
    return None


def _tokens(theme="cartovox-dark"):
    values = {}
    for name in CHROME_SHEETS:
        source = (WEB / name).read_text(encoding="utf-8")
        # Only a plain `:root {` block is a token block. survey-sheet.css
        # names the root in guarded and themed selectors without one.
        if not re.search(r"^:root \{", source, re.M):
            continue
        for match in re.finditer(r"(--[\w-]+):\s*([^;]+);", _root_block(source)):
            values[match.group(1)] = match.group(2).strip()
    if theme != "cartovox-dark":
        marker = THEME_SELECTORS[theme]
        start = DESIGN.index(marker)
        overrides = DESIGN[start:DESIGN.index("\n}", start)]
        for match in re.finditer(r"(--[\w-]+):\s*([^;]+);", overrides):
            values[match.group(1)] = match.group(2).strip()
        # A pair's shared block (type, geometry), then the theme's own
        # instruments block, when it has them.
        instruments = f':root:is([data-app-theme="{theme}"]) {{'
        for marker in (_direction_marker(theme), instruments):
            if not marker or marker not in DESIGN:
                continue
            start = DESIGN.index(marker)
            overrides = DESIGN[start:DESIGN.index("\n}", start)]
            for match in re.finditer(r"(--[\w-]+):\s*([^;]+);", overrides):
                values[match.group(1)] = match.group(2).strip()
    return values


def _rgb(value, tokens, depth=0):
    """Resolve a token value to (r, g, b), following one var() indirection."""
    value = value.strip()
    if value.startswith("var(") and depth < 4:
        inner = value[4:value.rindex(")")].split(",")[0].strip()
        return _rgb(tokens[inner], tokens, depth + 1)
    match = re.fullmatch(r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})", value)
    if not match:
        return None
    digits = match.group(1)
    if len(digits) == 3:
        digits = "".join(c * 2 for c in digits)
    return tuple(int(digits[i:i + 2], 16) for i in (0, 2, 4))


def _luminance(rgb):
    def channel(value):
        value /= 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(first, second):
    a, b = _luminance(first), _luminance(second)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


class TokenCompletenessTests(unittest.TestCase):
    def test_every_group_the_plan_names_is_defined(self):
        tokens = _tokens()
        missing = {group: [t for t in names if t not in tokens]
                   for group, names in REQUIRED_TOKENS.items()}
        missing = {g: m for g, m in missing.items() if m}
        self.assertEqual(missing, {},
                         "a theme cannot be complete without these")

    def test_colour_tokens_are_defined_in_exactly_one_place(self):
        # --ink-3 was declared in styles.css and corrected in
        # dashboard-shell.css, so the first definition a reader found was the
        # wrong one, and an audit reported a defect that had already been fixed.
        seen = {}
        for name in CHROME_SHEETS:
            source = (WEB / name).read_text(encoding="utf-8")
            if not re.search(r"^:root \{", source, re.M):
                continue
            for match in re.finditer(r"(--[\w-]+):", _root_block(source)):
                seen.setdefault(match.group(1), []).append(name)
        duplicated = {t: files for t, files in seen.items() if len(files) > 1}
        self.assertEqual(duplicated, {},
                         "define each token once; a later override is invisible")

    def test_no_token_reference_carries_a_literal_fallback(self):
        # `var(--success, #76b990)` appeared in four rules against a token that
        # was never defined, so every one silently used its literal fallback
        # and would have kept doing so under a second theme. A fallback colour
        # inside var() is exactly that trap, so none are allowed.
        self.assertIn("--success", _tokens())
        offenders = []
        # Every sheet, not only the chrome: `var(--danger, #c8553d)` in
        # write-workspace.css satisfied the declared-token scan while its
        # literal did nothing, which is the trap from the other side.
        for name in sorted(path.name for path in WEB.glob("*.css")):
            source = _without_comments((WEB / name).read_text(encoding="utf-8"))
            for line_number, line in enumerate(source.splitlines(), 1):
                if any(exempt in line for exempt in FALLBACK_EXEMPTIONS):
                    continue
                if re.search(r"var\(\s*--[\w-]+\s*,\s*(#|rgb|hsl)", line):
                    offenders.append(f"{name}:{line_number} {line.strip()[:60]}")
        self.assertEqual(offenders, [])

    def test_map_scrims_are_named_and_kept_out_of_the_theme(self):
        # Section 7.3: chrome that floats over the map keeps a fixed dark
        # scrim, because its contrast partner is the image and no token-pair
        # check can validate it.
        tokens = _tokens()
        for scrim in ("--map-scrim", "--map-scrim-soft"):
            self.assertIn(scrim, tokens)
        self.assertNotIn("--map-scrim", REQUIRED_TOKENS["surfaces"],
                         "a scrim is not a themeable surface")


#: Colour literals each sheet may hold outside its custom-property
#: declarations. The number is a ratchet, not an allowance: a new chrome
#: colour belongs in a token, and a sheet that loses literals lowers its own
#: line here so they cannot quietly come back. Audited 2026-10-01: 536
#: literals became 373, and every one left is named by CONTENT_SELECTORS.
COLOUR_LITERAL_BUDGET = {
    "app-settings.css": 3, "dashboard-shell.css": 1,  # Mini sheets keep three fixed map colours.
    "manuscript-design.css": 3, "map-dock.css": 4, "scene-player.css": 4,
    # pin-icons.css 2: a pin's icon is drawn white on its own coloured disc, on the map.
    "pin-icons.css": 2,
    # empire-sim.css 9: the Empire Builder's legend dots match the deposit
    # colours the simulator draws on its map (web/empire-sim.js).
    "empire-sim.css": 9,
    # styles.css 252: 76b3f0b1 (2026-10-11) labels the lore map's settlement
    # names (.lore-place-name) in parchment white, drawn on the map.
    # 305: the Deep Time viewer (V16) keys its frame, rock-age, height and
    # cycle colours to what the frame draws, and draws arrows on the map.
    # 313: its fossils and ore-belts views key their eight frame colours.
    # 310 (1.0 design system): the brass button's lit edge went with the
    # one button grammar, and token data URIs no longer count as literals.
    # survey-sheet.css 39 (was 66): the dock's repeated shadows are
    # --dock-shadow/--dock-shadow-ink, the dimmed map --map-dim, and the
    # daylight button overrides went with the grammar.
    # 309 (1.0 polish 3A): the lore overlay's names and symbols take the
    # map's ink and paper from tokens (--name-ink, --glyph-paper); only an
    # author-coloured pin keeps its literal ring and white drawing.
    # 315: a river service on the sheet uses the maps' teal ink, halo and
    # landing dots (#135d6e, #eef6f7), which are the symbol, not chrome.
    "scene-studio.css": 6, "styles.css": 315,
    "survey-sheet.css": 36, "voxels.css": 12, "world-workspace.css": 9,
}

#: What a colour literal is allowed to paint. The audit kept literals only
#: where the colour is the content rather than the interface: the map and
#: everything drawn on it (SVG overlays, brush and tool colours that match
#: the strokes they paint, canvases and their legends), artwork and book
#: covers, the theme previews that depict a theme, the map dock (dark in
#: every theme because it sits on the map, so its shadows stay black), the
#: 3D viewer and the scene player, and the daylight overrides themselves.
#: Everything else -- tints, washes, status colours, focus rings, backdrops,
#: chrome shadows -- is a token or a color-mix() of one.
CONTENT_SELECTORS = re.compile(
    r"map|canvas|svg|sculpt|measure|travel|campaign|regional|chronicle|"
    r"director|lore|deposit|history|globe|planet|hotspot|swatch|legend|"
    r"import-viewer|import-preview|tab-studio|dock|hud|cell-inspector|"
    r"region-explorer|climate-lab|weather-year|erosion-lab|place-canon|"
    r"render|structure-library|artwork-library|continuity|wc-|"
    r"theme-preview|theme-picker-hue|ms-cover|book-cover|world-chip-cover|"
    r"card-media|card-fav|progress-bar|brand-mark|home-hero|"
    r"settlement-preview|water-map-key|voxel|player|parchment-light|"
    r"feature-selection|transform-handle")

#: Sheets that are a viewer of their own rather than the app's chrome.
CONTENT_SHEETS = ("scene-player.css", "voxels.css")

#: Single rules kept on purpose. The brass button's lit top edge was the one
#: (until the 1.0 button grammar, which has none); the hook stays for the
#: next such decision, which must be named here.
CONTENT_RULES = ()


def _colour_literals(source):
    # A token's value may hold a quoted data URI with ';' in it; the whole
    # declaration is a token, so none of it counts.
    body = re.sub(r'--[\w-]+\s*:(?:[^;{}"]|"[^"]*")*;?', "", _without_comments(source))
    return len(re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", body))


def _chrome_literals(source):
    """`line selector` for each rule that paints chrome with a literal."""
    source = _without_comments(source)
    found = []
    for match in re.finditer(r"([^{}]*)\{([^{}]*)\}", source):
        selector, body = " ".join(match.group(1).split()), match.group(2)
        # A token's value may hold a quoted data URI with ';' in it.
        body = re.sub(r'--[\w-]+\s*:(?:[^;{}"]|"[^"]*")*;?', "", body)
        if not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", body):
            continue
        if selector in CONTENT_RULES or CONTENT_SELECTORS.search(selector):
            continue
        line = source[:match.start(2)].count("\n") + 1
        found.append(f"{line} {selector[-60:]}")
    return found


class ColourLiteralTests(unittest.TestCase):
    """A theme can only reach a colour it is given a name for.

    Settlement Studio was a whole page of dark literals that Parchment Light
    never touched (DESIGN-REVIEW.md finding 4), and nothing counted them.
    """

    def test_no_sheet_gains_a_colour_literal(self):
        counts = {path.name: _colour_literals(path.read_text(encoding="utf-8"))
                  for path in sorted(WEB.glob("*.css"))}
        over = {name: (count, COLOUR_LITERAL_BUDGET.get(name, 0))
                for name, count in counts.items()
                if count > COLOUR_LITERAL_BUDGET.get(name, 0)}
        self.assertEqual(over, {}, "(found, budget): name the colour as a "
                         "token, or say why it is map content and raise it")
        slack = {name: (counts.get(name, 0), budget)
                 for name, budget in COLOUR_LITERAL_BUDGET.items()
                 if counts.get(name, 0) < budget}
        self.assertEqual(slack, {}, "(found, budget): literals were removed; "
                         "lower the budget so they cannot return")

    def test_every_colour_literal_paints_content_not_chrome(self):
        """The budget alone would let a sheet swap one literal for another.

        This names what a literal may colour, so a new chrome colour fails
        here even when the count stays the same.
        """
        offenders = [f"{path.name}:{found}"
                     for path in sorted(WEB.glob("*.css"))
                     if path.name not in CONTENT_SHEETS
                     for found in _chrome_literals(
                         path.read_text(encoding="utf-8"))]
        self.assertEqual(offenders, [], "a chrome colour written as a literal: "
                         "use a token, or color-mix() of one")

    def test_the_content_scan_would_notice_a_chrome_literal(self):
        sample = """
          :root { --desk-tile: url("data:image/svg+xml;utf8,<svg stroke='rgba(1,2,3,.1)'/>"); }
          .map-measure-panel { border-color: rgba(217, 177, 91, .28); }
          .candidate-note { background: rgba(216, 177, 91, .07); }
          .btn-primary { box-shadow: inset 0 1px 0 rgba(255,255,255,.28); }
        """
        self.assertEqual([found.split(" ", 1)[1] for found in _chrome_literals(sample)],
                         [".candidate-note", ".btn-primary"])

    def test_the_printed_page_is_paper_in_every_theme(self):
        # The running head was flagged as unthemed. It is page furniture on
        # a page that is paper in both themes, so it reads from page tokens
        # that no theme may redefine -- --ink-3 there would be pale grey on
        # paper at night.
        tokens = _tokens()
        for theme, marker in THEME_SELECTORS.items():
            if theme == "cartovox-dark":
                continue
            start = DESIGN.index(marker)
            block = DESIGN[start:DESIGN.index("\n}", start)]
            self.assertNotIn("--page-", block)
        paper = _rgb(tokens["--page-paper"], tokens)
        for ink in ("--page-ink", "--page-ink-3"):
            self.assertGreaterEqual(
                _contrast(_rgb(tokens[ink], tokens), paper), 4.5, ink)
        design = (WEB / "manuscript-design.css").read_text(encoding="utf-8")
        running = design[design.index(".ms-running-preview"):]
        running = running[:running.index(".manuscript-page-break")]
        self.assertNotRegex(running, r"#[0-9a-fA-F]{3,6}\b")
        self.assertIn("var(--page-ink-3)", running)

    def test_every_page_that_loads_the_tokens_follows_the_theme(self):
        # Settlement Studio and its guide loaded styles.css but never set
        # data-app-theme, so they stayed dark whatever the author chose.
        for path in sorted(WEB.glob("*.html")):
            source = path.read_text(encoding="utf-8")
            if 'href="styles.css"' not in source:
                continue
            self.assertIn("<script data-atlas-theme-bootstrap>", source,
                          f"{path.name} never applies the chosen theme")


class ContrastTests(unittest.TestCase):
    """Computed, not remembered, and for every built-in theme."""

    def test_every_text_colour_clears_aa_on_every_surface(self):
        failures = []
        for theme in THEME_SELECTORS:
            tokens = _tokens(theme)
            for text in TEXT_TOKENS:
                ink = _rgb(tokens[text], tokens)
                self.assertIsNotNone(ink, f"{theme}: {text} is not a colour")
                for surface in SURFACE_TOKENS:
                    ratio = _contrast(ink, _rgb(tokens[surface], tokens))
                    if ratio < 4.5:
                        failures.append((theme, text, surface, round(ratio, 2)))
        self.assertEqual(failures, [], "below 4.5:1 for normal text")

    def test_every_ink_a_theme_declares_is_measured(self):
        """`--ink-4` sat outside TEXT_TOKENS, so nothing measured it.

        It was 3.04:1 on the night sheet and 2.22:1 on the daylight active
        surface, and it coloured the Library start cards' arrow, a pill
        button's mark and five labels. A fourth ink that clears AA on every
        surface comes out within a shade of --ink-3, so it was retired rather
        than lightened. Any ink a theme declares from now on is measured.
        """
        for theme in THEME_SELECTORS:
            inks = {token for token in _tokens(theme)
                    if re.fullmatch(r"--ink(-\d+)?", token)}
            self.assertEqual(inks - set(TEXT_TOKENS), set(),
                             f"{theme}: an ink nothing measures")

    def test_the_inverse_ink_is_measured_against_the_accent_it_sits_on(self):
        # It reads as a failure against the surfaces because it is never used
        # on one: it is the label on the accent. In CartoVox Dark that means dark
        # text on brass; in Parchment Light the accent goes dark and this goes
        # pale. The pairing is what has to hold, not the direction.
        for theme in THEME_SELECTORS:
            tokens = _tokens(theme)
            ratio = _contrast(_rgb(tokens["--ink-inverse"], tokens),
                              _rgb(tokens["--accent"], tokens))
            self.assertGreaterEqual(ratio, 4.5, theme)

    def test_the_focus_ring_is_visible_against_every_surface(self):
        for theme in THEME_SELECTORS:
            tokens = _tokens(theme)
            ring = _rgb(tokens["--focus-ring"], tokens)
            for surface in SURFACE_TOKENS:
                ratio = _contrast(ring, _rgb(tokens[surface], tokens))
                self.assertGreaterEqual(ratio, 3.0, f"{theme}: ring on {surface}")

    def test_shared_fields_resolve_to_readable_theme_pairs(self):
        for theme in THEME_SELECTORS:
            tokens = _tokens(theme)
            for ink in ("--control-ink", "--control-ink-muted"):
                for surface in ("--control-bg", "--control-bg-disabled",
                                "--control-bg-selected"):
                    ratio = _contrast(_rgb(tokens[ink], tokens),
                                      _rgb(tokens[surface], tokens))
                    self.assertGreaterEqual(
                        ratio, 4.5, f"{theme}: {ink} on {surface}")


class ParchmentLightTests(unittest.TestCase):
    """The light theme is designed, not inverted."""

    def setUp(self):
        start = DESIGN.index(THEME_SELECTORS["parchment-light"])
        self.block = DESIGN[start:DESIGN.index("\n}", start)]
        self.tokens = _tokens("parchment-light")

    def test_it_redefines_every_colour_group_rather_than_inheriting_dark_ones(self):
        for token in (TEXT_TOKENS + SURFACE_TOKENS
                      + ["--ink-inverse", "--line", "--line-strong",
                         "--accent-dim", "--accent-line", "--focus-ring"]):
            self.assertIn(f"{token}:", self.block,
                          f"{token} would inherit its CartoVox Dark value")

    def test_it_defines_its_own_shadows_instead_of_reusing_black_ones(self):
        # Black shadow on paper reads as dirt.
        for level in ("--shadow-1", "--shadow-2", "--shadow-3"):
            self.assertIn(f"{level}:", self.block)
        self.assertNotIn("rgba(0,0,0", self.block)
        self.assertNotIn("rgba(0, 0, 0", self.block)

    def test_map_scrims_stay_dark_in_the_light_theme(self):
        # Section 7.3: their contrast partner is the rendered map, not a
        # surface, so a light theme must not touch them.
        for scrim in ("--map-scrim", "--map-scrim-soft"):
            self.assertNotIn(scrim, self.block,
                             f"{scrim} must not be redefined by a theme")
            self.assertEqual(self.tokens[scrim], _tokens()[scrim])

    def test_the_paper_is_warm_rather_than_white(self):
        canvas = _rgb(self.tokens["--bg"], self.tokens)
        self.assertLess(canvas[2], canvas[0],
                        "the canvas should be warmer than neutral, not white")
        self.assertLess(max(canvas), 250, "stark white was explicitly rejected")


class AtlasTests(unittest.TestCase):
    """Atlas, the 1.0 default pair (owner, 2026-11-20).

    The dock rule above still holds in spirit: the instruments over the map
    never follow the light/dark flip. What a pair may do is bring its own
    dark for them, once, in the block both its themes share.
    """

    #: Every surface the chrome paints, in either theme.
    CHROME_SURFACES = ("--desk", "--sheet", "--sheet-2", "--sheet-3", "--sheet-4",
                       "--well", "--map-canvas", "--dock-bg", "--dock-bg-sunken",
                       "--dock-bg-raised", "--dock-bg-panel", "--dock-bg-hover",
                       "--dock-bg-active")
    #: How far blue may lead the mean of red and green, in 8-bit steps. The
    #: owner wants the night navy but never a saturated, glaring blue:
    #: Midnight atlas as first drawn led by up to 48 (36 on average), Atlas
    #: keeps about four fifths of that.
    MAX_BLUE_LEAD = 40
    MAX_MEAN_BLUE_LEAD = 32

    def test_no_chrome_surface_is_a_glaring_blue(self):
        for pair in DIRECTIONS.values():
            for theme in pair:
                tokens = _tokens(theme)
                leads = []
                for token in self.CHROME_SURFACES:
                    r, g, b = _rgb(tokens[token], tokens)
                    leads.append(b - (r + g) / 2)
                    self.assertLessEqual(leads[-1], self.MAX_BLUE_LEAD,
                                         f"{theme}: {token} is too saturated a blue")
                self.assertLessEqual(sum(leads) / len(leads), self.MAX_MEAN_BLUE_LEAD,
                                     f"{theme}: the chrome leans too far into blue")

    def test_the_scan_would_notice_midnight_atlas_as_first_drawn(self):
        # #1d3157 was the first draft's busiest panel.
        r, g, b = 0x1d, 0x31, 0x57
        self.assertGreater(b - (r + g) / 2, self.MAX_BLUE_LEAD)

    def test_following_the_system_lands_on_atlas(self):
        source = (WEB / "app-settings.js").read_text(encoding="utf-8")
        self.assertIn("prefersDark === false ? 'atlas-light' : 'atlas-dark'", source)

    def _block(self, theme):
        start = DESIGN.index(THEME_SELECTORS[theme])
        return DESIGN[start:DESIGN.index("\n}", start)]

    def test_atlas_dark_is_delta_dark_deepened(self):
        # Owner: "Delta dark as Atlas dark, with some black" -- each chrome
        # surface is Delta's own colour taken 30% toward black.
        delta, atlas = _tokens(), _tokens("atlas-dark")
        for token in ("--desk", "--sheet", "--sheet-2", "--sheet-3", "--sheet-4",
                      "--well", "--map-canvas"):
            for before, after in zip(_rgb(delta[token], delta), _rgb(atlas[token], atlas)):
                self.assertLessEqual(abs(after - round(before * .7)), 1, token)
        for token in ("--ink", "--ink-2", "--ink-3", "--brass", "--plate"):
            self.assertEqual(atlas[token], delta[token], f"{token} stays Delta's")

    def test_the_instruments_stay_dark_and_the_night_wears_its_own(self):
        for dark, light in DIRECTIONS.values():
            for theme in (dark, light):
                tokens = _tokens(theme)
                self.assertLess(_luminance(_rgb(tokens["--dock-bg"], tokens)), .03,
                                f"{theme}: the instruments must stay dark")
            tokens = _tokens(dark)
            for token in DOCK_FILLS:
                themed = token.replace("--dock-", "--", 1)
                self.assertEqual(_rgb(tokens[token], tokens),
                                 _rgb(tokens[themed], tokens), f"{dark}: {token}")

    def test_each_day_theme_is_designed_rather_than_inherited(self):
        for _dark, light in DIRECTIONS.values():
            block = self._block(light)
            for token in ("--sheet", "--sheet-2", "--sheet-3", "--sheet-4", "--desk",
                          "--well", "--ink", "--ink-2", "--ink-3", "--ink-inverse",
                          "--brass", "--brass-hi", "--brass-dim", "--brass-line",
                          "--rule", "--rule-2", "--danger", "--warning", "--ok",
                          "--plate", "--focus-ring", "--map-canvas"):
                self.assertIn(f"{token}:", block, f"{light}: {token}")
            self.assertNotIn("rgba(0, 0, 0", block, f"{light}: black shadow on paper")
            canvas = _rgb(_tokens(light)["--bg"], _tokens(light))
            self.assertLess(max(canvas), 250, f"{light}: stark white")


#: The panels that dock over the rendered map. Their surfaces are scrims, so
#: they stay dark in every theme — and so must their text.
DOCK_PANELS = (".cell-inspector", ".lore-overlay-panel", ".lore-feature-card",
               ".region-explorer", ".climate-lab-panel", ".weather-year-panel",
               ".director-audit-panel", ".erosion-lab-panel")

#: The World workspace's own chrome. It lies on the map only in the redesign
#: layout, so its exemption is scoped to that layout rather than global: below
#: the breakpoint these are an ordinary column of panels on the page, and the
#: dark ramp put light ink on parchment -- 37 failing pairs, the same defect
#: as the one this whole block exists for, with the theme on the other side.
WORLD_DOCK_PANELS = ("#world-context-panel", "#world-planet",
                     ".map-head .title-group", ".map-head .btn-row",
                     "#map-layer-legend", ".map-viewport",
                     ".map-resolution-badge", ".map-hud",
                     "#generated-map-library", ".sculptor", "#render-studio")

DOCK_INKS = ("--dock-ink", "--dock-ink-2", "--dock-ink-3", "--dock-accent",
             "--dock-danger")

#: The surface ramp the dock paints itself with. Aliasing the ink alone left
#: any component that fills itself -- a badge, a hovered row, a pressed
#: button -- holding its themed fill under dock-dark text. Measured across the
#: World workspace in Parchment Light that was 115 failing pairs.
DOCK_FILLS = ("--dock-bg", "--dock-bg-sunken", "--dock-bg-raised",
              "--dock-bg-panel", "--dock-bg-hover", "--dock-bg-active")

#: Variants of the accent and status colours. --accent-hi alone carries the
#: active row of the map library and the health score; --ok carries the
#: all-clear. Unaliased they flipped to their light-theme values on a dark
#: panel: 1.36:1 and 2.85:1.
#: --dock-ink-inverse is here rather than with the inks because it is not
#: text on a panel: it is what a primary button writes on the accent, so it
#: is measured against that instead of against the ramp.
DOCK_TINTS = ("--dock-accent-hi", "--dock-accent-dim", "--dock-accent-line",
              "--dock-warning", "--dock-info", "--dock-ok",
              "--dock-line-strong", "--dock-ink-inverse")


def _dock_block():
    """The exemption, as a (selector, body) pair.

    One block, not one per layout: splitting it so the World chrome followed
    the theme below the redesign's breakpoint was tried and measured worse
    (Parchment Light 37 failures to 59), because that narrow layout is an
    undesigned fallback the packaged window cannot reach.
    """
    source = _without_comments(STYLES)
    start = source.index("--ink:    var(--dock-ink)")
    assert "--ink:    var(--dock-ink)" not in source[start + 1:], (
        "the exemption must stay in one place")
    selector = source[:start].rsplit("}", 1)[-1].rsplit("{", 1)[0]
    return selector, source[start:source.index("}", start)]


def _composite(rgba, under):
    """Flatten one `rgba()` layer onto an opaque colour."""
    parts = [float(n) for n in re.findall(r"[\d.]+", rgba)]
    r, g, b = parts[:3]
    alpha = parts[3] if len(parts) > 3 else 1.0
    return tuple(c * alpha + u * (1 - alpha) for c, u in zip((r, g, b), under))


class MapDockContrastTests(unittest.TestCase):
    """Text on the map dock, measured against the dock rather than the theme.

    Parchment Light made every one of these panels unreadable and no test
    noticed: the surfaces are scrims, correctly exempt from theming, but the
    text on them was still drawing from the themed ramp. Measured in the
    browser before the fix, the cell inspector ran from 1.04:1 (value) to
    2.33:1 (heading) — nothing in it reached even 3:1 — while every one of
    those same pairs cleared AA in the dark default, which is why looking at
    it in the shipped theme proved nothing.

    Section 7.3 already said scrims keep their contrast partner outside the
    theme. This holds the other half of that sentence.
    """

    #: The translucent surfaces the dock's text lands on, flattened onto the
    #: map canvas beneath them. They were three literals (.94, .95, .98)
    #: until the colour audit named them: the inspector, lore and region
    #: panels are --dock-panel, and their sticky heads are the opaque
    #: --dock-bg, which the fill test below measures.
    SURFACE_TOKENS = ("--dock-panel", "--dock-surface", "--map-scrim",
                      "--map-scrim-strong")

    def test_the_dock_palette_exists(self):
        tokens = _tokens()
        for token in DOCK_INKS + ("--dock-line",):
            self.assertIn(token, tokens, f"{token} is what the dock reads")

    def test_no_theme_may_redefine_the_dock_palette(self):
        # The same rule the scrims live under: a theme that recoloured these
        # would put the panel's text back on the wrong side of its surface.
        for theme, marker in THEME_SELECTORS.items():
            if theme == "cartovox-dark":
                continue
            start = DESIGN.index(marker)
            block = DESIGN[start:DESIGN.index("\n}", start)]
            for token in DOCK_INKS + ("--dock-line",):
                self.assertNotIn(f"{token}:", block,
                                 f"{token} must not follow the theme")

    def test_every_dock_ink_clears_aa_on_every_dock_surface(self):
        # Per theme, because a 1.0 direction brings its own instruments and,
        # by day, a paper surround the scrims are laid over.
        failures = []
        for theme in THEME_SELECTORS:
            tokens = _tokens(theme)
            canvas = _rgb(tokens["--map-canvas"], tokens)
            for surface in (tokens[name] for name in self.SURFACE_TOKENS):
                under = _composite(surface, canvas)
                for token in DOCK_INKS:
                    ink = _rgb(tokens[token], tokens)
                    ratio = _contrast(ink, under)
                    if ratio < 4.5:
                        failures.append(f"{theme}: {token} on {surface}: {ratio:.2f}:1")
        self.assertEqual(failures, [], "text on the map dock must clear AA")

    def test_the_dock_aliases_the_themed_names_for_every_panel(self):
        # Aliasing once beats rewriting sixty declarations, but only if the
        # alias actually covers the panels — a missing one fails silently and
        # only under a light theme.
        selector, _body = _dock_block()
        for panel in DOCK_PANELS + WORLD_DOCK_PANELS:
            self.assertIn(panel, selector,
                          f"{panel} docks over the map but is not aliased")

    def test_the_exemption_covers_the_fills_as_well_as_the_ink(self):
        """Half an exemption is the same defect wearing the other hat.

        The block aliased --ink and --line but left --bg-active themed, so a
        badge on a dock panel painted itself #e0d2ba and then wrote #a7adb9
        on it: 1.51:1. The fills have to travel with the ink.
        """
        _selector, body = _dock_block()
        for token in DOCK_FILLS + DOCK_TINTS:
            themed = token.replace("--dock-", "--", 1)
            self.assertIn(f"var({token})", body,
                          f"{themed} must resolve to {token} on the dock")

    def test_a_primary_button_is_readable_on_the_dock_accent(self):
        """Parchment Light's --ink-inverse is near-white, which is right on
        its own dark accent and 1.8:1 on the dock's gold.

        "Apply & re-simulate" was the last of the dock's 425 elements still
        rendering differently between the two themes.
        """
        for theme in THEME_SELECTORS:
            tokens = _tokens(theme)
            for accent in ("--dock-accent", "--dock-accent-hi"):
                ratio = _contrast(_rgb(tokens["--dock-ink-inverse"], tokens),
                                  _rgb(tokens[accent], tokens))
                self.assertGreaterEqual(round(ratio, 2), 4.5,
                                        f"{theme}: ink-inverse on {accent}: {ratio:.2f}:1")

    def test_native_controls_take_the_exemption_too(self):
        """`color-scheme` is the one part a custom property cannot reach.

        It paints a range slider's track and a checkbox's box. Left on the
        theme, the sculptor's four sliders and its toggle rendered their
        light form inside a dark panel — the only five of the dock's 425
        elements that still differed between themes.
        """
        _selector, body = _dock_block()
        self.assertIn("color-scheme: dark", body)

    def test_shared_fields_take_the_complete_dock_palette(self):
        _selector, body = _dock_block()
        expected = {
            "--control-bg": "--dock-bg-sunken",
            "--control-bg-disabled": "--dock-bg-panel",
            "--control-bg-selected": "--dock-bg-active",
            "--control-ink": "--dock-ink",
            "--control-ink-muted": "--dock-ink-3",
            "--control-border": "--dock-line-strong",
            "--control-focus": "--dock-accent",
        }
        for control, dock in expected.items():
            self.assertIn(f"{control}:", body)
            self.assertIn(f"var({dock})", body)

    def test_the_dock_ramp_is_the_dark_ramp_exactly(self):
        """Aliasing must not be a redesign: CartoVox Dark has to be unchanged."""
        tokens = _tokens()
        for token in DOCK_FILLS:
            themed = token.replace("--dock-", "--", 1)
            self.assertEqual(_rgb(tokens[token], tokens),
                             _rgb(tokens[themed], tokens),
                             f"{token} should carry the {themed} literal")

    def test_no_theme_may_redefine_the_dock_ramp(self):
        for theme, marker in THEME_SELECTORS.items():
            if theme == "cartovox-dark":
                continue
            start = DESIGN.index(marker)
            block = DESIGN[start:DESIGN.index("\n}", start)]
            for token in DOCK_FILLS + DOCK_TINTS:
                self.assertNotIn(f"{token}:", block,
                                 f"{token} must not follow the theme")

    def test_every_dock_ink_clears_aa_on_every_dock_fill(self):
        """The surfaces above are the panels; these are what sits on them."""
        failures = []
        for theme in THEME_SELECTORS:
            tokens = _tokens(theme)
            for fill in DOCK_FILLS:
                under = _rgb(tokens[fill], tokens)
                for token in DOCK_INKS + ("--dock-accent-hi",):
                    ratio = _contrast(_rgb(tokens[token], tokens), under)
                    if ratio < 4.5:
                        failures.append(f"{theme}: {token} on {fill}: {ratio:.2f}:1")
        self.assertEqual(failures, [], "text on a dock fill must clear AA")

    def test_the_viewport_is_pinned_dark_under_its_own_scrims(self):
        """The letterbox the map sits in was painting itself --bg-sunken.

        Every scrim in the workspace mixes at .7 to .8, so in Parchment Light
        their worst case was pale parchment showing through -- which is the
        case they have to survive, because a bright map does the same thing.
        """
        selector, body = _dock_block()
        self.assertIn(".map-viewport", selector)
        self.assertIn("--bg-sunken: var(--dock-bg-sunken)".replace(" ", ""),
                      body.replace(" ", ""))

    def test_the_dock_states_its_own_text_colour(self):
        # Two of these panels set no colour of their own, so their body text
        # resolved --ink against the page instead of the panel: the alias
        # cannot reach text that never asked for it.
        _selector, body = _dock_block()
        self.assertIn("color: var(--ink)", body)


class TypeAndSpaceScaleTests(unittest.TestCase):
    def test_no_app_chrome_type_is_written_in_fixed_pixels(self):
        offenders = []
        for name in CHROME_SHEETS:
            source = (WEB / name).read_text(encoding="utf-8")
            body = re.sub(r":root[^{]*\{[^}]*\}", "", source)
            for exempt in TYPE_EXEMPTIONS:
                body = re.sub(rf"\.{re.escape(exempt)}\s*\{{[^}}]*\}}", "", body)
            for line in body.splitlines():
                if re.search(r"font-size:\s*[\d.]+px", line) or \
                        re.search(r"font:\s*(?:[\w-]+\s+)*?[\d.]+px", line):
                    offenders.append(f"{name}: {line.strip()[:70]}")
        self.assertEqual(offenders, [],
                         "a root type scale cannot move a fixed pixel size")

    def test_every_rem_type_size_is_a_step_on_the_scale(self):
        """98 distinct font sizes became twelve steps (DESIGN-REVIEW.md).

        The two most used sizes were 11px and 11.5px, a distinction no reader
        sees and every neighbouring rule disagreed about. Nothing rejected a
        new number, so each screen designed on its own day added a few more.
        This is what rejects them now: a rem size is a `var(--text-*)`.
        Relative `em` sizes (proportions of their parent) and the author's
        own manuscript size, a `var()` with a fallback, are not literals.
        """
        offenders = []
        for path in sorted(WEB.glob("*.css")):
            source = _without_comments(path.read_text(encoding="utf-8"))
            for line_number, line in enumerate(source.splitlines(), 1):
                for match in re.finditer(
                        r"(?:font-size\s*:\s*|(?<![\w-])font\s*:[^;{}]*?)"
                        r"(?<![\w.(/-])(\d*\.?\d+)rem", line):
                    offenders.append(f"{path.name}:{line_number} "
                                     f"{match.group(1)}rem")
        self.assertEqual(offenders, [], "use the --text-* step nearest the "
                         "size you meant; add a step only by design")

    def test_spacing_sits_on_the_grid_and_names_its_steps(self):
        """63 spacing values became a grid (DESIGN-REVIEW.md).

        `--space-1..5` existed, but 3, 5, 7 and 9px were the tell of
        components nudged by hand beside them, and compact density could
        only tighten the rules that happened to use a token. Padding, margin
        and gap now take: 0, a 1px hairline, even pixels to 24, fours to 48,
        and free layout geometry above that. A grid step that has a token is
        written as the token, so compact density reaches it. Lengths inside
        calc(), clamp() or env() are geometry and are not judged.
        """
        offenders = []
        for path in sorted(WEB.glob("*.css")):
            source = _without_comments(path.read_text(encoding="utf-8"))
            for line_number, line in enumerate(source.splitlines(), 1):
                for match in re.finditer(
                        r"(?<![\w-])(?:padding|margin|gap|row-gap|column-gap)"
                        r"(?:-[a-z-]+)?\s*:\s*([^;{}]+)", line):
                    value, depth, top = match.group(1), 0, ""
                    for char in value:
                        depth += char == "("
                        top += char if depth == 0 else ""
                        depth -= char == ")"
                    for number, unit in re.findall(
                            r"(?<![\w.#-])(-?\d*\.?\d+)(px|rem)\b", top):
                        px = abs(float(number)) * (16 if unit == "rem" else 1)
                        off_grid = px <= 48 and px not in (0, 1) and (
                            px % 2 or (px > 24 and px % 4))
                        untokened = (unit == "px" and float(number) > 0
                                     and px in (4, 8, 12, 16, 24))
                        if unit == "rem" or off_grid or untokened:
                            offenders.append(f"{path.name}:{line_number} "
                                             f"{match.group(0)[:60]}")
        self.assertEqual(offenders, [], "snap to the grid; 4/8/12/16/24px "
                         "are var(--space-1..5)")

    def test_breakpoints_come_from_one_set_and_never_overlap(self):
        """About 29 widths became ten (DESIGN-REVIEW.md, minor findings).

        `max-width: 900px` and `min-width: 900px` were both live, so at
        exactly 900px two layouts applied at once, and 1100 did the same.
        Each band is now `max-width: N` paired with `min-width: N + 1`.
        Every snap widened its squeeze rule rather than narrowing it: a rule
        that compacts a strip below 1180px is still needed at 1190px (the
        manuscript's Save button wrapped when one was narrowed instead).
        """
        allowed = {420, 620, 760, 820, 899, 1099, 1200, 1280, 1400, 1520}
        found = {"max": set(), "min": set()}
        for path in sorted(WEB.glob("*.css")):
            source = _without_comments(path.read_text(encoding="utf-8"))
            for query in re.findall(r"@media[^{]*", source):
                for edge, width in re.findall(r"(max|min)-width:\s*(\d+)px",
                                              query):
                    found[edge].add(int(width))
        self.assertEqual(found["max"] - allowed, set(),
                         "a max-width outside the breakpoint set")
        self.assertEqual({w - 1 for w in found["min"]} - allowed, set(),
                         "a min-width that does not start the band above one")
        self.assertEqual(found["max"] & found["min"], set(),
                         "a width that is both a max and a min applies two "
                         "layouts at once")

    def test_the_scale_is_eleven_rising_steps_in_rem(self):
        """Twelve steps became eleven in the 1.0 design system: 22px page
        titles sat a step from both 20px panel headings and 24px workspace
        headings, a distinction no reader saw. Page titles are 24px now."""
        tokens = _tokens()
        names = ["--text-2xs", "--text-xs", "--text-sm", "--text-base",
                 "--text-md", "--text-lg", "--text-xl", "--text-2xl",
                 "--text-4xl", "--text-5xl", "--text-6xl"]
        values = []
        for name in names:
            self.assertRegex(tokens.get(name, ""), r"^\d*\.?\d+rem$", name)
            values.append(float(tokens[name][:-3]))
        self.assertEqual(values, sorted(set(values)), "steps must rise")
        self.assertGreaterEqual(values[0] * 16, 10.5,
                                "micro labels keep the compact default size requested by the author")
        self.assertEqual(float(tokens['--text-base'][:-3]) * 16, 13,
                         "default controls stay compact; enlarged text remains an opt-in preference")
        declared = {t for t in tokens if t.startswith("--text-")
                    and t != "--text-scale"}
        self.assertEqual(declared, set(names), "one scale, no side steps")

    def test_the_exempted_fixed_type_is_map_content_and_says_so(self):
        for exempt in TYPE_EXEMPTIONS:
            index = STYLES.index(exempt)
            preceding = STYLES[max(0, index - 260):index]
            self.assertIn("Fixed px on purpose", preceding,
                          f"{exempt} is exempt but does not explain why")

    def test_the_scale_drives_the_root_and_the_choices_are_bounded(self):
        self.assertIn("font-size: calc(100% * var(--text-scale))", STYLES)
        for scale in ("1.1", "1.25"):
            self.assertIn(f':root[data-text-scale="{scale}"]', DESIGN)
        self.assertIn(':root[data-ui-density="compact"]', DESIGN)

    def test_compact_density_keeps_a_reachable_touch_target(self):
        block = DESIGN[DESIGN.index(':root[data-ui-density="compact"]'):]
        block = block[:block.index("}")]
        for match in re.finditer(r"--control-h[\w-]*:\s*(\d+)px", block):
            self.assertGreaterEqual(int(match.group(1)), 30,
                                    "compact must not shrink a control to a "
                                    "size the phone layout cannot pad to 44px")


#: The three type roles (UI sans, reading serif, measured-number mono), the
#: heading voice and the brand wordmark, as the only faces a rule may name.
FONT_ROLES = ("var(--sans)", "var(--serif)", "var(--mono)", "var(--display)",
              "var(--heading-face)", "var(--wordmark)", "inherit")

#: Faces that are content rather than chrome: the author's own book (their
#: chosen face, with its fallbacks), the printed homebrew layouts, the reading
#: faces offered in the Write tab and the brand faces themselves.
FONT_CONTENT = re.compile(r"var\(--ms-|data-page-layout|\.reading-face-|\.lore-label|"
                          r"\.manuscript-|\.ms-|\.atlas-plate|\.sheet-title|"
                          r"\.wordmark|\.brand-")

#: Every button variant the grammar defines. Markup and scripts may use only
#: these: a new look is a decision for design-system.css, not a new class.
BUTTON_GRAMMAR = ("btn-primary", "btn-secondary", "btn-ghost", "btn-quiet",
                  "btn-danger", "btn-sm", "btn-block", "btn-row")


class DesignSystemTests(unittest.TestCase):
    """The 1.0 design system: one sheet decides the look, and these caps keep
    the surface sheets from deciding it again one screen at a time."""

    def test_every_colour_token_lives_in_the_design_system(self):
        for theme, marker in THEME_SELECTORS.items():
            self.assertIn(marker, DESIGN, theme)
            for name in CHROME_SHEETS[1:]:
                if theme == "cartovox-dark":
                    continue
                self.assertNotIn(marker + " {", (WEB / name).read_text(encoding="utf-8"),
                                 f"{name} declares the {theme} theme again")
        for token in ("--ink", "--accent", "--sheet", "--text-base", "--space-3",
                      "--shadow-2", "--r", "--dur-2", "--ease"):
            self.assertRegex(_root_block(DESIGN), rf"\n\s*{re.escape(token)}:", token)

    def test_chrome_faces_are_the_three_roles(self):
        offenders = []
        for path in sorted(WEB.glob("*.css")):
            source = re.sub(r"@font-face\s*\{[^}]*\}", "",
                            _without_comments(path.read_text(encoding="utf-8")))
            for match in re.finditer(r"([^{}]*)\{([^{}]*)\}", source):
                selector, body = match.group(1), match.group(2)
                for face in re.findall(r"font-family\s*:\s*([^;}]+)", body):
                    face = face.strip()
                    if face in FONT_ROLES or FONT_CONTENT.search(selector + face):
                        continue
                    offenders.append(f"{path.name}: {' '.join(selector.split())[-50:]} -> {face}")
        self.assertEqual(offenders, [], "name a role token, not a face")

    def test_the_type_roles_are_the_bundled_faces(self):
        tokens = _tokens()
        self.assertTrue(tokens["--sans"].startswith("'Archivo'"))
        self.assertTrue(tokens["--serif"].startswith("'Newsreader'"))
        self.assertTrue(tokens["--mono"].startswith("'DM Mono'"))
        # In the studio the heading voice is the UI sans, not a fourth face.
        self.assertRegex(DESIGN, r"--display:\s*var\(--sans\);")

    def test_chrome_motion_is_drawn_from_the_motion_tokens(self):
        tokens = _tokens()
        self.assertEqual([tokens[name] for name in ("--dur-1", "--dur-2", "--dur-3")],
                         ["120ms", "200ms", "320ms"])
        offenders = []
        for name in CHROME_SHEETS + ("map-view.css",):
            source = _without_comments((WEB / name).read_text(encoding="utf-8"))
            for value in re.findall(r"(?<![\w-])transition(?:-duration|-timing-function)?"
                                    r"\s*:\s*([^;{}]+)", source):
                literal = re.sub(r"var\(--(dur-[123]|ease)\)", "", value)
                if re.search(r"\d*\.?\d+m?s\b|ease|cubic-bezier", literal):
                    offenders.append(f"{name}: {value.strip()[:60]}")
        self.assertEqual(offenders, [], "a duration is var(--dur-1..3) and "
                         "the easing var(--ease), so reduced motion reaches it")

    def test_reduced_motion_stops_every_token_timed_movement(self):
        block = DESIGN[DESIGN.index(':root[data-motion="reduced"]'):]
        block = block[:block.index("}")]
        for token in ("--dur-1", "--dur-2", "--dur-3"):
            self.assertIn(f"{token}: 0ms", block)

    def test_buttons_are_one_grammar(self):
        used = set()
        for path in list(WEB.glob("*.html")) + list(WEB.glob("*.js")):
            text = path.read_text(encoding="utf-8")
            for attr in re.findall(r"class(?:Name)?\s*[=:]\s*['\"`]([^'\"`]*)", text):
                used |= set(re.findall(r"(?<![\w-])(btn-[a-z]+)(?![\w-])", attr))
        self.assertEqual(used - set(BUTTON_GRAMMAR), set(),
                         "a button variant outside the grammar")
        # Each kind's look is written once, in the design system.
        for variant in ("btn-primary", "btn-quiet", "btn-danger"):
            self.assertIn(f".{variant}, #app .{variant}", DESIGN, variant)
        # No other sheet paints a bare button kind again (a context may
        # still resize or recolour a button where it lives).
        for name in CHROME_SHEETS[1:]:
            source = _without_comments((WEB / name).read_text(encoding="utf-8"))
            for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", source):
                if not re.search(r"(?<![\w-])(background|color|border(-color)?|box-shadow)\s*:", body):
                    continue
                for part in (" ".join(p.split()) for p in selector.split(",")):
                    self.assertNotRegex(
                        part, r"^(#app )?\.btn(-primary|-secondary|-ghost|-quiet|-danger)?(:hover)?$",
                        f"{name} restates the button grammar: {part}")

    def test_secondary_buttons_are_a_tone_not_an_outline(self):
        rule = DESIGN[DESIGN.index(".btn, #app .btn,"):]
        rule = rule[:rule.index("}")]
        self.assertIn("border: 1px solid transparent", rule)
        self.assertIn("background: var(--sheet-3)", rule)


if __name__ == "__main__":
    unittest.main()


#: Corners rounder than the controls' 2px (``--r``), counted over every
#: sheet. The design is square: 0 on sheets and dialogs, 2px on controls,
#: 1px on stamps. What is left is drawn content -- map keys and swatches,
#: story-canvas cards, tabletop tokens and pins, the scene player's own
#: button. A ratchet: lower it when one goes, never raise it for chrome
#: (Find places, Saved views and the oblique and voxel dialogs used to
#: round 8-16px, their chips were pills; the name-meaning and draft cards,
#: lineage diagram, flag preview, Library continue card and the tabletop's
#: fields and notes 4-18px).
ROUNDED_CORNER_BUDGET = 15


def test_chrome_corners_stay_square():
    rounded = 0
    for sheet in sorted(WEB.glob("*.css")):
        source = _without_comments(sheet.read_text(encoding="utf-8"))
        for value in re.findall(r"border-radius:\s*([^;}]+)", source):
            if re.match(r"(var\(--space-[1-9]\)|[3-9]px|[1-9]\d+px)", value.strip()):
                rounded += 1
    assert rounded <= ROUNDED_CORNER_BUDGET, (
        f"{rounded} rounded corners; chrome uses var(--r), var(--r-stamp) or var(--r-lg)")
