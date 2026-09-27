/* Places on the World map that open a scene, an article or a chapter.

   Hotspots are author data (world/world_hotspots.py). They show on the map
   as a category of the lore overlay, so clicking one opens the lore card;
   this module places new ones, edits them and follows them to their
   destination. */
(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldHotspots = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function() {
  'use strict';
  const KINDS = [['scene', 'Scene'], ['article', 'Codex article'], ['chapter', 'Manuscript chapter']];

  function describeTarget(target) {
    if (!target) return '';
    return target.kind === 'article' ? target.title : target.name;
  }

  function create(context) {
    const { document: doc, state } = context;
    let data = null;
    let armed = false;
    let draft = null;
    let busy = false;

    const node = id => doc.getElementById(id);
    const url = world => `/api/worlds/${encodeURIComponent(world)}/hotspots`;
    // Node tests build this module without a window; there the work simply
    // runs without the busy state.
    const trackWork = (task, options) => (typeof window !== 'undefined'
      && window.AtlasInteractionState?.track)
      ? window.AtlasInteractionState.track(document, task, options)
      : task();

    async function load() {
      const world = state.activeWorldId;
      if (!world) return null;
      const response = await fetch(`/api/worlds/${encodeURIComponent(world)}/hotspots`);
      const value = await response.json();
      if (!response.ok) throw Error(value.error || 'Hotspots could not be read.');
      if (state.activeWorldId === world) data = value;
      return value;
    }

    async function persist(pins) {
      const world = state.activeWorldId;
      const response = await fetch(`/api/worlds/${encodeURIComponent(world)}/hotspots`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ revision: data.revision, pins }),
      });
      const value = await response.json();
      if (!response.ok) throw Error(value.error || 'Hotspots could not be saved.');
      data = value;
      await context.refreshOverlay?.();
      return value;
    }

    let note = '';
    function status(text) {
      note = text;
      const target = node('hotspot-editor-status');
      if (target) target.textContent = text;
    }

    function setArmed(on) {
      armed = Boolean(on && state.activeWorldId);
      const button = node('btn-add-hotspot');
      button?.setAttribute('aria-pressed', String(armed));
      if (button) button.textContent = armed ? 'Choose its place…' : 'Hotspot';
      context.hint?.(armed ? 'Click the map where the hotspot goes · Escape cancels' : null);
    }

    function close() {
      draft = null;
      if (node('hotspot-editor')) context.closeCard?.();
    }

    function choicesFor(kind) {
      return (data?.choices?.[kind] || []);
    }

    function sameTarget(a, b) {
      return JSON.stringify(a) === JSON.stringify(b);
    }

    /* The editor is drawn in the World map's place card, which already
       shares the right edge with the other map panels. */
    function field(tag, attrs, parent) {
      const el = doc.createElement(tag);
      for (const [key, value] of Object.entries(attrs)) {
        if (key === 'text') el.textContent = value; else el.setAttribute(key, value);
      }
      parent.append(el);
      return el;
    }

    function render() {
      const body = node('lore-feature-body');
      if (!body || !draft) return;
      node('lore-feature-kind').textContent = 'Hotspot';
      node('lore-feature-name').textContent = draft.id ? 'Edit hotspot' : 'New hotspot';
      body.replaceChildren();
      const form = field('form', { id: 'hotspot-editor', class: 'hotspot-editor' }, body);
      form.addEventListener('submit', event => { event.preventDefault(); save(); });
      field('p', { class: 'lore-feature-meta', text:
        `${Math.abs(draft.lat).toFixed(2)}°${draft.lat >= 0 ? 'N' : 'S'} · ${Math.abs(draft.lon).toFixed(2)}°${draft.lon >= 0 ? 'E' : 'W'}` }, form);
      const labelRow = field('label', { text: 'Label ' }, form);
      const label = field('input', { id: 'hotspot-label', type: 'text', maxlength: '80', autocomplete: 'off' }, labelRow);
      label.value = draft.label || '';
      const kindRow = field('label', { text: 'Opens ' }, form);
      const kind = field('select', { id: 'hotspot-kind' }, kindRow);
      for (const [value, text] of KINDS) kind.append(new Option(text, value));
      kind.value = draft.kind;
      kind.addEventListener('change', () => {
        draft.label = label.value; draft.note = noteBox.value; draft.kind = kind.value; draft.target = null;
        render(); node('hotspot-kind')?.focus();
      });
      const targetRow = field('label', { text: 'Destination ' }, form);
      const target = field('select', { id: 'hotspot-target' }, targetRow);
      const options = choicesFor(draft.kind);
      if (!options.length) target.append(new Option('Nothing of this kind yet', ''));
      options.forEach((choice, index) => target.append(new Option(describeTarget(choice), String(index))));
      const current = options.findIndex(choice => sameTarget(choice, draft.target));
      target.value = current >= 0 ? String(current) : (options.length ? '0' : '');
      const noteRow = field('label', { text: 'Note (optional) ' }, form);
      const noteBox = field('textarea', { id: 'hotspot-note', rows: '2', maxlength: '500' }, noteRow);
      noteBox.value = draft.note || '';
      field('p', { id: 'hotspot-editor-status', role: 'status', text: note }, form);
      const actions = field('div', { class: 'lore-feature-actions' }, form);
      const saveButton = field('button', { type: 'submit', class: 'btn btn-primary btn-sm', text: 'Save hotspot' }, actions);
      saveButton.disabled = busy || !options.length;
      field('button', { type: 'button', class: 'btn btn-ghost btn-sm', text: 'Cancel' }, actions)
        .addEventListener('click', close);
      if (draft.id) {
        field('button', { type: 'button', class: 'btn btn-ghost btn-sm', text: 'Remove hotspot' }, actions)
          .addEventListener('click', remove);
      }
      context.showCard?.();
    }

    async function placeAt(lat, lon) {
      setArmed(false);
      try { await load(); } catch (error) { context.announce?.('failed', error.message); return; }
      draft = { id: null, label: '', lat, lon, kind: 'scene', target: null, note: '' };
      if (!choicesFor('scene').length) {
        draft.kind = KINDS.map(([kind]) => kind).find(kind => choicesFor(kind).length) || 'scene';
      }
      render();
      status('Name it and choose what it opens.');
      node('hotspot-label')?.focus();
    }

    async function edit(pinId) {
      try { await load(); } catch (error) { context.announce?.('failed', error.message); return; }
      const pin = data.pins.find(row => row.id === pinId);
      if (!pin) return;
      draft = { ...pin, kind: pin.target.kind };
      render();
      status(pin.available ? '' : 'Its destination has gone; choose another to keep it working.');
      node('hotspot-label')?.focus();
    }

    async function save() {
      if (!draft || busy) return;
      const label = node('hotspot-label').value.trim();
      draft.label = node('hotspot-label').value;
      draft.note = node('hotspot-note').value;
      const chosen = choicesFor(node('hotspot-kind').value)[Number(node('hotspot-target').value)];
      if (chosen) draft.target = chosen;
      if (!label) { status('Give the hotspot a label.'); node('hotspot-label').focus(); return; }
      if (!chosen) { status('Choose what it opens.'); return; }
      const pin = { id: draft.id || `hotspot_${Date.now().toString(36)}`, label,
        lat: draft.lat, lon: draft.lon, target: chosen };
      const note = node('hotspot-note').value.trim();
      if (note) pin.note = note;
      const pins = draft.id ? data.pins.map(row => (row.id === draft.id ? pin : strip(row)))
        : [...data.pins.map(strip), pin];
      // The form is not redrawn until the save settles: the button the
      // author pressed stays where it is and carries the spinner.
      busy = true;
      try {
        await trackWork(() => persist(pins), {
          control: node('hotspot-editor')?.querySelector('button[type="submit"]'),
          working: 'Saving…', region: node('hotspot-editor'),
          notice: { title: 'Still saving the hotspot',
            detail: 'The map overlay is redrawn once the hotspot is written.' } });
        busy = false;
        close();
        context.announce?.('completed', `Hotspot “${label}” saved.`);
      } catch (error) {
        status(error.message);
      } finally { busy = false; if (draft) render(); }
    }

    function strip(row) {
      const { available, ...pin } = row;
      return pin;
    }

    async function remove(event) {
      if (!draft?.id || busy) return;
      busy = true;
      try {
        await trackWork(() => persist(data.pins.filter(row => row.id !== draft.id).map(strip)), {
          control: event?.currentTarget, working: 'Removing…', region: node('hotspot-editor'),
          notice: { title: 'Still removing the hotspot',
            detail: 'The map overlay is redrawn once the hotspot is gone.' } });
        close();
        context.announce?.('completed', 'Hotspot removed.');
      } catch (error) { status(error.message); } finally { busy = false; }
    }

    function open(target, available = true) {
      if (!target) return;
      if (!available) {
        context.announce?.('unavailable', 'This hotspot’s destination has gone. Edit the hotspot to choose another.');
        return;
      }
      if (target.kind === 'scene') {
        context.navigate?.(`/scene-studio.html?scene=${encodeURIComponent(target.id)}`);
      } else if (target.kind === 'article') {
        context.openArticle?.(target);
      } else if (target.kind === 'chapter') {
        context.openChapter?.(target.book, target.chapter);
      }
    }

    function init() {
      node('btn-add-hotspot')?.addEventListener('click', () => setArmed(!armed));
      doc.addEventListener('keydown', event => {
        if (event.key === 'Escape' && armed) setArmed(false);
      });
    }

    return { init, load, placeAt, edit, open, close, setArmed, isArmed: () => armed,
      editing: () => Boolean(draft), url };
  }

  return { create, describeTarget };
}));
