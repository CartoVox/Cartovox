/* Author-facing names for the server's existing job kinds. */
(function attachAtlasJobPresentation(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasJobPresentation = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const ATLAS_KINDS = new Set(['atlas_deferred', 'atlas_variants', 'atlas_unlabelled']);
  const OPERATIONS = Object.freeze({
    generation: ['Simulating the world', 'World ready', 'Generation failed', 'Run cancelled'],
    city_plans: ['Drawing city plans', 'City plans ready', 'City drawing failed', 'City drawing stopped'],
    resimulate: ['Re-simulating the world', 'World updated', 'Re-simulation failed', 'Re-simulation stopped'],
    restore: ['Restoring a revision', 'Revision restored', 'Revision restore failed', 'Revision restore stopped'],
    erosion: ['Applying erosion', 'Erosion complete', 'Erosion failed', 'Erosion stopped'],
    resolution_upgrade: ['Building full resolution', 'Full-resolution world ready', 'Resolution upgrade failed', 'Resolution upgrade stopped'],
    render_studio: ['Rendering a map', 'Map render ready', 'Map rendering failed', 'Map rendering stopped'],
  });
  const ATLAS = ['Rendering the atlas', 'Atlas ready', 'Atlas rendering failed', 'Atlas rendering stopped'];

  function describe(job = {}) {
    const atlas = ATLAS_KINDS.has(job.kind);
    const sheets = atlas || job.kind === 'city_plans' || job.kind === 'render_studio';
    const labels = atlas ? ATLAS : OPERATIONS[job.kind] || OPERATIONS.generation;
    const deferred = Number(job.outputs?.atlas_render?.deferred?.length
      ?? job.atlas_deferred_count ?? 0);
    const status = job.status || 'running';
    let title = status === 'completed' ? labels[1]
      : status === 'failed' ? labels[2]
      : status === 'cancelled' ? labels[3] : labels[0];
    if (status === 'queued') title = `Waiting · ${labels[0].toLowerCase()}`;
    if (status === 'completed' && atlas && deferred) title = 'Atlas partially ready';
    return {
      title, atlas, sheets,
      completed: atlas
        ? deferred
          ? `${deferred} atlas plate${deferred === 1 ? '' : 's'} remain deferred. Completed sheets are saved; render the rest later from CartoVox.`
          : 'Requested atlas sheets are saved. View them in CartoVox; the simulation was not re-run.'
        : job.kind === 'city_plans'
          ? 'City plans are saved. View them in CartoVox; the simulation was not re-run.'
          : 'Requested outputs are saved.',
      recovery: sheets
        ? 'Completed sheets remain saved. Review the error and retry the rendering action.'
        : 'Review the error and saved output status before retrying. Your recipe remains available.',
      openLabel: atlas || job.kind === 'city_plans' ? 'View in CartoVox' : 'Open in studio',
      destination: atlas || job.kind === 'city_plans' ? 'atlas' : 'studio',
    };
  }
  return { describe };
}));
