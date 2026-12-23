/* Intent sheets route into the same exporters as All formats. Keep the
   underlying controls (including palette aliases) as the authority on
   availability. Audience and player defaults reset on each visit. */
(function (root) {
  'use strict';
  const t = (key, values) => root.AtlasInterfaceLanguage?.t(key, values) ?? key;

  function mount({doc, state, formatBytes, source, tone, close, showHex, openLarge, openLayout, currentPreview}) {
    const node = id => doc.getElementById(id);
    const menu = node('export-dropdown-menu');
    const scroll = menu.querySelector('.export-menu-scroll');
    const head = node('export-sheet-head');
    const back = node('export-sheet-back');
    const search = node('export-search');
    let current = null;
    const memory = 'cartovox.exportChoices.v1';
    function choices() {
      try { return JSON.parse(localStorage.getItem(memory)) || {}; } catch { return {}; }
    }
    const remember = (key, id) => {
      try { localStorage.setItem(memory, JSON.stringify({...choices(), [key]:id})); } catch { /* private window */ }
    };
    function add(parent, tag, text, name) {
      const el = doc.createElement(tag);
      if (name) el.className = name;
      if (text) el.textContent = text;
      parent.append(el);
      return el;
    }
    function select(parent, name, label, rows) {
      const field = add(parent, 'label', t(label));
      const picker = add(field, 'select');
      picker.id = 'export-' + name;
      for (const [value, title] of rows) add(picker, 'option', t(title)).value = value;
      return picker;
    }
    function action(parent, label, onClick) {
      const button = add(parent, 'button', t(label), 'btn btn-ghost btn-sm');
      button.type = 'button';
      button.addEventListener('click', onClick);
      return button;
    }
    function shortcut(parent, id, label) {
      const original = node('btn-dl-' + id);
      if (!original || original.hidden || getComputedStyle(original).display === 'none') return;
      const name = label ? t(label) : (original.querySelector('.export-item-title') || original).textContent.trim();
      const button = action(parent, name, () => original.click());
      button.dataset.exportFormat = original.id;
      button.dataset.tip = original.dataset.tip || name;
      return button;
    }
    function poster(fields, body) {
      const paper = select(fields, 'paper', 'Paper', [['a4','A4'],['a3','A3'],['letter','US Letter']]);
      const orientation = select(fields, 'orientation', 'Orientation', [['landscape','Landscape'],['portrait','Portrait']]);
      const dpi = select(fields, 'dpi', 'Resolution', [[300,'300 dpi'],[150,'150 dpi'],[600,'600 dpi']]);
      const estimate = add(body, 'p');
      let sheet;
      function plan() {
        const [w, h] = {a4:[297,210], a3:[420,297], letter:[279.4,215.9]}[paper.value];
        const [width,height] = orientation.value === 'portrait' ? [h,w] : [w,h];
        const px = mm => Math.round(mm / 25.4 * dpi.value);
        sheet = {width, height, pixels:px(w)};
        estimate.textContent = t('{width} × {height} mm · {x} × {y} px · about {size} before compression',
          {width:Math.round(width),height:Math.round(height),x:px(width),y:px(height),size:formatBytes(px(w)*px(h)*3)});
      }
      fields.onchange = plan;
      plan();
      const quick = add(body, 'div', '', 'export-options');
      shortcut(quick, 'atlas-pdf-quick');
      add(body, 'h4', t('Layout'));
      const options = add(body, 'div', '', 'export-options');
      const layout = action(options, 'Vector map', () => openLayout(sheet));
      layout.dataset.exportFormat = 'btn-dl-vector-map';
      layout.dataset.tip = node(layout.dataset.exportFormat).dataset.tip;
      const large = action(options, 'Large map', () => openLarge(sheet.pixels));
      large.dataset.exportFormat = 'btn-dl-large-map';
      large.dataset.tip = node(large.dataset.exportFormat).dataset.tip;
      add(body, 'p', t('Vector map uses the paper dimensions. Large map uses the long side in pixels and keeps the map’s proportions.'));
      shortcut(options, 'sea-chart');
      shortcut(options, 'atlas-pdf');
    }

    function audience(fields, name) {
      return select(fields, name, 'Audience', [['players','Players'],['author','Game master']]);
    }

    function share(fields, body) {
      const who = audience(fields, "share-audience");
      who.value = "author";
      const options = add(body, 'div');
      function show() {
        const players = who.value === 'players';
        options.replaceChildren();
        add(options, 'h4', t('Local file'));
        const files = add(options, 'div', '', 'export-options');
        shortcut(files, players ? 'player-web-map' : 'offline-web-map');
        const book = shortcut(files, 'world-bible');
        book?.addEventListener('click', () => { node('world-bible-players').checked = players; });
        if (players) {
          add(options, 'p', t('Use the player edition to leave private notes out of the copy.'));
        } else {
          for (const id of ['planet-turntable','seasonal-plates','interactive']) shortcut(files, id);
          add(options, 'h4', t('Website folder · host it to publish'));
          shortcut(options, 'world-website');
        }
      }
      who.onchange = show;
      show();
    }

    function table(fields, body, preview) {
      const who = audience(fields, 'table-audience');
      const platform = select(fields, 'platform', 'Platform', [
        ['png','PNG'],['dd2vtt','Universal VTT'],['foundry','Foundry'],['fgu','Fantasy Grounds'],
        ['owlbear','Owlbear Rodeo'],['roll20','Roll20']]);
      const grid = select(fields, 'grid', 'Grid', [['pointy','Pointy-top hexes'],['flat','Flat-top hexes'],['square','Squares']]);
      const distance = add(add(fields, 'label', t('Grid cell size')), 'input');
      distance.type = 'number';
      distance.min = '1';
      distance.max = '2000';
      distance.value = '500';
      const units = select(fields, 'units', 'Units', [['km','km'],['mi','mi']]);
      const walls = select(fields, 'walls', 'Walls', [['none','No walls'],['scene','Scene Studio']]);
      const note = add(body, 'p');
      const options = add(body, 'div', '', 'export-options');
      let km, players, timer, revision = 0;
      function update() {
        players = who.value === 'players';
        km = Math.round(Number(distance.value) * (units.value === 'mi' ? 1.609344 : 1) * 1000) / 1000;
        options.replaceChildren();
        clearTimeout(timer);
        const pass = ++revision;
        preview.style.visibility = 'hidden';
        if (walls.value === 'scene') {
          note.textContent = t('Draw walls in a scene. A world map has no walls or lights.');
          action(options, 'Scene Studio', () => { close(); node('world-scenes')?.click(); });
          return;
        }
        note.textContent = players
          ? t("Players' copy: pins marked GM only, hotspots, and story pins and places of power your active campaign has not revealed are left out.")
          : t('Game master');
        if (!distance.checkValidity() || km < 1 || km > 2000) {
          add(options, 'p', t('Grid cell size') + ' · 1–2,000 km');
          return;
        }
        const query = new URLSearchParams({format:'png', preview:1, size_km:km, grid:grid.value, players:Number(players)});
        // Decode away from the live image so changing the plan doesn't
        // interrupt an in-flight render or show a previous audience's map.
        preview.hidden = false;
        // The menu can close for a download while its details stays open.
        // In that case a queued preview must not start a second map render.
        const active = () => revision === pass && body.isConnected
          && body.closest('details')?.open && !menu.classList.contains('hidden');
        timer = setTimeout(() => {
          if (!active()) return;
          const next = new Image();
          next.className = preview.className;
          next.alt = t('Preview');
          next.onload = () => {
            if (!active()) return;
            preview.replaceWith(next);
            preview = next;
          };
          next.onerror = () => { if (active()) preview.hidden = true; };
          next.src = '/api/worlds/' + encodeURIComponent(state.activeWorldId) + '/export/hexcrawl?' + query;
        }, 250);
        const native = ['png','dd2vtt','foundry'].includes(platform.value);
        if (!native && !players) shortcut(options, platform.value + (platform.value === 'fgu' ? '-module' : '-pack'));
        // A full module contains GM material. The public hand-off to
        // platforms without a player export is the illustrated image.
        const launch = action(options, native ? 'Preview' : 'Illustrated hex map (PNG)', () => showHex({
          format: native ? platform.value : 'png', grid:grid.value, km, players,
        }));
        launch.dataset.exportFormat = 'btn-dl-hexcrawl';
        launch.dataset.tip = node(launch.dataset.exportFormat).dataset.tip;
        if (!players) for (const id of ['foundry-module','props','gm-screen','standees']) shortcut(options, id);
      }
      fields.oninput = update;
      update();
    }

    function engines(fields, body) {
      const destination = select(fields, 'destination', 'Destination', [
        ['game','Game engines'],['gis','GIS'],['mesh','3D terrain']]);
      const groups = {
        game:['Heightmap', 'heightmap-16','heightmap-8','heightmap-bed','engine-pack','layer-zip','terrain-kit'],
        mesh:['3D terrain', 'obj','glb','stl','print-stl','print-tiles'],
        gis:['Geodata','geojson','gpkg','kml','mbtiles','xyz-tiles','scientific-zip'],
      };
      const details = add(body, 'p');
      const title = add(body, 'h4');
      const options = add(body, 'div', '', 'export-options');
      function show() {
        const kind = destination.value;
        const [name,...ids] = groups[kind];
        title.textContent = t(name);
        details.textContent = t('The whole world') + ' · ' + t({
          game:'Height in metres · 8 or 16 bit · stretched sheet',
          mesh:'Terrain in metres · model scale in print setup',
          gis:'Coordinates in degrees · Web Mercator tiles',
        }[kind]);
        options.replaceChildren();
        ids.forEach(id => shortcut(options,id));
      }
      destination.onchange = show;
      show();
    }

    function backup(body) {
      const world = state.savedWorlds?.find(row => row.id === state.activeWorldId);
      add(body, 'p', t('World data, maps, writing and saved edits') + ' · ' +
        (world?.disk_bytes ? t('{size} on disk',{size:formatBytes(world.disk_bytes)}) : t('Not recorded')));
      shortcut(body, "project-backup");
      add(body, 'p', t('Restore the file from Library → Import project backup.'));
      const terrain = shortcut(body, 'rebuild-map');
      if (terrain) add(body, 'p', terrain.dataset.tip);
    }

    function filter() {
      const query = search.value.trim().toLocaleLowerCase();
      let any = false;
      for (const group of menu.querySelectorAll('.export-group')) {
        let matches = false;
        const title = group.querySelector('h3').textContent;
        for (const item of group.querySelectorAll('.export-item')) {
          const text = [title, item.textContent, item.dataset.tip, item.getAttribute('aria-label')].join(' ');
          const match = text.toLocaleLowerCase().includes(query);
          item.classList.toggle('is-filtered-out', !match);
          matches ||= match;
        }
        group.classList.toggle('is-filtered-out', !matches);
        any ||= matches;
      }
      node('export-no-results').hidden = any;
    }

    function projection() {
      const group = menu.querySelector('[data-command-fold="projection"]');
      const chips = [...group.querySelectorAll('[data-projection]')].filter(x =>
        !x.hidden && !x.classList.contains('hidden') && getComputedStyle(x).display !== 'none');
      const grey = node('btn-dl-greyscale');
      group.querySelector('.export-projection')?.remove();
      if (!chips.length) {
        if (grey) group.append(grey);
        return;
      }
      const box = add(group, 'div', '', 'export-projection');
      const picker = select(box, 'projection', 'Projection', chips.map(x => [x.id,x.textContent.trim()]));
      picker.dataset.tip = t('Choose a supported map projection.');
      const chosen = choices().projection;
      picker.value = (chips.find(x => x.id === chosen) || chips.find(x => x.classList.contains('is-current')) || chips[0]).id;
      const image = add(box, 'img');
      function preview() {
        const chip = node(picker.value);
        const selected = source();
        image.alt = chip.getAttribute('aria-label') || chip.textContent.trim();
        if (chip.classList.contains('is-current')) {
          image.src = currentPreview() || node('active-map-img').currentSrc;
        } else if (selected) {
          const key = chip.dataset.projection;
          const route = key === 'web-mercator' ? 'mercator?' : 'projection?projection=' + encodeURIComponent(key) + '&';
          image.src = '/api/worlds/' + encodeURIComponent(state.activeWorldId) + '/export/' + route
            + 'preview=1&source=' + encodeURIComponent(selected.selected) + selected.choices + tone();
        } else image.removeAttribute('src');
        image.hidden = !image.getAttribute('src');
      }
      picker.onchange = () => { remember('projection',picker.value); preview(); };
      if (grey) {
        box.append(grey);
        grey.onclick = () => queueMicrotask(preview);
      }
      const save = action(box, 'Download', () => {
        remember('projection',picker.value);
        node(picker.value).click();
      });
      save.dataset.tip = t('Save the current map in the selected projection.');
      preview();
    }

    function show(fold) {
      if (!fold.open) return;
      current = fold;
      const title = fold.querySelector('.export-intent-title');
      const mode = title.id.slice('export-intent-'.length);
      menu.classList.add('is-sheet');
      // The cards are menu items. Their sheets contain form fields, previews
      // and, in All formats, separate menus of download commands.
      menu.setAttribute('role', 'dialog');
      menu.setAttribute('aria-labelledby', 'export-sheet-title');
      head.hidden = false;
      node('export-sheet-title').textContent = title.textContent;
      search.hidden = mode !== 'formats';
      if (mode === 'formats') {
        search.value = '';
        projection();
        filter();
        const recent = Object.values(choices());
        for (const item of fold.querySelectorAll('[role=menuitem][id]')) item.classList.toggle('is-last-export', recent.includes(item.id));
      } else {
        const image = fold.querySelector('img');
        fold.querySelector('.export-plan')?.remove();
        const body = add(fold, 'div', '', 'export-plan');
        const fields = add(body, 'div', '', 'export-fields');
        if (mode === 'poster') poster(fields, body);
        if (mode === 'share') share(fields, body);
        if (mode === 'table') table(fields, body, image);
        if (mode === 'engine') engines(fields, body);
        if (mode === 'backup') backup(body);
      }
      scroll.scrollTop = 0;
      (search.hidden ? back : search).focus({preventScroll:true});
    }
    function reset() {
      head.hidden = true;
      menu.classList.remove('is-sheet');
      menu.setAttribute('role', 'menu');
      menu.removeAttribute('aria-labelledby');
      scroll.scrollTop = 0;
      current = null;
    }
    search.addEventListener('input', filter);
    back.addEventListener('click', () => {
      const fold = current;
      fold.open = false;
      reset();
      fold.querySelector('summary').focus();
    });
    menu.addEventListener('click', event => {
      const item = event.target.closest('[role=menuitem][id]');
      const group = item?.closest('.export-group');
      if (group) remember(group.getAttribute('aria-labelledby'), item.id);
    }, true);
    return {show, reset};
  }
  root.AtlasExportGuide = {mount};
})(globalThis);
