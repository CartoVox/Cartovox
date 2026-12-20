"""Every visible control explains itself on hover.

The owner (9 Dec): "Make sure every button and option has an explanation on
mouse hover (I found Folded belt has none, there might be more)." The app's
tooltip layer (web/ui-hints.js) turns a control's `title` (or `data-tip`) into
the one styled tooltip, and folds a `field-help`-style note on to the control
it explains. A tip says what the control does or what the option means; it
never repeats the label.

This journey walks the whole app -- a fixture globe and a Sketch ringworld --
and records, per surface, every visible enabled button, link-button, toggle,
segmented option/chip, link and form control that has no explanation.
Labelled plain text entries are exempt. Missing explanations and unreached
surfaces fail the journey. For the owner's quality pass, every control that
does have a tip is also compared with its caption and accessible name; tips
that add nothing beyond the name fail the journey unless they are on the
helper's reviewed allowlist. Each viewport writes a separate diagnostic
report outside the repository.
"""

from __future__ import annotations

import datetime
import json
import os
from pathlib import Path

import pytest

import test_no_clipped_text as clip
from control_tip_quality import allowlist_reason, near_caption_reason
from test_no_clipped_text import Sweep


pytestmark = [
    pytest.mark.e2e,
    pytest.mark.merge_on_demand,
    pytest.mark.viewports(
        "desktop", "compact", reason="both navigation layouts must expose their control explanations"),
]

OUTPUT_DIR = Path(os.environ.get("CVX_UFL3_OUT", "/tmp/cvx-ufl3"))

#: A control held disabled with a "Wait for..." reason is loading something:
#: Create's feature list, an imported map, a running search. The sweep skips
#: disabled controls, so without this wait whether the audit sees them depends
#: on how fast the lists arrive (Create's limits buttons were missed on
#: a loaded machine and present on a fast one). True once every visible such
#: control has settled; LOADING_PENDING names the stragglers.
LOADING_SELECTOR = """[...document.querySelectorAll(
  '[data-disabled-reason], [data-disabled-hint]')].filter(el =>
    el.getClientRects().length
    && el.checkVisibility({visibilityProperty: true})
    && getComputedStyle(el).visibility !== 'hidden'
    && /^wait for/i.test((el.dataset.disabledReason || el.dataset.disabledHint || '').trim())
    && (el.matches(':disabled') || el.getAttribute('aria-disabled') === 'true'))"""
LOADING_CONTROLS = f"() => {LOADING_SELECTOR}.length === 0"
LOADING_PENDING = f"""() => {LOADING_SELECTOR}
  .map(el => `${{el.id || el.tagName.toLowerCase()}}: `
    + `${{el.dataset.disabledReason || el.dataset.disabledHint}}`).join('; ')"""

#: Which workspace a surface belongs to. The audit's whole point is the
#: per-workspace totals, and a surface name is the only thing the sweep keeps.
WORKSPACES = (
    ("create", "Create"),
    ("deep-time", "Create"),
    ("import-or-draw", "Create"),
    ("map-review", "Create"),
    ("earth", "Create"),
    ("ringworld-create", "Create"),
    ("torus-create", "Create"),
    ("flat-create", "Create"),
    ("discover", "Discover"),
    ("disc", "Create"),
    ("region", "Create"),
    ("3d-terrain", "World map"),
    ("explore3d", "Ring world"),
    ("tool-btn-flat-explore3d", "Ring world"),
    ("tool-btn-ringworld-arch", "Ring world"),
    ("world", "World map"),
    ("export-", "World map"),
    ("tool-", "World map"),
    ("nations", "World map"),
    ("world-facts", "World map"),
    ("continents", "World map"),
    ("coast-lab", "World map"),
    ("cell-inspector", "World map"),
    ("sculptor", "World map"),
    ("render-studio", "World map"),
    ("atlas", "World map"),
    ("travel", "World map"),
    ("campaign", "World map"),
    ("scenes", "World map"),
    ("ringworld", "Ring world"),
    ("ring-system", "Ring world"),
    ("dossier", "Write"),
    ("compendium", "Write"),
    ("chronicle", "Write"),
    ("manuscript", "Write"),
    ("library", "Library"),
    ("settings", "Settings"),
    ("make", "Make"),
    ("palette", "Global chrome"),
    ("layout", "Global chrome"),
    ("title-screen", "Title & welcome"),
    ("welcome", "Title & welcome"),
    ("tour", "Title & welcome"),
)


def workspace_of(surface: str) -> str:
    for prefix, name in WORKSPACES:
        if surface.startswith(prefix):
            return name
    return surface

#: Every control the owner named, at the point a person sees it. `title` is
#: read too: ui-hints converts it on sight and a scan that runs before the
#: conversion must still count it as an explanation. A checkbox or radio is
#: explained by its own tip or by its label's tip/folded note. A `.hint-mark`
#: is the affordance that shows an explanation, never a control that needs one.
SCAN = r"""
() => {
  const visible = el => {
    // A native picker's menu lives outside the DOM. Its choices are
    // available whenever the enabled picker is visible, even though
    // the browser gives each option a zero-sized layout rectangle.
    if (el.matches('option')) {
      const select = el.closest('select');
      return select && !select.disabled && !el.closest('[hidden], optgroup:disabled')
        && getComputedStyle(el).display !== 'none' && visible(select);
    }
    if (!el.getClientRects().length || !el.checkVisibility({visibilityProperty: true})) return false;
    if (el.closest('[inert]')) return false;
    const style = getComputedStyle(el);
    return style.visibility !== 'hidden' && style.display !== 'none';
  };
  const disabled = el => el.matches(':disabled')
    || el.getAttribute('aria-disabled') === 'true'
    || el.getAttribute('data-disabled-reason')
    || el.classList.contains('disabled') || el.classList.contains('is-disabled');
  const words = text => (text || '').toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
  // A shortcut beside the caption or the tip is not part of the explanation.
  const shortcut = /\s*(?:·\s*(?:key \S+|[⌘⌥⇧⌃]+\S+)|\((?:[A-Z]|Esc|Enter|Delete|[⌘⌥⇧⌃][^)]*|(?:Ctrl|Cmd|Alt|Shift)[+/][^)]*)\))\.?$/i;
  const tipBody = tip => tip.replace(shortcut, '');
  const issue = el => {
    // Start's menu writes its own caption for the highlighted item (its
    // aria-describedby note, or Continue's note inside it) and ui-hints
    // stands aside there (fe84d7506), so that caption is the explanation.
    if (el.closest('.title-menu') && el.matches('.title-item')) {
      const caption = (el.getAttribute('aria-describedby') || '').split(/\s+/)
        .map(id => document.getElementById(id)?.textContent.trim() || '').join(' ').trim()
        || el.querySelector('.title-item-note')?.textContent.trim();
      return caption ? '' : 'missing explanation';
    }
    const tip = window.AtlasUiHints.instance.explanationFor(el).trim();
    if (!tip) return 'missing explanation';
    const caption = words(el.innerText);
    const explanation = tipBody(tip);
    if (caption && words(explanation) === caption) {
      return 'tooltip repeats the visible caption';
    }
    if (el.matches('button, a[href], [role=button]') && !caption
        && !el.getAttribute('aria-label')?.trim()
        && !el.getAttribute('aria-labelledby')?.split(/\s+/).some(id =>
          document.getElementById(id)?.textContent.trim())) return 'unnamed icon control';
    return '';
  };
  // A modal owns the screen; controls behind it cannot be reached. A
  // non-modal panel (an aside, an open details) does not, so the audit
  // stays on the whole page for it.
  const dialogs = [...document.querySelectorAll(
    'dialog[open]:modal, [role="dialog"][aria-modal="true"]')].filter(visible);
  const root = dialogs.length ? dialogs[dialogs.length - 1] : document.body;
  const selector = [
    'button', 'a[href]', '.btn', 'details > summary', 'select', 'select option', 'textarea',
    'input:not([type=hidden])', '[contenteditable=true]', '[aria-pressed]',
    ...['button', 'checkbox', 'menuitem', 'menuitemcheckbox', 'menuitemradio', 'option',
      'radio', 'slider', 'switch', 'tab', 'treeitem'].map(role => `[role="${role}"]`),
  ].join(', ');
  // A labelled text entry already tells the reader what to type. Action,
  // file, numeric and choice inputs must explain their effect like buttons.
  const selfExplainingEntry = el => {
    if (!el.matches('textarea, [contenteditable=true], input:not([type]), input[type=text], input[type=search], input[type=email], input[type=url], input[type=password], input[type=tel]')) return false;
    return Boolean(el.getAttribute('aria-label')?.trim()
      || Array.from(el.labels || []).some(label => label.textContent.trim())
      || el.getAttribute('aria-labelledby')?.split(/\s+/).some(id =>
        document.getElementById(id)?.textContent.trim()));
  };
  const named = el => (el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim();
  const controls = [...root.querySelectorAll(selector)].filter(el =>
    visible(el) && !disabled(el) && !selfExplainingEntry(el) && !el.closest('.hint-mark, .ui-tip, .hint-collapsed'));
  const describe = (el, extra) => ({
    ...extra,
    tag: el.tagName.toLowerCase(),
    type: el.getAttribute('type') || '',
    id: el.id || '',
    name: el.getAttribute('name') || '',
    aria: named(el),
    class: (el.className || '').toString().replace(/\s+/g, ' ').trim().slice(0, 120),
    text: (el.innerText || el.value || '').replace(/\s+/g, ' ').trim().slice(0, 120),
    label: (el.labels && el.labels[0]
      ? el.labels[0].innerText : '').replace(/\s+/g, ' ').trim().slice(0, 120),
    section: el.parentElement?.closest('[id]')?.id || '',
    action: Object.fromEntries(Object.entries(el.dataset || {}).filter(([key]) =>
      key !== 'i18n' && key !== 'i18nAttrs' && key !== 'tip' && key !== 'tipName')),
  });
  const missing = controls.map(el => [el, issue(el)]).filter(([, reason]) => reason)
    .map(([el, reason]) => describe(el, {reason}));
  // The quality pass needs the words a reader sees beside every control that
  // does have a tip, so the helper can tell an explanation from a caption.
  const tips = controls.map(el => {
    const tip = window.AtlasUiHints.instance.explanationFor(el).trim();
    if (!tip) return null;
    return describe(el, {tip: tipBody(tip).trim(), tipRaw: tip});
  }).filter(Boolean);
  return {root: root === document.body ? 'body' : (root.id || root.tagName.toLowerCase()),
          checked: controls.length, missing, tips};
}
"""


def _key(row: dict) -> str:
    if row.get("id"):
        return f"id:{row['id']}"
    return "sig:" + "|".join([
        row.get("tag", ""), row.get("type", ""), row.get("aria", ""),
        row.get("class", ""), row.get("text", ""), row.get("label", ""),
    ])


class TipSweep(Sweep):
    """The clipping sweep's journey, scanning for explanations instead."""

    def __init__(self, atlas_page, theme):
        super().__init__(atlas_page, theme)
        self.output = OUTPUT_DIR / f"missing-control-tips-{atlas_page.viewport['name']}.json"
        self.checked = 0
        self.tipped = 0
        self.allowed_keys: set[str] = set()
        self.surfaces: list[dict] = []
        self.controls: dict[str, dict] = {}
        self.flagged: dict[str, dict] = {}

    def home(self) -> None:
        """Return to the Library, once more if a reload ran out of room.

        The sweep reloads between every surface; on a loaded machine one
        reload can fail with the browser's net::ERR_INSUFFICIENT_RESOURCES
        before the Library draws. That is the environment, not a missing
        explanation, so the audit asks again rather than losing the run.
        """
        for attempt in range(3):
            try:
                if attempt:
                    self.page.wait_for_timeout(2_000)
                    self.page.reload(wait_until="domcontentloaded")
                    self.page.locator("#archive-grid article.world-card").first.wait_for(
                        state="visible", timeout=60_000)
                else:
                    super().home()
                return
            except Exception:  # noqa: BLE001 - retried; the third attempt raises
                if attempt == 2:
                    raise

    def scan(self, surface: str, also: str = "") -> None:
        self._record(surface)
        if surface == "create-describe":
            self.page.locator("#btn-create-earth").click()
            card = self.page.locator("#create-earth-card")
            card.locator('[data-earth-tier="full"]').wait_for(state="visible")
            self._record("earth-create-tiers")
            choices = card.locator("[data-earth-mode]")
            original = card.locator("[data-earth-mode]:checked").input_value()
            try:
                for choice in choices.all():
                    choice.check()
                    self._record(f"earth-create-{choice.input_value()}")
            finally:
                card.locator(f'[data-earth-mode][value="{original}"]').check()
            self.page.keyboard.press("Escape")
            card.wait_for(state="hidden")
        if surface == "library":
            switcher = self.page.locator(".world-chip-button")
            if switcher.is_visible():
                switcher.click()
                self.page.locator(".world-chip-menu").wait_for(state="visible")
                self._record("library-world-switcher")
                switcher.click()
        if surface == "world-export-menu":
            # The task shortcuts and All formats share actions but use different
            # controls. Open each disclosure so both sets are checked.
            drawers = self.page.locator('#export-dropdown-menu details[name="export-intent"]')
            for drawer in drawers.all():
                summary = drawer.locator(":scope > summary")
                name = summary.get_attribute("aria-labelledby")
                was_open = drawer.evaluate("el => el.open")
                if not was_open:
                    summary.click()
                try:
                    self._record(f"world-export-{name}")
                finally:
                    if not was_open:
                        self.page.locator("#export-sheet-back").click()
        if surface == "ringworld-card-flat-world-sculpt":
            brush = self.page.locator("#flat-world-sculpt #flat-sculpt-mode")
            original = brush.input_value()
            try:
                for mode in ("landform", "island_outline"):
                    brush.select_option(mode)
                    self._record(f"ringworld-sculpt-{mode}")
            finally:
                brush.select_option(original)
        if surface == "render-studio":
            panel = self.page.locator("#render-studio")
            tabs = panel.locator("[data-render-task]")
            current = panel.locator("[data-render-task][aria-selected=true]")
            original = current.get_attribute("data-render-task")
            for name in tabs.evaluate_all("nodes => nodes.map(n => n.dataset.renderTask)"):
                panel.locator(f'[data-render-task="{name}"]').click()
                view = panel.locator(f'[data-render-task-view="{name}"]')
                # The four tabs hold separate controls. Open their nested
                # disclosures before scanning and restore exactly those we opened.
                closed = view.evaluate_handle("el => [...el.querySelectorAll('details:not([open])')]")
                try:
                    closed.evaluate("nodes => nodes.forEach(n => { n.open = true; })")
                    self._record(f"render-studio-{name}")
                finally:
                    closed.evaluate("nodes => nodes.forEach(n => { n.open = false; })")
                    closed.dispose()
            panel.locator(f'[data-render-task="{original}"]').click()
        if surface == "settings-customise":
            # The Show/Pin rows only become visible inside their groups.
            # Exercise each workspace, including its maps and settings.
            workspace = self.page.locator("#customise-workspace")
            original = workspace.input_value()
            try:
                for value in workspace.locator("option").evaluate_all("opts => opts.map(o => o.value)"):
                    workspace.select_option(value)
                    groups = self.page.locator("#customise-surfaces details:not([open])")
                    groups.evaluate_all("nodes => nodes.forEach(n => { n.open = true; })")
                    self._record(f"settings-customise-{value}")
            finally:
                workspace.select_option(original)

    def _record(self, surface: str) -> None:
        clip._wait_for_rendered_controls(self.page)
        # A list still loading (a "Wait for..." disabled reason) would make a
        # control invisible to the audit. Wait for it, and name the surface as
        # unreached if it never settles rather than silently pass without it.
        try:
            self.page.wait_for_function(LOADING_CONTROLS, timeout=90_000)
        except Exception:  # noqa: BLE001 - recorded, and unreached fails the run
            self.unreached.append(
                f"{surface}: controls still waiting to load "
                f"({self.page.evaluate(LOADING_PENDING)[:160]})")
        # Fold every note and spend every title now, so the scan sees the
        # tooltips a reader will actually get rather than the pre-scan DOM.
        self.page.evaluate("() => window.AtlasUiHints?.instance?.refresh?.()")
        result = self.page.evaluate(SCAN)
        rows = result["missing"]
        for row in rows:
            row["surface"] = surface
            row["workspace"] = workspace_of(surface)
        keys = []
        for row in rows:
            key = _key(row)
            keys.append(key)
            seen = self.controls.setdefault(key, {
                "key": key, "occurrences": 0, "surfaces": [], "sample": row,
            })
            seen["occurrences"] += 1
            if surface not in seen["surfaces"]:
                seen["surfaces"].append(surface)
        flagged_keys = []
        for row in result.get("tips", []):
            row["surface"] = surface
            row["workspace"] = workspace_of(surface)
            reason = near_caption_reason(
                row.get("text", ""), row.get("aria", ""), row.get("tip", ""))
            if not reason:
                continue
            key = _key(row)
            if allowlist_reason(row, key):
                self.allowed_keys.add(key)
                continue
            flagged_keys.append(key)
            seen = self.flagged.setdefault(key, {
                "key": key, "occurrences": 0, "surfaces": [],
                "sample": dict(row, reason=reason),
            })
            seen["occurrences"] += 1
            if surface not in seen["surfaces"]:
                seen["surfaces"].append(surface)
        self.tipped += len(result.get("tips", []))
        self.checked += result["checked"]
        self.surfaces.append({
            "surface": surface,
            "workspace": workspace_of(surface),
            "checked": result["checked"],
            "missing": len(set(keys)),
            "flagged": len(set(flagged_keys)),
            "root": result["root"],
        })
        self.write()

    def write(self) -> None:
        if not self.surfaces:
            return
        unique = list(self.controls.values())
        global_keys = {row["key"] for row in unique if len(row["surfaces"]) >= 8}
        workspaces: dict[str, dict] = {}
        for surface in self.surfaces:
            total = workspaces.setdefault(surface["workspace"], {
                "surfaces": 0, "checked": 0, "missing": 0, "missing_keys": set(),
            })
            total["surfaces"] += 1
            total["checked"] += surface["checked"]
        for row in unique:
            if row["key"] in global_keys:
                continue
            for surface in row["surfaces"]:
                name = workspace_of(surface)
                if name in workspaces:
                    workspaces[name]["missing_keys"].add(row["key"])
        for total in workspaces.values():
            total["missing"] = len(total.pop("missing_keys"))
        top = sorted(unique, key=lambda row: (
            len(row["surfaces"]), row["occurrences"]), reverse=True)[:30]
        # The quality pass keeps every control that does have a tip, then
        # flags the ones whose tip only restates the name (UFL3 phase B).
        unique_flagged = list(self.flagged.values())
        flagged_global = {row["key"] for row in unique_flagged
                          if len(row["surfaces"]) >= 8}
        flagged_workspaces: dict[str, dict] = {}
        for surface in self.surfaces:
            flagged_workspaces.setdefault(surface["workspace"], {
                "flagged": 0, "flagged_keys": set(),
            })
        for row in unique_flagged:
            if row["key"] in flagged_global:
                continue
            for surface in row["surfaces"]:
                name = workspace_of(surface)
                if name in flagged_workspaces:
                    flagged_workspaces[name]["flagged_keys"].add(row["key"])
        def usage(row: dict) -> tuple[int, int]:
            return (len(row["surfaces"]), row["occurrences"])
        def flagged_row(row: dict) -> dict:
            return {
                "key": row["key"],
                "occurrences": row["occurrences"],
                "surfaces": row["surfaces"][:8],
                "surface_count": len(row["surfaces"]),
                "sample": row["sample"],
            }
        def top_flagged(rows: list[dict]) -> list[dict]:
            return [flagged_row(row) for row in sorted(
                rows, key=usage, reverse=True)[:60]]
        workspace_top = {}
        for name, total in flagged_workspaces.items():
            total["flagged"] = len(total.pop("flagged_keys"))
            workspace_top[name] = top_flagged([
                row for row in unique_flagged
                if row["key"] not in flagged_global
                and any(workspace_of(surface) == name
                        for surface in row["surfaces"])])
        reasons: dict[str, int] = {}
        for row in unique_flagged:
            reason = row["sample"].get("reason", "")
            reasons[reason] = reasons.get(reason, 0) + 1
        self.output.parent.mkdir(parents=True, exist_ok=True)
        self.output.write_text(json.dumps({
            "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "viewport": self.atlas.viewport["name"],
            "totals": {
                "surfaces": len(self.surfaces),
                "controls_checked": self.checked,
                "unique_controls_missing": len(unique),
                "global_chrome_missing": len(global_keys),
                "controls_with_tip": self.tipped,
                "unique_controls_flagged": len(unique_flagged),
                "unique_controls_allowlisted": len(self.allowed_keys),
                "global_chrome_flagged": len(flagged_global),
            },
            "workspaces": workspaces,
            "flagged": {
                "workspaces": {name: total["flagged"]
                               for name, total in flagged_workspaces.items()},
                "reasons": reasons,
                "top": top_flagged(unique_flagged),
                "top_by_workspace": workspace_top,
                "all": [flagged_row(row) for row in sorted(
                    unique_flagged, key=usage, reverse=True)],
            },
            "surfaces": self.surfaces,
            "unreached": self.unreached,
            "top_missing": [{
                "key": row["key"],
                "occurrences": row["occurrences"],
                "surfaces": row["surfaces"][:8],
                "surface_count": len(row["surfaces"]),
                "sample": row["sample"],
            } for row in top],
            "missing": sorted(unique, key=lambda row: (
                -len(row["surfaces"]), row["key"])),
        }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _extra_surfaces(atlas_page, sweep: TipSweep) -> None:
    """Create's shape workshops and region/disc routes, Make, and 3D terrain.

    The clipping sweep walks Create's generated path, Import/Draw and the
    World map, but not every shape's own workshop (their fields live in
    dialogs opened from the Library) or the region and disc routes. The ring
    sweep below walks the ring world's 3D tools.
    """
    from browser_helpers import open_library_shape, ring_step

    page = atlas_page.page

    def library_shapes():
        atlas_page.open_workspace("home", "archive")
        page.locator("#archive-grid article.world-card").first.wait_for(state="visible")
        page.locator('#library-new-world').click()
        page.locator("#home-start-shapes").click()
        page.locator("#home-shapes-menu").wait_for(state="visible")
        sweep.scan("library-world-shapes-menu")
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")

    def workshop(shape: str, dialog_selector: str, steps: tuple[str, ...]):
        def steps_for():
            atlas_page.open_workspace("home", "archive")
            page.locator("#archive-grid article.world-card").first.wait_for(state="visible")
            if shape in ("ringworld", "torus"):
                open_library_shape(page, shape)
            else:
                # The flat workshop's row is an advanced-depth item, so the
                # menu may keep it folded; its own click handler loads the
                # workshop lazily and opens it.
                page.locator('#library-new-world').click()
                page.locator("#home-start-shapes").click()
                page.locator("#home-shapes-menu").wait_for(state="visible")
                page.evaluate(
                    "() => document.querySelector('#home-shapes-menu [data-open-flat-world]')"
                    ".click()")
            dialog = page.locator(dialog_selector)
            dialog.wait_for(state="visible", timeout=30_000)
            modes = ("single", "system") if shape == "ringworld" else ("single",)
            for mode in modes:
                prefix = f"{shape}-create"
                if mode == "system":
                    ring_step(dialog, "size")
                    dialog.locator('[name=ring_arrangement]').select_option("system")
                    dialog.locator('[name=system_preset]').select_option("crossed")
                    dialog.locator(".ring-system-tab").nth(1).click()
                    prefix = "ringworld-create-system"
                for step in steps:
                    current = dialog.locator(
                        f'.ring-steps-bar [data-ring-step="{step}"][data-step-state="current"]')
                    if not current.count():
                        ring_step(dialog, step)
                    sweep.scan(f"{prefix}-{step}")
            dialog.evaluate("node => node.close()")
            dialog.wait_for(state="hidden")
        return steps_for

    def route(choice: str, selector: str, name: str):
        def steps_for():
            atlas_page.open_workspace("home", "archive")
            page.locator("#archive-grid article.world-card").first.wait_for(state="visible")
            if choice == "disc":
                # The disc is a row of the Library's World shapes menu.
                page.locator('#library-new-world').click()
                page.locator("#home-start-shapes").click()
                page.locator("#home-shapes-menu").wait_for(state="visible")
                page.locator(
                    f'#home-shapes-menu [data-create-choice="{choice}"]').click()
            else:
                page.locator('#library-new-world').click()
                page.locator(f'[data-create-choice="{choice}"]').first.click()
            page.locator(selector).wait_for(state="visible", timeout=30_000)
            sweep.scan(name)
        return steps_for

    def make():
        atlas_page.open_workspace("make", "make")
        sweep.scan("make")

    def voxels():
        atlas_page.open_fixture_world()
        atlas_page.open_world_tool("#btn-open-voxels")
        page.locator("#voxel-dialog").wait_for(state="visible", timeout=60_000)
        page.wait_for_function(
            "() => document.getElementById('voxel-dialog')?.dataset.ready === 'true'",
            timeout=60_000)
        sweep.scan("3d-terrain")
        page.keyboard.press("Escape")
        page.locator("#voxel-dialog").wait_for(state="hidden")

    for name, steps in (
        ("library-world-shapes", library_shapes),
        ("ringworld-create", workshop(
            "ringworld", "#ringworld-dialog",
            ("size", "light", "terrain", "candidates", "build"))),
        ("torus-create", workshop(
            "torus", "#torus-dialog",
            ("shape", "sun", "terrain", "candidates", "build"))),
        ("flat-create", workshop(
            "flat", "#flat-world-dialog",
            ("sheet", "light", "terrain", "candidates", "build"))),
        ("region-create", route(
            "region", "#create-region[data-region-step=describe]", "region-create-describe")),
        ("disc-create", route(
            "disc", "#create-region[data-region-step=describe]", "disc-create-describe")),
        ("make", make),
        ("3d-terrain", voxels),
    ):
        sweep.visit(name, steps)


def _system_view_surfaces(atlas_page, sweep: TipSweep) -> None:
    """The 3-ring System view: the view, its time controls, hover tooltip,
    default-view switch and the ring picker over it.

    Only a multi-ring world shows this view; the audit's globe and single-ring
    worlds never reach it. The world is the one test_ring_system_view_flow.py
    proves (three bands round a G star), so the journey and the audit agree on
    what the feature is. The view is left in place for the server's temp tree
    to remove at teardown; deleting it under the page could log a read error.
    """
    from browser_helpers import show_flat_world_card
    from conftest import FIXTURE_ID
    from test_ring_system_view_flow import (
        SYSTEM_VIEW_WORLD, _build_fast_world, _find_ring_hit_point)

    page = atlas_page.page
    try:
        # The ring sweep left the browser on a plain server page. Reopening
        # the app and reloading it for the new world cancels Create's
        # restored background reads; those ERR_ABORTEDs are the test's own
        # navigations, not a fault, as when the ring sweep leaves the app.
        atlas_page.failures.ignore_navigation_aborts = True
        page.goto(atlas_page.server.url)
        page.wait_for_function("() => window.AtlasUiHints")
        atlas_page.wait_until_settled()
        _build_fast_world(page, SYSTEM_VIEW_WORLD)
        atlas_page.reload()
        card = page.locator("#archive-grid .world-card", has_text=SYSTEM_VIEW_WORLD["name"])
        card.wait_for(state="visible", timeout=60_000)
        card.locator(".card-media-open").click()
        view = page.locator("#ring-system-view")
        view.wait_for(state="visible", timeout=60_000)
        page.wait_for_function(
            "() => Number(document.getElementById('ring-system-canvas')?.dataset.drawCount || 0) >= 1",
            timeout=60_000)
        sweep.scan("ring-system-view")

        # Time controls in a changed state: playing, yearly speed, mid-cycle.
        play = page.locator("#rsv-play")
        if play.get_attribute("aria-pressed") != "true":
            play.click()
        page.locator("#rsv-speed").select_option("year")
        page.locator("#rsv-scrubber").fill("500")
        page.locator("#rsv-scrubber").dispatch_event("input")
        sweep.scan("ring-system-time")
        if play.get_attribute("aria-pressed") == "true":
            play.click()

        # The hover tooltip over a ring.
        page.locator("#rsv-reset").click()
        hit = _find_ring_hit_point(page)
        if not hit:
            sweep.unreached.append("ring-system-tooltip: no ring pixel to hover")
        else:
            page.mouse.move(hit["x"], hit["y"])
            page.locator("#ring-system-tooltip").wait_for(state="visible", timeout=10_000)
            sweep.scan("ring-system-tooltip")

        # The default-view switch, off then on again. Toggled from script:
        # on a phone the map dock covers the switch, and this surface is about
        # the explanation and the state, not about pointer reachability.
        page.evaluate("""() => {
          const box = document.getElementById('rsv-default-open');
          box.checked = false;
          box.dispatchEvent(new Event('change', {bubbles: true}));
        }""")
        sweep.scan("ring-system-default-switch")
        page.evaluate("""() => {
          const box = document.getElementById('rsv-default-open');
          box.checked = true;
          box.dispatchEvent(new Event('change', {bubbles: true}));
        }""")

        # The ring picker over the System view, then over a ring's map.
        sweep.scan("ring-system-picker")
        page.locator("#ring-system-picker .ring-system-picker-btn").first.click()
        view.wait_for(state="hidden", timeout=60_000)
        page.locator("#active-map-img").wait_for(state="visible", timeout=60_000)
        sweep.scan("ring-system-ring-map")

        # The same default-view switch on the ring's own card.
        show_flat_world_card(page)
        page.locator("#flat-card-system-default-row").wait_for(state="visible", timeout=30_000)
        sweep.scan("ringworld-card-system-default")
    finally:
        page.evaluate("id => localStorage.setItem('fantasymap.activeWorldId', id)", FIXTURE_ID)
        page.evaluate("() => localStorage.removeItem('cartovox.ringSystemDefaultView.v1')")
        # The world stays for the server's temp tree to remove at teardown;
        # deleting it or navigating away under the page would abort the
        # background reads the strict collectors watch. The journey ends here.


def test_every_control_explains_itself(atlas_page):
    """Every reached control must offer a hover explanation on this layout."""
    page = atlas_page.page
    page.wait_for_function("() => window.AtlasUiHints")
    atlas_page.open_fixture_world()

    original = clip.Sweep
    clip.Sweep = TipSweep
    try:
        sweep = clip._sweep(atlas_page, "dark", everything=True)
    finally:
        clip.Sweep = original
    _extra_surfaces(atlas_page, sweep)
    clip._ring_sweep(atlas_page, sweep)
    _system_view_surfaces(atlas_page, sweep)
    sweep.write()

    # RD28: opening a just-built ring world can post detail-sections before
    # the world document is free and the server answers 409, which the
    # browser logs. Ring journeys already know this; it is not a control
    # without an explanation. The host can also refuse a request outright
    # while several sessions run browser suites at once; a surface that did
    # not open is recorded in `unreached` above, not hidden by this filter.
    ignored = ("status of 409", "net::ERR_INSUFFICIENT_RESOURCES")
    atlas_page.failures.console_errors[:] = [
        message for message in atlas_page.failures.console_errors
        if not any(text in message for text in ignored)]
    atlas_page.failures.request_failures[:] = [
        message for message in atlas_page.failures.request_failures
        if not any(text in message for text in ignored)]
    assert sweep.surfaces, "the audit reached no surface at all"

    print(f"UFL3 audit: {sweep.checked} controls checked over "
          f"{len(sweep.surfaces)} surfaces; {len(sweep.controls)} distinct "
          f"controls without an explanation, {len(sweep.flagged)} near-caption "
          f"tips outside the reviewed allowlist "
          f"({len(sweep.allowed_keys)} allowlisted). List: {sweep.output}")
    assert not sweep.unreached, sweep.unreached
    assert not sweep.controls, f"{len(sweep.controls)} missing explanations. See {sweep.output}"
    assert not sweep.flagged, (
        f"{len(sweep.flagged)} hover tips only restate their control and are "
        f"not on the reviewed allowlist. See {sweep.output}")


@pytest.mark.viewports("desktop", "laptop", "compact", "wide",
                       reason="verify the painted and keyboard-focused tip at every supported size")
def test_library_action_explains_itself_in_each_language(atlas_page):
    """Exercise the actual painted tip across language and preference changes."""
    from playwright.sync_api import expect

    page = atlas_page.page
    atlas_page.open_workspace("home", "archive")
    page.locator('[popovertarget="library-saved"]').click()
    action = page.locator("#btn-open-collection")
    tooltip = page.locator("#ui-tip.is-visible")
    message = "Browse world cards, manage favourites and restore backed-up worlds."
    locales = Path(__file__).resolve().parents[2] / "web" / "locales"
    for index, language in enumerate(("en", "de", "fr", "es", "pt", "pl")):
        light = index % 2 == 0
        page.evaluate("""preferences => window.atlasAppSettings.set(preferences)""", {
            "appearance": {
                "language": language,
                "theme": "atlas-light" if light else "atlas-dark",
                "motion": "reduced" if light else "system",
            },
            "workspace": {"surface": "essentials" if light else "everything"},
        })
        expect(page.locator("html")).to_have_attribute("lang", language)
        expected = json.loads((locales / f"{language}.json").read_text())["messages"][message]
        page.mouse.move(1, 1)
        action.hover()
        expect(tooltip).to_have_text(expected)
        expect(tooltip).to_be_visible()
        # Keyboard navigation must reach the same control and the same help.
        page.mouse.move(1, 1)
        action.focus()
        page.keyboard.press("Tab")
        page.keyboard.press("Shift+Tab")
        expect(action).to_be_focused()
        expect(tooltip).to_have_text(expected)
