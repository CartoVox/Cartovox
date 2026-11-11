/* Which place names the Campaign map writes, so its overview stays legible.

   At the overview every capital, wonder and story pin wanted its name, and
   across an archipelago they were drawn on top of one another. A name is
   written only where it does not collide with a name already placed, and
   names are placed in the order the table needs them: places on the
   journey being run, where the party stands, the session's open quests,
   then capitals, wonders and the rest. A name that does not fit joins the
   nearest written name as a "+N" mark (or marks its own pin), and that mark
   opens the names it holds on click.

   Sizes are in the overlay's plate units (1000 x 500). The labels are drawn
   at a fixed size on screen, so a larger map -- a wider window, Fullscreen --
   has room for more of them: `unit` is plate units per screen pixel.

   Pure: positions in, a decision out, so it runs under node in the tests. */
(function attachAtlasCampaignLabels(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCampaignLabels = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function campaignLabelsModule() {
  'use strict';

  /* Screen pixels: the label's type, its advance per character, the gap
     kept around a name, and how far a hidden place may be from the name it
     is folded into. */
  const FONT_PX = 10.5;
  const CHAR_PX = 6.1;
  const GAP_PX = 3;
  const CLUSTER_PX = 36;

  const PRIORITY = Object.freeze({ journey: 5, party: 4, quest: 3, capitals: 2, wonders: 1, story_pins: 0 });

  /* How much the table needs a place's name now. */
  function priority(feature, context = {}) {
    let best = PRIORITY[feature.category] ?? 0;
    if (context.journey?.has?.(feature.id)) best = Math.max(best, PRIORITY.journey);
    if (context.party?.has?.(feature.id)) best = Math.max(best, PRIORITY.party);
    if (context.quest?.has?.(feature.id)) best = Math.max(best, PRIORITY.quest);
    return best;
  }

  /* The box a name takes beside its pin, in plate units. */
  function box(item, unit, offset) {
    const width = (String(item.label).length * CHAR_PX + GAP_PX * 2) * unit;
    const height = (FONT_PX + GAP_PX * 2) * unit;
    const left = item.x - (item.radius || 0) - GAP_PX * unit;
    return { x0: left, x1: item.x + offset + width, y0: item.y - height / 2, y1: item.y + height / 2 };
  }

  function overlaps(a, b) {
    return a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;
  }

  /* items: [{id, x, y, label, priority, radius}]; options: {unit, offset}.
     Returns the ids whose names are written and the folded groups, each
     {id, x, y, members: [ids]} keyed by the place its "+N" is drawn on. */
  function thin(items, options = {}) {
    const unit = Number(options.unit) > 0 ? Number(options.unit) : 1;
    const offset = Number.isFinite(Number(options.offset)) ? Number(options.offset) : 9;
    const order = [...items].filter(item => item.label)
      .sort((a, b) => (b.priority - a.priority) || (String(a.label).length - String(b.label).length)
        || String(a.id).localeCompare(String(b.id)));
    const placed = [];
    const shown = new Set();
    const hidden = [];
    for (const item of order) {
      const area = box(item, unit, offset);
      if (placed.some(other => overlaps(area, other.area))) hidden.push(item);
      else { placed.push({ item, area }); shown.add(item.id); }
    }
    const reach = CLUSTER_PX * unit;
    const groups = new Map();
    for (const item of hidden) {
      // A pin that lies under a written name joins that name: a mark of its
      // own would be drawn on top of the name's letters.
      let anchor = placed.find(({ area }) => item.x >= area.x0 && item.x <= area.x1
        && item.y >= area.y0 && item.y <= area.y1)?.item || null;
      let distance = reach;
      for (const { item: other } of anchor ? [] : placed) {
        const d = Math.hypot(other.x - item.x, other.y - item.y);
        if (d <= distance) { anchor = other; distance = d; }
      }
      if (!anchor) {
        for (const group of groups.values()) {
          if (group.own && Math.hypot(group.x - item.x, group.y - item.y) <= reach) { anchor = group; break; }
        }
      }
      const key = anchor ? anchor.id : item.id;
      const group = groups.get(key) || { id: key, x: anchor ? anchor.x : item.x, y: anchor ? anchor.y : item.y,
        own: !anchor, members: [] };
      group.members.push(item.id);
      groups.set(key, group);
    }
    const clusters = [...groups.values()].map(({ own: _own, ...group }) => group);
    return { shown, clusters };
  }

  /* Written names whose boxes overlap: what the overview must keep at zero. */
  function collisions(items, shown, options = {}) {
    const unit = Number(options.unit) > 0 ? Number(options.unit) : 1;
    const offset = Number.isFinite(Number(options.offset)) ? Number(options.offset) : 9;
    const boxes = items.filter(item => shown.has(item.id) && item.label).map(item => box(item, unit, offset));
    let count = 0;
    for (let i = 0; i < boxes.length; i += 1) {
      for (let j = i + 1; j < boxes.length; j += 1) if (overlaps(boxes[i], boxes[j])) count += 1;
    }
    return count;
  }

  return { thin, priority, collisions, PRIORITY, FONT_PX };
}));
