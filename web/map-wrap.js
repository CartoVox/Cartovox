/* CartoVox world map: a cylinder you can turn.

   A whole-world sheet is a cylinder cut open at one meridian. Which meridian
   is an accident of how the world was generated, and it decides what you can
   look at: a continent that straddles the cut is drawn as two halves pinned
   to opposite edges of the picture, and there is no pan or zoom that brings
   it together. Half a world is only ever viewable side-on.

   So the sheet turns. Drag it sideways, or scroll sideways, and the cut moves
   with you: every continent can be brought to the middle, and scrolling far
   enough in either direction comes back round to where you started.

   How it is done matters, because the map carries a dozen overlays. The
   picture is tiled: one element covering exactly the plate, painted with the
   sheet as a horizontally repeating background, offset by the turn. An
   equirectangular sheet's left and right edges are the same meridian, so the
   repeat is seamless and there is no seam to hide. Everything else -- markers,
   routes, the graticule, the hover reading, the cell inspector -- already asks
   `AtlasMapProjection` where a degree lands on the sheet, and that module now
   knows the turn. Nothing else had to learn about it.

   The image element stays exactly where it was, laid out and measured as
   before, because that is what every overlay's geometry is registered
   against. It is simply not the thing you are looking at while the sheet is
   turned.

   A doughnut planet's sheet wraps north to south as well (its top and
   bottom edges are both the inner equator), so it also turns that way: the
   same background repeats vertically, offset by the frame latitude at the
   middle (`turnLatitude`). */
(function attachAtlasMapWrap(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapWrap = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function mapWrapModule() {
    'use strict';

    /* Degrees of longitude per pixel dragged, at a given plate width. */
    function degreesPerPixel(plateWidth, zoom) {
      const width = Number(plateWidth) * (Number(zoom) || 1);
      return width > 0 ? 360 / width : 0;
    }

    /* Where a turn of `centre` degrees puts the background, in plate widths.
       Kept in [0, 1) so the offset never grows without bound over a long
       drag and the repeat has something to repeat into on both sides. */
    function backgroundOffset(centre, period = 360) {
      const turns = ((Number(centre) || 0) / period) % 1;
      return turns < 0 ? turns + 1 : turns;
    }

    function create(context = {}) {
      const doc = context.document || {};
      const projection = context.projection
        || (typeof AtlasMapProjection !== 'undefined' ? AtlasMapProjection : null);
      const geometry = context.mapGeometry || {};
      const schedule = context.setTimeout || setTimeout;
      const cancel = context.clearTimeout || clearTimeout;
      let sheet = null;
      let repaintTimer = null;
      //: The plate rectangle the tiled sheet is laid out against, and the
      //: layout it was last written for.
      let plate = null;
      let laid = '';
      //: The sheet URL this module last asked for, so its own load events
      //: are not mistaken for somebody else opening a different map.
      let applied = '';

      function image() {
        return context.image?.() || doc.getElementById?.('active-map-img') || null;
      }

      function stage() {
        return context.stage?.() || doc.getElementById?.('map-container') || null;
      }

      /* The tiled sheet, made on first use and reused after. It sits under
         every overlay and takes no pointer events: the image element below
         it still owns hit testing, exactly as it did. */
      function element() {
        if (sheet && sheet.isConnected !== false) return sheet;
        const host = stage();
        if (!host) return null;
        sheet = doc.createElement?.('div');
        if (!sheet) return null;
        sheet.className = 'map-turned-sheet';
        sheet.setAttribute?.('aria-hidden', 'true');
        host.insertBefore?.(sheet, host.firstChild || null);
        return sheet;
      }

      /* Every whole-world sheet can be turned. Only an equirectangular one
         can be turned *here*: its left and right edges are the same
         meridian, so tiling it is exact and instant. A shaped sheet -- Equal
         Earth, Robinson, Mollweide -- has to be redrawn, and the server that
         warped it in the first place redraws it. */
      function available() {
        // Deliberately not "has the picture finished decoding". Turning a
        // shaped sheet asks the server for a new one, and for the moment
        // that one is in flight `naturalWidth` is zero -- so gating on it
        // silently dropped every gesture made while the map was catching up.
        return Boolean(projection?.setCentre && image());
      }

      function tiles() {
        return Boolean(projection?.canTurn?.());
      }

      /* Turn the sheet to put `centre` at the middle, and redraw.

         `settled` means the hand is off. A sheet that tiles is redrawn either
         way -- it is one style write. A shaped sheet has to be warped again
         by the server, which costs about half a second, so mid-gesture it is
         left showing the last one it was given and only asked for a new one
         when the gesture ends. Asking on a timer while somebody was still
         dragging is what made turning feel stuck and endlessly loading. */
      function turn(centre, { settled = true } = {}) {
        if (!projection?.setCentre) return 0;
        const applied = projection.setCentre(centre);
        // Overlays drawn in degrees (the map grid) follow the turn.
        const Announce = context.CustomEvent || (typeof CustomEvent === 'function' ? CustomEvent : null);
        if (Announce) doc.dispatchEvent?.(new Announce('cartovox:map-turned', { detail: { centre: applied } }));
        if (tiles()) {
          render();
        } else if (settled && shownCentre(image()) !== quantised(applied)) {
          // Only when the picture is drawn at a different meridian than the
          // one wanted. Asking unconditionally meant putting the world back
          // at zero re-assigned the sheet's own URL from a stale reading of
          // it, which undid whatever the catalogue had just opened.
          if (repaintTimer) cancel(repaintTimer);
          repaintTimer = schedule(repaint, 0);
        }
        return applied;
      }

      /* Ask for the open sheet again, opened at the meridian now chosen. */
      function repaint() {
        repaintTimer = null;
        const picture = image();
        if (!picture) return false;
        const source = picture.dataset?.turnSource
          || picture.currentSrc || picture.src || '';
        if (!source) return false;
        const base = source.replace(/([?&])centre_lon=[^&]*&?/, '$1')
          .replace(/[?&]$/, '');
        if (picture.dataset) picture.dataset.turnSource = base;
        const centred = quantised(centre());
        const next = centred
          ? `${base}${base.includes('?') ? '&' : '?'}centre_lon=${centred}`
          : base;
        applied = next;
        if (picture.src !== next) picture.src = next;
        return true;
      }

      /* Turn a doughnut's sheet north to south: `latitude` (frame degrees)
         at the middle. */
      function turnLatitude(latitude) {
        if (!projection?.setCentreLatitude) return 0;
        const applied = projection.setCentreLatitude(latitude);
        const Announce = context.CustomEvent || (typeof CustomEvent === 'function' ? CustomEvent : null);
        if (Announce) doc.dispatchEvent?.(new Announce('cartovox:map-turned', { detail: { centre: centre(), latitude: applied } }));
        if (tiles()) render();
        return applied;
      }

      /* Dragging down brings the ground north of the middle into it. */
      function turnByPixelsY(pixels, plateHeight, zoom) {
        const height = Number(plateHeight) * (Number(zoom) || 1);
        if (!(height > 0)) return latitude();
        return turnLatitude(latitude() + Number(pixels || 0) * 180 / height);
      }

      function latitude() {
        return projection?.centreLatitude?.() || 0;
      }

      function turnBy(degrees, options) {
        return turn((projection?.centreLongitude?.() || 0)
          + Number(degrees || 0), options);
      }

      /* Drag distance in pixels becomes a turn. Dragging right brings the
         ground to the west of the middle into the middle, which is what
         grabbing a globe and pulling it right does. */
      function turnByPixels(pixels, plateWidth, zoom, options) {
        const perPixel = degreesPerPixel(plateWidth, zoom);
        if (!perPixel) return projection?.centreLongitude?.() || 0;
        return turnBy(-Number(pixels || 0) * perPixel, options);
      }

      /* The plate, measured and remembered. Dropped whenever the map, the
         window or the projection changes, which is when it can actually move. */
      function measurePlate(picture) {
        const rect = geometry.geoRectInLayout?.(
          picture, context.frame?.() || null);
        if (!rect || !(rect.width > 0)) return null;
        plate = { ...rect, key: `${rect.left}:${rect.top}:${rect.width}:${rect.height}` };
        return plate;
      }

      function forget() {
        plate = null;
        laid = '';
      }

      function centre() {
        return projection?.centreLongitude?.() || 0;
      }

      function turned() {
        return available() && (Math.abs(centre()) > 1e-9 || Math.abs(latitude()) > 1e-9);
      }

      /* A sheet has just loaded. Decide whether it is the one we want.

         Judged on the meridian the picture is actually drawn at, not on
         whether its URL matches a string we remember. It cannot be: we
         assign a relative URL and the browser reports back an absolute one,
         so a string comparison never matched, every load looked like a new
         sheet, and asking for the right one started a reload that asked for
         it again -- for ever. Comparing the two centres terminates because
         the sheet we ask for comes back carrying the centre we asked for. */
      function adopt() {
        forget();
        const picture = image();
        if (picture?.dataset) delete picture.dataset.turnSource;
        applied = '';
        if (!tiles() && turned() && shownCentre(picture) !== quantised(centre())) {
          return repaint();
        }
        return render();
      }

      /* The meridian a sheet's URL says it was drawn at. */
      function shownCentre(picture) {
        const source = picture?.currentSrc || picture?.src || '';
        const match = /[?&]centre_lon=([^&]*)/.exec(source);
        return match ? quantised(Number(match[1])) : 0;
      }

      /* One hundredth of a degree: the precision a turn is requested at, so
         asking and reading back agree exactly. */
      function quantised(degrees) {
        return Math.round((Number(degrees) || 0) * 100) / 100;
      }

      /* Put the plate's own rectangle, in the stage's untransformed layout
         space, under the tiled background. Pan and zoom are a transform on
         the stage, so this does not have to be recomputed while they move. */
      function render() {
        const picture = image();
        const node = element();
        if (!node || !picture) return false;
        if (!turned() || !tiles()) {
          node.style.display = 'none';
          picture.style.opacity = '';
          return false;
        }
        // Measuring the plate reads layout, which forces the browser to
        // settle one. Doing that on every pointer event of a drag is a
        // layout per frame for a rectangle that has not moved, so the last
        // one is kept and only the one number that changes is written.
        const rect = plate || measurePlate(picture);
        const source = picture.currentSrc || picture.src || '';
        if (!rect || !source) {
          node.style.display = 'none';
          picture.style.opacity = '';
          return false;
        }
        const style = node.style;
        const offset = `${-backgroundOffset(centre()) * rect.width}px`;
        style.display = 'block';
        if (laid !== rect.key || node.dataset?.source !== source) {
          style.left = `${rect.left}px`;
          style.top = `${rect.top}px`;
          style.width = `${rect.width}px`;
          style.height = `${rect.height}px`;
          style.backgroundImage = `url("${source.replace(/"/g, '\\"')}")`;
          style.backgroundSize = `${rect.width}px ${rect.height}px`;
          if (node.dataset) node.dataset.source = source;
          laid = rect.key;
        }
        style.backgroundPositionX = offset;
        // A doughnut's sheet turned north to south repeats both ways.
        style.backgroundRepeat = latitude() ? 'repeat' : '';
        style.backgroundPositionY = latitude() ? `${backgroundOffset(latitude(), 180) * rect.height}px` : '';
        // The picture keeps its box -- every overlay is measured against it --
        // and stops being the thing on screen.
        picture.style.opacity = '0';
        return true;
      }

      function reset() {
        if (latitude()) turnLatitude(0);
        return turn(0);
      }

      function dispose() {
        if (repaintTimer) cancel(repaintTimer);
        repaintTimer = null;
        sheet?.remove?.();
        sheet = null;
      }

      return Object.freeze({
        available, tiles, turn, turnBy, turnByPixels, centre, turned,
        turnLatitude, turnByPixelsY, latitude,
        render, adopt, forget, repaint, reset, dispose,
      });
    }

    return { create, degreesPerPixel, backgroundOffset };
  }));
