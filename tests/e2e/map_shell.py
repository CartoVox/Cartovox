"""The one map shell's controls for journeys (docs/design/one-map-shell.md).

A continent, region or disc map shows in the World map's own chrome: its
view is chosen in Map layers, its projection and overlays sit in Map
appearance, its cells in the resolution line, its Sculpt on the dock's
Sculpt terrain, its Export on the dock's Export, its grid on Map aids'
Grid. Several of those live in summoned menus, so a journey that is about
something else sets them as the menus would.
"""


def show_tasks(page):
    """Reveal the phone's task rail before using one of its controls."""
    toggle = page.locator('.world-task-fold[aria-expanded="false"]')
    if toggle.is_visible():
        toggle.click()


def choose_view(page, view, season=None):
    """The open map's view, as a click in Map layers chooses it."""
    page.evaluate("([view, season]) => AtlasContinentMaps.instance.setView(view, season)", [view, season])


def choose(page, selector, value):
    """A select in a summoned menu set as the reader would set it."""
    page.locator(selector).evaluate("""(node, value) => {
      node.value = value;
      node.dispatchEvent(new Event('change', { bubbles: true }));
    }""", value)


def tick(page, selector, on=True):
    """A checkbox in a summoned menu ticked or cleared."""
    page.locator(selector).evaluate("""(node, on) => {
      if (node.checked === on) return;
      node.checked = on;
      node.dispatchEvent(new Event('change', { bubbles: true }));
    }""", on)


def press(page, selector):
    """A shell control pressed, wherever its menu stands."""
    page.locator(selector).first.evaluate("node => node.click()")


def close_on_top(page, selector):
    """Click a panel's close button after asserting nothing covers it: the
    element at its centre is the button itself. The World task rail lay over
    the continent cards' close buttons once panels stopped resizing the map
    (1.3.1); Playwright then timed out without saying what covered what."""
    close = page.locator(selector).first
    close.wait_for(state='visible')
    hit = close.evaluate("""node => {
      const box = node.getBoundingClientRect();
      const top = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
      return top && (top === node || node.contains(top)) ? null
        : (top ? `${top.tagName.toLowerCase()}#${top.id}.${top.className}` : 'nothing');
    }""")
    assert hit is None, f'{selector} is covered by {hit}'
    close.click()


#: The shell's controls a closer map acts through.
SCULPT = "[data-world-edit-map]"
EXPORT = "#btn-export-dropdown"
GRID = "#btn-map-grid"
FIND = "#btn-place-finder"
SPLIT = "#btn-map-split"
OVERLAY = "#continent-overlay-layers input[data-overlay=\"{}\"]"


def open_world_export_formats(page):
    """Open the World map's full format list, including specialist exports."""
    menu = page.locator('#export-dropdown-menu')
    if not menu.is_visible():
        page.locator(EXPORT).click()
    formats = page.locator('#export-all-formats')
    if not formats.evaluate('node => node.open'):
        formats.locator('summary').click()
