/* The Import/Export page. Layer choices stay in #export-layers-form so the
   layer ZIP request is unchanged. Other ticked kinds reuse the export
   control that already writes that file. A chooser (a quote, a size, a
   format) is opened, not replaced. */
(function attachAtlasImportExportPage(root) {
  'use strict';
  const doc = root.document;
  if (!doc?.getElementById) return;
  const t = (key, vars) => (root.AtlasInterfaceLanguage?.t?.(key, vars) ?? key);

  let submittedBody = '';

  function pickerBody() {
    const row = doc.getElementById('import-export-ring-row');
    return row && !row.hidden ? doc.getElementById('import-export-ring-select')?.value || '' : '';
  }

  function selectedBody() {
    return dialog()?.open ? pickerBody() : submittedBody;
  }

  function dialog() {
    return doc.getElementById('import-export-page');
  }

  function selected() {
    const host = dialog();
    return host ? [...host.querySelectorAll('input[data-kind]:checked')] : [];
  }

  function run(chosen) {
    let openedSetup = false;
    for (const box of chosen) {
      if (box.dataset.exportRecipe === 'true') {
        doc.getElementById('import-export-world-recipe')?.click();
        continue;
      }
      if (box.dataset.exportFocus === 'manuscript-export') {
        root.AtlasImportExportDestination('chapter-export');
        continue;
      }
      if (box.dataset.exportUrl) {
        const worldId = root.AtlasImportExportWorld?.();
        if (!worldId) continue;
        let url = box.dataset.exportUrl.replaceAll('{id}', encodeURIComponent(worldId));
        if (submittedBody) {
          url += `${url.includes('?') ? '&' : '?'}ring=${encodeURIComponent(submittedBody)}`;
        }
        root.open(url, '_blank');
        continue;
      }
      const setup = box.dataset.exportSetup === 'true';
      if (setup && openedSetup) continue;
      if (setup) openedSetup = true;
      const button = doc.getElementById(box.dataset.exportButton || '');
      button?.click();
    }
  }

  function syncRingSystem() {
    const ringRow = doc.getElementById('import-export-ring-row');
    const ringSel = doc.getElementById('import-export-ring-select');
    const sheetRow = doc.getElementById('import-export-ring-sheet-row');
    const system = root.AtlasImportExportRingSystem?.() || null;
    const rings = system?.planet ? [system.planet, ...system.rings] : (system?.rings || []);
    const isSystem = rings.length >= 2;
    if (ringRow) {
      ringRow.hidden = !isSystem;
      const ringLegend = ringRow.querySelector('legend');
      if (ringLegend) {
        const labelKey = system?.planet ? 'Body to export' : 'Ring to export';
        ringLegend.dataset.i18n = labelKey;
        ringLegend.textContent = t(labelKey);
      }
    }
    if (sheetRow) sheetRow.hidden = !isSystem;
    if (ringSel) {
      const tip = t(system?.planet
        ? 'Choose whether to export the planet or its habitat ring.'
        : 'Choose which ring in this system to export.');
      ringSel.setAttribute('aria-label', t(system?.planet ? 'Body to export' : 'Ring to export'));
      ringSel.setAttribute('data-tip', tip);
      ringSel.removeAttribute('title');
      ringSel.replaceChildren();
      if (isSystem) {
        for (const ring of rings) {
          const opt = doc.createElement('option');
          opt.value = ring.id;
          opt.textContent = ring.name || ring.id;
          if (ring.id === system.active_ring_id) opt.selected = true;
          ringSel.append(opt);
        }
      }
    }
  }

  function syncFormats() {
    const host = dialog();
    const body = pickerBody();
    for (const box of host.querySelectorAll('input[data-kind]')) {
      const unavailable = root.AtlasImportExportNeedsGlobe?.(box.dataset.exportButton, body);
      if (unavailable || box.dataset.sheetDisabled) {
        box.disabled = Boolean(unavailable);
        const label = box.closest('label');
        if (unavailable) {
          box.checked = false;
          box.dataset.sheetDisabled = 'true';
          label.dataset.tip = t('Not on flat worlds yet');
        } else {
          delete box.dataset.sheetDisabled;
          delete label.dataset.tip;
        }
      }
    }
  }

  doc.getElementById('import-export-ring-select')?.addEventListener('change', syncFormats);

  // Keep one set of controls. In particular, an import must not submit
  // the layer form or drop its selection while switching between modes.
  function switchMode(mode) {
    const host = dialog();
    for (const button of host.querySelectorAll('[data-transfer]')) {
      const active = button.dataset.transfer === mode;
      button.classList.toggle('btn-primary', active);
      button.classList.toggle('btn-secondary', !active);
      button.setAttribute('aria-pressed', String(active));
      doc.getElementById(button.getAttribute('aria-controls')).hidden = !active;
    }
  }

  function prepareImports(host) {
    const inputs = doc.getElementById('transfer-import');
    if (!inputs || inputs.childElementCount) return;
    for (const button of host.querySelectorAll('[data-import-target], [data-import-selector]')) {
      const row = button.closest('.import-export-kind');
      const entry = doc.createElement('div');
      entry.className = 'import-export-kind';
      entry.dataset.importKind = row.querySelector('[data-kind]').dataset.kind;
      if (row.dataset.importSurface) entry.dataset.importSurface = row.dataset.importSurface;
      const caption = row.querySelector('label span').cloneNode(true);
      entry.append(caption, button);
      inputs.append(entry);
    }
    for (const button of host.querySelectorAll('[data-transfer]')) {
      button.addEventListener('click', () => switchMode(button.dataset.transfer));
    }
  }

  function open(options = {}) {
    const host = dialog();
    if (!host || host.open) return;
    prepareImports(host);
    switchMode(options.mode === 'import' ? 'import' : 'export');
    syncRingSystem();
    const note = doc.getElementById('import-export-why-rebuild');
    if (note) {
      note.dataset.i18n = root.AtlasFlatSheet
        ? 'Save only the terrain. Importing it simulates a new world. Use Project backup to keep this world.'
        : "The simulator's own pack. Bring the world back with the project backup.";
      note.textContent = t(note.dataset.i18n);
    }
    syncFormats();
    const ticks = new Set(options.ticks || []);
    for (const box of host.querySelectorAll('input[data-kind]')) {
      const noGlobe = box.dataset.kind === 'turntable' && Boolean(root.AtlasFlatSheet);
      if (box.dataset.kind === 'turntable') box.closest('label').hidden = noGlobe;
      box.checked = !noGlobe && !box.dataset.sheetDisabled && ticks.has(box.dataset.kind);
    }
    if (options.returnFocus) host.dataset.returnFocus = options.returnFocus;
    else delete host.dataset.returnFocus;
    if (options.preset) {
      host.querySelector(`[data-layer-preset="${options.preset}"]`)?.click();
    } else if (options.clearLayers) {
      for (const input of host.querySelectorAll('input[name="layer"]')) input.checked = false;
      doc.getElementById('export-layers-form')?.dispatchEvent(new Event('change', { bubbles: true }));
    }
    host.dispatchEvent(new Event('change', { bubbles: true }));
    host.showModal();
  }

  const form = doc.getElementById('export-layers-form');
  form?.addEventListener('submit', () => {
    const layers = form.querySelector('input[name="layer"]:checked');
    const chosen = selected();
    const host = dialog();
    const body = pickerBody();
    if (!layers && chosen.length) host?.close();
    queueMicrotask(() => {
      submittedBody = body;
      try { run(chosen); } finally { submittedBody = ''; }
    });
  });

  dialog()?.addEventListener('click', event => {
    const button = event.target.closest?.('[data-import-target], [data-import-selector]');
    if (!button) return;
    event.preventDefault();
    const source = button.dataset.importSource;
    if (source) {
      const select = doc.getElementById('writing-import-source');
      if (select) select.value = source;
    }
    const host = dialog();
    host?.close();
    queueMicrotask(() => {
      const row = button.closest('.import-export-kind');
      const kind = row?.dataset.importKind;
      if (kind === 'lexicon' || kind === 'manuscript') root.AtlasImportExportDestination(kind === 'lexicon' ? kind : 'chapter-import');
      else {
        // Open the native file chooser while this click still has user
        // activation. Its result and any retry instructions belong on the
        // original import form, even when the author started on the map.
        if (button.dataset.importTarget) doc.getElementById(button.dataset.importTarget)?.click();
        else doc.querySelector(button.dataset.importSelector)?.click();
        if (row?.dataset.importSurface) {
          const destination = row.dataset.importSurface;
          // The first-run chooser sits over Advanced. As with a palette
          // deep link, keep the current brief and expose the retry form.
          if (destination === 'recipes') {
            Promise.resolve(root.switchTab('explorer')).then(() => {
              if (doc.getElementById('create-start')?.getClientRects().length) {
                doc.getElementById('create-start-skip')?.click();
              }
              return root.AtlasImportExportDestination(destination);
            });
          } else root.AtlasImportExportDestination(destination);
        }
      }
    });
  });

  root.AtlasImportExport = Object.freeze({ open, selectedBody });
}(typeof globalThis !== 'undefined' ? globalThis : this));
