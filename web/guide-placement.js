/* Where to put a guide card so it does not cover what it is pointing at.

   The capability tour was pinned to the bottom-right corner, which is where
   the map dock lives -- so the card that says "open the Tools menu" sat on
   top of the Tools menu. A tester found it immediately: "the tutorial is
   statically covering the bottom right, where some of the tools are located
   and it blocks them."

   Pinning it somewhere else only moves the problem, because the tour points
   at controls in every corner of the app. So the card picks its corner from
   where the thing it is highlighting actually is, and the only interesting
   part of that is arithmetic -- which is all this module is. */
(function attachAtlasGuidePlacement(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasGuidePlacement = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function guidePlacementModule() {
    'use strict';

    /* Tried in this order, so a card with nowhere better to be goes back to
       the bottom-right it has always used. */
    const CORNERS = Object.freeze([
      'bottom-right', 'bottom-left', 'top-right', 'top-left',
    ]);

    /* Room the app's own chrome needs: the header across the top and the
       workspace rail down the left are always there, and a card tucked under
       either of them is as hidden as one behind a menu. */
    const DEFAULT_INSET = Object.freeze({
      top: 56, right: 18, bottom: 18, left: 18,
    });

    function box(left, top, width, height) {
      return { left, top, right: left + width, bottom: top + height,
               width, height };
    }

    /** Where the card would sit in a given corner. */
    function rectFor(corner, size, viewport, inset = DEFAULT_INSET) {
      const gaps = { ...DEFAULT_INSET, ...(inset || {}) };
      const width = Math.min(size.width, viewport.width - gaps.left - gaps.right);
      const height = size.height;
      const atLeft = corner.endsWith('left');
      const atTop = corner.startsWith('top');
      return box(
        atLeft ? gaps.left : viewport.width - gaps.right - width,
        atTop ? gaps.top : viewport.height - gaps.bottom - height,
        width, height);
    }

    /** How much of two rectangles share the same pixels. */
    function overlap(a, b) {
      if (!a || !b) return 0;
      const width = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const height = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      return Math.max(0, width) * Math.max(0, height);
    }

    /** The corner that covers least of what it must keep clear.

        `targets` is the control this step is pointing at, and anything else
        that must stay reachable while the tour runs -- the map dock above
        all, since it is permanently in the bottom-right corner this card
        used to live in, and being able to see a tool you have been told
        about is not much use if you cannot reach it.

        A target the size of the whole workspace -- a map, an open panel --
        cannot be avoided by moving a card around inside it, so `clear`
        reports whether the winner actually got out of the way. The caller
        uses that to step aside some other way rather than pretending the
        card is innocent. */
    function bestCorner(size, targets, viewport, inset = DEFAULT_INSET) {
      const rects = (Array.isArray(targets) ? targets : [targets])
        .filter(rect => rect && (rect.width || rect.height));
      let best = CORNERS[0];
      let least = Infinity;
      for (const corner of CORNERS) {
        const placed = rectFor(corner, size, viewport, inset);
        const covered = rects.reduce(
          (total, rect) => total + overlap(placed, rect), 0);
        if (covered < least) { least = covered; best = corner; }
        if (!least) break;
      }
      return { corner: best, covered: least, clear: least === 0 };
    }

    /** The insets in this window: on a desktop width the workspace rail
        stands down the left edge (the app header as a column), and a card
        in a left corner stands beside it, clear of its lower buttons. */
    function insetFor(doc) {
      const rail = doc?.querySelector?.('.app-header')?.getBoundingClientRect?.();
      const column = rail && rail.width > 0 && rail.height > rail.width && rail.left <= 1;
      return { ...DEFAULT_INSET, left: column ? Math.ceil(rail.right) + DEFAULT_INSET.left : DEFAULT_INSET.left };
    }

    return { bestCorner, rectFor, overlap, insetFor, CORNERS, DEFAULT_INSET };
  }));
