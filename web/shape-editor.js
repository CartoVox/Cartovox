/* Optional stage in Generate. A draft, the version on the Build sheet and
   the immutable search card have separate lifetimes. Only Use changes or
   Use original changes the Build sheet. */
(function (root) {
  'use strict';
  const t = (key, args) => root.AtlasInterfaceLanguage?.t(key, args) ?? key;
  const node = id => document.getElementById(id);
  const el = name => node('shape-' + name);

  function create({state, inputs, save, refresh, own, resync}) {
    let subject, kind, seed, session;
    const dialog = node('candidate-shape');
    const rows = () => state.candidateShapes ||= [];
    function recipe() {
      const sheet = kind === 'map' && own(seed);
      if (!Number.isInteger(seed) || (!sheet && (!subject || state.terrainImportUpload))) return null;
      const choice = kind === 'candidate' ? Number(subject.choice_id ?? subject.seed) : sheet?.card?.choice_id;
      const hash = sheet ? sheet.card?.inputs_hash : subject.inputs_hash || subject.preview?.inputs_hash;
      if (!hash && !sheet) return null;
      const atlas = node('header-atlas').checked;
      const raw = node('header-fit-memory')?.value;
      return {seed, choice_id: choice ?? seed, preset: state.activePreset || 'balanced',
        inputs_hash: hash ?? null, atlas,
        ...(sheet ? {...sheet.inputs, own_map: 'copy'} : inputs(choice ?? null)),
        tier: document.querySelector('input[name="header-tier"]:checked')?.value || 'full',
        memory_profile: node('header-memory-profile')?.value || 'standard',
        ...(state.createFitSelected && !atlas ? {fit: true,
          ...(raw ? {fit_budget_bytes: Math.round(Number(raw) * 1e9)} : {})} : {})};
    }

    function keyOf(card) {
      const stamp = card.inputs_hash || own(card.seed)?.key;
      return JSON.stringify([kind, card.seed, card.choice_id, stamp, card.preset]);
    }

    function entry(card) {
      const key = keyOf(card);
      return rows().find(row => row.key === key);
    }

    function accepted(runSeed, preset, fields, candidate) {
      if (!rows().length) return null;
      const card = recipe();
      if (!card || card.seed !== runSeed || card.preset !== preset
          || (candidate?.choice_id ?? runSeed) !== card.choice_id
          || (kind !== 'map' && Boolean(candidate) !== (kind === 'candidate'))) return null;
      const row = entry(card);
      if (!row?.useEdits || !row.accepted) return null;
      if (row.grid !== gridKey(card)) return null;
      return {record: row.accepted, picture: row.picture};
    }

    function sizeOf({tier, memory_profile, atlas, fit, fit_budget_bytes}) {
      return {tier, memory_profile, atlas, fit, fit_budget_bytes};
    }

    function gridKey(card) {
      return JSON.stringify([card.tier, card.memory_profile, card.fit, card.fit_budget_bytes]);
    }

    function sync(nextKind = kind, next = subject, value = seed) {
      kind = nextKind;
      subject = next;
      seed = kind === 'map' ? value ?? 60613 : value;
      const ready = kind === 'map' ? Boolean(own()) : Boolean(subject && (subject.inputs_hash || subject.preview?.inputs_hash)
        && kind !== 'map' && Number.isInteger(seed) && !state.terrainImportUpload);
      const card = ready && rows().length ? recipe() : null;
      const row = card && entry(card);
      const edited = row?.useEdits && row.picture?.startsWith?.('data:image/png;base64,')
        && row.grid === gridKey(card);
      for (const id of ['btn-candidate-shape', 'btn-build-shape', 'btn-import-shape']) {
        const button = node(id);
        if (id === 'btn-import-shape' && kind !== 'map') continue;
        if (id !== 'btn-import-shape') button.hidden = !ready || (id === 'btn-candidate-shape' && kind !== 'candidate');
        const label = kind === 'map' ? t('Shape a copy') : t('Shape');
        button.textContent = row?.useEdits && !edited ? t('Review changes') : edited ? t('Edited') + ' · ' + label
          : row ? t('Original') + ' · ' + label : label;
      }
      const image = el('build-image');
      // Rebuild images only on the accepted tier. Ranking and brief
      // checks stay attached to the original search card.
      if (edited) {
        const label = t('Edited') + ' · ' + t('Landmasses: {count}', {count: row.total});
        el('build-version').textContent = label;
      }
      el('build-version').hidden = !edited;
      image.hidden = !edited;
      if (edited) {
        image.src = row.picture;
        image.alt = t('Edited');
      } else image.removeAttribute('src');
      node('create-choose').classList.toggle('shape-edited', Boolean(edited));
      node('tab-explorer')?.classList?.toggle('has-edited-shape', Boolean(edited));
    }

    function close(direction) {
      const s = session;
      if (!s) return;
      session = null;
      root.removeEventListener('pagehide', s.exit);
      s.tools?.destroy();
      s.client.close().catch(() => {});
      if (dialog.open) dialog.close();
      if (s.workshop) {
        s.workshop.done(direction);
        s.opener.focus();
        return;
      }
      sync();
      if (direction === 'build' && s.fromGrid && s.card.own_map) node('create-step-own-build').click();
      else if (direction === 'back' && !s.fromGrid && s.card.own_map) node('create-step-choices').click();
      else if (direction === 'build' && s.fromGrid) node('btn-create-to-choose').click();
      else if (direction === 'back' && !s.fromGrid && kind === 'candidate') node('create-step-candidates').click();
      else s.opener.focus();
    }

    function history(s, ops) {
      return {version: 1, source: s.base.source, frame: s.base.frame, operations: ops};
    }
    function persist(s) {
      if (!rows().includes(s.row)) rows().push(s.row);
      if (!save()) el('status').textContent = t('Storage is full. Keep this window open.');
    }

    function controls(s) {
      const ready = !s.busy && Boolean(s.view);
      el('accept').disabled = !ready;
      el('accept').textContent = s.original || !s.view?.candidate_shape ? t('Use original') : t('Use changes');
      el('undo').disabled = !ready || s.original || !s.ops.length;
      el('redo').disabled = !ready || s.original || !s.redo.length;
      const original = s.original || !s.ops.length;
      el('original').disabled = !s.base || s.busy || !s.ops.length;
      el('edited').disabled = !ready || !s.ops.length;
      el('original').setAttribute('aria-pressed', String(original));
      el('edited').setAttribute('aria-pressed', String(!original));
      el('discard').disabled = !s.base || s.busy || (!s.ops.length && !s.redo.length && !s.row.accepted);
      el('label').textContent = s.original || !s.ops.length ? t('Original') : t('Edited');
      s.tools?.sync();
    }

    function paint(s) {
      const picture = s.original ? s.base : s.view;
      if (!picture) return;
      const canvas = el('map');
      const img = new Image();
      s.image = img;
      img.onload = () => {
        if (session !== s || s.image !== img) return;
        if (s.tools) s.tools.draw();
        else {
          canvas.width = img.width;
          canvas.height = img.height;
          canvas.getContext('2d').drawImage(img, 0, 0);
        }
      };
      img.src = picture.overview;
    }

    async function render(s, ops, action) {
      if (s.busy) return;
      s.busy = true;
      controls(s);
      el('retry').hidden = true;
      el('status').textContent = t('Preparing the map…');
      try {
        while ((state.isScanning || (s.card.own_map && ['planning', 'searching'].includes(state.importCandidates?.status)))
            && session === s) await new Promise(resolve => setTimeout(resolve, 200));
        if (session !== s) return;
        if (!root.AtlasSculptEngine) await import('./sculpt-engine.js');
        if (session !== s) return;
        if (!s.base) s.base = await s.client.open(s.card);
        if (session !== s || !s.base) return;
        const draft = action === 'restore' ? s.row.draft : history(s, ops);
        const rematch = !s.workshop && action === 'restore' && ops.length && s.row.size
          && JSON.stringify(s.base.frame) !== JSON.stringify(draft.frame);
        const view = draft?.operations.length || s.view
          ? await s.client.open(s.card, draft, undefined, rematch ? s.row.size : undefined) : s.base;
        if (session !== s || !view) return;
        if (action === 'undo') s.redo.push(s.ops.at(-1));
        if (action === 'redo') s.redo.pop();
        if (action === 'edit' || action === 'discard') s.redo = [];
        if (rematch) {
          ops = view.candidate_shape.operations;
          s.redo = [];
        }
        s.ops = ops;
        s.view = view;
        s.original = false;
        if (action !== 'restore') {
          s.row.draft = history(s, ops);
          s.row.redo = s.redo;
          s.row.size = sizeOf(s.card);
        }
        if (view.sheet) {
          const sheet = view.sheet;
          const notes = [t('Your original map stays saved. Edits apply to a copy.'),
            sheet.kept && t('Untouched heights stay as supplied.'),
            sheet.plates && t('The plate guide stays in place.'),
            sheet.protected && t('Protected cells: {count}', {count: sheet.protected}),
            sheet.covered < view.frame.width * view.frame.height && t('The rest of the globe is generated.'),
            s.picture && t('Your picture stays unchanged. Edits affect the terrain beneath it.')];
          el('copy-note').textContent = notes.filter(Boolean).join(' ');
        }
        el('size').textContent = view.frame.width + ' × ' + view.frame.height;
        el('status').textContent = t('Landmasses: {count}', {count: view.total});
        const coast = view.reports.at(-1);
        if (s.workshop && coast?.clipped) el('status').textContent = t('The brush faded at the protected edge.');
        if (coast?.core_cells) {
          el('status').textContent = t('Changed cells: {changed} · Ocean: {sea} · Inland sea: {inland} · Hollows: {dry}', {
            changed:coast.changed_cells, sea:coast.ocean_cells, inland:coast.inland_sea_cells, dry:coast.hollow_cells,
          });
        }
        if (rematch) el('status').textContent = t('Review the matched pieces at this size before accepting.');
        if (action !== 'restore') persist(s);
        s.tools?.changed(view);
        paint(s);
      } catch (error) {
        if (session !== s) return;
        // A rejected prefix superseded the old hit-test revision on the
        // server. Reopen the last good mask, keeping draft and undo intact.
        if (s.view && action !== 'restore') {
          try {
            const previous = await s.client.open(s.card, history(s,s.ops));
            if (previous) s.view = previous;
          } catch { /* Retry remains available even if the cache was evicted. */ }
          if (session !== s) return;
        }
        el('status').textContent = error.message === 'winding'
          ? t('This piece wraps around the map. Move it without turning or scaling it.')
          : error.message === 'overlap'
          ? t('Two islands would occupy the same cell. Try a larger scale.')
          : error.message === 'join'
          ? t('Land touches another piece. Allow joins or move it away.')
          : error.message === 'held' && s.workshop ? t('Keep land clear of the protected edge.')
          : error.message === 'held' ? t('This change crosses a protected guide. Move it clear of the guide.')
          : error.message === 'source' ? t('Return to your map and confirm the source again.')
          : ['frame','target'].includes(error.message)
          ? t('The grid changed. Restore the previous size or discard the draft.')
          : t('Cannot apply this change. Check the map and try again.');
        el('retry').hidden = false;
        s.retry = () => render(s, ops, action);
      } finally {
        s.busy = false;
        if (session === s) controls(s);
      }
    }

    function open(event, workshop) {
      if (!workshop) resync();
      const card = workshop?.card || recipe();
      if (!card || session) return;
      const upload = card.own_map ? own(seed).upload : undefined;
      el('copy-note').hidden = !upload;
      el('copy-note').textContent = '';
      const row = workshop?.row || entry(card) || {key: keyOf(card)};
      const s = session = {card, row, workshop, client: root.AtlasCandidateShape.create(root.fetch.bind(root), undefined, upload),
        picture: upload?.interpretation?.outcome === 'picture',
        opener: event.currentTarget, fromGrid: event.currentTarget.id !== 'btn-build-shape',
        ops: row.draft?.operations || [], redo: row.redo || [], original: false};
      const guide = node('guided-tutorial');
      el('skip').hidden = el('independent').hidden = !guide?.getClientRects().length;
      el('map').width = 1;
      el('size').textContent = '';
      dialog.showModal();
      s.tools = root.AtlasShapeTools.create(s, {
        el, t, edit: op => render(s, [...s.ops, op], 'edit'),
      });
      root.addEventListener('pagehide', s.exit = () => close(), {once: true});
      render(s, s.ops, 'restore');
    }

    function init() {
      root.AtlasShapeEditor.workshop = open;
      // A tier change needs review before any accepted selection can be
      // carried to different cells. Continue still works on untouched cards.
      node('btn-generate-full').addEventListener('click', event => {
        if (!rows().length) return;
        const card = recipe(), row = card && entry(card);
        if (row?.useEdits && row.grid !== gridKey(card)) {
          event.preventDefault();
          event.stopImmediatePropagation();
          node('btn-build-shape').click();
        }
      }, true);
      node('btn-import-shape').onclick = node('btn-candidate-shape').onclick = node('btn-build-shape').onclick = open;
      el('back').onclick = () => close('back');
      el('close').onclick = () => close();
      // The desktop Back button may close a native dialog directly.
      dialog.onclose = () => { if (!dialog.open && session) close(); };
      dialog.oncancel = event => {
        event.preventDefault();
        if (!session?.tools?.cancel()) close();
      };
      for (const id of ['skip', 'independent']) el(id).onclick = () => {
        node(id === 'skip' ? 'guided-tutorial-skip' : 'guided-tutorial-close').click();
        el('skip').hidden = el('independent').hidden = true;
      };
      el('inspect').onclick = () => {
        const panel = el('panel');
        panel.hidden = !panel.hidden;
        el('inspect').setAttribute('aria-expanded', String(!panel.hidden));
      };
      el('retry').onclick = () => session.retry();
      el('undo').onclick = () => render(session, session.ops.slice(0, -1), 'undo');
      el('redo').onclick = () => render(session, [...session.ops, session.redo.at(-1)], 'redo');
      el('discard').onclick = () => {
        const s = session;
        render(s, s.row.grid === gridKey(s.card) ? s.row.accepted?.operations || [] : [], 'discard');
      };
      for (const id of ['original', 'edited']) el(id).onclick = () => {
        if (!session.view && id === 'original') session.view = session.base;
        session.original = id === 'original';
        controls(session);
        paint(session);
      };
      el('accept').onclick = () => {
        const s = session;
        if (s.busy || !s.view) return;
        s.row.useEdits = !s.original && Boolean(s.view.candidate_shape);
        if (s.row.useEdits) {
          s.row.draft = history(s, s.ops);
          s.row.redo = s.redo;
          s.row.size = sizeOf(s.card);
          s.row.accepted = s.view.candidate_shape;
          s.row.picture = s.view.overview;
          s.row.total = s.view.total;
          s.row.grid = gridKey(s.card);
        }
        if (s.ops.length || s.row.accepted) persist(s);
        close('build');
        if (!s.workshop) refresh();
      };
    }
    return {init, sync, accepted};
  }
  function version(state, world, kind = 'candidate') {
    if (!world) return null;
    const key = JSON.stringify([kind,Number(world.seed),Number(world.choice_id ?? world.seed),
      world.inputs_hash,world.preset || state.activePreset || 'balanced']);
    const row = state.candidateShapes?.find(item => item.key === key);
    return row?.useEdits && row.picture?.startsWith?.('data:image/png;base64,') ? row : null;
  }
  root.AtlasShapeEditor = {create, version};
}(globalThis));
