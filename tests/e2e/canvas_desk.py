"""Visible routes to the two drawing desks' controls."""


def city_settings(page, show=True):
    if page.locator('#city-settings-panel').is_visible() != show:
        page.locator('#city-settings-toggle').click()


def city_tab(page, name):
    city_settings(page, False)
    if page.locator('#city-inspection-panel').is_hidden():
        page.locator('#city-inspection-reopen').click()
    page.locator('#city-tab-' + name).click()


def scene_inspector(page):
    page.locator('#scene-inspector-toggle').wait_for()
    if page.locator('#scene-task-sidebar').is_hidden():
        page.locator('#scene-inspector-reopen').click()
