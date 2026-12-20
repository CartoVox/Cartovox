'use strict';
/* Settings, Performance: how many cores a build may use, whether it
   gives way to the author's other programs, and the map pace
   (world/performance.py). They belong to the computer, so the local server
   keeps them beside the memory allowance. None of them changes a world:
   the same seed builds the same world on one core or all of them. */
(function () {
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // The Settings markup arrives on first open and may be mounted again.
  const bound = new WeakSet();

  function mount() {
    const cores = document.getElementById('settings-build-cores-select');
    const coresNote = document.getElementById('settings-build-cores-note');
    const priority = document.getElementById('settings-build-priority-select');
    const priorityNote = document.getElementById('settings-build-priority-note');
    const quiet = document.getElementById('btn-settings-quiet-builds');
    const pace = document.getElementById('settings-map-pace-select');
    const paceNote = document.getElementById('settings-map-pace-note');
    const paceHint = 'Adaptive follows free memory and uses every core. Quiet uses one core and the smallest caches. Balanced uses half the cores. Unleashed uses every core and the largest caches. A world is the same at any pace.';
    if (!cores || !coresNote || !priority || !priorityNote || !pace || !paceNote || bound.has(cores)) return;
    bound.add(cores);
    let state = null;
    const presets = document.querySelectorAll('[data-pace]');
    const preset = key => ({map_pace:key, build_cores:null, memory_allowance_gb:null,
      build_priority:key === 'quiet' ? 'background' : 'normal'});
    presets.forEach(button => {
      button.disabled = true;
      button.addEventListener('click', () => send(preset(button.dataset.pace), paceNote, t('The pace setting was not saved')));
    });

    function fill(value) {
      state = value;
      const total = Math.max(1, Number(value.processors) || 1);
      const rows = [new Option(t('Automatic: all {count} cores', { count: total }), '')];
      for (let count = total; count >= 1; count -= 1) {
        rows.push(new Option(count === 1 ? t('1 core') : t('{count} cores', { count }), String(count)));
      }
      cores.replaceChildren(...rows);
      cores.value = value.build_cores ? String(value.build_cores) : '';
      cores.disabled = Boolean(value.cores_override);
      const using = Number(value.usable_cores) || total;
      coresNote.textContent = value.cores_override
        ? t('Set for this session by CARTOVOX_BUILD_CORES: builds use {count} of {total} cores.', { count: using, total })
        : using < total
          ? t('Builds use {count} of {total} cores. Your other programs keep the rest; a build takes longer. The world it makes is the same.', { count: using, total })
          : t('Builds use every core: the fastest builds, and the computer is busy while one runs. Fewer cores leave room for other programs; the world is the same either way.');
      priority.value = value.build_priority || 'normal';
      const effect = value.priority_in_effect || 'normal';
      priorityNote.textContent = priority.value === 'background'
        ? t('Builds give way to your other programs, so the computer stays responsive; a build takes longer while something else is busy.')
        : t('Builds run beside your other programs as equals: the quickest builds.');
      if (effect !== priority.value) {
        priorityNote.textContent += ` ${t('This applies the next time CartoVox starts.')}`;
      }
      if (quiet) {
        const half = Math.max(1, Math.floor(total / 2));
        quiet.disabled = Boolean(value.cores_override)
          || (Number(value.build_cores) === half && priority.value === 'background');
      }
      pace.value = value.map_pace || 'adaptive';
      paceNote.textContent = t(paceHint);
      presets.forEach(button => {
        const key = button.dataset.pace;
        button.disabled = Boolean(value.cores_override);
        button.setAttribute('aria-pressed', String(key === pace.value && !value.build_cores &&
          !value.memory_allowance_gb && priority.value === preset(key).build_priority));
      });
    }

    async function send(body, note, failed) {
      cores.disabled = priority.disabled = pace.disabled = true;
      if (quiet) quiet.disabled = true;
      presets.forEach(button => { button.disabled = true; });
      note.textContent = t('Saving…');
      try {
        const response = await fetch('/api/performance', {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
        const value = await response.json();
        if (!response.ok) throw Error(value.error || failed);
        window.dispatchEvent(new CustomEvent('cartovox:performance-changed', {detail:value}));
      } catch (error) {
        if (state) fill(state);
        note.textContent = error.message;
      } finally {
        cores.disabled = Boolean(state?.cores_override);
        priority.disabled = false;
        pace.disabled = false;
      }
    }

    cores.addEventListener('change', () => send(
      {build_cores: cores.value ? Number(cores.value) : null}, coresNote, t('The cores setting was not saved')));
    priority.addEventListener('change', () => send(
      {build_priority: priority.value}, priorityNote, t('The priority was not saved')));
    pace.addEventListener('change', () => send(
      {map_pace: pace.value}, paceNote, t('The pace was not saved')));
    quiet?.addEventListener('click', () => {
      const total = Math.max(1, Number(state?.processors) || 1);
      send({build_cores: Math.max(1, Math.floor(total / 2)), build_priority: 'background'},
           priorityNote, t('The quiet settings were not saved'));
    });

    window.addEventListener('cartovox:performance-changed', event => { if (event.detail) fill(event.detail); });
    (async () => {
      try {
        const response = await fetch('/api/performance', {cache: 'no-store'});
        const value = await response.json();
        if (!response.ok) throw Error(value.error || t('The build settings could not be read'));
        fill(value);
      } catch (error) {
        coresNote.textContent = error.message;
      }
    })();
  }

  window.addEventListener('atlas:settings-mounted', mount);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount);
  else mount();
}());
