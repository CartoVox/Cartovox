/* Read drawn marks in screen pixels so the reach of a pointer stays the same
   at every zoom, on a projected globe or a closer map. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapMarkReading = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const t = (key, values) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => values?.[name] ?? match);

  const KINDS = {
    royal: 'Royal road', trunk: 'Trunk road', spur: 'Road', cart: 'Cart road',
    pass: 'Pass road', causeway: 'Causeway', track: 'Track',
    footpath: 'Footpath', old: 'Old road', main_road: 'Main road',
    roads: 'Road', railways: 'Railway', sea_lanes: 'Sea lane',
    river_services: 'River service',
    capital: 'Capital', centre: 'Regional centre', city: 'City', town: 'Town',
    port: 'Port', village: 'Village', hamlet: 'Hamlet', castle: 'Castle', fort: 'Fort',
    settlement: 'Settlement',
  };
  const roadCategories = new Set(['roads', 'railways', 'sea_lanes', 'river_services']);
  function text(row) {
    if (!row) return '';
    const kind = t(KINDS[row.kind] || KINDS[row.category] || 'Road');
    const [first, second] = row.endpoint_names || [];
    const name = row.name || (first && second ? t('{first} to {second}', { first, second }) : '');
    return name ? t('{name} · {kind}', { name, kind }) : kind;
  }

  function line(row, points) {
    let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
    for (const point of points) {
      if (!point) continue;
      left = Math.min(left, point[0]);
      top = Math.min(top, point[1]);
      right = Math.max(right, point[0]);
      bottom = Math.max(bottom, point[1]);
    }
    return { ...row, points, bounds: [left, top, right, bottom] };
  }

  function distanceSquared(x, y, a, b, scaleX, scaleY) {
    const ax = (a[0] - x) * scaleX;
    const ay = (a[1] - y) * scaleY;
    const bx = (b[0] - x) * scaleX;
    const by = (b[1] - y) * scaleY;
    const dx = bx - ax, dy = by - ay;
    const lengthSquared = dx * dx + dy * dy;
    const along = lengthSquared ? Math.max(0, Math.min(1, -(ax * dx + ay * dy) / lengthSquared)) : 0;
    return (ax + dx * along) ** 2 + (ay + dy * along) ** 2;
  }

  function hitLine(lines, x, y, scaleX, scaleY, visible = () => true) {
    const reach = 6;
    const padX = reach / scaleX, padY = reach / scaleY;
    let nearest = null, best = reach ** 2;
    for (const row of lines) {
      const [left, top, right, bottom] = row.bounds;
      if (x < left - padX || x > right + padX || y < top - padY || y > bottom + padY || !visible(row)) continue;
      for (let i = 1; i < row.points.length; i += 1) {
        const a = row.points[i - 1], b = row.points[i];
        if (!a || !b) continue;
        const distance = distanceSquared(x, y, a, b, scaleX, scaleY);
        if (distance >= best) continue;
        nearest = row;
        best = distance;
      }
    }
    return nearest;
  }

  function hitPlace(places, x, y, scaleX, scaleY, visible = () => true) {
    let nearest = null, best = 8 ** 2;
    for (const row of places) {
      const distance = ((row.x - x) * scaleX) ** 2 + ((row.y - y) * scaleY) ** 2;
      if (distance >= best || !visible(row)) continue;
      nearest = row;
      best = distance;
    }
    return nearest;
  }

  return { roadCategories, text, line, hitLine, hitPlace };
}));
