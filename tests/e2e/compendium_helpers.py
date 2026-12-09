"""Reach retained Compendium actions through their visible section groups."""


def open_compendium_section(page, view):
    # Describe everything is the Names and descriptions sheet now.
    if view == "descriptions":
        view = "renames"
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


def open_gazetteer_entry(page, entry_id, name):
    open_compendium_section(page, 'gazetteer')
    search = page.locator('#gazetteer-search')
    search.fill(name)
    row = page.locator(f'#gazetteer-results [data-gazetteer-id="{entry_id}"]').first
    row.wait_for(state='visible')
    row.click()
    return page.locator('.gazetteer-article')
