/* CartoVox geography checks for a drawn world.

   "Providing realistic worldbuilding tips or geography prompts while drawing
   ... flagging common geography mistakes it notes that would help catch
   unrealistic details -- like a river splitting or crossing an entire
   landmass without clear reason." (tester round 2026-09-23)

   Each check reads the drawing the way the simulation will: the ground is
   the painted field with its ranges raised over it (sea level 0.5), the
   rivers are the author's lines. A note is a *mistake* when water could not
   do what the line says, and a *tip* when the drawing is possible but reads
   as drawn rather than grown. Nothing here edits the drawing. */
(function attachAtlasGeographyChecks(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasGeographyChecks = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, () => {
  // Interface text in the reader's language (web/interface-language.js).
  const uiText = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const SEA_LEVEL = 0.5;
  /* A river may not climb more than this above the ground it rose on:
     about a tenth of the canvas's land relief, so a line drawn a little
     carelessly over a hill is not a mistake but one over a range is. */
  const CLIMB_TOLERANCE = 0.035;
  const MAX_NOTES = 14;

  function at(ground, width, height, x, y) {
    const column = ((Math.round(x) % width) + width) % width;
    const row = Math.min(height - 1, Math.max(0, Math.round(y)));
    return ground[row * width + column];
  }

  /* Mean of the 3x3 around a point: an end is judged by its ground, not by
     the one cell the pen happened to stop on. */
  function localHeight(ground, width, height, x, y) {
    let sum = 0;
    for (let dy = -1; dy <= 1; dy += 1) {
      for (let dx = -1; dx <= 1; dx += 1) sum += at(ground, width, height, x + dx, y + dy);
    }
    return sum / 9;
  }

  function nearSea(ground, width, height, x, y, reach) {
    for (let dy = -reach; dy <= reach; dy += 1) {
      for (let dx = -reach; dx <= reach; dx += 1) {
        if (dx * dx + dy * dy > reach * reach) continue;
        if (at(ground, width, height, x + dx, y + dy) < SEA_LEVEL) return true;
      }
    }
    return false;
  }

  /* The line, sampled about once a cell, crossing the seam the short way. */
  function dense(points, width) {
    const out = [];
    for (let i = 0; i < points.length; i += 1) {
      const [x0, y0] = points[i];
      if (i === points.length - 1) {
        out.push([x0, y0]);
        break;
      }
      let [x1, y1] = points[i + 1];
      if (x1 - x0 > width / 2) x1 -= width;
      if (x0 - x1 > width / 2) x1 += width;
      const steps = Math.max(1, Math.ceil(Math.hypot(x1 - x0, y1 - y0)));
      for (let s = 0; s < steps; s += 1) {
        const t = s / steps;
        out.push([x0 + (x1 - x0) * t, y0 + (y1 - y0) * t]);
      }
    }
    return out;
  }

  function length(samples) {
    let total = 0;
    for (let i = 1; i < samples.length; i += 1) {
      total += Math.hypot(samples[i][0] - samples[i - 1][0], samples[i][1] - samples[i - 1][1]);
    }
    return total;
  }

  function wrapDistance(a, b, width) {
    let dx = Math.abs(a[0] - b[0]);
    dx = Math.min(dx, width - dx);
    return Math.hypot(dx, a[1] - b[1]);
  }

  /* Which way a line runs: from its higher, inland end to its lower one,
     or to the sea. */
  function orient(river, ground, width, height, reach) {
    const samples = dense(river.points, width);
    const first = samples[0];
    const last = samples[samples.length - 1];
    const firstSea = nearSea(ground, width, height, first[0], first[1], reach);
    const lastSea = nearSea(ground, width, height, last[0], last[1], reach);
    const firstHeight = localHeight(ground, width, height, first[0], first[1]);
    const lastHeight = localHeight(ground, width, height, last[0], last[1]);
    const reversed = firstSea !== lastSea ? firstSea : firstHeight < lastHeight;
    const ordered = reversed ? samples.slice().reverse() : samples;
    return {
      samples: ordered,
      source: ordered[0],
      mouth: ordered[ordered.length - 1],
      sourceSea: reversed ? lastSea : firstSea,
      mouthSea: reversed ? firstSea : lastSea,
      // On flat ground the direction is only the order it was drawn in, and
      // a check that depends on direction says nothing about it.
      confident: firstSea !== lastSea || Math.abs(firstHeight - lastHeight) > 0.004,
    };
  }

  function segmentsCross(a0, a1, b0, b1) {
    const d = (a1[0] - a0[0]) * (b1[1] - b0[1]) - (a1[1] - a0[1]) * (b1[0] - b0[0]);
    if (Math.abs(d) < 1e-9) return null;
    const t = ((b0[0] - a0[0]) * (b1[1] - b0[1]) - (b0[1] - a0[1]) * (b1[0] - b0[0])) / d;
    const u = ((b0[0] - a0[0]) * (a1[1] - a0[1]) - (b0[1] - a0[1]) * (a1[0] - a0[0])) / d;
    if (t <= 0.02 || t >= 0.98 || u <= 0.02 || u >= 0.98) return null;
    return [a0[0] + (a1[0] - a0[0]) * t, a0[1] + (a1[1] - a0[1]) * t];
  }

  function riverNotes(input, notes) {
    const { ground, width, height } = input;
    const rivers = (input.rivers || []).filter(river => (river?.points || []).length >= 2);
    const reach = Math.max(2, Math.round(width / 300));
    const coastReach = Math.max(4, Math.round(width / 30));
    const oriented = rivers.map(river => orient(river, ground, width, height, reach));
    oriented.forEach((river, index) => {
      const { samples, source, mouth } = river;
      const long = length(samples) > Math.max(12, width / 40);
      const middle = samples[Math.floor(samples.length / 2)];
      if (long && river.sourceSea && river.mouthSea) {
        const onLand = samples.filter(([x, y]) => at(ground, width, height, x, y) >= SEA_LEVEL).length;
        if (onLand / samples.length > 0.8) {
          notes.push({
            id: `river-sea-to-sea-${index}`, kind: 'mistake', river: index,
            title: uiText('A river joins two seas'),
            detail: uiText('Both ends of this river reach the sea. A river rises on high ground and runs down to one sea; water crossing a whole landmass from sea to sea is a strait or a canal. Start it inland, on the high ground it drains.'),
            x: middle[0], y: middle[1],
          });
          return;
        }
      }
      const rise = localHeight(ground, width, height, source[0], source[1]);
      let crest = -Infinity;
      let crestAt = middle;
      samples.forEach(point => {
        const value = at(ground, width, height, point[0], point[1]);
        if (value > crest) { crest = value; crestAt = point; }
      });
      if (crest - rise > CLIMB_TOLERANCE) {
        notes.push({
          id: `river-climbs-${index}`, kind: 'mistake', river: index,
          title: uiText('A river runs uphill'),
          detail: uiText('Part of this river crosses ground higher than where it rises, and water cannot climb. Rivers go round a range, or cut a gorge through one that rose after they did (lower the ground along the gorge if that is the story).'),
          x: crestAt[0], y: crestAt[1],
        });
      }
      if (long && river.confident && !river.mouthSea
          && localHeight(ground, width, height, mouth[0], mouth[1]) > SEA_LEVEL + 0.01) {
        notes.push({
          id: `river-ends-inland-${index}`, kind: 'tip', river: index,
          title: uiText('A river ends inland'),
          detail: uiText('This river stops short of the sea. That is right for a desert basin that swallows its river, or where it fills a lake; anywhere wetter it would keep going until it reached a lake or the coast.'),
          x: mouth[0], y: mouth[1],
        });
      }
    });

    // Where two rivers meet, the water from one has to be joining the other.
    for (let i = 0; i < oriented.length; i += 1) {
      for (let j = 0; j < oriented.length; j += 1) {
        if (i === j) continue;
        const branch = oriented[i];
        const trunk = oriented[j].samples;
        const inner = trunk.slice(2, -2);
        const touches = end => inner.some(point => wrapDistance(point, end, width) <= 1.6);
        if (branch.confident && touches(branch.source) && !touches(branch.mouth)
            && !nearSea(ground, width, height, branch.source[0], branch.source[1], coastReach)) {
          notes.push({
            id: `river-splits-${i}-${j}`, kind: 'mistake', river: i,
            title: uiText('A river splits in two'),
            detail: uiText('This river leaves another one downstream of their meeting, so the water divides. Rivers gather tributaries and rarely part, except in a delta close to the sea. Draw it flowing into the other river instead.'),
            x: branch.source[0], y: branch.source[1],
          });
        }
      }
    }
    for (let i = 0; i < rivers.length; i += 1) {
      for (let j = i + 1; j < rivers.length; j += 1) {
        const a = oriented[i].samples;
        const b = oriented[j].samples;
        let crossing = null;
        for (let p = 1; p < a.length && !crossing; p += 1) {
          for (let q = 1; q < b.length && !crossing; q += 1) {
            crossing = segmentsCross(a[p - 1], a[p], b[q - 1], b[q]);
          }
        }
        if (crossing) {
          notes.push({
            id: `rivers-cross-${i}-${j}`, kind: 'mistake', river: i,
            title: uiText('Two rivers cross'),
            detail: uiText('These rivers pass through each other. Where two rivers meet they join and flow on as one; end the smaller one where it reaches the larger.'),
            x: crossing[0], y: crossing[1],
          });
        }
      }
    }
  }

  function rangeNotes(input, notes) {
    const { base, width, height } = input;
    (input.ranges || []).forEach((range, index) => {
      const points = range?.points || [];
      if (points.length < 2) return;
      const samples = dense(points, width);
      const straight = points.length === 2
        || Math.hypot(points[points.length - 1][0] - points[0][0],
          points[points.length - 1][1] - points[0][1]) > 0.985 * length(samples);
      if (straight && length(samples) > width * 0.18) {
        const middle = samples[Math.floor(samples.length / 2)];
        notes.push({
          id: `range-straight-${index}`, kind: 'tip',
          title: uiText('A long, straight range'),
          detail: uiText('Ranges follow the plate edges that raised them, so a long one curves and steps. Add a point or two and bend it; a straight wall reads as drawn with a ruler.'),
          x: middle[0], y: middle[1],
        });
      }
      if (base) {
        const wet = samples.filter(([x, y]) => at(base, width, height, x, y) < SEA_LEVEL).length;
        if (wet / samples.length > 0.9 && length(samples) > 8) {
          const middle = samples[Math.floor(samples.length / 2)];
          notes.push({
            id: `range-at-sea-${index}`, kind: 'tip',
            title: uiText('A range in open sea'),
            detail: uiText('This range stands almost wholly in the sea, where it reads as an island arc. Arcs curve and break the surface as a chain of islands; a narrower, lower range there gives islands rather than a wall.'),
            x: middle[0], y: middle[1],
          });
        }
      }
    });
  }

  /* A landmass whose coast is nearly a circle or a box: possible, never
     seen. Measured on a coarse copy, so every stroke does not pay for it. */
  function coastNotes(input, notes) {
    const { ground, width, height } = input;
    const step = Math.max(1, Math.round(width / 256));
    const w = Math.floor(width / step);
    const h = Math.floor(height / step);
    const land = new Uint8Array(w * h);
    for (let y = 0; y < h; y += 1) {
      for (let x = 0; x < w; x += 1) {
        land[y * w + x] = at(ground, width, height, x * step, y * step) >= SEA_LEVEL ? 1 : 0;
      }
    }
    const seen = new Int32Array(w * h).fill(-1);
    const stack = [];
    let label = 0;
    for (let start = 0; start < land.length; start += 1) {
      if (!land[start] || seen[start] >= 0) continue;
      let area = 0;
      let edge = 0;
      let sx = 0;
      let sy = 0;
      stack.push(start);
      seen[start] = label;
      while (stack.length) {
        const cell = stack.pop();
        const x = cell % w;
        const y = (cell - x) / w;
        area += 1;
        sx += x;
        sy += y;
        for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
          const nx = (x + dx + w) % w;
          const ny = y + dy;
          if (ny < 0 || ny >= h) { edge += 1; continue; }
          const next = ny * w + nx;
          if (!land[next]) { edge += 1; continue; }
          if (seen[next] < 0) { seen[next] = label; stack.push(next); }
        }
      }
      label += 1;
      if (area < land.length * 0.015) continue;
      // Cells stair-step every curve, so a perfect disc measures about
      // pi/4 of a smooth one; scaled back so a disc reads near one.
      const compact = (4 * Math.PI * area) / (edge * edge) * (16 / (Math.PI * Math.PI));
      if (compact > 0.72) {
        notes.push({
          id: `coast-smooth-${label}`, kind: 'tip',
          title: uiText('A smooth, rounded coast'),
          detail: uiText('This landmass is close to a circle or a box. Real coasts are bays, headlands, peninsulas and islands; Roughen coasts in the Land tools breaks the line without moving the land.'),
          x: (sx / area) * step, y: (sy / area) * step,
        });
      }
    }
  }

  function check(input) {
    const notes = [];
    if (!input?.ground || !input.width || !input.height) return { notes, mistakes: 0, tips: 0 };
    riverNotes(input, notes);
    rangeNotes(input, notes);
    coastNotes(input, notes);
    notes.sort((a, b) => (a.kind === b.kind ? 0 : a.kind === 'mistake' ? -1 : 1));
    const shown = notes.slice(0, MAX_NOTES);
    return {
      notes: shown,
      mistakes: shown.filter(note => note.kind === 'mistake').length,
      tips: shown.filter(note => note.kind === 'tip').length,
    };
  }

  return { check, SEA_LEVEL, CLIMB_TOLERANCE };
}));
