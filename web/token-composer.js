/* Token and medallion composer (world/token_composer.py).
 * Layered builder for round VTT tokens and printable medallions with portrait
 * upload, house/realm arms, coin silhouettes, wax-seal monograms (including
 * tongue scripts and Your fonts), and bestiary creature silhouettes.
 * Loaded with the world workspace (data-workspace-asset="world").
 */
(function attach(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTokenComposer = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function tokenComposerModule() {
  'use strict';

  const t = (key, values) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (values && name in values ? String(values[name]) : match));

  const RING_LABELS = () => ({
    gold: t('Gold'),
    silver: t('Silver'),
    bronze: t('Bronze'),
    iron: t('Iron'),
    parchment: t('Parchment'),
    ink: t('Ink'),
    painted: t('Painted (realm colour)'),
  });

  const CONTENT_LABELS = () => ({
    portrait: t('Uploaded portrait'),
    house_arms: t('House arms'),
    realm_arms: t('Realm arms'),
    coin: t('Coin silhouette'),
    monogram: t('Wax-seal monogram'),
    creature: t('Creature silhouette'),
  });

  const composer = {
    worldId: '',
    data: null,
    selectedId: '',
    portraitRel: '',
    previewTimer: null,
  };

  function el(id) { return document.getElementById(id); }

  function activeWorldId() {
    if (composer.worldId) return composer.worldId;
    const held = typeof state !== 'undefined' ? state : globalThis.state; // eslint-disable-line no-undef
    return held?.activeWorldId || globalThis.currentWorldId || '';
  }

  function setStatus(msg) {
    const node = el('tok-status');
    if (node) node.textContent = msg || '';
  }

  function fillSelect(select, rows, emptyLabel) {
    if (!select) return;
    const prev = select.value;
    select.replaceChildren();
    if (emptyLabel !== undefined) select.add(new Option(t(emptyLabel), ''));
    for (const row of rows) {
      select.add(new Option(row.label, row.value));
    }
    if ([...select.options].some(o => o.value === prev)) select.value = prev;
  }

  function currentSpec() {
    const facingEnabled = el('tok-facing-on')?.checked;
    const statusEnabled = el('tok-status-on')?.checked;
    return {
      id: composer.selectedId || '',
      name: (el('tok-name')?.value || '').trim() || t('Token'),
      subject_kind: el('tok-subject-kind')?.value || 'custom',
      subject_key: (el('tok-subject-key')?.value || '').trim(),
      content: el('tok-content')?.value || 'monogram',
      portrait: composer.portraitRel || '',
      monogram: (el('tok-monogram')?.value || 'CV').trim().slice(0, 4).toUpperCase(),
      font: el('tok-font')?.value || '',
      ring: el('tok-ring')?.value || 'gold',
      ring_color: el('tok-ring-color')?.value || '#8c3b2f',
      bg_color: el('tok-bg-color')?.value || '#1d2432',
      banner_text: (el('tok-banner')?.value || '').trim().slice(0, 48),
      facing_deg: facingEnabled ? Number(el('tok-facing-deg')?.value || 0) : null,
      status_color: statusEnabled ? (el('tok-status-color')?.value || '#4fd18b') : '',
      size_px: Number(el('tok-size-px')?.value || 256),
    };
  }

  function previewUrl(spec, sizeOverride) {
    const wid = activeWorldId();
    if (!wid) return '';
    const params = new URLSearchParams();
    params.set('content', spec.content);
    params.set('name', spec.name);
    params.set('subject_kind', spec.subject_kind);
    if (spec.subject_key) params.set('subject_key', spec.subject_key);
    if (spec.portrait) params.set('portrait', spec.portrait);
    if (spec.monogram) params.set('monogram', spec.monogram);
    if (spec.font) params.set('font', spec.font);
    params.set('ring', spec.ring);
    params.set('ring_color', spec.ring_color);
    params.set('bg_color', spec.bg_color);
    if (spec.banner_text) params.set('banner_text', spec.banner_text);
    if (spec.facing_deg !== null && spec.facing_deg !== undefined) params.set('facing_deg', String(spec.facing_deg));
    if (spec.status_color) params.set('status_color', spec.status_color);
    params.set('size', String(sizeOverride || spec.size_px || 256));
    params.set('_t', String(Date.now()));
    return `/api/worlds/${encodeURIComponent(wid)}/export/token-png?${params.toString()}`;
  }

  function refreshVisibility() {
    const content = el('tok-content')?.value || 'monogram';
    const ring = el('tok-ring')?.value || 'gold';
    const rowPortrait = el('tok-row-portrait');
    const rowMonogram = el('tok-row-monogram');
    const rowRingColor = el('tok-row-ring-color');
    if (rowPortrait) rowPortrait.hidden = content !== 'portrait';
    if (rowMonogram) rowMonogram.hidden = content !== 'monogram';
    if (rowRingColor) rowRingColor.hidden = ring !== 'painted';
    const facingDeg = el('tok-facing-deg');
    if (facingDeg) facingDeg.disabled = !el('tok-facing-on')?.checked;
    const statusColor = el('tok-status-color');
    if (statusColor) statusColor.disabled = !el('tok-status-on')?.checked;
  }

  function syncSubjectOptions() {
    const kind = el('tok-subject-kind')?.value || 'custom';
    const keySel = el('tok-subject-select');
    if (!keySel || !composer.data) return;
    let rows = [];
    if (kind === 'character') rows = (composer.data.characters || []).map(c => ({ value: c.name, label: c.name }));
    else if (kind === 'creature') rows = (composer.data.creatures || []).map(c => ({ value: c.name, label: c.name }));
    else if (kind === 'realm') rows = (composer.data.realms || []).map(r => ({ value: r.name, label: r.name }));
    fillSelect(keySel, rows, 'Choose a subject');
    // The caption goes with its list: a custom token has no entry to bind.
    const holder = keySel.closest('label') || keySel;
    holder.hidden = kind === 'custom' || !rows.length;
  }

  function updatePreview() {
    refreshVisibility();
    const img = el('tok-preview');
    if (!img) return;
    const spec = currentSpec();
    const player = el('token-composer-dialog')?.querySelector?.('[data-token-proof="player"][aria-pressed="true"]');
    // Both views use the exported art, including its actual portrait crop.
    // The GM also sees the private name used to file the token.
    const note = el('tok-proof-note');
    if (note) note.textContent = player
      ? (spec.banner_text ? t('Visible banner: {text}', {text: spec.banner_text}) : t('No name banner'))
      : t('Private name: {name}', {name: spec.name});
    const url = previewUrl(spec, 256);
    if (url) img.src = url;
  }

  function schedulePreview() {
    clearTimeout(composer.previewTimer);
    composer.previewTimer = setTimeout(updatePreview, 120);
  }

  function applySpecToForm(spec) {
    composer.selectedId = spec.id || '';
    composer.portraitRel = spec.portrait || '';
    if (el('tok-name')) el('tok-name').value = spec.name || '';
    if (el('tok-subject-kind')) el('tok-subject-kind').value = spec.subject_kind || 'custom';
    syncSubjectOptions();
    if (el('tok-subject-key')) el('tok-subject-key').value = spec.subject_key || '';
    if (el('tok-subject-select') && spec.subject_key) {
      const sel = el('tok-subject-select');
      if ([...sel.options].some(o => o.value === spec.subject_key)) sel.value = spec.subject_key;
    }
    if (el('tok-content')) el('tok-content').value = spec.content || 'monogram';
    if (el('tok-monogram')) el('tok-monogram').value = spec.monogram || 'CV';
    if (el('tok-font')) el('tok-font').value = spec.font || '';
    if (el('tok-ring')) el('tok-ring').value = spec.ring || 'gold';
    if (el('tok-ring-color')) el('tok-ring-color').value = spec.ring_color || '#8c3b2f';
    if (el('tok-bg-color')) el('tok-bg-color').value = spec.bg_color || '#1d2432';
    if (el('tok-banner')) el('tok-banner').value = spec.banner_text || '';
    const hasFacing = spec.facing_deg !== null && spec.facing_deg !== undefined && spec.facing_deg !== '';
    if (el('tok-facing-on')) el('tok-facing-on').checked = hasFacing;
    if (el('tok-facing-deg')) el('tok-facing-deg').value = hasFacing ? String(spec.facing_deg) : '0';
    const hasStatus = Boolean(spec.status_color);
    if (el('tok-status-on')) el('tok-status-on').checked = hasStatus;
    if (el('tok-status-color')) el('tok-status-color').value = spec.status_color || '#4fd18b';
    if (el('tok-size-px')) el('tok-size-px').value = String(spec.size_px || 256);
    if (el('tok-delete')) el('tok-delete').hidden = !composer.selectedId;
    composer.kept = JSON.stringify(currentSpec());
    updatePreview();
  }

  /* The form no longer reads as the token it was filled from. */
  const edited = () => Boolean(composer.kept) && JSON.stringify(currentSpec()) !== composer.kept;
  const mayLeave = async () => !globalThis.CartoVoxClose || globalThis.CartoVoxClose.discard(edited);

  function renderSavedList() {
    const list = el('tok-saved-list');
    if (!list) return;
    list.replaceChildren();
    const tokens = composer.data?.tokens || [];
    if (!tokens.length) {
      const empty = document.createElement('p');
      empty.className = 'side-note';
      empty.textContent = t('No tokens saved yet. Compose one and save it to use in Props Studio, Tabletop and VTT exports.');
      list.append(empty);
      return;
    }
    const wid = activeWorldId();
    for (const row of tokens) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'tok-chip' + (row.id === composer.selectedId ? ' is-active' : '');
      btn.dataset.tokenId = row.id;
      const thumb = document.createElement('img');
      thumb.src = `/api/worlds/${encodeURIComponent(wid)}/export/token-png?id=${encodeURIComponent(row.id)}&size=70&_t=${row.updated_at || 1}`;
      thumb.alt = row.name;
      thumb.width = 32;
      thumb.height = 32;
      const cap = document.createElement('span');
      cap.textContent = row.name;
      btn.append(thumb, cap);
      btn.addEventListener('click', async () => {
        if (!await mayLeave()) return;
        applySpecToForm(row);
        renderSavedList();
      });
      list.append(btn);
    }
  }

  let openRequest = 0;

  function setLoading(loading) {
    el('token-composer-dialog').querySelector('.tok-body').inert = loading;
    for (const id of ['tok-save', 'tok-export-png', 'tok-export-sheet']) el(id).disabled = loading;
  }

  async function loadData(opts, ticket) {
    const wid = activeWorldId();
    if (!wid) {
      setStatus(t('Open a world first to compose tokens and medallions.'));
      return;
    }
    setStatus(t('Loading saved tokens…'));
    try {
      const resp = await fetch(`/api/worlds/${encodeURIComponent(wid)}/tokens`);
      const body = await resp.json();
      if (ticket !== openRequest) return;
      if (!resp.ok) throw new Error(body.error || t('Could not read tokens.'));
      composer.data = body;
      const contentMap = CONTENT_LABELS();
      const ringMap = RING_LABELS();
      fillSelect(el('tok-content'), (body.content_kinds || []).map(k => ({ value: k, label: contentMap[k] || k })));
      fillSelect(el('tok-ring'), (body.ring_styles || []).map(r => ({ value: r, label: ringMap[r] || r })));
      fillSelect(el('tok-size-px'), (body.vtt_px_presets || [70, 100, 140, 200, 256]).map(p => ({ value: String(p), label: `${p} px` })));
      fillSelect(el('tok-print-mm'), (body.print_mm_presets || [25, 32, 50]).map(m => ({ value: String(m), label: `${m} mm` })));
      const defaultFonts = [{ id: '', label: t('Display serif') }];
      fillSelect(el('tok-font'), (body.fonts || defaultFonts).map(f => ({ value: f.id, label: f.id ? f.label : t('Display serif') })));
      syncSubjectOptions();

      if (opts && (opts.subjectName || opts.subjectKey)) {
        const key = opts.subjectName || opts.subjectKey;
        const kind = opts.subjectKind || 'custom';
        // Older composers saved a subject name. Some imported tokens use
        // its id. Prefer a binding to either over an unbound display name.
        const keys = [opts.subjectKey, opts.subjectName].filter(Boolean).map(value => value.toLowerCase());
        const tokens = (body.tokens || []).filter(tok => tok.subject_kind === kind);
        const existing = keys.map(key => tokens.find(tok => tok.subject_key.toLowerCase() === key)).find(Boolean)
          || tokens.find(tok => !tok.subject_key && keys.includes(tok.name.toLowerCase()));
        if (existing) {
          applySpecToForm(existing);
        } else {
          const initials = key.split(/\s+/).map(w => w[0] || '').join('').slice(0, 3).toUpperCase() || 'CV';
          applySpecToForm({
            id: '',
            name: key,
            subject_kind: kind,
            subject_key: key,
            content: opts.contentKind || (kind === 'creature' ? 'creature' : kind === 'realm' ? 'realm_arms' : 'monogram'),
            monogram: initials,
            ring: kind === 'realm' ? 'gold' : 'bronze',
            banner_text: key.slice(0, 24),
            size_px: 256,
          });
        }
      } else if (body.tokens?.length) {
        applySpecToForm(body.tokens.find(row => row.id === composer.selectedId) || body.tokens[0]);
      } else {
        applySpecToForm({ id: '', name: t('New token'), content: 'monogram', monogram: 'CV', ring: 'gold', size_px: 256 });
      }
      renderSavedList();
      setLoading(false);
      setStatus('');
    } catch (err) {
      if (ticket === openRequest) setStatus(err.message || t('Could not read tokens.'));
    }
  }

  async function saveCurrent() {
    const wid = activeWorldId();
    const ticket = openRequest;
    if (!wid) return;
    setStatus(t('Saving token…'));
    try {
      const resp = await fetch(`/api/worlds/${encodeURIComponent(wid)}/tokens`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'save', token: currentSpec() }),
      });
      const body = await resp.json();
      if (ticket !== openRequest) return;
      if (!resp.ok) throw new Error(body.error || t('Could not save token.'));
      composer.data = body;
      if (body.saved) applySpecToForm(body.saved);
      renderSavedList();
      setStatus(t('Token saved.'));
      globalThis.CartovoxRecords?.kept(el('token-composer-dialog'), wid);
    } catch (err) {
      if (ticket === openRequest) setStatus(err.message || t('Could not save token.'));
    }
  }

  async function deleteCurrent() {
    const wid = activeWorldId();
    const ticket = openRequest;
    if (!wid || !composer.selectedId) return;
    if (globalThis.requestConfirmation && !await globalThis.requestConfirmation({
      title: t('Delete {name}? This cannot be undone.', { name: el('tok-name')?.value || t('New token') }),
      confirmLabel: t('Delete') })) return;
    if (ticket !== openRequest) return;
    setStatus(t('Removing token…'));
    try {
      const resp = await fetch(`/api/worlds/${encodeURIComponent(wid)}/tokens`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'delete', id: composer.selectedId }),
      });
      const body = await resp.json();
      if (ticket !== openRequest) return;
      if (!resp.ok) throw new Error(body.error || t('Could not remove token.'));
      composer.data = body;
      composer.selectedId = '';
      if (body.tokens?.length) applySpecToForm(body.tokens[0]);
      else applySpecToForm({ id: '', name: t('New token'), content: 'monogram', monogram: 'CV', ring: 'gold', size_px: 256 });
      renderSavedList();
      setStatus(t('Token removed.'));
    } catch (err) {
      if (ticket === openRequest) setStatus(err.message || t('Could not remove token.'));
    }
  }

  async function uploadPortraitFile(file) {
    const wid = activeWorldId();
    const ticket = openRequest;
    if (!wid || !file) return;
    setStatus(t('Uploading portrait…'));
    try {
      const dataUrl = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ''));
        reader.onerror = () => reject(new Error(t('Could not read the chosen file.')));
        reader.readAsDataURL(file);
      });
      const resp = await fetch(`/api/worlds/${encodeURIComponent(wid)}/tokens`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'upload_portrait', data: dataUrl }),
      });
      const body = await resp.json();
      if (ticket !== openRequest) return;
      if (!resp.ok) throw new Error(body.error || t('Could not upload portrait.'));
      composer.portraitRel = body.portrait || '';
      if (el('tok-content')) el('tok-content').value = 'portrait';
      updatePreview();
      setStatus(t('Portrait uploaded (EXIF stripped).'));
    } catch (err) {
      if (ticket === openRequest) setStatus(err.message || t('Could not upload portrait.'));
    }
  }

  async function downloadPng() {
    const spec = currentSpec();
    const url = previewUrl(spec, spec.size_px);
    if (!url) return;
    try {
      const resp = await fetch(url);
      if (!resp.ok) throw new Error(t('Could not export token PNG.'));
      const blob = await resp.blob();
      const obj = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = obj;
      a.download = 'token.png';
      a.click();
      setTimeout(() => URL.revokeObjectURL(obj), 1500);
      setStatus(t('Token PNG downloaded.'));
    } catch (err) {
      setStatus(err.message || t('Could not export token PNG.'));
    }
  }

  async function downloadSheetPdf() {
    const wid = activeWorldId();
    if (!wid) return;
    const mm = el('tok-print-mm')?.value || '32';
    const copies = el('tok-print-copies')?.value || '1';
    const params = new URLSearchParams({ size_mm: mm, copies });
    setStatus(t('Preparing printable token sheet…'));
    try {
      const resp = await fetch(`/api/worlds/${encodeURIComponent(wid)}/export/composed-token-sheet?${params.toString()}`);
      if (!resp.ok) {
        const body = await resp.json().catch(() => ({}));
        throw new Error(body.error || t('Could not export printable token sheet.'));
      }
      const blob = await resp.blob();
      const obj = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = obj;
      a.download = 'token-sheet.pdf';
      a.click();
      setTimeout(() => URL.revokeObjectURL(obj), 1500);
      setStatus(t('Printable token sheet downloaded.'));
    } catch (err) {
      setStatus(err.message || t('Could not export printable token sheet.'));
    }
  }

  let wired = false;
  function wire() {
    if (wired) return;
    const dlg = el('token-composer-dialog');
    if (!dlg) return;
    wired = true;

    for (const button of dlg.querySelectorAll?.('[data-token-proof]') || []) {
      button.addEventListener('click', () => {
        for (const choice of dlg.querySelectorAll('[data-token-proof]')) {
          choice.setAttribute('aria-pressed', String(choice === button));
          choice.classList.toggle('btn-secondary', choice === button);
          choice.classList.toggle('btn-ghost', choice !== button);
        }
        updatePreview();
      });
    }
    el('tok-close')?.addEventListener('click', () => dlg.close());
    globalThis.CartoVoxClose?.guard(dlg, edited, { closers: '#tok-close' });
    el('tok-new')?.addEventListener('click', async () => {
      if (!await mayLeave()) return;
      applySpecToForm({ id: '', name: t('New token'), content: 'monogram', monogram: 'CV', ring: 'gold', size_px: 256 });
      renderSavedList();
    });
    el('tok-save')?.addEventListener('click', saveCurrent);
    el('tok-delete')?.addEventListener('click', deleteCurrent);
    el('tok-export-png')?.addEventListener('click', downloadPng);
    el('tok-export-sheet')?.addEventListener('click', downloadSheetPdf);

    el('tok-subject-kind')?.addEventListener('change', () => {
      syncSubjectOptions();
      schedulePreview();
    });
    el('tok-subject-select')?.addEventListener('change', () => {
      const val = el('tok-subject-select').value;
      if (val) {
        if (el('tok-subject-key')) el('tok-subject-key').value = val;
        if (el('tok-name') && (!el('tok-name').value || el('tok-name').value === t('New token'))) {
          el('tok-name').value = val;
        }
        /* A fresh token picks up its subject: a realm shows its arms, and
           the seal's initials become the subject's own instead of "CV". */
        const kind = el('tok-subject-kind')?.value;
        if (kind === 'realm' && el('tok-content')?.value === 'monogram') el('tok-content').value = 'realm_arms';
        const seal = el('tok-monogram');
        if (seal && (!seal.value || seal.value === 'CV')) {
          const words = val.split(/\s+/).filter(word => /^\p{Lu}/u.test(word));
          seal.value = (words.length ? words : [val]).slice(0, 2).map(word => [...word][0]).join('').toUpperCase();
        }
      }
      schedulePreview();
    });
    el('tok-portrait-file')?.addEventListener('change', event => {
      const file = event.target.files?.[0];
      if (file) uploadPortraitFile(file);
    });

    for (const id of [
      'tok-name', 'tok-subject-key', 'tok-content', 'tok-monogram', 'tok-font',
      'tok-ring', 'tok-ring-color', 'tok-bg-color', 'tok-banner',
      'tok-facing-on', 'tok-facing-deg', 'tok-status-on', 'tok-status-color', 'tok-size-px',
    ]) {
      el(id)?.addEventListener('input', schedulePreview);
      el(id)?.addEventListener('change', schedulePreview);
    }

    el('btn-open-token-composer')?.addEventListener('click', () => open({}));
  }

  function open(opts = {}) {
    wire();
    const held = typeof state !== 'undefined' ? state : globalThis.state;
    const world = opts.worldId || held?.activeWorldId || globalThis.currentWorldId || '';
    if (world !== composer.worldId) composer.selectedId = '';
    composer.worldId = world;
    const dlg = el('token-composer-dialog');
    if (!dlg) return;
    // Until the requested subject is loaded, no control can act on the
    // previous world's token. The close button stays available on error.
    setLoading(true);
    el('tok-delete').hidden = true;
    if (!dlg.open) dlg.showModal();
    loadData(opts, ++openRequest);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', wire);
  } else {
    wire();
  }

  return { open };
}));
