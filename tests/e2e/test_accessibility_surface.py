"""Critical control semantics and compact-layout reachability."""

from __future__ import annotations

import re

import pytest

from control_manifest import ACTION_CLASSES, CRITICAL_CONTROLS


pytestmark = pytest.mark.e2e


def _normalise(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _declared_name(locator) -> str:
    return locator.evaluate("""
        element => {
          const explicit = element.getAttribute('aria-label');
          if (explicit) return explicit;
          const text = (element.innerText || '').replace(/\\s+/g, ' ').trim();
          if (text) return text;
          return element.getAttribute('title') || '';
        }
    """)


def _open_surface(atlas_page, surface: str) -> None:
    if surface == "library":
        atlas_page.open_workspace("home", "archive")
    elif surface == "map":
        atlas_page.open_workspace("world", "studio")
    elif surface in ("travel", "travel-setup"):
        atlas_page.open_workspace("world", "studio")
        if surface == "travel-setup":
            atlas_page.open_fixture_journey_setup()
        else:
            atlas_page.open_tab("travel")
    elif surface == "campaign":
        atlas_page.open_workspace("world", "studio")
        atlas_page.open_tab("campaign")
    elif surface == "chronicle":
        atlas_page.open_workspace("write", "dossier")
        atlas_page.open_tab("chronicle")
    elif surface == "chronicle-edit":
        # The Chronicle reads first; its editors open on a selection.
        atlas_page.open_workspace("write", "dossier")
        atlas_page.open_tab("chronicle")
        atlas_page.open_chronicle_era_editor()
    elif surface == "codex":
        atlas_page.open_workspace("write", "dossier")
    else:  # pragma: no cover - a malformed manifest should be obvious
        raise AssertionError(f"Unknown manifest surface: {surface}")


def test_critical_control_contract_is_complete_and_reachable(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()

    problems = []
    for contract in CRITICAL_CONTROLS:
        assert contract.action_class in ACTION_CLASSES
        assert contract.prerequisite and contract.effect and contract.persistence
        assert contract.destructive == (contract.action_class == "destructive")
        _open_surface(atlas_page, contract.surface)
        control = page.locator(contract.selector).first
        if control.count() != 1:
            problems.append(f"{contract.selector}: missing")
            continue
        if contract.selector.startswith("#world-task-rail"):
            atlas_page.show_map_tasks()
        if not control.is_visible() and contract.surface == "map":
            tools = page.locator("#map-tools-menu")
            if tools.count():
                tools.evaluate("details => { details.open = true; }")
        if (contract.surface == "campaign"
                and control.evaluate("element => Boolean(element.closest('#campaign-share'))")):
            page.locator("#campaign-share-tab").click()
        if not control.is_visible():
            # A control kept in a disclosure menu (Campaign's Player exports)
            # is reached by opening that menu, as a person would.
            control.evaluate(
                "element => { for (let menu = element.closest('details'); menu;"
                " menu = menu.parentElement && menu.parentElement.closest('details'))"
                " menu.open = true; }")
        control.scroll_into_view_if_needed()
        if not control.is_visible():
            problems.append(f"{contract.selector}: not visible on {contract.surface}")
            continue
        name = _normalise(_declared_name(control))
        if contract.accessible_name.lower() not in name.lower():
            problems.append(
                f"{contract.selector}: expected name containing "
                f"{contract.accessible_name!r}, got {name!r}")
        if not control.is_disabled() and control.evaluate(
                "element => element.tabIndex") < 0:
            problems.append(f"{contract.selector}: not keyboard focusable")
        control.focus()
        if not control.evaluate("element => document.activeElement === element"):
            problems.append(f"{contract.selector}: focus did not land on control")

    assert not problems, "\n".join(problems)


def test_visible_native_controls_have_names(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    surfaces = ("map", "travel", "campaign", "chronicle", "codex", "library")
    unnamed = []
    for surface in surfaces:
        _open_surface(atlas_page, surface)
        rows = page.locator(
            ".tab-view.active button:visible, .tab-view.active a[href]:visible, "
            ".tab-view.active input:visible, .tab-view.active select:visible, "
            ".tab-view.active textarea:visible").evaluate_all("""
          controls => controls.map(element => {
            const label = element.getAttribute('aria-label')
              || Array.from(element.labels || []).map(row => row.innerText).join(' ')
              || element.innerText || element.getAttribute('title')
              || element.getAttribute('placeholder') || '';
            return {
              id: element.id || element.outerHTML.slice(0, 100),
              label: label.replace(/\\s+/g, ' ').trim(),
            };
          }).filter(row => !row.label)
        """)
        unnamed.extend(f"{surface}: {row['id']}" for row in rows)
    assert not unnamed, "Visible controls without a usable name:\n" + "\n".join(unnamed)
