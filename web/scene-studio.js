/* Standalone scene library using the same document and artwork editor. */
let renderStudioDomain;
(async function () {
  'use strict';
  const node = id => document.getElementById(id);
  /* Every message here is said in the reader's language (messages.tsv);
     one the catalogue does not hold, such as a server's own error, reads as
     it came. The last message is said again when the language changes. */
  const t = (key, values = {}) => window.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const spoken = new Map();
  const speak = (id, key, values) => { spoken.set(id, [key, values]); node(id).textContent = key ? t(key, values) : ''; };
  addEventListener('atlas:interface-language-changed', () => { for (const [id, [key, values]] of spoken) node(id).textContent = key ? t(key, values) : ''; });
  const status = (message, values) => speak('scene-status', message, values);
  // A control that starts a wait says so until it ends (interaction-state.js).
  const trackWork = (task, options) => window.AtlasHelpers.trackWork(task, options);
  const state = {activeWorldId: null, mapCatalog: []};
  const token = document.querySelector('meta[name="atlas-session-token"]').content;
  const localLayers = new Set(['scene', 'objects', 'lighting', 'scene_grid', 'captions']);
  const scope = new URLSearchParams(location.search);
  node('scene-library-tabletop').dataset.tabletopWorld = scope.get('world_id') || '';
  // Make's "Set up a blank scene" arrives at the new scene, ready to name.
  const focusBlankSetup = () => {
    node('scene-blank-setup').scrollIntoView({block: 'center'});
    node('scene-name').focus({preventScroll: true});
    node('scene-name').select();
    status('Name your scene, choose a canvas, then choose Create scene.');
  };

  /* --- the two ways in, drawn ----------------------------------------------
     The Settlement and "Bring your map" cards are pictures as the canvases
     above them are (renderCanvasTemplates): drawn here on the page's own
     paper and inks (design-system.css --page-*), so they follow the theme
     and stay sharp at any card size. Each viewBox is filled edge to edge
     and kept whole round its middle, since the card crops it to a band on a
     phone and to a near-square beside the words on a desk. Seeded, so the
     same town and the same cave are drawn every visit. */
  function seededRandom(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let x = Math.imul(a ^ (a >>> 15), 1 | a);
      x = (x + Math.imul(x ^ (x >>> 7), 61 | x)) ^ x;
      return ((x ^ (x >>> 14)) >>> 0) / 4294967296;
    };
  }
  const fixed = value => value.toFixed(1);
  // A line through the points as smooth curves (Catmull-Rom as cubics).
  function smoothPath(points, closed = false) {
    const at = index => points[closed ? (index + points.length) % points.length
      : Math.max(0, Math.min(points.length - 1, index))];
    const last = closed ? points.length : points.length - 1;
    let path = `M${fixed(points[0][0])} ${fixed(points[0][1])}`;
    for (let index = 0; index < last; index += 1) {
      const [p0, p1, p2, p3] = [at(index - 1), at(index), at(index + 1), at(index + 2)];
      path += `C${fixed(p1[0] + (p2[0] - p0[0]) / 6)} ${fixed(p1[1] + (p2[1] - p0[1]) / 6)} `
        + `${fixed(p2[0] - (p3[0] - p1[0]) / 6)} ${fixed(p2[1] - (p3[1] - p1[1]) / 6)} ${fixed(p2[0])} ${fixed(p2[1])}`;
    }
    return closed ? `${path}Z` : path;
  }
  function distanceToLine(point, line) {
    let best = Infinity;
    for (let index = 1; index < line.length; index += 1) {
      const [ax, ay] = line[index - 1], [bx, by] = line[index];
      const dx = bx - ax, dy = by - ay;
      const along = Math.max(0, Math.min(1, ((point[0] - ax) * dx + (point[1] - ay) * dy) / (dx * dx + dy * dy || 1)));
      best = Math.min(best, Math.hypot(point[0] - ax - along * dx, point[1] - ay - along * dy));
    }
    return best;
  }
  function blob(random, x, y, radius, points = 14) {
    const ring = [];
    for (let index = 0; index < points; index += 1) {
      const angle = index / points * Math.PI * 2;
      const reach = radius * (0.8 + random() * 0.3);
      ring.push([x + Math.cos(angle) * reach, y + Math.sin(angle) * reach * 0.86]);
    }
    return smoothPath(ring, true);
  }

  /* A walled market town on its river, as the city builder plans one: the
     roads in from the country meet at the market, the houses face the
     streets inside the wall and string out along the roads beyond it, and
     the fields and woods run to the frame. */
  function settlementPicture() {
    const random = seededRandom(1409);
    const centre = [160, 90];
    const river = [[-12, 154], [44, 141], [100, 152], [158, 163], [214, 150], [270, 160], [332, 148]];
    const roads = [
      [centre, [150, 40], [146, -12]],
      [centre, [232, 62], [334, 30]],
      [centre, [96, 82], [-12, 72]],
      [centre, [168, 138], [176, 212]],
      [centre, [238, 104], [334, 118]],
    ];
    // The wall: a ring of towers round the old town, a little uneven.
    const towers = [];
    for (let index = 0; index < 11; index += 1) {
      const angle = index / 11 * Math.PI * 2 + 0.2;
      const reach = 0.92 + random() * 0.14;
      towers.push([centre[0] + Math.cos(angle) * 72 * reach, centre[1] + Math.sin(angle) * 48 * reach]);
    }
    // How far out the wall is at a bearing, in the ellipse's own measure.
    const inside = point => {
      const dx = (point[0] - centre[0]) / 72, dy = (point[1] - centre[1]) / 48;
      return Math.hypot(dx, dy);
    };
    const nearRoad = (point, room) => roads.some(road => distanceToLine(point, road) < room);
    const nearRiver = (point, room) => distanceToLine(point, river) < room;
    const parts = [];
    // Fields in a patchwork, each ploughed one way; a wood here and there.
    for (let y = -6; y < 206; y += 24) {
      for (let x = -8; x < 328; x += 32) {
        const middle = [x + 16, y + 12];
        if (inside(middle) < 1.35 || nearRiver(middle, 14) || nearRoad(middle, 7)) continue;
        if (random() < 0.22) {
          for (let tree = 0; tree < 7; tree += 1) {
            parts.push(`<circle class="scene-art-tree" cx="${fixed(x + 4 + random() * 24)}" cy="${fixed(y + 3 + random() * 18)}" r="${fixed(2.4 + random() * 1.8)}"/>`);
          }
          continue;
        }
        const furrows = [];
        const across = random() < 0.5;
        for (let step = 4; step < (across ? 28 : 20); step += 3) {
          furrows.push(across ? `M${x + 2 + step} ${y + 2}v18` : `M${x + 2} ${y + 2 + step}h28`);
        }
        parts.push(`<rect class="scene-art-field" x="${x + 2}" y="${y + 2}" width="28" height="20" rx="1"/>`
          + `<path class="scene-art-furrow" d="${furrows.join('')}"/>`);
      }
    }
    parts.push(`<path class="scene-art-bank" d="${smoothPath(river)}"/><path class="scene-art-river" d="${smoothPath(river)}"/>`);
    for (const road of roads) {
      const path = smoothPath(road);
      parts.push(`<path class="scene-art-road-edge" d="${path}"/><path class="scene-art-road" d="${path}"/>`);
    }
    // Houses: in rings inside the wall, facing the streets, and along the
    // roads outside it, fewer the further out.
    const houses = [];
    const house = (point, angle, width, depth) => houses.push(
      `<rect class="scene-art-house" x="${fixed(-width / 2)}" y="${fixed(-depth / 2)}" width="${fixed(width)}" height="${fixed(depth)}" `
      + `transform="translate(${fixed(point[0])} ${fixed(point[1])}) rotate(${fixed(angle * 180 / Math.PI)})"/>`);
    // Two rows back to back between each pair of ring lanes (at 0.5 and
    // 0.78 of the way to the wall), so the old town reads as blocks.
    for (const ring of [0.25, 0.36, 0.6, 0.7, 0.86]) {
      const count = Math.round(ring * 50);
      for (let index = 0; index < count; index += 1) {
        const angle = (index + random() * 0.35) / count * Math.PI * 2;
        const reach = ring + (random() - 0.5) * 0.025;
        const point = [centre[0] + Math.cos(angle) * 72 * reach, centre[1] + Math.sin(angle) * 48 * reach];
        if (nearRoad(point, 5) || nearRiver(point, 13) || random() < 0.1) continue;
        const width = random() < 0.12 ? 10 + random() * 3 : 5.5 + random() * 3;
        house(point, angle + Math.PI / 2, width, 4.5 + random() * 2);
      }
    }
    for (const road of roads) {
      const [, bend, end] = road;
      for (let share = 0.3; share < 1; share += 0.045) {
        const point = share < 0.5
          ? [centre[0] + (bend[0] - centre[0]) * share * 2, centre[1] + (bend[1] - centre[1]) * share * 2]
          : [bend[0] + (end[0] - bend[0]) * (share - 0.5) * 2, bend[1] + (end[1] - bend[1]) * (share - 0.5) * 2];
        const ahead = share < 0.5 ? bend : end, behind = share < 0.5 ? centre : bend;
        const angle = Math.atan2(ahead[1] - behind[1], ahead[0] - behind[0]);
        const far = inside(point);
        if (far < 0.95 || random() < (far - 1) * 0.55) continue;
        for (const side of [-1, 1]) {
          const at = [point[0] + Math.cos(angle + Math.PI / 2) * 6.5 * side, point[1] + Math.sin(angle + Math.PI / 2) * 6.5 * side];
          if (!nearRiver(at, 12) && random() > 0.2) house(at, angle, 6 + random() * 3, 4.5 + random() * 2);
        }
      }
    }
    parts.push(houses.join(''));
    parts.push(`<path class="scene-art-wall" d="${smoothPath(towers, true)}"/>`);
    parts.push(towers.map(([x, y]) => `<circle class="scene-art-tower" cx="${fixed(x)}" cy="${fixed(y)}" r="3"/>`).join(''));
    // The market, open, with its hall on the square.
    parts.push(`<circle class="scene-art-square" cx="${centre[0]}" cy="${centre[1]}" r="10"/>`
      + `<rect class="scene-art-hall" x="${centre[0] - 5}" y="${centre[1] - 3}" width="10" height="6" rx=".6"/>`);
    return `<rect class="scene-art-ground" width="320" height="200"/>${parts.join('')}`;
  }

  /* A hand-drawn cave on its sheet of squares, 196 by 136 (``maskId``
     names the mask that keeps its grid on the floor). */
  function caveDrawing(maskId) {
    const random = seededRandom(2207);
    const chambers = [[52, 46, 24], [104, 70, 30], [156, 44, 20], [150, 100, 19], [60, 100, 17]];
    const passages = [[0, 1], [1, 2], [1, 3], [1, 4], [2, 3]];
    const halls = chambers.map(([x, y, radius]) => blob(random, x, y, radius));
    const tunnels = passages.map(([from, to]) => {
      const [ax, ay] = chambers[from], [bx, by] = chambers[to];
      const bend = [(ax + bx) / 2 + (random() - 0.5) * 14, (ay + by) / 2 + (random() - 0.5) * 14];
      return smoothPath([[ax, ay], bend, [bx, by]]);
    });
    // The rock's hatching, short strokes out from every wall.
    const hatches = [];
    for (const [x, y, radius] of chambers) {
      for (let index = 0; index < 30; index += 1) {
        const angle = random() * Math.PI * 2;
        const from = radius * (0.95 + random() * 0.1), to = from + 4 + random() * 5;
        const lean = (random() - 0.5) * 0.5;
        hatches.push(`M${fixed(x + Math.cos(angle) * from)} ${fixed(y + Math.sin(angle) * from * 0.86)}`
          + `L${fixed(x + Math.cos(angle + lean) * to)} ${fixed(y + Math.sin(angle + lean) * to * 0.86)}`);
      }
    }
    const floor = halls.map(path => `<path d="${path}"/>`).join('')
      + tunnels.map(path => `<path class="is-tunnel" d="${path}"/>`).join('');
    const squares = [];
    for (let step = 8; step < 196; step += 8) squares.push(`M${step} 0v136`);
    for (let step = 8; step < 136; step += 8) squares.push(`M0 ${step}h196`);
    const pillars = [[94, 62], [114, 62], [94, 80], [114, 80]]
      .map(([x, y]) => `<circle class="scene-art-pillar" cx="${x}" cy="${y}" r="2.4"/>`).join('');
    const stairs = [0, 1, 2, 3, 4].map(step => `M${146 + step * 3} 94v12`).join('');
    return `<rect class="scene-art-sheet" width="196" height="136" rx="1.5"/>`
      + `<path class="scene-art-hatch" d="${hatches.join('')}"/>`
      + `<g class="scene-art-cave-wall">${floor}</g><g class="scene-art-cave-floor">${floor}</g>`
      + `<path class="scene-art-cave-grid" d="${squares.join('')}" mask="url(#${maskId})"/>`
      + `<mask id="${maskId}" maskUnits="userSpaceOnUse" x="0" y="0" width="196" height="136"><g fill="#fff" stroke="#fff">${floor}</g></mask>`
      + `<ellipse class="scene-art-pool" cx="52" cy="48" rx="10" ry="6.5"/>`
      + pillars + `<path class="scene-art-stairs" d="${stairs}"/>`;
  }

  /* A map of the author's own, laid on the scene's grid: a hand-drawn
     cave on its sheet, turned a little as a scan comes, the frame that
     fits it and the grid it is fitted to over it, with a saved scene's
     sheet under it. */
  function importPicture() {
    const cave = `<g transform="translate(62 32) rotate(-3 98 68)">${caveDrawing('scene-art-floor')}</g>`;
    // The scene grid the map is fitted to, and the frame that fits it.
    const grid = [];
    for (let x = 58; x <= 262; x += 12) grid.push(`M${x} 22V178`);
    for (let y = 22; y <= 178; y += 12) grid.push(`M58 ${y}H262`);
    const handles = [[58, 22], [262, 22], [58, 178], [262, 178]]
      .map(([x, y]) => `<rect class="scene-art-handle" x="${x - 3.5}" y="${y - 3.5}" width="7" height="7" rx="1"/>`).join('');
    return `<rect class="scene-art-desk" width="320" height="200"/>`
      + `<rect class="scene-art-sheet is-under" x="74" y="26" width="196" height="136" rx="1.5" transform="rotate(5 172 94)"/>`
      + cave
      + `<path class="scene-art-fit-grid" d="${grid.join('')}"/>`
      + `<rect class="scene-art-fit" x="58" y="22" width="204" height="156"/>${handles}`;
  }

  /* The Caves starter: a cave on its squares, filling the picture. */
  function cavesPicture() {
    return `<rect class="scene-art-desk" width="320" height="200"/>`
      + `<g transform="translate(0 -11) scale(1.633)">${caveDrawing('scene-art-floor-caves')}</g>`;
  }

  function drawStarterPictures() {
    const drawings = {settlement: settlementPicture, import: importPicture, caves: cavesPicture};
    for (const picture of document.querySelectorAll('[data-starter-picture]')) {
      picture.innerHTML = drawings[picture.dataset.starterPicture]?.() || '';
    }
  }
  drawStarterPictures();
  const importPopup = node('scene-import-popup');
  node('scene-import-open').addEventListener('click', () => importPopup.showModal());
  node('scene-import-close').addEventListener('click', () => importPopup.close());
  importPopup.addEventListener('keydown', event => {
    if (event.key !== 'Tab') return;
    const controls = [...importPopup.querySelectorAll('.btn')];
    const first = controls[0], last = controls[controls.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault(); last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault(); first.focus();
    }
  });
  importPopup.addEventListener('click', event => {
    if (event.target !== importPopup) return;
    const bounds = importPopup.getBoundingClientRect();
    if (event.clientX < bounds.left || event.clientX > bounds.right
        || event.clientY < bounds.top || event.clientY > bounds.bottom) importPopup.close();
  });
  for (const id of ['scene-import', 'scene-tree-import', 'scene-atlas-import']) {
    node(id).addEventListener('change', event => {
      if (event.target.files.length && importPopup.open) importPopup.close();
    });
  }
  let hotspots, fog, sceneViews, atlasOriginal = null;
  let linkEpoch = 0, linkRevision = 0, linkDirty = false, linkReady = false;
  let linkSaving = null;
  const linkStatus = text => { node('scene-link-status').textContent = text; };
  function choices(id, rows, selected = '', savedName = '') {
    const select = node(id); select.replaceChildren(new Option(t('None'), ''));
    for (const row of rows) select.append(new Option(row.name, row.id));
    if (selected && !rows.some(row => row.id === selected)) select.append(new Option(t('Unavailable: {name}', {name: savedName || selected}), selected));
    select.value = selected;
  }
  async function linkTargets(world, selection = {}, epoch = linkEpoch) {
    linkReady = false; node('scene-link-fields').disabled = true;
    node('scene-link-refresh').disabled = true; node('scene-region-create').hidden = true;
    speak('scene-region-help', world ? 'Reading saved working maps…' : 'Choose a world to see its saved working maps.');
    try {
      const data = world ? await json(`/api/scenes/targets?world_id=${encodeURIComponent(world)}`) : {regions: [], features: [], articles: []};
      if (epoch !== linkEpoch) return;
      choices('scene-link-region', data.regions, selection.region_id, selection.region_name);
      choices('scene-link-feature', data.features, selection.feature_id, selection.feature_name);
      choices('scene-link-article', data.articles || [], selection.article_id, selection.article_name);
      node('scene-link-region').disabled = !data.regions.length && !selection.region_id;
      node('scene-link-feature').disabled = !data.features.length && !selection.feature_id;
      node('scene-link-article').disabled = !(data.articles || []).length && !selection.article_id;
      if (!world) speak('scene-region-help', 'Choose a world to see its saved working maps.');
      else if (data.regions.length === 1) speak('scene-region-help', '1 saved working map available. Refresh choices after creating one in another tab.');
      else if (data.regions.length) speak('scene-region-help', '{count} {count|one:saved working map|other:saved working maps} available. Refresh choices after creating one in another tab.', {count: data.regions.length});
      else speak('scene-region-help', 'No saved working maps in this world. Use Area preview on the World map, choose a place, then select Open as working map.');
      const create = node('scene-region-create'); create.hidden = !world;
      if (world) create.href = '/?' + new URLSearchParams({scene_world: world, scene_create_region: '1'});
      linkReady = true;
    } catch (error) {
      if (epoch !== linkEpoch) return;
      choices('scene-link-region', [], selection.region_id, selection.region_name);
      choices('scene-link-feature', [], selection.feature_id, selection.feature_name);
      choices('scene-link-article', [], selection.article_id, selection.article_name);
      linkStatus(t('{error}. Choose another world or None to unlink.', {error: error.message}));
      speak('scene-region-help', 'Working maps could not be read. Refresh choices to retry.');
      node('scene-link-region').disabled = node('scene-link-feature').disabled = node('scene-link-article').disabled = false;
      // Keep the world selector usable even when this target was removed.
    } finally { if (epoch === linkEpoch) { node('scene-link-fields').disabled = false; node('scene-link-refresh').disabled = false; } }
  }
  function showLink(data) {
    linkRevision = data.revision; linkStatus(data.message);
    const source = node('scene-link-source'); source.hidden = !data.source_link;
    source.textContent = data.source_link ? t('Original context: {path}', {path: [data.source_link.world_name,
      data.source_link.region_name, data.source_link.feature_name, data.source_link.article_name].filter(Boolean).join(' → ')}) : '';
    const open = node('scene-link-open'); open.hidden = data.status !== 'linked';
    if (data.status === 'linked') {
      const params = new URLSearchParams({scene_world: data.link.world_id,
        scene_feature: data.link.feature_id, scene_region: data.link.region_id,
        scene_article: data.link.article_id || ''});
      open.href = '/?' + params;
    }
  }
  async function loadLink() {
    const identifier = state.activeWorldId, epoch = ++linkEpoch;
    linkReady = false; node('scene-link-fields').disabled = true; node('scene-link-open').hidden = true;
    node('scene-link-refresh').disabled = true; node('scene-region-create').hidden = true;
    linkStatus(t('Opening saved link…')); node('scene-link-source').hidden = true;
    try {
      const [saved, available] = await Promise.all([
        json(`/api/scenes/${identifier}/link`), json('/api/scenes/targets')]);
      if (epoch !== linkEpoch) return;
      linkDirty = false; showLink(saved);
      const selection = saved.link || (!saved.source_link && scope.get('world_id') ? {
        world_id: scope.get('world_id'), region_id: scope.get('region_id') || '', feature_id: scope.get('feature_id') || '',
        article_id: scope.get('article_id') || ''} : {});
      choices('scene-link-world', available.worlds, selection.world_id, selection.world_name);
      await linkTargets(selection.world_id, selection, epoch);
      if (epoch === linkEpoch && !saved.link && selection.world_id && linkReady) {
        linkDirty = true; linkStatus(t('Link choices follow this world. Save link or leave the scene to attach it.'));
      }
    } catch (error) { if (epoch === linkEpoch) linkStatus(t('{error}. Reload saved link to retry.', {error: error.message})); }
  }
  globalThis.CartoVoxClose?.watch('scene-link', () =>
    (linkDirty || linkSaving) && 'World link in Scene Studio', saveLink);
  async function saveLink() {
    if (linkSaving) return linkSaving;
    if (!linkDirty) return true;
    if (!linkReady) { linkStatus(t('Choose an available world or None, then save the link.')); return false; }
    const identifier = state.activeWorldId, epoch = linkEpoch;
    const command = {revision: linkRevision, world_id: node('scene-link-world').value,
      region_id: node('scene-link-region').value, feature_id: node('scene-link-feature').value,
      article_id: node('scene-link-article').value};
    node('scene-link-fields').disabled = true;
    linkSaving = (async () => {
      try {
        const saved = await trackWork(() => json(`/api/scenes/${identifier}/link`, command),
          {control: node('scene-link-save'), working: 'Saving…'});
        if (epoch === linkEpoch) { linkDirty = false; showLink(saved); }
        return true;
      } catch (error) { if (epoch === linkEpoch) linkStatus(error.message); return false; }
      finally { if (epoch === linkEpoch) node('scene-link-fields').disabled = false; linkSaving = null; }
    })();
    return linkSaving;
  }
  let hierarchyEpoch=0, hierarchyRevision=0, hierarchyBusy=false, navigationBusy=false, hierarchyReady=false, transferBusy=false;
  function syncSceneTransferControls() {
    const disabled=transferBusy||hierarchyBusy||navigationBusy;
    // trackWork temporarily replaces the import label's children with its
    // progress display. Its restored input is synchronized again on release.
    for(const id of ['scene-tree-backup','scene-tree-import','scene-image-import','scene-vtt-import','scene-child-vtt-import','scene-atlas-import','scene-atlas-import-selected','scene-atlas-cancel','scene-import-open']) {
      const control=node(id);if(control)control.disabled=disabled;
    }
  }
  const parentStatus=text=>{node('scene-parent-status').textContent=text;};
  function hierarchyControls(disabled) {
    for(const id of ['scene-parent','scene-parent-save','scene-child-submit']) node(id).disabled=disabled||!hierarchyReady;
    node('scene-parent-refresh').disabled=disabled;
  }
  function sceneButton(scene, host) {
    const button=document.createElement('button');button.type='button';button.className='btn btn-ghost';
    button.textContent=scene.name;button.setAttribute('aria-label',t('Open scene {name}',{name:scene.name}));
    button.addEventListener('click',async()=>{
      if(navigationBusy)return;
      try{await trackWork(()=>openScene(scene),{control:button,working:t('Opening…')});}catch(error){parentStatus(error.message);}
    });host.append(button);
  }
  /* What a child takes from its parent (world/scene_inherit.py). */
  function showFollowing(data) {
    node('scene-inherit').hidden=!data.can_inherit;
    for(const part of ['place','sun','lighting'])node('scene-inherit-'+part).checked=(data.inherit||[]).includes(part);
  }
  async function saveFollowing(control) {
    if(hierarchyBusy||navigationBusy||!hierarchyReady)return;
    hierarchyBusy=true;syncSceneTransferControls();hierarchyControls(true);node('scene-inherit').disabled=true;
    const identifier=state.activeWorldId,epoch=hierarchyEpoch;
    const inherit=['place','sun','lighting'].filter(part=>node('scene-inherit-'+part).checked);
    try {
      await trackWork(async()=>{
        // Unsaved edits first, then the parent's values over them.
        if(!await renderStudioDomain.flush())throw Error(t('Save the current map before following the parent scene.'));
        const data=await json(`/api/scenes/${identifier}/hierarchy`,{revision:hierarchyRevision,inherit});
        if(epoch!==hierarchyEpoch)return;
        showHierarchy(data);
        await renderStudioDomain.open();isometric?.refresh();
        await loadLink();
        node('scene-inherit-status').textContent=inherit.length?t('Following the parent scene’s {parts}.',{parts:inherit.map(part=>({place:t('world and place'),sun:t('time of day'),lighting:t('lighting')})[part]).join(', ')}):t('This scene keeps its own world, time and lighting.');
      // A spinner beside the tickbox, which stays where it is.
      },{control,working:''});
    } catch(error){if(epoch===hierarchyEpoch){node('scene-inherit-status').textContent=error.message;await loadHierarchy();}}
    finally{hierarchyBusy=false;syncSceneTransferControls();node('scene-inherit').disabled=false;if(epoch===hierarchyEpoch)hierarchyControls(false);}
  }
  function showHierarchy(data) {
    hierarchyRevision=data.revision;hierarchyReady=true;showFollowing(data);
    choices('scene-parent',data.choices,data.parent?.id,data.parent?.name);
    parentStatus(data.message);
    const source=node('scene-parent-source');source.hidden=!data.source_parent;
    source.textContent=data.source_parent?t('Original parent: {name}',{name:data.source_parent.name}):'';
    const ancestors=node('scene-ancestors');ancestors.replaceChildren();
    for(const scene of data.ancestors)sceneButton(scene,ancestors);
    const current=document.createElement('span');current.textContent=node('scene-title').textContent;current.setAttribute('aria-current','page');ancestors.append(current);
    const children=node('scene-children');children.replaceChildren();
    for(const scene of data.children)sceneButton(scene,children);
    if(!data.children.length)children.textContent=t('No child scenes yet.');
  }
  async function loadHierarchy() {
    const identifier=state.activeWorldId,epoch=++hierarchyEpoch;
    hierarchyReady=false;hierarchyControls(true);parentStatus(t('Opening scene navigation…'));
    node('scene-ancestors').replaceChildren();node('scene-children').replaceChildren();
    choices('scene-parent',[]);node('scene-parent-source').hidden=true;
    try{const data=await json(`/api/scenes/${identifier}/hierarchy`);if(epoch===hierarchyEpoch)showHierarchy(data);}
    catch(error){if(epoch===hierarchyEpoch)parentStatus(t('{error}. Refresh scene navigation to retry.',{error:error.message}));}
    finally{if(epoch===hierarchyEpoch)hierarchyControls(false);}
  }
  async function saveParent() {
    if(hierarchyBusy||transferBusy||!hierarchyReady)return;
    hierarchyBusy=true;syncSceneTransferControls();hierarchyControls(true);
    const identifier=state.activeWorldId,epoch=hierarchyEpoch;
    try {
      const data=await trackWork(async()=>{
        // A scene that follows its parent takes its new parent's world, time
        // and dark: keep unsaved edits first, and show what it took after.
        const follows=['place','sun','lighting'].some(part=>node('scene-inherit-'+part).checked);
        if(follows&&!await renderStudioDomain.flush())throw Error(t('Save the current map before moving the scene.'));
        const saved=await json(`/api/scenes/${identifier}/hierarchy`,{revision:hierarchyRevision,parent_id:node('scene-parent').value});
        if(follows&&epoch===hierarchyEpoch){await renderStudioDomain.open();isometric?.refresh();await loadLink();}
        return saved;
      },{control:node('scene-parent-save'),working:'Saving…'});
      if(epoch===hierarchyEpoch)showHierarchy(data);
    } catch(error){if(epoch===hierarchyEpoch)parentStatus(error.message);}
    finally{hierarchyBusy=false;syncSceneTransferControls();if(epoch===hierarchyEpoch)hierarchyControls(false);}
  }
  const endpoint = value => {
    const url = new URL(value, location.href);
    if (url.origin !== location.origin) throw Error(t('Scene requests must stay on this CartoVox server.'));
    return url.pathname.replace(/^\/api\/worlds\/(scene_[0-9a-f]{32})\//, '/api/scenes/$1/') + url.search;
  };
  async function request(url, options = {}) {
    const headers = new Headers(options.headers);
    if (options.method && options.method !== 'GET') headers.set('X-Atlas-Session', token);
    const result = await fetch(endpoint(url), {...options, headers});
    if (url === '/api/render-studio' && result.ok) {
      const catalog = await result.json();
      catalog.bases = [{id: 'full', label: t('Local scene'), layers: [...localLayers], note: t('A canvas in author units.')}];
      catalog.recipes = [];
      catalog.appearance_defaults.scene.space = 'local';
      catalog.appearance_defaults.scene.canvas = 'square';
      return {ok: true, json: async () => catalog};
    }
    return result;
  }
  async function json(url, body) {
    const response = await request(url, body === undefined ? {} : {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const value = await response.json();
    if (!response.ok) throw Error(value.error || t('The scene request failed'));
    return value;
  }
  function confirmation(options) {
    return new Promise(resolve => {
      const dialog = node('scene-confirm');
      dialog.querySelector('h2').textContent = options.title || t('Continue?');
      dialog.querySelector('p').textContent = options.description || '';
      dialog.querySelector('[value="confirm"]').textContent = options.confirmLabel || t('Continue');
      if (state.activeWorldId && !node('scene-editor').hidden) {
        const objects = renderStudioDomain?.payload()?.appearance?.objects;
        const name = node('scene-title').textContent;
        if (objects) dialog.querySelector('p').textContent += ' ' +
          t('{name} · Objects in scene: {count}', {name, count: objects.length});
      }
      dialog.returnValue = '';
      dialog.addEventListener('close', () => resolve(dialog.returnValue === 'confirm'), {once: true});
      dialog.showModal();
    });
  }
  function download(blob, name) { window.AtlasHelpers.saveBlob(blob, name); }
  function hideWorldControls() {
    for (const id of ['render-base', 'render-detail', 'render-scene-space', 'render-palette',
      'render-ocean-bands', 'render-contour-interval', 'render-grid-step', 'render-scale-unit',
      'render-settlement-density']) node(id)?.closest('label')?.setAttribute('hidden', '');
    node('render-scene-space').value = 'local';
    node('render-place-select')?.closest('details')?.setAttribute('hidden', '');
    document.querySelector('.render-map-detail-help')?.setAttribute('hidden', '');
    node('render-studio-badge').textContent = t('standalone scene');
    node('render-scope-title').textContent = t('One local scene per render');
    document.querySelector('.render-layer-help').textContent = t('Choose the scene layers to include in the exported composition.');
    node('render-filter').closest('details').querySelector('summary').textContent = t('Scene appearance');
    node('btn-object-background').textContent = t('Load scene background');
    node('render-recipe-status').textContent = t('Import or save a reusable local scene recipe. Save a map copy to keep another version in this project.');
    node('render-textures').hidden = true;
    node('render-textures').previousElementSibling.hidden = true;
  }
  let workspace, isometric;
  /* A scene of a city: the city document it shows, and where in it
     (world/scene_projects.py ``city``: a world's city is its linked
     place's), or a plan made with the earlier
     settlement maker, which the city builder plans again from its place
     (owner decision D1): said in one line, since its hand edits stay here. */
  function cityHref(scene) {
    const city = scene.city || null, link = scene.link || {};
    const view = city?.viewport ? { view: [...city.viewport.centre, city.viewport.mpp].join(',') } : {};
    if (link.world_id && link.feature_id) {
      return '/city-builder.html?' + new URLSearchParams({ world_id: link.world_id, place: link.feature_id, ...view });
    }
    if (city?.city_id) return '/city-builder.html?' + new URLSearchParams({ city: city.city_id, ...view });
    // A blank plan of the earlier settlement maker: planned again from its recipe.
    if (scene.settlement_source) return '/city-builder.html?' + new URLSearchParams({ scene: scene.id });
    return null;
  }
  function showCityRow(scene) {
    let row = node('scene-city-row');
    if (!row) {
      row = document.createElement('p');
      row.id = 'scene-city-row';
      row.className = 'scene-city-row';
      node('scene-city-place').after(row);
    }
    const href = (scene.city || scene.settlement_source) ? cityHref(scene) : null;
    row.replaceChildren();
    row.hidden = !href;
    if (!href) return;
    const said = (key, values) => window.AtlasInterfaceLanguage?.t?.(key, values) ?? key;
    const open = document.createElement('a');
    open.className = 'btn btn-ghost';
    open.href = href;
    open.textContent = said('Open city');
    row.append(open);
    if (scene.settlement_source && !scene.city) {
      const note = document.createElement('span');
      note.className = 'side-note';
      note.textContent = said('Made with the earlier settlement maker. Open city plans it again in the city builder from its recipe; the hand edits made to that plan are not carried over.');
      row.append(' ', note);
    }
  }
  async function openScene(scene) {
    if(navigationBusy || hierarchyBusy || transferBusy) throw Error(t('Wait for the current scene operation to finish.'));
    navigationBusy=true;syncSceneTransferControls();
    // Until the whole scene is read, a quick start waits (scene-workspace.js):
    // laid sooner, the scene being read replaced it.
    node('scene-editor').dataset.opening = 'true';
    try {
      if (renderStudioDomain && !await renderStudioDomain.flush()) throw Error(t('Save the current scene before switching.'));
      state.activeWorldId = scene.id;
      node('scene-title').textContent = scene.name;
      showCityRow(scene);
      node('scene-atlas-source').hidden = !scene.atlas_vtt_source;
      node('scene-atlas-notes').replaceChildren(); atlasOriginal = null;
      node('scene-library').hidden = true; node('scene-editor').hidden = false;
      node('scene-filter').hidden = true;
      node('scene-output').hidden = true;
      speak('scene-transfer-status','');
      node('render-studio').open = true;
      // Until the scene's own map is read the editor still holds the last
      // one's settings, or the catalogue's: an empty canvas, "Open a world",
      // a Wide 2:1 sheet (hands-on report). It says it is opening instead,
      // and shows nothing that does not describe this scene.
      const editor = node('scene-editor'), loading = node('scene-loading');
      editor.classList.add('is-loading'); editor.setAttribute('aria-busy', 'true');
      loading.textContent = said('Opening {name}…', {name: scene.name}); loading.hidden = false;
      try {
        // Quick start lays the objects, lights their fires and folds undo
        // in one turn. Load the floor materials before accepting that edit.
        await Promise.all([renderStudioDomain.open(), globalThis.AtlasSceneTextures?.ready()]);
        hideWorldControls(); workspace.refresh(); isometric?.refresh();
      } finally {
        editor.classList.remove('is-loading'); editor.removeAttribute('aria-busy'); loading.hidden = true;
      }
      await Promise.all([loadLink(),loadHierarchy(),hotspots.load(),fog.load(),sceneViews.load()]);
      if (scene.atlas_vtt_source) {
        const data = await json(`/api/scenes/${scene.id}/atlas-source`);
        atlasOriginal = data.source;
        node('scene-atlas-source-status').textContent = data.source.warnings.join(' ') || t('Walls, doors and lights are editable in this scene. Notes are retained below; the original collection is included in backups.');
        for (const note of data.source.notes) {
          const panel = document.createElement('details'), summary = document.createElement('summary'), text = document.createElement('pre');
          summary.textContent = note.name; text.textContent = note.text; text.style.whiteSpace = 'pre-wrap'; text.style.overflowWrap = 'anywhere';
          panel.append(summary, text); node('scene-atlas-notes').append(panel);
        }
      }
      status(said('{name} is ready to edit.', {name: scene.name}));
    } finally {navigationBusy=false;delete node('scene-editor').dataset.opening;syncSceneTransferControls();}
  }
  /* A returning author's scenes come first, newest first, each with a
     picture of its map, the world it belongs to and when it was last
     edited; the ways to start another follow, smaller. Two scenes both
     called "My scene" in the same world used to be two identical text rows
     (hands-on report, 2026-10-24). With no scenes yet, the starting points
     lead as they always have. */
  const said = (key, values) => window.AtlasInterfaceLanguage?.t?.(key, values) ?? key;
  function edited(seconds) {
    if (!Number.isFinite(seconds)) return '';
    try { return new Date(seconds * 1000).toLocaleString(globalThis.AtlasInterfaceLanguage?.locale?.(), {dateStyle: 'medium', timeStyle: 'short'}); }
    catch (_error) { return ''; }
  }
  function arrange(count) {
    const library = node('scene-library'), saved = node('scene-saved'), start = node('scene-start');
    library.classList.toggle('has-scenes', count > 0);
    if (count > 0 && saved.nextElementSibling !== start) library.insertBefore(saved, start);
    if (!count && start.nextElementSibling !== saved) library.insertBefore(start, saved);
  }
  /* Which worlds the list spans, when it is not already filtered to one. */
  function showScope(scenes) {
    const scopeNote = node('scene-library-scope');
    const names = [...new Set(scenes.map(scene => scene.link?.world_name).filter(Boolean))];
    const independent = scenes.some(scene => !scene.link);
    scopeNote.hidden = Boolean(scope.get('world_id')) || names.length + (independent ? 1 : 0) < 2;
    if (scopeNote.hidden) return;
    scopeNote.textContent = names.length === 1
      ? said('From {name} and independent scenes', {name: names[0]})
      : said('From {count} worlds: {names}', {count: names.length, names: names.join(', ')})
        + (independent ? ' · ' + said('and independent scenes') : '');
  }
  // Said again when the language arrives: the list is often read first.
  function sayFilter() {
    node('scene-filter').querySelector('span').textContent = t(scope.get('article_id') ? 'Showing scenes linked to this Compendium article.'
      : scope.get('feature_id') ? 'Showing scenes linked to this place.' : scope.get('region_id') ? 'Showing scenes linked to this working map.' : 'Showing scenes linked to this world.');
  }
  addEventListener('atlas:interface-language-changed', sayFilter);
  async function refresh() {
    const data = await json(`/api/scenes?world_id=${encodeURIComponent(scope.get('world_id') || '')}&region_id=${encodeURIComponent(scope.get('region_id') || '')}&feature_id=${encodeURIComponent(scope.get('feature_id') || '')}&article_id=${encodeURIComponent(scope.get('article_id') || '')}`);
    node('scene-filter').hidden = !scope.get('world_id');
    sayFilter();
    arrange(data.scenes.length);
    showScope(data.scenes);
    const recent = (a, b) => (b.modified_at || b.created_at || 0) - (a.modified_at || a.created_at || 0);
    for (const [key, hostId] of [['scenes', 'scene-list'], ['trash', 'scene-trash']]) {
      const host = node(hostId); host.replaceChildren();
      const count = node(key === 'scenes' ? 'scene-library-count' : 'scene-trash-count');
      count.textContent = String(data[key].length);
      count.setAttribute('aria-label', data[key].length === 1 ? t('1 scene') : t('{count} scenes', {count: data[key].length}));
      const listed = [...data[key]].sort(recent);
      const rows=new Map(listed.map(scene=>[scene.id,scene])), ordered=[], visited=new Set();
      function parentInView(scene){const parent=rows.get(scene.parent?.id);return parent&&parent.created_at===scene.parent.created_at?parent:null;}
      function visit(scene,depth){if(visited.has(scene.id))return;visited.add(scene.id);ordered.push({...scene,depth});
        for(const child of listed)if(parentInView(child)?.id===scene.id)visit(child,depth+1);}
      for(const scene of listed)if(!parentInView(scene))visit(scene,0);
      for(const scene of listed)visit(scene,0);
      for (const scene of ordered) {
        const row = document.createElement('article'); row.className = 'scene-card';
        row.dataset.depth = String(Math.min(scene.depth, 3));
        // The scene's own map, drawn small: what tells two "My scene"s apart.
        if (key === 'scenes') {
          const media = document.createElement('button'); media.type = 'button'; media.className = 'scene-card-media';
          media.tabIndex = -1; media.setAttribute('aria-hidden', 'true');
          const picture = document.createElement('img'); picture.alt = ''; picture.loading = 'lazy'; picture.decoding = 'async';
          picture.src = `/api/scenes/${scene.id}/thumbnail?${new URLSearchParams({v: String(scene.map_revision || 0)})}`;
          picture.addEventListener('error', () => { media.classList.add('is-unavailable'); picture.remove(); }, {once: true});
          media.append(picture);
          media.addEventListener('click', () => row.querySelector('.scene-card-open')?.click());
          row.append(media);
        }
        const identity = document.createElement('div'); identity.className = 'scene-card-identity'; row.append(identity);
        const name = document.createElement('h3'); name.textContent = scene.name; identity.append(name);
        const world = document.createElement('p'); world.className = 'scene-card-world';
        if (scene.link) {
          const home = document.createElement('strong'); home.textContent = scene.link.world_name || said('Linked world');
          world.append(home);
          const within = [scene.link.region_name, scene.link.feature_name].filter(Boolean);
          if (within.length) world.append(' → ' + within.join(' → '));
        } else world.textContent = said('Independent scene');
        identity.append(world);
        const when = key === 'scenes' ? edited(scene.modified_at || scene.created_at) : '';
        if (when) {
          const line = document.createElement('p'); line.className = 'scene-card-when';
          const time = document.createElement('time');
          time.dateTime = new Date((scene.modified_at || scene.created_at) * 1000).toISOString();
          time.textContent = when;
          line.append(said('Edited') + ' ', time);
          identity.append(line);
        }
        const context = document.createElement('p'); context.className = 'side-note';
        if(scene.parent)context.textContent=t(parentInView(scene)?'Inside {name}':'Inside {name} (outside this view or unavailable)',{name:scene.parent.name});
        if(scene.source_parent&&!scene.parent)context.textContent=t('Original parent: {name}',{name:scene.source_parent.name});
        if (context.textContent) identity.append(context);
        const actions = document.createElement('div'); actions.className = 'btn-row'; row.append(actions);
        // The question comes first; the button only says it is working once
        // the author has answered it.
        function button(label, working, callback, ask = null) {
          const control = document.createElement('button'); control.type = 'button'; control.className = 'btn btn-ghost'; control.textContent = t(label);
          control.addEventListener('click', async () => {
            try { if (ask && !await ask()) return; await trackWork(callback, {control, working: t(working)}); } catch (e) { status(e.message); }
          });
          actions.append(control);
          return control;
        }
        if (key === 'scenes') {
          // Open edits a scene here; Play on tabletop runs it at the table,
          // as the editor's own button and Make's routes say.
          const open = button('Open', 'Opening…', () => openScene(scene));
          open.setAttribute('aria-label', t('Open {name}', {name: scene.name}));
          open.classList.replace('btn-ghost', 'btn-secondary');
          open.classList.add('scene-card-open');
          const play = button(said('Play on tabletop'), 'Opening table…', () => CartoVoxTabletop.open({scene: scene.id, world: scene.link?.world_id || '', campaign: scope.get('campaign') || ''}));
          play.setAttribute('aria-label', said('Play on tabletop: {name}', {name: scene.name}));
          /* Removal is set apart from Open and Play, in the one removal
             style every surface shares (styles.css .btn-danger). */
          const trash = button('Move to trash', 'Moving…', async () => { await json(`/api/scenes/${scene.id}/trash`, {}); await refresh(); },
            () => confirmation({title: t('Move scene to trash?'), description: t('{name} and its documents can be restored later. Child scenes stay in the library and keep their parent reference.', {name: scene.name}), confirmLabel: t('Move to trash')}));
          trash.classList.replace('btn-ghost', 'btn-danger');
          trash.classList.add('action-apart');
        } else button(t('Restore {name}', {name: scene.name}), 'Restoring…', async () => { await json(`/api/scenes/${scene.id}/restore`, {}); await refresh(); });
        host.append(row);
      }
      if (!data[key].length) {
        const empty = document.createElement('p'); empty.className = 'scene-library-empty';
        // Said again when the language arrives (interface-language.js resay).
        empty.dataset.i18nLive = '';
        empty.textContent = key === 'scenes' ? t('No scenes yet. Create a canvas above.') : t('Scene trash is empty.');
        host.append(empty);
      }
    }
    status(data.damaged.length ? 'Some scene files could not be read. Their files were preserved.' : '');
  }
  try {
    // World Render Studio still owns the markup. Load only its generated
    // fragment here, never parse the whole application to get the editor.
    const response = await fetch('scene-editor.html');
    if (!response.ok) throw Error(t('The editor could not be loaded'));
    const source = new DOMParser().parseFromString(await response.text(), 'text/html');
    const editor = source.getElementById('render-studio');
    if (!editor) throw Error(t('The editor markup is missing'));
    node('scene-editor-host').append(document.importNode(editor, true));
    renderStudioDomain = AtlasRenderStudio.create({document, state, fetch: request, url: endpoint, sceneOnly: true,
      storage: {getItem: key => localStorage.getItem(`scene.${key}`), setItem: (key, value) => localStorage.setItem(`scene.${key}`, value)},
      URL, requestConfirmation: confirmation,
      viewOutput(entry) {
        if (!entry.viewable) return;
        node('scene-output').src = `/api/scenes/${state.activeWorldId}/render-studio/view?name=${encodeURIComponent(entry.name)}`;
        node('scene-output').hidden = false;
      }});
    renderStudioDomain.init();
    // A small handle for the scene-only workspace: time of day is one edit,
    // with its sun and ambience kept in one undo step.
    globalThis.CartoVoxSceneStudio = Object.freeze({timeOfDay: name => renderStudioDomain.timeOfDay(name),
      timeOfDayNow: () => renderStudioDomain.timeOfDayNow?.() || 'custom',
      lightFires: () => renderStudioDomain.lightFires(), payload: () => renderStudioDomain.payload(),
      history: () => renderStudioDomain.history || null});
    hotspots = AtlasSceneHotspots.create({json, sceneId: () => state.activeWorldId, openScene, preview: () => renderStudioDomain.preview(),
      openView: identifier => sceneViews.open(identifier),
      leave: async href => { if (await renderStudioDomain.flush()) CartoVoxPage.go(href); }});
    fog = AtlasSceneFog.create({json, sceneId: () => state.activeWorldId, changed: () => isometric?.fogChanged?.()});
    workspace = AtlasSceneWorkspace.init();
    // A picture of the same document, never a copy of it (scene-iso-view.js).
    isometric = globalThis.AtlasSceneIsoView?.mount({document, domain: () => renderStudioDomain,
      title: () => node('scene-title').textContent, track: trackWork,
      views: {save: (map, settings) => sceneViews?.saveSettings(map, settings)},
      documentId: () => node('map-document-select')?.value || 'composition', fog: () => fog?.shown?.() || null});
    sceneViews = AtlasSceneViews.create({json, sceneId: () => state.activeWorldId, isometric, track: trackWork,
      show: () => workspace?.closePreview()});
    const flushDocuments = renderStudioDomain.flush;
    renderStudioDomain = {...renderStudioDomain, flush: async () => hotspots.flush() && await saveLink() && await flushDocuments()};
    // Inside the window this frame is kept, not left; it is only written
    // before it shows another scene address (embedded-page.js).
    CartoVoxPage.onFlush(async () => !transferBusy && !navigationBusy && !hierarchyBusy
      && await renderStudioDomain.flush());
    node('scene-map-open').addEventListener('click', async () => {
      await trackWork(() => renderStudioDomain.preview(), {
        control: node('scene-map-open'), working: t('Drawing…'),
        notice: {title: t('Still drawing the scene map'), detail: t('A large canvas with many stamps takes a while to draw. The map is still being drawn.')}});
      const image = node('render-preview-img');
      if (!image.classList.contains('hidden')) image.scrollIntoView({block:'center'});
    });
    node('scene-parent').addEventListener('change',()=>parentStatus(t('Parent choice is not applied. Choose Save parent to move this scene.')));
    node('scene-parent-save').addEventListener('click',saveParent);
    node('scene-inherit').addEventListener('change',event=>saveFollowing(event.target.closest('label')));
    node('scene-parent-refresh').addEventListener('click',loadHierarchy);
    node('scene-child-create').addEventListener('submit',async event=>{
      event.preventDefault();if(hierarchyBusy||navigationBusy||transferBusy)return;
      hierarchyBusy=true;syncSceneTransferControls();hierarchyControls(true);
      const parent=state.activeWorldId;
      try {
        await trackWork(async()=>{
          if(!await renderStudioDomain.flush())throw Error(t('Save the current map before creating a child scene.'));
          const result=await json('/api/scenes',{name:node('scene-child-name').value,canvas:node('scene-child-canvas').value,parent_id:parent});
          node('scene-child-name').value='';hierarchyBusy=false;await openScene(result.scene);
        },{control:node('scene-child-submit'),working:'Creating…'});
      }catch(error){parentStatus(error.message);}
      finally{hierarchyBusy=false;syncSceneTransferControls();hierarchyControls(false);}
    });
    node('scene-link-world').addEventListener('change', async () => {
      linkDirty = true; linkStatus(t('Unsaved link choices. Save now or leave the scene to save.'));
      await linkTargets(node('scene-link-world').value, {}, ++linkEpoch);
    });
    for (const id of ['scene-link-region', 'scene-link-feature', 'scene-link-article']) node(id).addEventListener('change', () => {
      linkDirty = true; linkStatus(t('Unsaved link choices. Save now or leave the scene to save.'));
    });
    node('scene-link-refresh').addEventListener('click', async () => {
      if (linkSaving) await linkSaving;
      const selection = {region_id: node('scene-link-region').value, feature_id: node('scene-link-feature').value,
        article_id: node('scene-link-article').value};
      await linkTargets(node('scene-link-world').value, selection, ++linkEpoch);
    });
    node('scene-region-create').addEventListener('click', async event => {
      event.preventDefault();
      if (await renderStudioDomain.flush() && !node('scene-region-create').hidden) CartoVoxPage.go(node('scene-region-create').href);
    });
    node('scene-link-save').addEventListener('click', () => { linkDirty = true; saveLink(); });
    node('scene-open-tabletop').addEventListener('click', () => {
      CartoVoxTabletop.open({scene: state.activeWorldId, world: scope.get('world_id') || '', campaign: scope.get('campaign') || '',
        floor: Number(node('render-scene-level')?.value || 0), document: node('map-document-select')?.value || 'composition',
        beforeOpen: () => renderStudioDomain.flush()}).catch(error => status(error.message));
    });
    node('scene-link-reload').addEventListener('click', async () => {
      if (linkSaving) await linkSaving;
      if (!linkDirty || await confirmation({title: t('Reload saved link?'), description: t('Discard the open link choices and read the saved link.'), confirmLabel: t('Reload saved')})) await loadLink();
    });
    node('scene-link-open').addEventListener('click', async event => {
      event.preventDefault();
      if (await renderStudioDomain.flush() && !node('scene-link-open').hidden) CartoVoxPage.go(node('scene-link-open').href);
    });
    window.addEventListener('beforeunload', event => { if (linkDirty) { event.preventDefault(); event.returnValue = ''; } });
    /* A new scene is sized in its own units, not left at 40 columns of five
       feet: a 60 ft chamber on a 5 ft grid is twelve cells across (hands-on
       report). The grid is what every distance in the scene is read from:
       the tabletop's ruler, sight, shadows and exports. */
    const UNIT_WORDS = {ft: 'ft', m: 'm'};
    function sceneGrid() {
      const width = Number(node('scene-width').value), cell = Number(node('scene-cell').value);
      const unit = node('scene-unit').value, word = UNIT_WORDS[unit] || unit;
      if (!(width > 0) || !(cell > 0)) return {error: said('Give the scene a width and a grid cell.')};
      const columns = Math.round(width / cell);
      if (columns < 10) return {error: said('A scene needs at least 10 cells across: make it {width} {unit} wide or use a smaller cell.', {width: +(cell * 10).toFixed(2), unit: word})};
      if (columns > 100) return {error: said('A scene has at most 100 cells across: use a cell of at least {cell} {unit}.', {cell: +(width / 100).toFixed(2), unit: word})};
      return {grid: {columns, cell_size: cell, unit},
        note: said('{columns} cells of {cell} {unit} · {width} {unit} across', {columns, cell: +cell.toFixed(2), unit: word, width: +(columns * cell).toFixed(2)})};
    }
    function showSceneGrid() {
      const {error, note} = sceneGrid();
      node('scene-size-note').textContent = error || note;
      node('scene-size-note').classList.toggle('is-error', Boolean(error));
      node('scene-width').setCustomValidity(error || '');
      renderCanvasTemplates();
    }
    /* The canvases as pictures, as a battle-map maker opens on its
       templates: each drawn from its own proportions (world/map_scene.py
       CANVASES) with the grid the size below gives it, so choosing a canvas
       is choosing what the scene will look like. The hidden list beside the
       form is still what the form sends; the pictures choose in it. */
    const CANVAS_RATIOS = {square: [1, 1], wide: [2, 1], landscape: [3, 2], portrait: [2, 3], tall: [1, 2]};
    function canvasPicture(canvas, columns) {
      const [across, down] = CANVAS_RATIOS[canvas] || [1, 1];
      const frameWidth = 120, frameHeight = 76;
      const scale = Math.min((frameWidth - 10) / across, (frameHeight - 10) / down);
      const width = across * scale, height = down * scale;
      const left = (frameWidth - width) / 2, top = (frameHeight - height) / 2;
      const rows = Math.max(1, Math.round(columns * down / across));
      const lines = [];
      // Every fifth line drawn stronger, as a battle map's grid is ruled.
      for (let index = 1; index < columns; index += 1) {
        const x = (left + index * width / columns).toFixed(2);
        lines.push(`<path class="${index % 5 ? 'is-minor' : 'is-major'}" d="M${x} ${top.toFixed(2)}V${(top + height).toFixed(2)}"/>`);
      }
      for (let index = 1; index < rows; index += 1) {
        const y = (top + index * height / rows).toFixed(2);
        lines.push(`<path class="${index % 5 ? 'is-minor' : 'is-major'}" d="M${left.toFixed(2)} ${y}H${(left + width).toFixed(2)}"/>`);
      }
      return `<svg viewBox="0 0 ${frameWidth} ${frameHeight}" aria-hidden="true" focusable="false">`
        + `<rect class="scene-template-ground" x="${left.toFixed(2)}" y="${top.toFixed(2)}" width="${width.toFixed(2)}" height="${height.toFixed(2)}" rx="1.5"/>`
        + lines.join('')
        + `<rect class="scene-template-edge" x="${left.toFixed(2)}" y="${top.toFixed(2)}" width="${width.toFixed(2)}" height="${height.toFixed(2)}" rx="1.5"/></svg>`;
    }
    function renderCanvasTemplates() {
      const box = node('scene-templates'), select = node('scene-canvas');
      if (!box || !select) return;
      const {grid} = sceneGrid();
      // A size the form refuses still draws: at its nearest allowed grid.
      const columns = grid?.columns || Math.max(10, Math.min(100, Math.round(Number(node('scene-width').value) / Number(node('scene-cell').value)) || 40));
      box.innerHTML = [...select.options].map(option => {
        const [across, down] = CANVAS_RATIOS[option.value] || [1, 1];
        const rows = Math.max(1, Math.round(columns * down / across));
        const chosen = option.value === select.value;
        return `<button type="button" class="scene-template" role="radio" data-canvas="${option.value}" aria-checked="${chosen}" tabindex="${chosen ? 0 : -1}">`
          + canvasPicture(option.value, columns)
          + `<span class="scene-template-name">${option.textContent.replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]))}</span>`
          + `<span class="scene-template-grid">${t('{columns} × {rows} cells', {columns, rows})}</span></button>`;
      }).join('');
    }
    function chooseCanvas(value, focus = false) {
      const select = node('scene-canvas');
      if (![...select.options].some(option => option.value === value)) return;
      select.value = value;
      renderCanvasTemplates();
      if (focus) node('scene-templates').querySelector(`[data-canvas="${value}"]`)?.focus();
    }
    node('scene-templates').addEventListener('click', event => {
      const button = event.target.closest('[data-canvas]');
      if (button) chooseCanvas(button.dataset.canvas, true);
    });
    // A radio group moves with the arrow keys, as the list it stands for did.
    node('scene-templates').addEventListener('keydown', event => {
      const step = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1}[event.key];
      if (!step) return;
      event.preventDefault();
      const values = [...node('scene-canvas').options].map(option => option.value);
      const at = values.indexOf(node('scene-canvas').value);
      chooseCanvas(values[(at + step + values.length) % values.length], true);
    });
    node('scene-canvas').addEventListener('change', renderCanvasTemplates);
    // The size line and the suggested name are words of the page, said
    // again in the reader's language; a name the author typed is kept.
    let suggestedName = node('scene-name').value;
    addEventListener('atlas:interface-language-changed', () => {
      renderCanvasTemplates();
      showSceneGrid();
      if (node('scene-name').value === suggestedName) node('scene-name').value = suggestedName = said('My scene');
    });
    for (const id of ['scene-width', 'scene-unit', 'scene-cell']) node(id).addEventListener('input', showSceneGrid);
    // A unit change keeps the scene's size: 200 ft becomes 61 m, on 1.5 m cells.
    let lastUnit = node('scene-unit').value;
    node('scene-unit').addEventListener('change', () => {
      const unit = node('scene-unit').value;
      if (unit !== lastUnit) {
        const metres = {ft: 0.3048, m: 1}, factor = metres[lastUnit] / metres[unit];
        node('scene-width').value = String(+(Number(node('scene-width').value) * factor).toFixed(unit === 'm' ? 1 : 0));
        node('scene-cell').value = unit === 'm' ? '1.5' : '5';
        lastUnit = unit;
      }
      showSceneGrid();
    });
    showSceneGrid();
    node('scene-choose-blank').addEventListener('click', focusBlankSetup);
    node('scene-create').addEventListener('submit', async event => {
      event.preventDefault(); if(transferBusy)return; const button = event.submitter || node('scene-create').querySelector('button');
      const {grid, error} = sceneGrid();
      if (error) { node('scene-width').reportValidity(); status(error); return; }
      try {
        await trackWork(async () => {
          // Made from a world's Scene maps, it belongs to that world from the
          // start, as an added map image does: unlinked until the author left
          // it, it was missing from that world's tabletop list.
          const link = Object.fromEntries(['world_id', 'region_id', 'feature_id', 'article_id'].filter(key => scope.get(key)).map(key => [key, scope.get(key)]));
          const kind = scope.get('site');
          const site = link.world_id && link.article_id && ['ruin', 'temple', 'power', 'cave'].includes(kind)
            ? {worldId: link.world_id, articleId: link.article_id, kind} : null;
          const result = await json('/api/scenes', {name: node('scene-name').value, canvas: node('scene-canvas').value, grid, ...(link.world_id ? {link} : {})});
          await openScene(result.scene);
          const starter = button.dataset.starter;
          if (starter && !site) {
            node('scene-quick-start').querySelector('[data-scene-quick="' + starter + '"]').click();
            if (!await renderStudioDomain.flush()) throw Error(t('The scene has unsaved edits. Retry saving or export a recipe.'));
          }
          if (site) {
            if (!await renderStudioDomain.generateSite(site)) {
              status('The site layout could not be generated. The linked scene is ready to edit.');
              return;
            }
            if (!await renderStudioDomain.flush()) throw Error(t('The scene has unsaved edits. Retry saving or export a recipe.'));
            workspace.refresh();
            isometric?.refresh();
          }
        }, {control: button, working: 'Creating…'});
      } catch (e) { status(e.message); }
    });
    /* The Caves starter: a new square scene on five-foot squares with a
       cave of the chosen kind from the server floor planner. No world is needed; every part is the room tool's own. */
    node('scene-cave-create').addEventListener('click', async event => {
      if (transferBusy) return;
      const kind = node('scene-cave-kind').value;
      const names = {karst: 'Karst cave', 'lava-tube': 'Lava tube', fissure: 'Fissure'};
      try {
        await trackWork(async () => {
          const result = await json('/api/scenes', {name: t(names[kind] || 'Caves'), canvas: 'square',
            grid: {columns: 40, cell_size: 5, unit: 'ft'}});
          await openScene(result.scene);
          // The scene's map is still being read when openScene returns: laid
          // before it is in, the cave was replaced by the empty saved map.
          if (!await renderStudioDomain.flush()) throw Error(t('The scene has unsaved edits. Retry saving or export a recipe.'));
          if (!await renderStudioDomain.generateCave(kind)) {
            status('The cave could not be laid out. The scene is ready to edit.');
            return;
          }
          if (!await renderStudioDomain.flush()) throw Error(t('The scene has unsaved edits. Retry saving or export a recipe.'));
          workspace.refresh();
          isometric?.refresh();
        }, {control: event.currentTarget, working: 'Creating…'});
      } catch (e) { status(e.message); }
    });
    node('scene-discover-share').addEventListener('click', async event => {
      const trigger = event.currentTarget;
      const {share} = await import('./discover-share.js');
      await share(async () => {
        if (!await renderStudioDomain.flush()) throw Error(t('The scene has unsaved edits. Retry saving or export a recipe.'));
        return {kind: 'scene', scene_id: state.activeWorldId};
      }, trigger);
    });
    node('scene-back').addEventListener('click', async () => {
      try {
        if(navigationBusy||hierarchyBusy||transferBusy)throw Error(t('Wait for the current scene operation to finish.'));
        if (!await renderStudioDomain.flush()) throw Error(t('The scene has unsaved edits. Retry saving or export a recipe.'));
        state.activeWorldId = null;
        ++linkEpoch; ++hierarchyEpoch;
        node('scene-editor').hidden = true; node('scene-library').hidden = false; await refresh();
      } catch (e) { status(e.message); }
    });
    /* Linked scenes is reached from a world, a regional map or a place, and
       until now the only way back was the Library. The same parameters that
       filtered the list name where the author came from, and the app already
       knows how to reopen a world at a place: that is the door back. */
    /* Building a settlement from one of the author's own towns was a small
       link under the create row that dropped the world they came from, so a
       tester reported the feature gone. Arriving from a world (or from one of
       its places), the door names that world and hands it on; Settlement
       Studio opens with the world chosen and, from a place, that place. */
    if (scope.get('world_id')) {
      // The rail's City builder and Tabletop stay with the world, as the city builder's do.
      const rail = node('studio-rail');
      for (const link of rail ? rail.querySelectorAll('.city-rail-hierarchy, .city-rail-grid') : []) {
        link.search = new URLSearchParams({ world_id: scope.get('world_id') });
      }
      const fromWorld = node('scene-settlement-from-world');
      const plan = new URLSearchParams({ world_id: scope.get('world_id') });
      if (scope.get('feature_id')) plan.set('place', scope.get('feature_id'));
      else plan.set('start', 'world');
      fromWorld.href = '/city-builder.html?' + plan;
      json('/api/scenes/targets').then(data => {
        const world = (data.worlds || []).find(row => row.id === scope.get('world_id'));
        if (world) fromWorld.textContent = t('New settlement from {name}', {name: world.name});
      }).catch(() => { /* the generic label still leads to the right world */ });
    }
    if (scope.get('world_id')) {
      const back = new URLSearchParams({ scene_world: scope.get('world_id') });
      if (scope.get('feature_id')) back.set('scene_feature', scope.get('feature_id'));
      if (scope.get('region_id')) back.set('scene_region', scope.get('region_id'));
      const href = '/?' + back;
      for (const id of ['scene-back-world', 'scene-filter-back']) {
        const link = node(id);
        link.href = href;
        link.hidden = false;
        const campaign = CartoVoxPage.embedded && scope.get('campaign');
        link.dataset.i18n = campaign ? 'Back to Campaign' : scope.get('feature_id') ? 'Back to the place'
          : scope.get('region_id') ? 'Back to the working map' : 'Back to the world';
        link.textContent = t(link.dataset.i18n);
        link.addEventListener('click', async event => {
          event.preventDefault();
          if (transferBusy) { status('Wait for scene transfer to finish.'); return; }
          if (!await renderStudioDomain.flush()) { status('Save or export your scene before leaving.'); return; }
          if (campaign) parent.document.querySelector('.tab-btn[data-tab="campaign"]')?.click();
          else CartoVoxPage.go(href);
        });
      }
    }
    for (const id of ['scene-import', 'scene-tree-import', 'scene-image-import', 'scene-vtt-import', 'scene-child-vtt-import', 'scene-atlas-import']) {
      const input = node(id);
      input.closest('label')?.addEventListener('keydown', event => {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        event.preventDefault();
        input.click();
      });
    }
    // Keep a single explicit origin, even when the shell is also visible.
    node('scene-world-library').hidden = Boolean(scope.get('world_id'));
    node('scene-world-library').addEventListener('click', async event => {
      event.preventDefault();
      if(transferBusy){status('Wait for scene transfer to finish.');return;}
      if (await renderStudioDomain.flush()) CartoVoxPage.go('/');
      else status('Save or export your scene before leaving.');
    });
    node('scene-backup').addEventListener('click', async () => {
      const identifier = state.activeWorldId;
      try {
        const blob = await trackWork(async () => {
          if (!await renderStudioDomain.flush()) throw Error(t('Save your scene before exporting its backup.'));
          const response = await request(`/api/scenes/${identifier}/backup`);
          if (!response.ok) throw Error((await response.json()).error);
          return response.blob();
        }, {control: node('scene-backup'), working: t('Exporting…'),
          notice: {title: t('Still exporting the scene backup'), detail: t('The saved maps and their versions are being packed. The backup is still being written.')}});
        download(blob, identifier + '.atlas-scene');
      } catch (e) { status(e.message); }
    });
    /* A virtual-tabletop copy of the saved scene. The walls come from the
       server's reading of the saved shapes; the picture is drawn on the
       server from the saved scene at exactly its squares times the pixels a
       square chosen here, so the walls land on what it draws (CS-1). */
    const vttStatus = (text, values) => speak('scene-vtt-status', text, values);
    const vttPixels = () => Number(node('scene-vtt-pixels').value) || 140;
    const grouped = value => Number(value).toLocaleString(document.documentElement.lang || undefined);
    async function vttPlan() {
      const identifier = state.activeWorldId;
      speak('scene-vtt-plan', 'Counting what a tabletop would receive…');
      try {
        if (!await renderStudioDomain.flush()) throw Error(t('Save the scene to count what a tabletop would receive.'));
        const plan = await json('/api/vtt-export', {format: 'plan', scene_id: identifier, pixels_per_grid: vttPixels()});
        if (identifier !== state.activeWorldId) return;
        const c = plan.counts, picture = plan.picture;
        const values = {columns: plan.squares[0], rows: plan.squares[1], walls: c.walls, objects: c.objects, lights: c.lights,
          difficult: c.difficult, areas: c.areas, width: grouped(picture.width), height: grouped(picture.height),
          pixels: picture.pixels_per_grid};
        // A picture past 16,384 pixels a side is drawn at fewer pixels a square, and says so.
        speak('scene-vtt-plan', picture.pixels_per_grid < picture.asked
          ? '{columns} × {rows} squares · picture {width} × {height} pixels, {pixels} a square to stay within 16,384 · walls: {walls} · low obstacles: {objects} · lights: {lights} · difficult terrain: {difficult} · named areas: {areas}.'
          : '{columns} × {rows} squares · picture {width} × {height} pixels · walls: {walls} · low obstacles: {objects} · lights: {lights} · difficult terrain: {difficult} · named areas: {areas}.', values);
      } catch (e) { speak('scene-vtt-plan', e.message); }
    }
    async function previewDataUrl() {
      await renderStudioDomain.preview();
      const image = node('render-preview-img');
      const url = image?.dataset?.objectUrl || image?.src;
      if (!url || image.classList.contains('hidden')) return '';
      const blob = await (await fetch(url)).blob();
      return await new Promise(resolve => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result)); reader.readAsDataURL(blob); });
    }
    function blobDataUrl(blob) {
      return new Promise(resolve => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result)); reader.readAsDataURL(blob); });
    }
    /* An animated battle map (scene-animate.js): the scene's picture with
       its fires flickering and its water shimmering, filmed as one loop.
       The last one filmed of this scene goes with its Foundry module. */
    let lastAnimation = null;
    // A button disabled while it works drops the focus to the page; it gets
    // it back when the work is done, unless the author has moved on.
    const regainFocus = control => {
      if (!document.activeElement || document.activeElement === document.body) control.focus();
    };
    async function exportAnimation() {
      const identifier = state.activeWorldId, control = node('scene-vtt-animate');
      control.disabled = true;
      vttStatus('Filming the animated battle map…');
      try {
        const {blob, type} = await trackWork(async () => {
          if (!await renderStudioDomain.flush()) throw Error(t('Save the scene before exporting it for a tabletop.'));
          const plan = await json('/api/vtt-export', {format: 'plan', scene_id: identifier});
          const url = await previewDataUrl();
          if (!url) throw Error(t('The scene has no picture yet. Open its preview, then try again.'));
          const base = new Image();
          await new Promise((resolve, reject) => { base.onload = resolve; base.onerror = reject; base.src = url; });
          const motion = window.AtlasSceneAnimate.validate(plan.animate);
          return window.AtlasSceneAnimate.record({doc: document, win: window, base, plan: motion,
            options: {mist: node('scene-vtt-mist').checked}});
        }, {control, working: t('Filming…')});
        if (identifier !== state.activeWorldId) return;
        lastAnimation = {scene: identifier, blob, type};
        const title = (node('scene-title').textContent || t('scene')).replace(/[\\/:*?"<>|]+/g, ' ').trim().slice(0, 80) || t('scene');
        download(blob, `${title}.${type === 'video/mp4' ? 'mp4' : 'webm'}`);
        vttStatus(type === 'video/webm'
          ? 'Animated battle map downloaded. Export the Foundry module now and it plays as the scene\'s background.'
          : 'Animated battle map downloaded as MP4, which is what this window can film. Foundry wants WebM, so its module keeps the still picture.');
      } catch (e) { vttStatus(e.message); }
      finally { control.disabled = false; regainFocus(control); }
    }
    node('scene-vtt-animate').addEventListener('click', exportAnimation);
    async function exportTabletop(format) {
      const identifier = state.activeWorldId;
      const buttons = ['scene-vtt-dd2vtt', 'scene-vtt-floors', 'scene-vtt-foundry', 'scene-vtt-fgu', 'scene-vtt-owlbear', 'scene-vtt-roll20', 'scene-vtt-atlas'];
      for (const id of buttons) node(id).disabled = true;
      vttStatus('Preparing the tabletop map…');
      try {
        const data = await trackWork(async () => {
          if (!await renderStudioDomain.flush()) throw Error(t('Save the scene before exporting it for a tabletop.'));
          const body = {format: format === 'floors' ? 'dd2vtt' : format, scene_id: identifier, name: node('scene-title').textContent || '',
            doors: node('scene-vtt-doors').value === 'drawn' ? 'drawn' : 'played', pixels_per_grid: vttPixels(),
            table_drawings: node('scene-vtt-table-drawings').checked, table_notes: node('scene-vtt-table-notes').checked};
          // Each floor's picture is drawn on the server, with the scene showing that floor;
          // every format's picture is drawn there, at the pixels a square chosen.
          if (format === 'floors') body.every_floor = true;
          // An animated battle map filmed of this scene plays as its Foundry background.
          if (format === 'foundry' && lastAnimation?.scene === identifier && lastAnimation.type === 'video/webm') {
            body.video_data_url = await blobDataUrl(lastAnimation.blob);
          }
          return json('/api/vtt-export', body);
        }, {control: node('scene-vtt-' + format), working: t('Preparing…'),
          notice: {title: t('Still preparing the tabletop map'), detail: t('The scene is drawn and its walls are read from the saved shapes. The tabletop file is still being made.')}});
        const bytes = Uint8Array.from(atob(data.data_url.split(',')[1]), c => c.charCodeAt(0));
        download(new Blob([bytes], {type: data.data_url.startsWith('data:application/zip') ? 'application/zip' : 'application/json'}), data.name);
        // A file that goes beside the map: a Universal VTT map's table notes.
        for (const file of data.extra || []) {
          download(new Blob([Uint8Array.from(atob(file.data_url.split(',')[1]), c => c.charCodeAt(0))], {type: 'application/json'}), file.name);
        }
        vttStatus(format === 'fgu' ? 'Fantasy Grounds Unity module downloaded, with the scene\'s picture, walls, doors, lights and pins. Put the .mod file in Fantasy Grounds\' modules folder and load it in your campaign.'
          : format === 'owlbear' ? 'Owlbear Rodeo pack downloaded: the scene\'s picture, its walls and doors as fog, its lights and pins. Its README says how to bring it into a room.'
          : format === 'roll20' ? 'Roll20 pack downloaded: the picture fitted to Roll20\'s 70-pixel grid and a Mod script that draws the walls, doors and lights. Its README says how to run it.'
          : format === 'floors' ? 'One Universal VTT map for each floor downloaded in a ZIP, each with its own picture, walls, doors and lights. Import each floor as its own map.'
          : format === 'dd2vtt' && data.extra?.length ? 'Universal VTT downloaded, with a picture of the scene, and the table\'s notes beside it as {name}. Keep the two files together.'
          : format === 'atlas' ? 'Atlas collection downloaded. In Atlas VTT for Obsidian, open Asset Manager → Import collection, select this zip, review and import. To bring edits back, export the collection in Atlas and import it from Bring your map in under All scenes.' : format === 'dd2vtt'
          ? 'Universal VTT downloaded, with a picture of the scene. Foundry reads it with the Universal Battlemap Importer; Roll20, Fantasy Grounds and Arkenforge read it too.'
          : data.format === 'foundry_zip'
            ? 'Foundry module downloaded: the scene with its picture, walls, doors and lights, its difficult terrain and named areas as Regions, the tokens and areas on its table (hidden tokens stay hidden) and its hotspots as map notes. Unzip it into Foundry\'s Data/modules folder, enable it in your world, then import the scene from Module Settings.'
            : 'Foundry scene downloaded, with the tokens and areas on its table (hidden tokens stay hidden) and its hotspots as map notes. Import it as a scene, then set its background to a render of this scene.', {name: data.extra?.[0]?.name || ''});
      } catch (e) { vttStatus(e.message); }
      finally { for (const id of buttons) node(id).disabled = false; }
    }
    /* The room key (world/room_key.py): the scene's numbered rooms, each
       entry editable, its numbers on the map at a tick. Read from the
       saved map, so the scene is saved first. */
    const roomKeyStatus = (text, values) => speak('scene-room-key-status', text, values);
    let roomKey = null;
    function showRoomKey(value) {
      roomKey = value;
      node('scene-room-key-numbers').checked = value.numbers_shown;
      const list = node('scene-room-key-rooms');
      // The list is drawn afresh: a room's Save or field keeps the focus.
      const held = list.contains(document.activeElement) ? document.activeElement : null;
      const heldRoom = held?.closest('li')?.dataset.room;
      const heldMark = held && (held.dataset.field ? `[data-field="${held.dataset.field}"]`
        : held.dataset.roomRevert ? '[data-room-save]' : held.dataset.roomSave ? '[data-room-save]' : '');
      list.replaceChildren();
      for (const room of value.rooms) {
        const item = document.createElement('li');
        item.dataset.room = room.id;
        // Every room asks the same three things: its fields are grouped
        // under its number, so "What the players see" says which room.
        const group = document.createElement('fieldset');
        group.className = 'scene-room-key-room';
        const legend = document.createElement('legend');
        legend.className = 'sr-only';
        legend.textContent = t('Room {number}', {number: room.number});
        group.append(legend);
        const field = (kind, label, text) => {
          const wrap = document.createElement('label'), caption = document.createElement('span');
          caption.textContent = label;
          const input = document.createElement(kind === 'title' ? 'input' : 'textarea');
          if (kind === 'title') input.type = 'text'; else input.rows = 2;
          input.value = text;
          input.dataset.field = kind;
          wrap.append(caption, input);
          return wrap;
        };
        const save = document.createElement('button');
        save.type = 'button'; save.className = 'btn btn-ghost'; save.dataset.roomSave = room.id;
        save.textContent = t('Save room {number}', {number: room.number});
        const row = document.createElement('div');
        row.className = 'btn-row';
        row.append(save);
        if (room.edited.length) {
          const revert = document.createElement('button');
          revert.type = 'button'; revert.className = 'btn btn-ghost'; revert.dataset.roomRevert = room.id;
          revert.textContent = t('Back to the drawn entry');
          row.append(revert);
        }
        group.append(field('title', t('Room {number}', {number: room.number}), room.title),
          field('text', t('What the players see'), room.text), field('gm', t('Game master only'), room.gm), row);
        item.append(group);
        list.append(item);
      }
      if (heldRoom && heldMark && !held.isConnected) {
        [...list.children].find(item => item.dataset.room === heldRoom)?.querySelector(heldMark)?.focus();
      }
      /* With no rooms there is nothing to number, draw or download: the
         buttons rest until the first room (fresh-eyes walk, Delta V16). */
      const empty = !value.rooms.length;
      for (const id of ['scene-room-key-numbers', 'scene-room-key-reroll', 'scene-room-key-md', 'scene-room-key-pdf', 'scene-room-key-players',
        'scene-room-key-sheet', 'scene-room-key-players-sheet']) {
        node(id).disabled = empty;
      }
      if (empty) roomKeyStatus('This scene has no rooms yet. Lay rooms with the room tool, or generate a dungeon.');
      else if (value.tables.length) roomKeyStatus('{count} {count|one:room|other:rooms}. Game-master lines are drawn from {tables}.', {count: value.rooms.length, tables: value.tables.join(', ')});
      else if (value.linked) roomKeyStatus('{count} {count|one:room|other:rooms}. Its world has no encounter, loot or hazard roll tables yet: make them under Campaign › Roll tables and press New draws. Until then the lines are dungeon prompts.', {count: value.rooms.length});
      else roomKeyStatus('{count} {count|one:room|other:rooms}. Link the scene to a world with encounter, loot and hazard roll tables to draw from them; until then the lines are dungeon prompts.', {count: value.rooms.length});
    }
    async function roomKeyCommand(command) {
      const identifier = state.activeWorldId;
      try {
        const value = await trackWork(async () => {
          if (!await renderStudioDomain.flush()) throw Error(t('Save the scene to read its rooms.'));
          const url = `/api/scenes/${identifier}/room-key`;
          return command ? json(url, {...command, revision: roomKey?.revision ?? 0}) : json(url);
        }, {control: node('scene-room-key-reroll'), working: t('Reading…')});
        if (identifier !== state.activeWorldId) return;
        // Numbers are captions on the saved map: open it again to show them.
        if (command?.action === 'numbers') await renderStudioDomain.open();
        showRoomKey(value);
      } catch (e) { roomKeyStatus(e.message); }
      finally { if (command?.action === 'reroll') regainFocus(node('scene-room-key-reroll')); }
    }
    node('scene-room-key').addEventListener('toggle', () => { if (node('scene-room-key').open) roomKeyCommand(); });
    node('scene-room-key-numbers').addEventListener('change', event => roomKeyCommand({action: 'numbers', show: event.target.checked}));
    node('scene-room-key-reroll').addEventListener('click', () => roomKeyCommand({action: 'reroll'}));
    node('scene-room-key-rooms').addEventListener('click', event => {
      const saved = event.target.closest('[data-room-save]'), reverted = event.target.closest('[data-room-revert]');
      if (reverted) { roomKeyCommand({action: 'revert', room: reverted.dataset.roomRevert}); return; }
      if (!saved) return;
      const item = saved.closest('li'), room = roomKey.rooms.find(row => row.id === saved.dataset.roomSave);
      const entry = {};
      for (const input of item.querySelectorAll('[data-field]')) if (input.value !== room[input.dataset.field]) entry[input.dataset.field] = input.value;
      if (!Object.keys(entry).length) { roomKeyStatus('Nothing changed in room {number}.', {number: room.number}); return; }
      roomKeyCommand({action: 'save', room: room.id, entry});
    });
    /* The scene sheet (format "sheet", world/room_key.py sheet) is the
       battle map drawn on the server with its grid and room numbers, then
       the key, as one PDF to print. */
    for (const [id, format, players] of [['scene-room-key-md', 'md', false], ['scene-room-key-pdf', 'pdf', false], ['scene-room-key-players', 'md', true],
      ['scene-room-key-sheet', 'sheet', false], ['scene-room-key-players-sheet', 'sheet', true]]) {
      node(id).addEventListener('click', async () => {
        const identifier = state.activeWorldId, sheet = format === 'sheet';
        try {
          const response = await trackWork(async () => {
            if (sheet && !await renderStudioDomain.flush()) throw Error(t('Save the scene to read its rooms.'));
            const answer = await request(`/api/scenes/${identifier}/room-key/export?format=${format}&players=${players ? 1 : 0}`);
            if (!answer.ok) throw Error((await answer.json()).error);
            return answer;
          }, {control: node(id), working: sheet ? t('Drawing…') : t('Preparing…')});
          const title = (node('scene-title').textContent || t('scene')).replace(/[\\/:*?"<>|]+/g, ' ').trim().slice(0, 80) || t('scene');
          const edition = sheet ? (players ? t('players-scene-sheet') : t('scene-sheet'))
            : (players ? t('players') : t('room-key'));
          download(await response.blob(), `${title}-${edition}.${sheet ? 'pdf' : format}`);
          if (sheet) roomKeyStatus(players ? 'Players\' scene sheet downloaded: the battle map without its secret doors, then each room\'s number, title and description.'
            : 'Scene sheet downloaded: the battle map with its grid and room numbers on a page of its own, then the room key.');
          else roomKeyStatus(players ? 'Players\' copy downloaded: each room\'s number, title and description, without the game-master lines.' : 'Room key downloaded.');
        } catch (e) { roomKeyStatus(e.message); }
      });
    }
    /* The one-page dungeon (world/one_page_dungeon.py): every level of a
       generated ship or dungeon, or this scene alone, with its key and a
       wandering table on one sheet of A4 or Letter. */
    for (const [id, players] of [['scene-room-key-one-page', false], ['scene-room-key-players-one-page', true]]) {
      node(id).addEventListener('click', async () => {
        const identifier = state.activeWorldId, paper = node('scene-room-key-paper').value;
        try {
          const response = await trackWork(async () => {
            if (!await renderStudioDomain.flush()) throw Error(t('Save the scene to read its rooms.'));
            const answer = await request(`/api/scenes/${identifier}/one-page?paper=${encodeURIComponent(paper)}&players=${players ? 1 : 0}`);
            if (!answer.ok) throw Error((await answer.json()).error);
            return answer;
          }, {control: node(id), working: t('Drawing…')});
          const title = (node('scene-title').textContent || t('scene')).replace(/[\\/:*?"<>|]+/g, ' ').trim().slice(0, 80) || t('scene');
          download(await response.blob(), `${title}-${players ? t('players-one-page') : t('one-page')}.pdf`);
          roomKeyStatus(players ? 'Players\' one-page sheet downloaded: the maps without secret doors and the key without the game master\'s lines.'
            : 'One-page dungeon downloaded: every level\'s map, the numbered key and the wandering table on one page.');
        } catch (e) { roomKeyStatus(e.message); }
      });
    }
    node('scene-vtt').addEventListener('toggle', () => { if (node('scene-vtt').open) vttPlan(); });
    node('scene-vtt-pixels').addEventListener('change', () => { if (node('scene-vtt').open) vttPlan(); });
    node('scene-vtt-dd2vtt').addEventListener('click', () => exportTabletop('dd2vtt'));
    node('scene-vtt-foundry').addEventListener('click', () => exportTabletop('foundry'));
    node('scene-vtt-floors').addEventListener('click', () => exportTabletop('floors'));
    node('scene-vtt-atlas').addEventListener('click', () => exportTabletop('atlas'));
    for (const format of ['fgu', 'owlbear', 'roll20']) node('scene-vtt-' + format).addEventListener('click', () => exportTabletop(format));
    /* The scene's picture alone, named the way Owlbear Rodeo and Roll20 read a
       square grid off a file name: its columns × rows at the end
       (city-export.js battleMapName). A hex or gridless scene keeps its name. */
    node('scene-vtt-svg').addEventListener('click', () => {
      const svg = renderStudioDomain.siteSvg();
      if (!svg) { vttStatus('This scene has no rooms yet.'); return; }
      const title = (node('scene-title').textContent || t('scene')).replace(/[^\p{L}\p{N} _-]/gu, '').trim() || t('scene');
      download(new Blob([svg], {type: 'image/svg+xml'}), `${title}.svg`);
    });
    node('scene-vtt-png').addEventListener('click', async () => {
      const identifier = state.activeWorldId, control = node('scene-vtt-png');
      control.disabled = true;
      vttStatus('Preparing the tabletop map…');
      try {
        const {plan, image} = await trackWork(async () => {
          if (!await renderStudioDomain.flush()) throw Error(t('Save the scene before exporting it for a tabletop.'));
          const plan = await json('/api/vtt-export', {format: 'plan', scene_id: identifier, pixels_per_grid: vttPixels()});
          // Drawn on the server at exactly the squares × pixels a square its name declares.
          const image = await json('/api/vtt-export', {format: 'picture', scene_id: identifier, pixels_per_grid: vttPixels(),
            name: node('scene-title').textContent || ''});
          return {plan, image};
        }, {control, working: t('Preparing…')});
        const title = (node('scene-title').textContent || t('scene')).replace(/[\\/:*?"<>|]+/g, ' ').trim().slice(0, 80) || t('scene');
        const name = plan.grid === 'square' ? `${title}_${plan.squares[0]}x${plan.squares[1]}.png` : `${title}.png`;
        download(new Blob([Uint8Array.from(atob(image.data_url.split(',')[1]), c => c.charCodeAt(0))], {type: 'image/png'}), name);
        vttStatus(plan.grid === 'square'
          ? 'Picture downloaded as {name}. Owlbear Rodeo and Roll20 read its {columns} × {rows} squares from the name.'
          : 'Picture downloaded as {name}. This scene has no square grid, so set the grid by hand on the tabletop.',
          {name, columns: plan.squares[0], rows: plan.squares[1]});
      } catch (e) { vttStatus(e.message); }
      finally { control.disabled = false; }
    });
    const transferStatus=(text,values)=>speak('scene-transfer-status',text,values);
    let atlasArchive = '';
    node('scene-atlas-original').addEventListener('click', () => {
      if (!atlasOriginal) return;
      const bytes = Uint8Array.from(atob(atlasOriginal.archive), c => c.charCodeAt(0));
      download(new Blob([bytes], {type: 'application/zip'}), 'original.atlas-collection.zip');
    });
    async function importAtlas(path) {
      if (transferBusy || hierarchyBusy || navigationBusy) return;
      transferBusy = true; syncSceneTransferControls();
      try {
        const result = await trackWork(async () => {
          const link = Object.fromEntries(['world_id', 'region_id', 'feature_id', 'article_id'].filter(key => scope.get(key)).map(key => [key, scope.get(key)]));
          return json('/api/scenes/import-atlas', {archive: atlasArchive, scene_path: path, ...(link.world_id ? {link} : {})});
        }, {control: node('scene-atlas-import-selected'), working: t('Importing…')});
        node('scene-atlas-choices').hidden = true; atlasArchive = '';
        await refresh(); transferBusy = false; await openScene(result.scene);
        transferStatus('Atlas map imported as a new scene. Scene connections contains its notes and original collection.');
      } catch (error) { status(error.message); }
      finally { transferBusy = false; syncSceneTransferControls(); }
    }
    node('scene-atlas-import-selected').addEventListener('click', () => importAtlas(node('scene-atlas-choice').value));
    node('scene-atlas-cancel').addEventListener('click', () => { atlasArchive = ''; node('scene-atlas-choices').hidden = true; });
    node('scene-atlas-import').addEventListener('change', async event => {
      const file = event.target.files[0]; if (!file) return;
      if (transferBusy || hierarchyBusy || navigationBusy) { event.target.value = ''; return; }
      transferBusy = true; syncSceneTransferControls();
      node('scene-atlas-choices').hidden = true; atlasArchive = '';
      try {
        const data = await trackWork(async () => {
          if (file.size > 512 * 1024 * 1024) throw Error(t('Atlas collection imports support up to 512 MiB. Export a smaller collection from Atlas.'));
          const encoded = await new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result).split(',')[1]); reader.onerror = () => reject(Error(t('Could not read this collection.'))); reader.readAsDataURL(file); });
          const report = await json('/api/scenes/import-atlas', {archive: encoded});
          atlasArchive = encoded; return report;
        }, {control: event.target.closest('label'), working: 'Reading…'});
        node('scene-atlas-choice').replaceChildren(...data.scenes.map(scene => new Option(scene.name, scene.path)));
        transferBusy = false;
        if (data.scenes.length === 1) await importAtlas(data.scenes[0].path);
        else { node('scene-atlas-choices').hidden = false; node('scene-atlas-choice').focus(); status('Choose a scene from this Atlas collection.'); }
      } catch (error) { status(error.message); }
      finally { transferBusy = false; syncSceneTransferControls(); event.target.value = ''; }
    });
    node('scene-image-import').addEventListener('change', async event => {
      const file = event.target.files[0]; if (!file) return;
      if (transferBusy || hierarchyBusy || navigationBusy) { event.target.value = ''; status('Wait for the current scene operation to finish.'); return; }
      transferBusy = true; syncSceneTransferControls();
      try {
        const result = await trackWork(async () => {
          if (file.size > 8 * 1024 * 1024) throw Error(t('Map images must be at most 8 MiB.'));
          const image = await new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result)); reader.onerror = () => reject(Error(t('Could not read this map image.'))); reader.readAsDataURL(file); });
          const link = Object.fromEntries(['world_id', 'region_id', 'feature_id', 'article_id'].filter(key => scope.get(key)).map(key => [key, scope.get(key)]));
          return json('/api/scenes', {name: file.name.replace(/\.[^.]+$/, '').slice(0, 80) || 'Imported map', image, ...(link.world_id ? {link} : {})});
        }, {control: event.target.closest('label'), working: t('Adding…')});
        await refresh(); transferBusy = false; await openScene(result.scene);
        transferStatus('Your map is saved as a scene. Add pins, lighting and a grid here; its original image is kept with the scene.');
      } catch (error) { status(error.message); }
      finally { transferBusy = false; syncSceneTransferControls(); event.target.value = ''; }
    });
    // A Universal VTT battle map (.dd2vtt/.uvtt) from Dungeondraft, Dungeon
    // Alchemist and others: its grid, walls, doors, lights and picture become
    // the new scene's (world/uvtt_import.py), under the open scene when
    // `parent` is given (a site's level), else in the page's world and place.
    async function importVtt(event, parent) {
      const file = event.target.files[0]; if (!file) return;
      if (transferBusy || hierarchyBusy || navigationBusy) { event.target.value = ''; status('Wait for the current scene operation to finish.'); return; }
      transferBusy = true; syncSceneTransferControls();
      try {
        const result = await trackWork(async () => {
          if (parent && !await renderStudioDomain.flush()) throw Error(t('Save the current map before creating a child scene.'));
          if (file.size > 128 * 1024 * 1024) throw Error(t('Universal VTT battle maps can be at most 128 MiB.'));
          const data = await new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result).split(',')[1] || ''); reader.onerror = () => reject(Error(t('Could not read this battle map.'))); reader.readAsDataURL(file); });
          const link = parent ? {} : Object.fromEntries(['world_id', 'region_id', 'feature_id', 'article_id'].filter(key => scope.get(key)).map(key => [key, scope.get(key)]));
          return json('/api/scenes/import-vtt', {data, name: file.name.replace(/\.[^.]+$/, '').slice(0, 80), ...(parent ? {parent_id: parent} : {}), ...(link.world_id ? {link} : {})});
        }, {control: event.target.closest('label'), working: t('Importing…'),
          notice: {title: t('Still importing the battle map'), detail: t('Its walls, doors, lights and picture are being checked and placed on the grid. The import is still working.')}});
        await refresh(); transferBusy = false; await openScene(result.scene);
        const report = result.report;
        transferStatus('Battle map imported. Walls: {walls}, low walls: {low}, doors: {doors}, lights: {lights}, grid: {across} × {down} squares.',
          {walls: report.walls, low: report.low_walls, doors: report.doors, lights: report.lights, across: report.squares[0], down: report.squares[1]});
        if (report.left_out) status('Walls, doors or lights left out because they lie off the map: {count}.', {count: report.left_out});
        else if (report.reduced) status('The battle map picture was made smaller to fit a scene. Every wall, door and light keeps its exact place.');
      } catch (error) { status(error.message); }
      finally { transferBusy = false; syncSceneTransferControls(); event.target.value = ''; }
    }
    node('scene-vtt-import').addEventListener('change', event => importVtt(event, ''));
    node('scene-child-vtt-import').addEventListener('change', event => importVtt(event, state.activeWorldId));
    node('scene-tree-backup').addEventListener('click',async()=>{
      if(transferBusy||hierarchyBusy||navigationBusy)return;
      transferBusy=true;syncSceneTransferControls();const identifier=state.activeWorldId;
      transferStatus('Saving this map and preparing its scene tree…');
      try{
        const blob=await trackWork(async()=>{
          if(!await renderStudioDomain.flush())throw Error(t('Save the current scene before exporting its tree.'));
          const response=await request(`/api/scenes/${identifier}/tree-backup`);
          if(!response.ok)throw Error((await response.json()).error);
          return response.blob();
        },{control:node('scene-tree-backup'),working:t('Exporting…'),
          notice:{title:t('Still exporting the scene tree'),detail:t('Every connected scene and its saved maps are being packed. The tree is still being written.')}});
        download(blob,identifier+'.atlas-scene-tree');
        transferStatus('Scene tree exported with saved documents and connected active descendants.');
      }catch(error){transferStatus(error.message);}finally{transferBusy=false;syncSceneTransferControls();}
    });
    node('scene-tree-import').addEventListener('change',async event=>{
      const file=event.target.files[0];if(!file)return;
      if(transferBusy||hierarchyBusy||navigationBusy){event.target.value='';status('Wait for the current scene operation to finish.');return;}
      transferBusy=true;syncSceneTransferControls();status('Validating and importing scene tree…');
      try{
        // The file input sits inside its button-styled label; that label is
        // what the author pressed, so it is what shows the wait.
        await trackWork(async()=>{
          if(file.size>1024*1024*1024)throw Error(t('Scene trees must be at most 1 GiB.'));
          const archive=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file);});
          const result=await json('/api/scenes/import-tree',{archive});await refresh();transferBusy=false;await openScene(result.scene);
          transferStatus(result.count===1?'Imported 1 scene as an independent copy. Internal parents are reconnected; world links need an explicit choice.'
            :'Imported {count} scenes as independent copies. Internal parents are reconnected; world links need an explicit choice.',{count:result.count});
        },{control:event.target.closest('label'),working:t('Importing…'),
          notice:{title:t('Still importing the scene tree'),detail:t('Every scene in the package is checked and copied in. The import is still working.')}});
      }catch(error){status(error.message);}finally{transferBusy=false;syncSceneTransferControls();event.target.value='';}
    });
    node('scene-import').addEventListener('change', async event => {
      const file = event.target.files[0]; if (!file) return;
      if(transferBusy){event.target.value='';status('Wait for scene transfer to finish.');return;}
      try {
        await trackWork(async () => {
          if (file.size > 1024*1024*1024) throw Error(t('Scene backups must be at most 1 GiB.'));
          const archive = await new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(reader.result.split(',')[1]); reader.onerror = reject; reader.readAsDataURL(file); });
          const result = await json('/api/scenes/import', {archive}); await refresh(); await openScene(result.scene);
        }, {control: event.target.closest('label'), working: t('Importing…'),
          notice: {title: t('Still importing the scene backup'), detail: t('The package is checked and its maps copied in. The import is still working.')}});
      } catch (e) { status(e.message); } finally { event.target.value = ''; }
    });
    // The library filter is part of bootstrap. Keep the native submit action
    // unavailable until its handler is installed and that first read settles;
    // otherwise a fast click submits the bare HTML form and drops the world or
    // regional context from the URL.
    await refresh();
    node('scene-create-submit').disabled = false;
    // Make's "Set up a blank scene" (focusBlankSetup).
    if (scope.get('start') === 'blank') focusBlankSetup();
    if (scope.get('site') && scope.get('world_id') && scope.get('article_id')) {
      focusBlankSetup();
      node('scene-name').value = (scope.get('name') || '').slice(0, 80);
      node('scene-starter-choices').hidden = true;
      node('scene-create-submit').textContent = t('Generate site map');
    }
    if (scope.get('start') === 'new') node('scene-name').focus();
    if (scope.get('import') === 'image') {
      const button = node('scene-image-import').closest('label');
      button.scrollIntoView({block: 'center'}); button.focus();
      status('Choose Add your map image to nest an existing map here. PNG or JPEG, up to 8 MiB.');
    }
    if(scope.get('scene')){const data=await json('/api/scenes');const scene=data.scenes.find(row=>row.id===scope.get('scene'));if(!scene)throw Error(t('This scene is missing or in trash.'));await openScene(scene);
      // A World map hotspot may open one of its viewpoints.
      if(scope.get('view'))await sceneViews.open(scope.get('view'));}
  } catch (error) {
    const internal = error instanceof TypeError || error instanceof ReferenceError || error instanceof RangeError || error instanceof SyntaxError;
    if (internal) { console.error(error); status('Could not open Scene Studio. Reload to retry.'); }
    else status('{error}. Reload to retry.', {error: error?.message || t('Could not open Scene Studio')});
  }
}());
