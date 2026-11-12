/* What a token shows round itself on the tabletop, the same on the game
   master's desk, the player window and the players' own devices
   (table-player.js): its aura ring and the turn marker under it, and the
   height it stands at and the way it faces on it. Sizes are percent of the
   sheet's width, as the tokens' own (world/tabletop.py token). */
(function () {
  'use strict';
  function ring(className, row, width) {
    const el = document.createElement('span');
    el.className = className;
    el.style.left = row.x + '%'; el.style.top = row.y + '%'; el.style.width = width + '%';
    return el;
  }
  /* The aura reaches its radius beyond the token's own edge; the turn marker
     rings the token whose turn it is. */
  function under(layer, row, grid, active) {
    const token = row.size / grid.columns * 100;
    if (row.aura > 0) {
      const aura = ring('tabletop-aura', row, token + 2 * row.aura / (grid.columns * grid.cell_size) * 100);
      aura.style.setProperty('--aura-color', row.aura_color);
      layer.append(aura);
    }
    if (active) layer.append(ring('tabletop-turn-marker', row, token * 1.5));
  }
  function on(el, row, grid) {
    if (row.facing !== null && row.facing !== undefined) {
      const facing = document.createElement('span');
      facing.className = 'tabletop-token-facing';
      facing.style.transform = `rotate(${row.facing}deg)`;
      el.append(facing);
    }
    if (row.elevation) {
      const badge = document.createElement('span');
      badge.className = 'tabletop-token-elevation';
      badge.textContent = `${row.elevation > 0 ? '+' : '−'}${Math.abs(row.elevation)} ${grid.unit}`;
      el.append(badge);
    }
  }
  /* Names under neighbouring tokens ran into one another ("Mir Bram").
     Each name, in the order the tokens are drawn, takes the first place
     that keeps it clear of the names already placed: under its token, over
     it, then a row further under or over. A name with no clear place is
     tucked away; the token still shows its initials and names itself on
     hover. Measured on screen, so it is done again when the zoom changes
     (``zoom``) and whenever the tokens are drawn (``zoom`` omitted). */
  const PLACES = [['', ''], ['is-above', ''], ['', '2'], ['is-above', '2']];
  const spread = new WeakMap();
  function spreadLabels(layer, zoom) {
    if (!layer) return;
    if (zoom !== undefined && spread.get(layer) === zoom) return;
    spread.set(layer, zoom);
    const labels = [...layer.querySelectorAll('.tabletop-token-label')];
    for (const label of labels) {
      label.classList.remove('is-above', 'is-tucked');
      delete label.dataset.row;
    }
    const placed = [];
    const clear = box => box.width && placed.every(other => box.right <= other.left || box.left >= other.right
      || box.bottom <= other.top || box.top >= other.bottom);
    for (const label of labels) {
      let box = null;
      for (const [side, row] of PLACES) {
        label.classList.toggle('is-above', side === 'is-above');
        if (row) label.dataset.row = row; else delete label.dataset.row;
        box = label.getBoundingClientRect();
        if (clear(box)) break;
        box = null;
      }
      if (box) { placed.push(box); continue; }
      label.classList.remove('is-above');
      delete label.dataset.row;
      label.classList.add('is-tucked');
    }
  }
  window.CartoVoxTokenMarks = Object.freeze({under, on, spreadLabels});
}());
