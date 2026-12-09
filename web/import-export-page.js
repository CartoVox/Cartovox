/* The Import/Export page. Layer choices stay in #export-layers-form so the
   layer ZIP request is unchanged. Other ticked kinds reuse the export
   control that already writes that file. A chooser (a quote, a size, a
   format) is opened, not replaced. */
(function attachAtlasImportExportPage(root) {
  'use strict';
  const doc = root.document;
  if (!doc?.getElementById) return;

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
      if (box.dataset.exportFocus) {
        doc.getElementById(box.dataset.exportFocus)?.focus();
        continue;
      }
      if (box.dataset.exportUrl) {
        const worldId = root.AtlasImportExportWorld?.();
        if (!worldId) continue;
        root.open(box.dataset.exportUrl.replaceAll('{id}', encodeURIComponent(worldId)), '_blank');
        continue;
      }
      const setup = box.dataset.exportSetup === 'true';
      if (setup && openedSetup) continue;
      if (setup) openedSetup = true;
      const button = doc.getElementById(box.dataset.exportButton || '');
      button?.click();
    }
  }

  function open(options = {}) {
    const host = dialog();
    if (!host || host.open) return;
    const ticks = new Set(options.ticks || []);
    for (const box of host.querySelectorAll('input[data-kind]')) {
      box.checked = ticks.has(box.dataset.kind);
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
    if (!layers && chosen.length) host?.close();
    queueMicrotask(() => run(chosen));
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
      if (button.dataset.importTarget) doc.getElementById(button.dataset.importTarget)?.click();
      else doc.querySelector(button.dataset.importSelector)?.click();
    });
  });

  root.AtlasImportExport = Object.freeze({ open });
}(typeof globalThis !== 'undefined' ? globalThis : this));
