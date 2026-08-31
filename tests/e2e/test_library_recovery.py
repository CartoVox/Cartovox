"""Recoverable and permanent deletion, confined to one disposable fixture."""

from __future__ import annotations

import pytest


pytestmark = pytest.mark.e2e


def _confirm(page, label: str) -> None:
    modal = page.locator("#text-input-modal")
    modal.wait_for(state="visible")
    submit = modal.get_by_role("button", name=label, exact=True)
    assert submit.evaluate("element => document.activeElement === element")
    submit.click()
    modal.wait_for(state="hidden")


def test_trash_restore_and_permanent_delete_are_honest(recovery_page):
    page = recovery_page.page
    recovery_card = page.locator("article.world-card").filter(
        has_text="Recovery Test World")
    recovery_card.wait_for(state="visible")

    recovery_card.get_by_role(
        "button", name="Delete Recovery Test World", exact=True).click()
    assert page.locator("#text-input-title").inner_text() == (
        "Move this project to trash?")
    _confirm(page, "Move to trash")
    recovery_card.wait_for(state="detached")

    trash_row = page.locator("#trash-list .trash-row").filter(
        has_text="Recovery Test World")
    trash_row.wait_for(state="visible")
    assert "recoverable" in page.locator("#trash-status").inner_text()
    trash_row.get_by_role("button", name="Restore", exact=True).click()
    recovery_card.wait_for(state="visible")
    page.locator("#trash-status").filter(
        has_text="Restored to the library.").wait_for(state="visible")

    recovery_card.get_by_role(
        "button", name="Delete Recovery Test World", exact=True).click()
    _confirm(page, "Move to trash")
    trash_row.wait_for(state="visible")
    trash_row.get_by_role(
        "button", name="Delete permanently", exact=True).click()
    assert page.locator("#text-input-title").inner_text().startswith(
        "Permanently delete")
    _confirm(page, "Delete permanently")
    trash_row.wait_for(state="detached")
    assert page.locator("#btn-trash-empty").is_disabled()
