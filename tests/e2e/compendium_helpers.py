"""Reach retained Compendium actions through their visible section groups."""


def open_compendium_section(page, view):
    link = page.locator(f'.codex-nav-link[data-view="{view}"]')
    group = link.locator('xpath=ancestor::details[1]')
    if group.count() and group.get_attribute('open') is None:
        group.locator(':scope > summary').click()
    link.click()
    return page


def open_compendium_transfers(page):
    menu = page.locator('#compendium-transfers')
    if menu.count() and menu.get_attribute('open') is None:
        menu.locator(':scope > summary').click()
    return page
