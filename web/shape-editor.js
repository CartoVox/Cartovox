/* Optional stage in Generate. A draft, the version on the Build sheet and
   the immutable search card have separate lifetimes. Only Use changes or
   Use original changes the Build sheet. */
(function (root) {
  'use strict';
  const t = (key, args) => root.AtlasInterfaceLanguage?.t(key, args) ?? key;
  const node = id => document.getElementById(id);
  const el = name => node('shape-' + name);

  function create({state, inputs, save}) {
    let subject, kind, seed, session;
    const dialog = node('candidate-shape');
    const rows = () => state.candidateShapes ||= [];
    function recipe() {
      if (!subject || !Number.isInteger(seed) || kind === 'map' || state.terrainImportUpload) return null;
      const choice = kind === 'candidate' ? Number(subject.choice_id ?? subject.seed) : null;
      const hash = subject.inputs_hash || subject.preview?.inputs_hash;
      if (!hash) return null;
      const atlas = node('header-atlas').checked;
      const raw = node('header-fit-memory')?.value;
      return {seed, choice_id: choice ?? seed, preset: state.activePreset || 'balanced',
        inputs_hash: hash, ...inputs(choice), atlas,
        tier: document.querySelector('input[name="header-tier"]:checked')?.value || 'full',
        memory_profile: node('header-memory-profile')?.value || 'standard',
        ...(state.createFitSelected && !atlas ? {fit: true,
          ...(raw ? {fit_budget_bytes: Math.round(Number(raw) * 1e9)} : {})} : {})};
    }

    function keyOf(card) {
      return JSON.stringify([kind, card.seed, card.choice_id, card.inputs_hash, card.preset]);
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
          || Boolean(candidate) !== (kind === 'candidate')) return null;
      const row = entry(card);
      if (!row?.useEdits || !row.accepted) return null;
      if (row.grid !== gridKey(card)) return null;
      return row.accepted;
    }

    function gridKey(card) {
      return JSON.stringify([card.tier, card.memory_profile, card.fit, card.fit_budget_bytes]);
    }

    function sync(nextKind = kind, next = subject, value = seed) {
      kind = nextKind;
      subject = next;
      seed = value;
      const ready = Boolean(subject && (subject.inputs_hash || subject.preview?.inputs_hash)
        && kind !== 'map' && Number.isInteger(seed) && !state.terrainImportUpload);
      const card = ready && rows().length ? recipe() : null;
      const row = card && entry(card);
      const edited = row?.useEdits && row.grid === gridKey(card);
      for (const id of ['btn-candidate-shape', 'btn-build-shape']) {
        const button = node(id);
        button.hidden = !ready || (id === 'btn-candidate-shape' && kind !== 'candidate');
        button.textContent = edited ? t('Edited') + ' · ' + t('Shape')
          : row ? t('Original') + ' · ' + t('Shape') : t('Shape');
      }
      const image = el('build-image');
      image.hidden = !edited;
      if (edited) {
        image.src = row.picture;
        image.alt = t('Edited');
      } else image.removeAttribute('src');
      node('create-choose').classList.toggle('shape-edited', Boolean(edited));
    }

    function close(direction) {
      const s = session;
      if (!s) return;
      session = null;
      root.removeEventListener('pagehide', s.exit);
      s.client.close().catch(() => {});
      dialog.close();
      sync();
      if (direction === 'build' && s.fromGrid) node('btn-create-to-choose').click();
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
      el('accept').textContent = t(s.original || !s.view?.candidate_shape ? 'Use original' : 'Use changes');
      el('undo').disabled = !ready || s.original || !s.ops.length;
      el('redo').disabled = !ready || s.original || !s.redo.length;
      el('original').disabled = !ready;
      el('edited').disabled = !ready;
      el('original').setAttribute('aria-pressed', String(s.original));
      el('edited').setAttribute('aria-pressed', String(!s.original));
      el('discard').disabled = !s.base || s.busy;
      el('label').textContent = s.original ? t('Original') : t('Edited');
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
        if (!s.base) s.base = await s.client.open(s.card);
        if (session !== s || !s.base) return;
        const draft = action === 'restore' ? s.row.draft : history(s, ops);
        const view = draft?.operations.length ? await s.client.open(s.card, draft) : s.base;
        if (session !== s || !view) return;
        if (action === 'undo') s.redo.push(s.ops.at(-1));
        if (action === 'redo') s.redo.pop();
        if (action === 'edit' || action === 'discard') s.redo = [];
        s.ops = ops;
        s.view = view;
        s.original = false;
        s.row.draft = history(s, ops);
        s.row.redo = s.redo;
        el('size').textContent = view.frame.width + ' × ' + view.frame.height;
        el('status').textContent = t('Landmasses: {count}', {count: view.total});
        if (action !== 'restore') persist(s);
        s.tools?.changed(view);
        paint(s);
      } catch (error) {
        if (session !== s) return;
        el('status').textContent = error.message === 'frame'
          ? t('The grid changed. Restore the previous size or discard the draft.')
          : t('Cannot apply this change. Check the map and try again.');
        el('retry').hidden = false;
        s.retry = () => render(s, ops, action);
      } finally {
        s.busy = false;
        if (session === s) controls(s);
      }
    }

    function open(event) {
      const card = recipe();
      if (!card || session) return;
      const row = entry(card) || {key: keyOf(card)};
      const s = session = {card, row, client: root.AtlasCandidateShape.create(root.fetch.bind(root)),
        opener: event.currentTarget, fromGrid: event.currentTarget.id === 'btn-candidate-shape',
        ops: row.draft?.operations || [], redo: row.redo || [], original: false};
      const guide = node('guided-tutorial');
      el('skip').hidden = el('independent').hidden = !guide?.getClientRects().length;
      el('map').width = 1;
      el('size').textContent = '';
      dialog.showModal();
      root.addEventListener('pagehide', s.exit = () => close(), {once: true});
      render(s, s.ops, 'restore');
    }

    function init() {
      node('btn-candidate-shape').onclick = node('btn-build-shape').onclick = open;
      el('back').onclick = () => close('back');
      el('close').onclick = () => close();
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
        session.original = id === 'original';
        controls(session);
        paint(session);
      };
      el('accept').onclick = () => {
        const s = session;
        if (s.busy || !s.view) return;
        s.row.useEdits = !s.original && Boolean(s.view.candidate_shape);
        if (s.row.useEdits) {
          s.row.accepted = s.view.candidate_shape;
          s.row.picture = s.view.overview;
          s.row.grid = gridKey(s.card);
        }
        if (s.ops.length || s.row.accepted) persist(s);
        close('build');
      };
    }
    return {init, sync, accepted};
  }
  root.AtlasShapeEditor = {create};
}(globalThis));
