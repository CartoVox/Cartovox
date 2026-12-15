"""Point at painted objects in either editor, with or without SVG stamps."""


def ink_point(page, identifier, local=(0, 0)):
    """Bring the object's local point into view, verify the hit, return mouse coordinates."""
    page.wait_for_function("id => AtlasRenderObjects.debug.drawnIds().includes(id)", arg=identifier)
    canvas = page.locator('#render-object-canvas')
    canvas.scroll_into_view_if_needed()
    point = canvas.evaluate("""(canvas, [id, local]) => {
      const ink = AtlasRenderObjects.debug, p = ink.sheetPoint(id, ...local);
      const screen = () => new DOMPoint(p.x, p.y).matrixTransform(canvas.getScreenCTM());
      const port = document.querySelector('#render-object-viewport');
      if (port) {
        const r = port.getBoundingClientRect(), q = screen();
        port.scrollLeft += q.x - (r.left+r.right)/2;
        port.scrollTop += q.y - (r.top+r.bottom)/2;
      }
      const {x,y} = screen();
      return {x,y,hits:ink.objectsAt(p.x,p.y)};
    }""", [identifier, local])
    assert identifier in point['hits'], (identifier, point)
    return point['x'], point['y']


def ink(page, identifier):
    """The current paint, including a transient preview, never the saved recipe."""
    result = page.evaluate('id => AtlasRenderObjects.debug.inkOf(id)', identifier)
    assert result is not None, f'{identifier!r} has no painted ink'
    return result
