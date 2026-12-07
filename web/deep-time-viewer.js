/* CartoVox Deep Time viewer: how the history's eras are read once it has run.

   Four things the plain frame and slider could not say:
   - the supercontinent cycle along the timeline: which stage every era is
     in (one supercontinent, breaking apart, dispersed, gathering again),
     where the kept era and the present sit, and a sentence that tells the
     cycle;
   - the era drawn another way: by rock age, by height or by plate;
   - the plates' motions, as arrows in cm a year with each plate labelled;
   - a click on the map that says what that ground is and tells the whole
     story its crust remembers, in order, and a divider that lays another
     era over this one to compare;
   - where the old seas laid down fossils and limestone, and the ore belts
     that sutures, collisions, arcs, rifts and plumes left in the continents.
   It reads only the saved history (world/geologic_history_eras.py) and
   never changes it. */
(function attachDeepTimeViewer(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasDeepTimeViewer = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function deepTimeViewerModule() {
    'use strict';
    const Units = typeof module !== 'undefined' && module.exports
      ? require('./units.js') : globalThis.AtlasUnits;
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    // A figure as the reader's language writes it (web/formatting.js): an
    // English interface keeps the device's own, as toLocaleString() wrote it.
    const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
      ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);

    /* The same colours as the plate painter (geologic-history.js) and the
       plates view (world/geologic_history_eras.py PLATE_COLOURS). */
    const PLATE_COLOURS = [
      [230, 25, 75], [60, 180, 75], [255, 225, 25], [67, 99, 216],
      [245, 130, 49], [145, 30, 180], [66, 212, 244], [240, 50, 230],
      [191, 239, 69], [250, 190, 212], [70, 153, 144], [220, 190, 255],
      [154, 99, 36], [255, 250, 200], [128, 0, 0], [170, 255, 195],
      [128, 128, 0], [255, 216, 177], [0, 0, 117], [169, 169, 169],
      [255, 105, 180], [0, 128, 255], [210, 180, 140], [124, 252, 0],
    ];
    /* A frame is the grid drawn five times over under a 64-pixel caption
       band (HISTORY_FRAME_RENDER_SCALE and HISTORY_FRAME_BANNER_HEIGHT). */
    const FRAME_SCALE = 5;
    const FRAME_BANNER = 64;
    const VIEWS = ['climate', 'rock-age', 'elevation', 'plates', 'shaped-by', 'fossils', 'ores'];
    const SVG = 'http://www.w3.org/2000/svg';

    /* Where an era stands in the supercontinent cycle, from the measured
       land alone: the same thresholds as Find a stage (75% of the land in
       one mass; three or more masses with no more than 55% in the
       largest), and eras near the most dispersed share count as dispersed.
       Before the most dispersed era the rest is the breakup; after it,
       the gathering. */
    function cycleStages(snapshots) {
      const shares = snapshots.map(row => {
        const metrics = row?.metrics || {};
        const share = Number(metrics.largest_land_component_share
          ?? metrics.largest_continental_component_share);
        return Number.isFinite(share) ? share : null;
      });
      const bodies = snapshots.map(row => Number(row?.metrics?.land_components
        ?? row?.metrics?.continental_components) || 0);
      let lowest = -1;
      shares.forEach((share, index) => {
        if (share !== null && (lowest < 0 || share < shares[lowest])) lowest = index;
      });
      // A long plateau near the most dispersed share is the continents
      // drifting, not still breaking up or already gathering: within eight
      // points of the lowest share counts as dispersed.
      const floor = lowest >= 0 ? shares[lowest] + 0.08 : 0;
      return shares.map((share, index) => {
        if (share === null) return 'unknown';
        if (share >= 0.75) return 'assembled';
        if ((bodies[index] >= 3 && share <= 0.55) || share <= floor) return 'dispersed';
        return index < lowest ? 'breakup' : 'gathering';
      });
    }

    /* The cycle told in sentences, each measured off the saved eras. */
    function cycleStory(history, say) {
      const snapshots = history?.snapshots || [];
      if (snapshots.length < 2) return '';
      const stages = cycleStages(snapshots);
      const share = row => Number(row.metrics?.largest_land_component_share
        ?? row.metrics?.largest_continental_component_share);
      const age = row => Math.round(Number(row.age_myr));
      const percent = value => Math.round(value * 100);
      const parts = [];
      // The supercontinent a run of assembled eras is, by the era it
      // gathered the land in (the history's names, world/geologic_history_eras.py).
      const nameAt = row => (history.supercontinents || []).find(entry =>
        Math.abs(Number(entry.assembled_myr) - Number(row.age_myr)) < 1e-6)?.name || '';
      const first = stages.indexOf('assembled');
      if (first < 0) {
        parts.push(say('No saved era holds a supercontinent: at most {share}% of the land was ever in one mass.',
          { share: percent(Math.max(...snapshots.map(share).filter(Number.isFinite))) }));
      } else {
        const name = nameAt(snapshots[first]);
        parts.push(name
          ? say('One supercontinent, {name}, at {age} million years, with {share}% of the land in one mass.',
            { name, age: age(snapshots[first]), share: percent(share(snapshots[first])) })
          : say('One supercontinent at {age} million years, with {share}% of the land in one mass.',
            { age: age(snapshots[first]), share: percent(share(snapshots[first])) }));
        const broke = stages.findIndex((stage, index) => index > first && stage !== 'assembled');
        if (broke > 0) {
          parts.push(name
            ? say('{name} had broken apart by {age} million years.', { name, age: age(snapshots[broke]) })
            : say('It had broken apart by {age} million years.', { age: age(snapshots[broke]) }));
          let lowest = broke;
          snapshots.forEach((row, index) => {
            if (index >= broke && share(row) < share(snapshots[lowest])) lowest = index;
          });
          const bodies = Math.round(Number(snapshots[lowest].metrics?.land_components) || 0);
          parts.push(say('Most dispersed at {age} million years: {count} landmasses, the largest holding {share}%.',
            { age: age(snapshots[lowest]), count: bodies, share: percent(share(snapshots[lowest])) }));
          const again = stages.findIndex((stage, index) => index > lowest && stage === 'assembled');
          const next = again > 0 ? nameAt(snapshots[again]) : '';
          const cycle = again > 0 ? { age: age(snapshots[again]), length: age(snapshots[again]) - age(snapshots[first]) } : null;
          parts.push(!cycle ? say('The continents have not reassembled by the last era.')
            : next ? say('Reassembled as {name} by {age} million years: one full cycle of about {length} million years.', { name: next, ...cycle })
              : say('Reassembled by {age} million years: one full cycle of about {length} million years.', cycle));
        }
      }
      const kept = Number(history.selected_foundation?.selected_age_myr);
      if (Number.isFinite(kept)) {
        const index = snapshots.reduce((best, row, at) =>
          Math.abs(Number(row.age_myr) - kept) < Math.abs(Number(snapshots[best].age_myr) - kept)
            ? at : best, 0);
        const words = {
          assembled: 'in the supercontinent’s tenure',
          breakup: 'while the supercontinent breaks apart',
          dispersed: 'among dispersed continents',
          gathering: 'while the continents gather again',
        }[stages[index]];
        if (words) parts.push(say('The kept era, {age} million years, stands {stage}.',
          { age: Math.round(kept), stage: say(words) }));
      }
      return parts.join(' ');
    }

    /* How a piece of ground came to be, in one sentence per fact. */
    const EVENT_STORIES = {
      'continental collision': 'Raised where two continents collided, {when}.',
      'terrane suture': 'Joined on when a drifting fragment welded to its continent, {when}.',
      'island-arc volcanism': 'Built by island-arc volcanoes over a sinking plate, {when}.',
      subduction: 'Shaped by a plate sinking beneath it, {when}.',
      'hotspot volcanism': 'Built by a plume rising from deep in the mantle, {when}.',
      'seafloor spreading': 'Made at a spreading ridge, {when}.',
      'continental rifting': 'Stretched as its continent rifted apart, {when}.',
    };
    /* One episode of a crust's story, named as the frame's key names it. */
    const EPISODE_NAMES = {
      'continental collision': 'Collision', 'terrane suture': 'Suture',
      'island-arc volcanism': 'Island arc', subduction: 'Subduction',
      'hotspot volcanism': 'Hotspot', 'seafloor spreading': 'Spreading ridge',
      'continental rifting': 'Continental rift',
    };
    /* The ore belts of world/geologic_history.py ORE_BELTS. */
    const ORE_NAMES = {
      suture: 'jade and chromite of an old suture',
      collision: 'gold of an old collision belt',
      arc: 'copper of an old volcanic arc',
      rift: 'copper shale of an old rift',
      plume: 'nickel and platinum of an old plume',
    };
    /* How long a continent must lie under the sea to keep a record
       (FOSSIL_SHELF_MYR). */
    const FOSSIL_SHELF_MYR = 10;
    const SURFACES = {
      land: 'Dry land', 'shelf sea': 'Shelf sea over continental crust',
      'deep ocean': 'Deep ocean', ice: 'Under an ice sheet',
    };

    function probeLines(probe, say, temperature) {
      const lines = [];
      const lat = `${Math.abs(probe.lat).toFixed(0)}°${probe.lat >= 0 ? 'N' : 'S'}`;
      const lon = `${Math.abs(probe.lon).toFixed(0)}°${probe.lon >= 0 ? 'E' : 'W'}`;
      const title = `${say(SURFACES[probe.surface] || probe.surface)} · ${lat} ${lon}`;
      const height = deviceNumber(Math.round(probe.elevation_m), { signDisplay: 'negative' });
      lines.push(probe.elevation_m > 0
        ? say('{height} m above the era’s sea.', { height })
        : say('{depth} m below the era’s sea.', { depth: deviceNumber(Math.round(-probe.elevation_m)) }));
      const age = deviceNumber(Math.round(probe.rock_age_myr));
      const thickness = Math.round(probe.thickness_km);
      lines.push(probe.crust === 'continental'
        ? say('Continental crust {thickness} km thick; its rock is {age} million years old.', { thickness, age })
        : say('Ocean floor {thickness} km thick, made {age} million years ago.', { thickness, age }));
      const shelf = Math.round(Number(probe.shelf_sea_myr) || 0);
      const warm = Math.round(Number(probe.warm_shelf_myr) || 0);
      if (probe.crust === 'continental' && shelf >= FOSSIL_SHELF_MYR) {
        lines.push(warm >= FOSSIL_SHELF_MYR
          ? say('Under a shallow sea for {years} million years, {warm} of them warm: limestone and fossil beds.',
            { years: deviceNumber(shelf), warm: deviceNumber(warm) })
          : say('Under a shallow sea for {years} million years: fossil-bearing beds.',
            { years: deviceNumber(shelf) }));
      }
      const ores = (probe.ore_belts || []).filter(key => ORE_NAMES[key]);
      if (ores.length) {
        lines.push(say('Ore belts here: {belts}.', { belts: ores.map(key => say(ORE_NAMES[key])).join('; ') }));
      }
      const event = probe.last_event;
      if (event && EVENT_STORIES[event.kind]) {
        const before = Math.round(Number(event.before_era_myr) || 0);
        const when = before < 1 ? say('during this era')
          : say('{years} million years before this era', { years: deviceNumber(before) });
        lines.push(say(EVENT_STORIES[event.kind], { when }));
      } else {
        lines.push(say('Nothing has reshaped this crust since the history began.'));
      }
      if (probe.landmass) lines.push(say('Part of {name}.', { name: probe.landmass }));
      else if (probe.ocean) lines.push(say('In the {ocean}.', { ocean: say('{name} Ocean', { name: probe.ocean }) }));
      if (probe.crust === 'continental') {
        lines.push(probe.fragment
          ? say('A piece of fragment {number} of the first supercontinent.', { number: probe.fragment })
          : say('Continental crust the history made itself.'));
      }
      lines.push(probe.welded_with?.length
        ? say('Carried by plate {plate} at {speed} cm a year, welded to plates {plates}.',
          { plate: probe.plate, speed: decimalText(Number(probe.speed_cm_yr).toFixed(1)), plates: probe.welded_with.join(', ') })
        : say('Carried by plate {plate} at {speed} cm a year.',
          { plate: probe.plate, speed: decimalText(Number(probe.speed_cm_yr).toFixed(1)) }));
      lines.push(say('Climate then: {temperature}, {rain} mm of rain a year.',
        { temperature: temperature(probe.temperature_c), rain: deviceNumber(Math.round(probe.precipitation_mm)) }));
      return { title, lines, story: probeStory(probe, say) };
    }

    /* Everything the crust remembers, oldest first: one line per episode,
       with the span it lasted, counted back from the era. */
    function probeStory(probe, say) {
      const history = (probe.history || []).filter(row => EPISODE_NAMES[row.kind]);
      if (history.length < 2) return [];
      const story = history.map(row => {
        const from = Math.round(Number(row.began_before_era_myr) || 0);
        const to = Math.round(Number(row.before_era_myr) || 0);
        // An episode at the history's first moment is older than the history.
        const first = Number(row.from_myr) === 0 && Number(row.to_myr) === 0;
        const when = first ? say('before the history began')
          : to < 1 && from < 1 ? say('during this era')
          : from > to ? say('{from}–{to} million years before this era', { from: deviceNumber(from), to: deviceNumber(to) })
            : say('{years} million years before this era', { years: deviceNumber(to) });
        return say('{event}, {when}.', { event: say(EPISODE_NAMES[row.kind]), when });
      });
      if (probe.history_complete === false) story.unshift(say('Older episodes are beyond what this crust remembers.'));
      return story;
    }

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const request = context.fetch;
      const seek = context.seek || (() => {});
      const temperature = context.temperature || (value => Units.format('temperature-c', value, { digits: 0 }));
      const warn = context.warn || (() => {});
      const say = (key, values = {}) => win.AtlasInterfaceLanguage?.t?.(key, values)
        ?? key.replace(/\|[a-z][a-z0-9-]*$/, '')
          .replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
      const byId = id => doc.getElementById?.(id) || null;
      const owned = [];
      const listen = (target, type, handler) => {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        owned.push([target, type, handler]);
      };
      let history = null;
      let index = 0;
      let view = 'climate';
      let eraRead = null;
      let eraKey = '';
      let probeSerial = 0;
      let probePoint = null;
      // A probe dragged across the map: asked one at a time, the newest
      // place waiting while one is on its way, and whether the press that
      // just ended was answered on the way down (its click is not asked).
      let probing = false;
      let probeNext = null;
      let probePressed = false;
      let probePressHandled = false;
      let followData = null;
      let followChoice = false;
      let followNotice = '';
      let followRevision = 0;

      const frame = () => context.frame || byId('history-frame');
      const historyId = () => history?.id || '';
      function frameUrl(snapshot, at = index) {
        if (view === 'climate' || !historyId()) return snapshot?.frame_url || '';
        return `/api/geologic-history/${encodeURIComponent(historyId())}/era/${at}/view/${view}`;
      }
      /* The frame's size in its own pixels, from the image once it has
         loaded and from the run's grid until then. */
      function frameSize() {
        const image = frame();
        if (image?.naturalWidth) return { width: image.naturalWidth, height: image.naturalHeight };
        const cfg = history?.config || {};
        return { width: Number(cfg.width || 240) * FRAME_SCALE,
          height: Number(cfg.height || 120) * FRAME_SCALE + FRAME_BANNER };
      }
      const project = (lat, lon, size) => ({
        x: (Number(lon) + 180) / 360 * size.width,
        y: FRAME_BANNER + (90 - Number(lat)) / 180 * (size.height - FRAME_BANNER),
      });

      /* --- the cycle along the timeline ------------------------------- */
      function drawCycle() {
        const chart = byId('history-cycle-chart');
        const story = byId('history-cycle-story');
        const snapshots = history?.snapshots || [];
        if (story) story.textContent = cycleStory(history, say);
        if (!chart || !doc.createElementNS) return;
        chart.replaceChildren?.();
        if (snapshots.length < 2) { chart.setAttribute('hidden', ''); return; }
        chart.removeAttribute('hidden');
        const width = 1000;
        const height = 64;
        const stages = cycleStages(snapshots);
        const x = at => at / (snapshots.length - 1) * width;
        const band = width / (snapshots.length - 1);
        const add = (name, attributes, parent = chart) => {
          const node = doc.createElementNS(SVG, name);
          for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
          parent.appendChild(node);
          return node;
        };
        stages.forEach((stage, at) => add('rect', {
          x: Math.max(0, x(at) - band / 2), y: 0, width: band, height,
          class: `history-cycle-band is-${stage}`,
        }));
        // The look-ahead is the future of the present the author chose.
        const ahead = Number(history.config?.lookahead_myr || 0);
        const end = Number(snapshots[snapshots.length - 1].age_myr);
        if (ahead > 0) {
          const from = snapshots.findIndex(row => Number(row.age_myr) > end - ahead + 1e-6);
          if (from > 0) add('rect', { x: x(from) - band / 2, y: 0,
            width: width - x(from) + band / 2, height, class: 'history-cycle-ahead' });
        }
        const line = (values, cls) => {
          const points = values.map((value, at) => (Number.isFinite(value)
            ? `${x(at).toFixed(1)},${(height - 4 - value * (height - 8)).toFixed(1)}` : null))
            .filter(Boolean);
          if (points.length > 1) add('polyline', { points: points.join(' '), class: cls });
        };
        line(snapshots.map(row => Number(row.metrics?.largest_land_component_share
          ?? row.metrics?.largest_continental_component_share)), 'history-cycle-share');
        // Seafloor age, scaled to its own range: old seafloor goes with a
        // supercontinent, young with the ridges a breakup opens.
        const ages = snapshots.map(row => Number(row.metrics?.mean_oceanic_age_myr));
        const finite = ages.filter(Number.isFinite);
        if (finite.length > 1) {
          const low = Math.min(...finite);
          const span = Math.max(...finite) - low || 1;
          line(ages.map(value => (value - low) / span), 'history-cycle-seafloor');
        }
        const kept = Number(history.selected_foundation?.selected_age_myr);
        if (Number.isFinite(kept)) {
          const at = snapshots.reduce((best, row, i) => Math.abs(Number(row.age_myr) - kept)
            < Math.abs(Number(snapshots[best].age_myr) - kept) ? i : best, 0);
          add('line', { x1: x(at), x2: x(at), y1: 0, y2: height, class: 'history-cycle-kept' });
        }
        add('line', { x1: x(index), x2: x(index), y1: 0, y2: height,
          class: 'history-cycle-cursor', 'data-cycle-cursor': '' });
      }
      function moveCursor() {
        const cursor = byId('history-cycle-chart')?.querySelector?.('[data-cycle-cursor]');
        const count = history?.snapshots?.length || 0;
        if (!cursor || count < 2) return;
        const at = index / (count - 1) * 1000;
        cursor.setAttribute('x1', String(at));
        cursor.setAttribute('x2', String(at));
      }

      /* --- the key under the frame ------------------------------------ */
      const KEYS = {
        climate: [
          ['spreading', 'Spreading ridge'], ['rifting', 'Continental rift'],
          ['subduction', 'Subduction'], ['arc', 'Island arc'], ['hotspot', 'Hotspot'],
          ['collision', 'Collision'], ['suture', 'Suture'], ['shelf', 'Shelf sea'],
          ['ice', 'Ice sheet'],
        ],
        'rock-age': [
          ['age-young', 'New ocean floor'], ['age-mid', '50–90 million years'],
          ['age-old', 'Old ocean floor'], ['age-craton', 'Continental rock, paler is younger'],
        ],
        elevation: [
          ['deep', 'Deep ocean'], ['shallow', 'Shallow sea'], ['lowland', 'Lowland'],
          ['upland', 'Upland'], ['peak', 'High mountains'],
        ],
        plates: [['plates', 'One colour per plate; continents paler']],
        'shaped-by': [
          ['collision', 'Collision belt'], ['suture', 'Suture'], ['arc', 'Island arc'],
          ['subduction', 'Subduction margin'], ['rifting', 'Rift'], ['hotspot', 'Hotspot'],
          ['craton', 'Untouched continent'], ['faded', 'Paler is longer ago'],
        ],
        fossils: [
          ['fossil-beds', 'Fossil beds of a shallow sea, deeper is longer'],
          ['limestone', 'Limestone of a warm sea'], ['craton', 'Never under the sea'],
        ],
        ores: [
          ['ore-suture', 'Jade and chromite: old suture'], ['ore-collision', 'Gold: old collision belt'],
          ['ore-arc', 'Copper: old volcanic arc'], ['ore-rift', 'Copper shale: old rift'],
          ['ore-plume', 'Nickel and platinum: old plume'], ['craton', 'No ore belt'],
        ],
      };
      function drawKey() {
        const hotspots = byId('history-hotspot-label');
        if (hotspots) hotspots.hidden = !['climate', 'shaped-by'].includes(view);
        const key = byId('history-frame-key');
        if (!key) return;
        const rows = (KEYS[view] || []).map(([swatch, label]) =>
          `<span class="history-key-item"><i class="history-key-swatch is-${swatch}"></i>${say(label)}</span>`);
        if (followData) rows.push(`<span class="history-key-item"><i class="history-key-swatch is-followed"></i>${say('Followed land')}</span>`);
        if (byId('history-show-motions')?.checked) {
          // The key's arrow is as long as five cm a year is on the map shown.
          const shown = Math.round((frame()?.getBoundingClientRect?.().width || 720) / 30);
          rows.push(`<span class="history-key-item"><i class="history-key-arrow" style="width:${Math.max(8, shown)}px"></i>${say('Plate motion, 5 cm a year')}</span>`);
        }
        key.innerHTML = rows.join('');
      }

      /* --- arrows, labels and the probe's marker over the frame -------- */
      function drawOverlay() {
        const overlay = byId('history-frame-overlay');
        if (!overlay || !doc.createElementNS) return;
        const size = frameSize();
        overlay.setAttribute('viewBox', `0 0 ${size.width} ${size.height}`);
        overlay.replaceChildren?.();
        const add = (name, attributes, parent = overlay) => {
          const node = doc.createElementNS(SVG, name);
          for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
          parent.appendChild(node);
          return node;
        };
        if (followData) {
          const xScale = size.width / followData.width;
          const yScale = (size.height - FRAME_BANNER) / followData.height;
          const split = byId('history-compare-split');
          const cut = split && !split.hidden ? Number(split.value || 50) * size.width / 100 : 0;
          const drawLand = (era, left, right) => {
            const pieces = [];
            for (const [row, col, end] of followData.eras[era]?.runs || []) {
              const first = Math.max(left, col * xScale);
              const last = Math.min(right, end * xScale);
              if (last > first) pieces.push(`M${first},${FRAME_BANNER + row * yScale}H${last}v${yScale}H${first}Z`);
            }
            if (pieces.length) add('path', { d: pieces.join(' '), class: 'history-follow-shape' });
          };
          if (cut) drawLand(compareIndex(), 0, cut);
          drawLand(index, cut, size.width);
        }

        const motions = byId('history-show-motions')?.checked && eraRead;
        if (motions) {
          // Five cm a year is about a thirtieth of the map's width: long
          // enough to read the direction, short of the next arrow. Arrows
          // stay on the map, never over its caption band.
          const unit = size.width / 30 / 5;
          const clip = add('clipPath', { id: 'history-overlay-map' });
          add('rect', { x: 0, y: FRAME_BANNER, width: size.width,
            height: size.height - FRAME_BANNER }, clip);
          const arrows = add('g', { 'clip-path': 'url(#history-overlay-map)' });
          for (const arrow of eraRead.arrows || []) {
            const start = project(arrow.lat, arrow.lon, size);
            // East is stretched as the map stretches it near the poles.
            const stretch = Math.min(3, 1 / Math.max(Math.cos(arrow.lat * Math.PI / 180), 0.33));
            const dx = arrow.east_cm_yr * unit * stretch;
            const dy = -arrow.north_cm_yr * unit;
            const length = Math.hypot(dx, dy);
            if (length < 2) continue;
            const end = { x: start.x + dx, y: start.y + dy };
            const ux = dx / length;
            const uy = dy / length;
            const head = Math.min(9, length * 0.45);
            add('path', {
              d: `M${start.x.toFixed(1)} ${start.y.toFixed(1)} L${end.x.toFixed(1)} ${end.y.toFixed(1)}`
                + ` M${(end.x - head * ux - head * 0.6 * uy).toFixed(1)} ${(end.y - head * uy + head * 0.6 * ux).toFixed(1)}`
                + ` L${end.x.toFixed(1)} ${end.y.toFixed(1)}`
                + ` L${(end.x - head * ux + head * 0.6 * uy).toFixed(1)} ${(end.y - head * uy - head * 0.6 * ux).toFixed(1)}`,
              class: 'history-motion-arrow',
            }, arrows);
          }
          for (const plate of eraRead.plates || []) {
            if (plate.area_share < 0.01) continue;
            const at = project(plate.lat, plate.lon, size);
            const colour = PLATE_COLOURS[(plate.number - 1) % PLATE_COLOURS.length];
            const group = add('g', { class: 'history-plate-label',
              transform: `translate(${at.x.toFixed(1)} ${at.y.toFixed(1)})` });
            const text = say('Plate {number} · {speed} cm/yr',
              { number: plate.number, speed: decimalText(Number(plate.speed_cm_yr).toFixed(1)) });
            const widthGuess = text.length * 8.4 + 22;
            add('rect', { x: -widthGuess / 2, y: -13, width: widthGuess, height: 26, rx: 3,
              class: 'history-plate-label-box' }, group);
            add('circle', { cx: -widthGuess / 2 + 11, cy: 0, r: 5,
              fill: `rgb(${colour.join(',')})` }, group);
            const label = add('text', { x: 7, y: 5, 'text-anchor': 'middle', 'font-size': 14 }, group);
            label.textContent = text;
          }
        }
        if (byId('history-show-names')?.checked && eraRead) {
          // Past continents and oceans, named as the history knows them
          // (world/geologic_history_eras.py era_geography).
          const place = (row, text, cls) => {
            const at = project(row.lat, row.lon, size);
            const label = add('text', { x: at.x.toFixed(1), y: at.y.toFixed(1),
              'text-anchor': 'middle', 'font-size': cls === 'is-super' ? 26 : 19,
              class: `history-past-name ${cls}` });
            label.textContent = text;
          };
          for (const ocean of eraRead.oceans || []) {
            place(ocean, say('{name} Ocean', { name: ocean.name }), 'is-ocean');
          }
          for (const land of eraRead.landmasses || []) {
            place(land, land.name, land.supercontinent ? 'is-super' : 'is-land');
          }
        }
        const split = byId('history-compare-split');
        if (split && !split.hidden) {
          // The divider: left of it the era compared with, right this one.
          const at = Number(split.value || 50) / 100 * size.width;
          add('line', { x1: at, x2: at, y1: FRAME_BANNER, y2: size.height, class: 'history-compare-divider' });
        }
        if (probePoint) {
          const at = { x: probePoint.x * size.width,
            y: FRAME_BANNER + probePoint.y * (size.height - FRAME_BANNER) };
          add('circle', { cx: at.x, cy: at.y, r: 9, class: 'history-probe-marker' });
        }
      }

      const wantsEra = () => Boolean(byId('history-show-motions')?.checked
        || byId('history-show-names')?.checked);

      async function readEra() {
        const key = `${historyId()}#${index}`;
        if (!historyId() || !request || eraKey === key) return;
        eraKey = key;
        eraRead = null;
        try {
          const response = await request(`/api/geologic-history/${encodeURIComponent(historyId())}/era/${index}`);
          const body = await response.json();
          if (eraKey !== key) return;
          eraRead = response.ok ? body : null;
        } catch (error) {
          warn('Could not read the era’s plates:', error);
        }
        if (eraKey === key) { drawOverlay(); drawKey(); }
      }

      /* --- what is this ground? ---------------------------------------- */
      async function probeAt(xFraction, yFraction) {
        const card = byId('history-probe');
        if (!card || !historyId() || !request) return;
        const serial = ++probeSerial;
        probePoint = { x: xFraction, y: yFraction };
        drawOverlay();
        try {
          const response = await request(`/api/geologic-history/${encodeURIComponent(historyId())}/era/${index}`
            + `?x=${xFraction.toFixed(4)}&y=${yFraction.toFixed(4)}`);
          const body = await response.json();
          if (serial !== probeSerial) return;
          if (!response.ok || !body.probe) throw new Error(body.error || 'unreadable');
          const { title, lines, story } = probeLines(body.probe, say, temperature);
          card.innerHTML = '';
          const head = doc.createElement('strong');
          head.textContent = title;
          card.appendChild(head);
          for (const line of lines) {
            const paragraph = doc.createElement('p');
            paragraph.textContent = line;
            card.appendChild(paragraph);
          }
          if (story.length) {
            const heading = doc.createElement('p');
            heading.className = 'history-probe-story-head';
            heading.textContent = say('The story of this ground, oldest first:');
            const list = doc.createElement('ol');
            list.className = 'history-probe-story';
            for (const line of story) {
              const item = doc.createElement('li');
              item.textContent = line;
              list.appendChild(item);
            }
            card.append(heading, list);
          }
          card.hidden = false;
        } catch (error) {
          if (serial !== probeSerial) return;
          card.textContent = say('That ground could not be read from the saved era.');
          card.hidden = false;
        }
      }
      /* The probe moved to (x, y) at once, the ground there read one
         place at a time: a drag shows the ground under the pointer
         without a queue of requests. */
      async function followProbe(x, y) {
        probePoint = { x, y };
        drawOverlay();
        if (probing) { probeNext = { x, y }; return; }
        probing = true;
        try {
          await probeAt(x, y);
        } finally {
          probing = false;
        }
        const next = probeNext;
        probeNext = null;
        if (next) followProbe(next.x, next.y);
      }

      /* Where on the era's map (0..1 across and down, under the banner) a
         pointer event falls, or null outside it. */
      function framePoint(event) {
        const image = frame();
        if (!image?.getBoundingClientRect || !image.naturalWidth) return null;
        // The picture is contained in its box: find it inside the letterbox.
        const box = image.getBoundingClientRect();
        const scale = Math.min(box.width / image.naturalWidth, box.height / image.naturalHeight);
        const shownWidth = image.naturalWidth * scale;
        const shownHeight = image.naturalHeight * scale;
        const left = box.left + (box.width - shownWidth) / 2;
        const top = box.top + (box.height - shownHeight) / 2;
        const x = (event.clientX - left) / shownWidth;
        const y = ((event.clientY - top) / scale - FRAME_BANNER) / (image.naturalHeight - FRAME_BANNER);
        if (!(x >= 0 && x <= 1 && y >= 0 && y <= 1)) return null;
        return { x, y };
      }

      function drawFollowCaption() {
        const button = byId('history-follow-continent');
        const line = byId('history-follow-caption');
        if (button) {
          const label = followData ? 'Stop following' : followChoice ? 'Cancel selection' : 'Follow a continent';
          if (button.dataset) button.dataset.i18n = label;
          button.textContent = say(label);
          button.setAttribute?.('aria-pressed', String(Boolean(followChoice || followData)));
        }
        if (!line) return;
        const names = followData?.eras[index]?.names?.join(', ');
        const caption = followNotice || (names ? say('Following {names}', { names })
          : followData ? say('No matching land in this era.') : '');
        if (line.textContent !== caption) line.textContent = caption;
        line.hidden = !caption;
      }

      function resetFollowing() {
        followRevision += 1;
        followData = null;
        followChoice = false;
        followNotice = '';
        drawFollowCaption();
      }

      function toggleFollowing() {
        if (followChoice || followData) {
          resetFollowing();
          drawOverlay();
          drawKey();
          return;
        }
        followChoice = true;
        probePressHandled = false;
        followNotice = say('Choose land on the map, or move with the arrow keys and press Enter.');
        drawFollowCaption();
        frame()?.focus?.();
      }

      async function chooseFollow(point) {
        const id = historyId();
        if (!id || !request) return;
        const serial = ++followRevision;
        const divider = byId('history-compare-split');
        const fromOtherEra = divider && !divider.hidden && point.x < Number(divider.value || 50) / 100;
        const at = fromOtherEra ? compareIndex() : index;
        followNotice = say('Tracing the land through the saved eras…');
        drawFollowCaption();
        try {
          const query = new URLSearchParams({ x: String(point.x), y: String(point.y) });
          const response = await request(`/api/geologic-history/${encodeURIComponent(id)}/era/${at}/lineage?${query}`);
          const body = await response.json();
          if (followRevision !== serial) return;
          if (!response.ok) {
            const detail = globalThis.AtlasInterfaceLanguage?.say(body.i18n?.error, body.error) ?? body.error;
            throw new Error(detail || say('The land could not be followed.'));
          }
          // Sea: nothing to follow, and the reader still chooses.
          if (body.note && !body.eras?.some(Boolean)) {
            followNotice = globalThis.AtlasInterfaceLanguage?.say(body.i18n?.note, body.note) ?? body.note;
            drawFollowCaption();
            return;
          }
          followData = body;
          followChoice = false;
          followNotice = '';
          probeSerial += 1;
          probeNext = null;
          probePoint = null;
          const card = byId('history-probe');
          if (card) card.hidden = true;
          drawOverlay();
          drawKey();
        } catch (error) {
          if (followRevision !== serial) return;
          followNotice = error.message || say('The land could not be followed.');
        }
        drawFollowCaption();
      }

      function onFrameClick(event) {
        if (followChoice) {
          const at = framePoint(event);
          if (at) chooseFollow(at);
          return;
        }
        if (probePressHandled) { probePressHandled = false; return; }
        const at = framePoint(event);
        if (at) probeAt(at.x, at.y);
      }

      /* Pressed and dragged: the probe follows the pointer. */
      function onFramePointerDown(event) {
        if (event.button !== 0 || followChoice) return;
        const at = framePoint(event);
        if (!at) return;
        probePressed = true;
        probePressHandled = true;
        event.target.setPointerCapture?.(event.pointerId);
        event.preventDefault?.();
        followProbe(at.x, at.y);
      }

      function onFramePointerMove(event) {
        if (!probePressed) return;
        const at = framePoint(event);
        if (at) followProbe(at.x, at.y);
      }

      function onFramePointerUp() {
        probePressed = false;
      }

      /* The arrow keys move the probe 2% of the map (Shift 10%) from where
         it stands, or from the middle; Enter or Space reads it there. */
      function onFrameKey(event) {
        const steps = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
        const from = probePoint || { x: 0.5, y: 0.5 };
        if (event.key === 'Escape' && followChoice) {
          event.preventDefault();
          toggleFollowing();
          byId('history-follow-continent')?.focus();
          return;
        }
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          if (followChoice) chooseFollow(from);
          else followProbe(from.x, from.y);
          return;
        }
        const step = steps[event.key];
        if (!step) return;
        event.preventDefault();
        const share = event.shiftKey ? 0.1 : 0.02;
        const x = Math.min(1, Math.max(0, from.x + step[0] * share));
        const y = Math.min(1, Math.max(0, from.y + step[1] * share));
        if (followChoice) {
          probePoint = { x, y };
          drawOverlay();
        } else followProbe(x, y);
      }

      /* --- compare with another era ------------------------------------ */
      function compareIndex() {
        const choice = byId('history-compare')?.value || 'off';
        const snapshots = history?.snapshots || [];
        if (choice === 'off' || snapshots.length < 2) return -1;
        if (choice === 'first') return 0;
        if (choice === 'last') return snapshots.length - 1;
        if (choice === 'previous') return Math.max(0, index - 1);
        const kept = Number(history.selected_foundation?.selected_age_myr);
        if (!Number.isFinite(kept)) return -1;
        return snapshots.reduce((best, row, at) => Math.abs(Number(row.age_myr) - kept)
          < Math.abs(Number(snapshots[best].age_myr) - kept) ? at : best, 0);
      }
      function drawCompare() {
        const image = byId('history-frame-compare');
        const split = byId('history-compare-split');
        const note = byId('history-compare-note');
        const other = compareIndex();
        const on = other >= 0 && other !== index;
        if (split) split.hidden = !on;
        if (!image) return;
        image.hidden = !on;
        if (note) {
          const row = on ? history.snapshots[other] : null;
          note.textContent = row ? say('Left of the divider: {age} million years', { age: Math.round(Number(row.age_myr)) }) : '';
        }
        if (!on) return;
        const url = frameUrl(history.snapshots[other], other);
        if (image.getAttribute?.('src') !== url) image.src = url;
        const at = Number(split?.value || 50);
        image.style?.setProperty?.('--history-compare-split', `${100 - at}%`);
      }

      /* The frame said in words: which drawing, of which era. */
      const VIEW_NAMES = { climate: 'Climate', 'rock-age': 'Rock age', elevation: 'Height',
        plates: 'Plates|tectonic', 'shaped-by': 'Last shaped by', fossils: 'Fossils', ores: 'Ore belts' };
      function describeFrame() {
        const image = frame();
        const snapshot = history?.snapshots?.[index];
        if (!image || !snapshot) return;
        image.alt = say('{view} of the world {age} million years ago, era {era} of {count}', {
          view: say(VIEW_NAMES[view]), age: Math.round(Number(snapshot.age_myr)),
          era: index + 1, count: history.snapshots.length });
      }

      function setView(next) {
        view = VIEWS.includes(next) ? next : 'climate';
        // One radio of the group is in the tab order: the one chosen.
        doc.querySelectorAll?.('[data-history-view]').forEach(button => {
          button.setAttribute('aria-checked', String(button.dataset.historyView === view));
          button.tabIndex = button.dataset.historyView === view ? 0 : -1;
        });
        const snapshot = history?.snapshots?.[index];
        const image = frame();
        if (image && snapshot) image.src = frameUrl(snapshot);
        describeFrame();
        drawKey();
        drawCompare();
      }

      /* The view switch is a radio group: the arrow keys choose the next
         or previous drawing, as in any radio group. */
      function onViewKey(event) {
        const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
        if (!step) return;
        event.preventDefault();
        const next = VIEWS[(VIEWS.indexOf(view) + step + VIEWS.length) % VIEWS.length];
        setView(next);
        doc.querySelector?.(`[data-history-view="${next}"]`)?.focus?.();
      }

      /* Called on every era the history viewer shows. */
      function render(nextHistory, nextIndex) {
        const changed = nextHistory !== history;
        if (nextHistory?.id !== history?.id) resetFollowing();
        history = nextHistory;
        index = Number(nextIndex) || 0;
        if (changed) {
          probePoint = null;
          probeSerial += 1;
          const card = byId('history-probe');
          if (card) { card.hidden = true; card.textContent = ''; }
          drawCycle();
        } else {
          moveCursor();
        }
        // The caller points the frame at frameUrl(); the rest is drawn here.
        describeFrame();
        drawKey();
        drawCompare();
        drawOverlay();
        drawFollowCaption();
        if (wantsEra()) readEra();
        // A probe answers for the era it was asked in; a new era asks again.
        if (probePoint && !changed) probeAt(probePoint.x, probePoint.y);
      }

      function init() {
        doc.querySelectorAll?.('[data-history-view]').forEach(button => {
          listen(button, 'click', () => setView(button.dataset.historyView));
          listen(button, 'keydown', onViewKey);
          button.tabIndex = button.dataset.historyView === view ? 0 : -1;
        });
        for (const id of ['history-show-motions', 'history-show-names']) {
          listen(byId(id), 'change', () => {
            drawKey();
            drawOverlay();
            if (wantsEra()) readEra();
          });
        }
        const compare = () => { drawCompare(); drawOverlay(); };
        listen(byId('history-compare'), 'change', compare);
        listen(byId('history-compare-split'), 'input', compare);
        const follow = byId('history-follow-continent');
        if (follow) {
          listen(follow, 'click', toggleFollowing);
          listen(win, 'atlas:interface-language-changed', () => { drawFollowCaption(); drawKey(); });
        }
        listen(frame(), 'click', onFrameClick);
        listen(byId('history-frame-overlay'), 'click', onFrameClick);
        for (const target of [frame(), byId('history-frame-overlay')]) {
          listen(target, 'pointerdown', onFramePointerDown);
          listen(target, 'pointermove', onFramePointerMove);
          listen(target, 'pointerup', onFramePointerUp);
          listen(target, 'pointercancel', onFramePointerUp);
        }
        listen(frame(), 'keydown', onFrameKey);
        listen(frame(), 'dragstart', event => event.preventDefault());
        listen(frame(), 'load', drawOverlay);
        listen(byId('history-cycle-chart'), 'click', event => {
          const chart = byId('history-cycle-chart');
          const count = history?.snapshots?.length || 0;
          if (!chart?.getBoundingClientRect || count < 2) return;
          const box = chart.getBoundingClientRect();
          const fraction = Math.min(1, Math.max(0, (event.clientX - box.left) / Math.max(box.width, 1)));
          seek(Math.round(fraction * (count - 1)));
        });
      }

      function dispose() {
        for (const [target, type, handler] of owned.splice(0)) {
          target.removeEventListener?.(type, handler);
        }
        probeSerial += 1;
      }

      return { init, render, dispose, frameUrl: snapshot => frameUrl(snapshot), setView };
    }

    return { create, cycleStages, cycleStory, probeLines };
  }));
