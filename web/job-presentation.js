/* Author-facing names for the server's existing job kinds. */
(function attachAtlasJobPresentation(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasJobPresentation = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const ATLAS_KINDS = new Set(['atlas_deferred', 'atlas_variants', 'atlas_unlabelled']);
  /* Background plate drawing gives way to what the author asks for next: a
     search or a build starts beside it and the plates pause until it is
     done (world/jobs.py YIELDING_KINDS), so it holds no control back. */
  const YIELDING_KINDS = new Set(['atlas_deferred', 'atlas_variants']);
  const yieldsToAuthor = kind => YIELDING_KINDS.has(String(kind || ''));
  const OPERATIONS = Object.freeze({
    generation: ['Building your world', 'Map saved', 'The world could not be built', 'Build stopped'],
    city_plans: ['Drawing city plans', 'City plans ready', 'City drawing failed', 'City drawing stopped'],
    resimulate: ['Rebuilding the world', 'World rebuilt', 'The rebuild failed', 'Rebuild stopped'],
    version_update: ['Updating to this version', 'World updated', 'Update failed', 'Update stopped'],
    restore: ['Restoring a revision', 'Revision restored', 'Revision restore failed', 'Revision restore stopped'],
    erosion: ['Applying erosion', 'Erosion complete', 'Erosion failed', 'Erosion stopped'],
    climate: ['Applying the climate change', 'Climate change applied', 'Climate change failed', 'Climate change stopped'],
    resolution_upgrade: ['Building the world in full detail', 'Full-detail world ready', 'The full-detail build failed', 'Full-detail build stopped'],
    render_studio: ['Rendering a map', 'Map render ready', 'Map rendering failed', 'Map rendering stopped'],
    trade_history: ['Growing trade…', 'Trade preview ready', 'Trade preview failed', 'Trade preview stopped'],
    living_history: ['Running history', 'History written', 'History run failed', 'History run stopped'],
    atlas_pdf: ['Binding the atlas PDF', 'Atlas PDF ready', 'Atlas export failed', 'Atlas export stopped'],
    animation_export: ['Exporting saved frames', 'Animation ready', 'Animation export failed', 'Animation export stopped'],
    continent_map: ['Building a continent map', 'Continent map ready', 'Continent map failed', 'Continent map stopped'],
    // A continent's Fine or Finest tiles where the author looked.
    continent_detail: ['Adding finer detail to a continent', 'Finer detail ready', 'Finer detail failed', 'Finer detail stopped'],
    // The Slope Detail Curve (slope-detail-curve.js): finer cells where a
    // flat world's ground is steep, on one continent map or the whole world.
    continent_slope_detail: ['Adding slope detail to a continent', 'Slope detail ready', 'Slope detail failed', 'Slope detail stopped'],
    world_slope_detail: ['Rebuilding the world with slope detail', 'World map rebuilt with slope detail', 'Slope detail rebuild failed', 'Slope detail rebuild stopped'],
    // A region map's build or update after an edit: the world is not simulated again.
    region_map: ['Building the region map', 'Region map ready', 'Region map failed', 'Region map stopped'],
    large_map_export: ['Exporting a large map', 'Large map ready', 'Large map export failed', 'Large map export stopped'],
    seasonal_plates: ['Exporting seasonal plates', 'Seasonal plates ready', 'Seasonal plates export failed', 'Seasonal plates export stopped'],
    web_export: ['Making a web map or website', 'Web export ready', 'Web export failed', 'Web export stopped'],
  });
  const ATLAS = ['Drawing the atlas plates', 'Atlas ready', 'Atlas rendering failed', 'Atlas rendering stopped'];
  /* A disc world's map is its disc (world/region_generation.run_job sets the
     job's subject): the author never sees a region or the globe under it. */
  const DISC_MAP = ['Building the disc map', 'Disc map ready', 'Disc map failed', 'Disc map stopped'];
  /* Jobs that build a world. Queued, they have not begun simulating, so the
     title says they are waiting to build rather than naming a phase. */
  const BUILDS = new Set(['generation', 'resimulate', 'world_recovery', 'version_update', 'resolution_upgrade',
    'restore']);

  /* Jobs whose window is the full-screen reveal: the world (or its disc,
     region or continent map) forming stage by stage, rather than a dialog
     with a log. Everything else (an atlas, a render, an export) keeps the
     compact window. */
  const REVEALS = new Set(['generation', 'resimulate', 'world_recovery', 'version_update',
    'resolution_upgrade', 'erosion', 'climate', 'civilisation', 'region_map', 'continent_map',
    'restore']);
  /* Of those, the ones that end on a world opened on its map, where the
     reveal offers the three first things to do with it. */
  const NEXT_STEPS = new Set(['generation', 'resimulate', 'world_recovery', 'version_update',
    'resolution_upgrade', 'erosion', 'climate', 'civilisation', 'restore']);

  /* The stages a world passes through as the reveal tells them. The first
     six are the ladder under the picture; the last three are said in the
     line but stay on the ladder's last rung (the world is formed by then;
     what remains is drawing it). */
  const STAGES = Object.freeze([
    { key: 'plates', name: 'Tectonic plates', line: 'The plates drift and the first land rises' },
    { key: 'relief', name: 'Relief', line: 'Mountains lift and the coasts take shape' },
    { key: 'climate', name: 'Climate', line: 'Winds carry the rain across the land' },
    { key: 'rivers', name: 'Rivers', line: 'Rivers find their way to the sea' },
    { key: 'biomes', name: 'Biomes', line: 'Forests, grasslands and deserts take root' },
    { key: 'peoples', name: 'Peoples', line: 'Peoples settle, roads join their towns and places take names' },
    { key: 'maps', line: 'The maps are drawn' },
    { key: 'atlas', line: 'The atlas plates are painted' },
    { key: 'finish', line: 'Final touches' },
  ]);
  const LADDER = 6;
  /* The step a job reports (English, as the server keeps it) -> its stage.
     Every pipeline is covered: a globe's phases (world/progress.py), a
     flat world's (world/flat_world.py), a region's and a disc's tiles and
     peoples (world/region_generation.py, world/region_peoples.py) and a
     continent's (world/continent_generation.py). First match wins, so the
     specific patterns come first; a step that matches none keeps the stage. */
  const STAGE_RULES = Object.freeze([
    ['plates', /^measuring the continent/i],
    ['finish', /visual styles|vector exports|^checking the|^done$|is ready$|^finished/i],
    ['atlas', /atlas plate|\bplate \d+ of \d+|atlas plan/i],
    ['maps', /data maps|^maps$|novel handbooks/i],
    ['peoples', /civili[sz]ation|impossible layer|fantasy|roads|realms|sea lanes|naming|names|dossier|lore|peoples|towns|baronies|lives by|hearths/i],
    ['biomes', /biome|classifying the ground|forests|soils|resources|canopy/i],
    ['rivers', /hydrology|final terrain|rivers|lakes|water routing/i],
    ['climate', /^climate|sunlight|\brain|winds/i],
    ['relief', /sculpt|glacial|measuring the ground|building step|building the continent|erosion|terrain/i],
    ['plates', /tectonic|plates|reading the world|starting|preparing|initiali[sz]/i],
  ]);
  /* A provisional picture says how far the world has come at least
     (world/live_preview.py FRAMES), even when the step line lags it. */
  const FRAME_FLOOR = Object.freeze({ relief: 1, climate: 2, biomes: 4, map: 6 });

  /* Where the reveal stands: the stage's index (never going back from
     ``floor``, the index it last showed), its plain line, and the ladder's
     rungs as done, current or to come. */
  function buildStage(job = {}, floor = 0) {
    const step = String(job.current_step || '').trim();
    const rule = STAGE_RULES.find(([, pattern]) => pattern.test(step));
    let index = rule ? STAGES.findIndex(stage => stage.key === rule[0]) : 0;
    index = Math.max(index, Number(floor) || 0, FRAME_FLOOR[job.live_preview?.stage] || 0);
    if (job.status === 'completed') index = STAGES.length - 1;
    const stage = STAGES[index];
    const rung = Math.min(index, LADDER - 1);
    return {
      key: stage.key,
      index,
      line: t(stage.line),
      ladder: STAGES.slice(0, LADDER).map((item, at) => ({
        key: item.key,
        name: t(item.name),
        state: job.status === 'completed' || at < rung ? 'done' : at === rung ? 'current' : 'next',
      })),
    };
  }

  /* The time left as one plain sentence for the reveal, and honest about
     what it knows: nothing before the run has a pace ("Measuring…"), the
     preflight's band until a phase has finished, a rough guess said so,
     and a run past its estimate said so rather than "0s left". */
  function plainTimeLeft(job = {}) {
    if (!job || job.status === 'queued') return '';
    const range = Array.isArray(job.eta_range) && job.eta_range.length === 2
      ? job.eta_range.map(Number) : null;
    if (range && range.every(Number.isFinite) && range[1] > 0) {
      return `${t('About {time} left', { time: durationRange(range[0], range[1]) })} · ${t('a first guess')}`;
    }
    const eta = Number(job.eta);
    if (job.eta === null || job.eta === undefined || !Number.isFinite(eta)) {
      return t('Measuring how long this will take');
    }
    if (eta <= 0) return Number(job.progress) >= 99.5 ? t('Almost done') : t('Taking a little longer than expected');
    const said = eta < 45 ? t('Less than a minute left')
      : eta < 90 ? t('About a minute left')
        : eta < 3600 ? t('About {count} minutes left', { count: Math.round(eta / 60) })
          : t('About {hours} h {minutes} min left',
            { hours: Math.floor(eta / 3600), minutes: Math.round((eta % 3600) / 60) });
    return job.eta_confidence === 'low' ? `${said} · ${t('a rough guess')}` : said;
  }

  /* A campaign's player atlas is drawn like the author's but is not the
     author's atlas: it is downloaded from the campaign, not viewed in Atlas. */
  function describePlayerAtlas(job) {
    const status = job.status || 'running';
    const result = job.outputs?.player_atlas || {};
    const deferred = Number(result.deferred?.length || 0);
    const paused = result.state === 'stopped';
    const title = t(status === 'queued' ? 'Waiting · drawing the player atlas'
      : status === 'failed' ? 'Player atlas failed'
      : status === 'cancelled' || paused ? 'Player atlas stopped'
      : status === 'completed' ? (deferred ? 'Player atlas partially ready' : 'Player atlas ready')
      : 'Drawing the player atlas');
    return {
      title, atlas: false, sheets: true,
      completed: paused
        ? t('Drawn plates are kept; download again to carry on.')
        : deferred
          ? t(deferred === 1
            ? '{count} plate did not fit in memory and was left out. Download it from the campaign, or try again for smaller plates.'
            : '{count} plates did not fit in memory and were left out. Download it from the campaign, or try again for smaller plates.',
          { count: deferred })
          : t('Download it from the campaign.'),
      recovery: t('Drawn plates are kept; download again to retry.'),
      openLabel: t('Open campaign'),
      destination: 'campaign',
    };
  }

  /* "Waiting · building a continent map": English lowers the job's name
     inside the line; a translated name keeps its own capitals (German
     nouns, for one). */
  function waitingFor(label) {
    const said = t(label);
    return said === label ? label.toLowerCase() : said;
  }

  // Both surfaces use the job's own identity, including after reattachment.
  function buildIdentity(job) {
    if (job.kind !== 'generation' || (!job.world_id && !job.world_name)) return '';
    const phase = job.status === 'queued' ? t('Queued')
      : job.status === 'completed' ? t('Complete')
      : ['failed', 'cancelled', 'interrupted'].includes(job.status) ? t('Interrupted')
      : job.atlas_phase || ['maps', 'atlas', 'finish'].includes(buildStage(job).key) ? t('Drawing') : t('Calculating');
    return [job.world_name || job.world_id, phase].filter(Boolean).join(' · ');
  }

  function buildNotice(job) {
    const cancel = job.cancellable && !job.atlas_phase && ['queued', 'running'].includes(job.status)
      ? t('Cancel keeps your brief and earlier worlds. The unfinished world goes to the Trash.') : '';
    return [earthResult(job.subject), cancel].filter(Boolean).join(' ');
  }

  function earthResult(subject) {
    if (subject === 'observed') return t('Observed Earth') + ' · ' +
      t('Terrain, climate, rivers, lakes and land cover come from Earth data. Peoples, settlements and history are generated.') +
      ' ' + t('Fantasy features are off. Physical features keep their real names.');
    if (subject === 'generated' || subject === 'named') return t('Simulated Earth') + ' · ' +
      t('Elevation is measured. Climate, rivers, peoples and history are simulated. Observed layers are off.');
    return '';
  }

  function describe(job = {}) {
    if (job.kind === 'player_atlas') return describePlayerAtlas(job);
    const atlas = ATLAS_KINDS.has(job.kind);
    const sheets = atlas || ['city_plans', 'render_studio', 'continent_map', 'continent_detail', 'continent_slope_detail']
      .includes(job.kind);
    const labels = atlas ? ATLAS
      : job.kind === 'region_map' && job.subject === 'disc' ? DISC_MAP
        : OPERATIONS[job.kind] || OPERATIONS.generation;
    const deferred = Number(job.outputs?.atlas_render?.deferred?.length
      ?? job.atlas_deferred_count ?? 0);
    const status = job.status || 'running';
    let title = t(status === 'completed' ? labels[1]
      : status === 'failed' ? labels[2]
      : status === 'cancelled' ? labels[3] : labels[0]);
    if (status === 'queued') {
      title = BUILDS.has(job.kind || 'generation') ? t('Waiting to build')
        : t('Waiting · {job}', { job: waitingFor(labels[0]) });
    }
    if (status === 'completed' && atlas && deferred) title = t('Atlas partially ready');
    /* A continent or region map is kept with its world, in Continents &
       regions, not in the Library (a disc's map is a world of its own). */
    const closer = job.kind === 'continent_map'
      || (job.kind === 'region_map' && job.subject !== 'disc');
    /* A finished large map is a file to save, not a world to open: the
       dock and Details offer its download (world/large_maps.file_record),
       wherever the author has gone since. */
    const file = job.kind === 'large_map_export' && job.outputs?.large_map?.url
      ? { url: String(job.outputs.large_map.url), name: String(job.outputs.large_map.name || '') }
      : job.kind === 'seasonal_plates' && job.outputs?.seasonal_plates?.zip_url
        ? { url: String(job.outputs.seasonal_plates.zip_url), name: String(job.outputs.seasonal_plates.zip_name || '') }
        : job.kind === 'web_export' && job.outputs?.web_export?.url
          ? { url: String(job.outputs.web_export.url), name: String(job.outputs.web_export.name || '') }
          : null;
    const kind = job.kind || 'generation';
    return {
      title, atlas, sheets, closer, file,
      ...(kind === 'generation' && job.kind ? { identity: buildIdentity(job) } : {}),
      reveal: REVEALS.has(kind),
      nextSteps: NEXT_STEPS.has(kind),
      completed: atlas
        ? deferred
          ? t(deferred === 1
            ? '{count} atlas plate remain deferred. Completed sheets are saved; render the rest later from Atlas.'
            : '{count} atlas plates remain deferred. Completed sheets are saved; render the rest later from Atlas.',
          { count: deferred })
          : t('Atlas sheets saved; the simulation was not re-run.')
        : job.kind === 'city_plans'
          ? t('City plans saved; the simulation was not re-run.')
          : job.kind === 'trade_history'
            ? t('Trade preview ready')
          : job.kind === 'living_history'
            ? t('Scrub the Chronicle\'s years to watch the borders move.')
            : job.kind === 'large_map_export'
              ? t('Download it here, or again from Export › Large map on the same map.')
              : job.kind === 'seasonal_plates'
                ? t('Twelve monthly plates and a looping GIF are ready to download.')
                : closer
                ? t('Saved with this world. Open it now, or later from Tools › Continents & regions.')
                : t('Saved.'),
      /* A rebuild that failed after it began writing puts its world back
         (world/publication_rollback.py), so nothing needs recovering. */
      recovery: t(job.failure?.kind === 'world_unchanged' ? 'The world is as it was before this rebuild; nothing was lost.'
        : job.kind === 'animation_export' ? 'Previous animations are kept. Retry from the source’s Export animation controls.'
        : job.kind === 'large_map_export' ? 'Nothing was kept. Export it again from the same map.'
        : job.kind === 'seasonal_plates' ? 'Previous exports are kept. Retry from Export › Seasonal plates.'
        : job.kind === 'web_export' ? 'Export it again; map tiles already drawn are kept.'
        : job.kind === 'atlas_pdf' ? 'The previous PDF is kept. Review freshness and retry from Export.' : sheets
          ? 'Completed sheets remain saved.'
          : 'Your recipe is kept.'),
      openLabel: t(file ? 'Download' : atlas || job.kind === 'city_plans' ? 'View in Atlas' : 'Open the map'),
      destination: file ? 'download' : atlas || job.kind === 'city_plans' ? 'atlas' : 'studio',
    };
  }
  /* Why a running job might look stuck, in one place for the build window and
     the background dock. A run that has said nothing for three minutes, or a
     machine nearly out of memory, gets a sentence; a healthy run gets none.
     It never stops anything: a Full build can legitimately go quiet. */
  const WORKER_IDLE_WARNING_SECONDS = 180;
  function workerWarning(worker, { dock = false } = {}) {
    if (!worker || typeof worker !== 'object') return '';
    const idle = Math.max(0, Number(worker.idle_seconds || 0));
    const available = Number(worker.available_bytes || 0);
    const total = Number(worker.total_bytes || 0);
    if (total > 0 && available < Math.max(1e9, total * 0.04)) {
      return t('Memory is nearly full; the machine may be paging. Close other apps or choose Draft plates.');
    }
    if (idle >= WORKER_IDLE_WARNING_SECONDS) {
      // The progress dock has no log of its own; its Details opens it.
      return dock
        ? t('Nothing has been reported for a while. If the worker is idle too, copy the log from Details into a report.')
        : t('Nothing has been reported for a while. If the worker is idle too, copy the log from this dialog into a report.');
    }
    return '';
  }
  /* "2–4 min": the band a build quotes before it has a pace of its own.
     Whole minutes, as the preflight rounds its own band. */
  function durationRange(low, high) {
    const lo = Math.max(0, Math.round(Number(low) || 0));
    const hi = Math.max(lo, Math.round(Number(high) || 0));
    if (hi < 90) return lo === hi ? `${hi}s` : `${lo}–${hi}s`;
    if (hi < 3600) {
      const first = Math.max(1, Math.floor(lo / 60));
      const last = Math.max(first, Math.ceil(hi / 60));
      return first === last ? `${last} min` : `${first}–${last} min`;
    }
    const hours = value => (Math.round(value / 360) / 10).toString();
    return `${hours(lo)}–${hours(hi)} h`;
  }

  /* What the build window and the dock say about the time left, as parts
     ("about 2–4 min left", "low-confidence estimate"). A build reads it from
     its phases (world/progress.py): the preflight's band until its first
     phase has finished, then one figure and how sure it is. ``fallback`` is
     the old reading by percentage, for a job that sends no confidence. */
  function timeLeft(job, duration, fallback) {
    if (!job || typeof job !== 'object') return [];
    const range = Array.isArray(job.eta_range) && job.eta_range.length === 2
      ? job.eta_range.map(Number) : null;
    if (range && range.every(Number.isFinite) && range[1] > 0) {
      return [t('about {time} left', { time: durationRange(range[0], range[1]) }),
        t(CONFIDENCE[job.eta_confidence] || CONFIDENCE.low)];
    }
    const eta = Number(job.eta);
    if (!Number.isFinite(eta) || eta <= 0) return [];
    const confidence = job.eta_confidence
      || (typeof fallback === 'function' ? fallback(Number(job.progress) || 0, eta) : null);
    return [t('about {time} left', { time: duration(eta) }),
      ...(confidence ? [t(CONFIDENCE[confidence] || '{level}-confidence estimate', { level: confidence })] : [])];
  }
  /* How sure the figure is, said as a person would. */
  const CONFIDENCE = Object.freeze({
    low: 'a rough guess', medium: 'a fair guess', high: 'a close estimate',
  });

  /* A job's step (or another of its lines) as the server wrote it, in the
     reader's language when the server sent its message beside the English
     (world/ui_text.py; world/jobs.py job_card). */
  function stepText(job, field = 'current_step') {
    const english = String(job?.[field] || '');
    return globalThis.AtlasInterfaceLanguage?.say?.(job?.i18n?.[field], english) ?? english;
  }

  /* What a queued job waits behind, from the occupant the server describes
     (world/jobs.py MemoryGate.occupant_card): its kind and world, its phase,
     how long this job has waited, and where to look at it. A build waiting
     behind a candidate search used to show the search's opaque id and
     "elapsed 0s". The wait is its own figure: processing time starts at
     zero when the job does. Null for a job that is not queued, or whose
     server sent no queue record: its own step is said then. */
  function queueText(job, duration) {
    if (!job || job.status !== 'queued' || !job.queue) return null;
    const queue = job.queue || {};
    const behind = queue.behind || null;
    let what = t('other work');
    let phase = '';
    if (behind?.kind === 'candidate_search') {
      what = t('the candidate search');
      if (Number(behind.budget) > 0) {
        phase = t('{done} of {total} seeds checked',
          { done: Number(behind.completed) || 0, total: Number(behind.budget) });
      }
    } else if (behind) {
      const labels = ATLAS_KINDS.has(behind.kind) ? ATLAS : OPERATIONS[behind.kind];
      const label = labels ? t(labels[0]) : t('another job');
      what = behind.name ? `${label} (${behind.name})` : label;
      const progress = Number(behind.progress);
      phase = [stepText(behind, 'step').trim(),
        Number.isFinite(progress) && progress > 0 ? `${Math.round(progress)}%` : '']
        .filter(Boolean).join(' · ');
    }
    const waited = Number(queue.waited);
    return {
      step: [t('Queued behind: {job}', { job: what }), phase].filter(Boolean).join(' · '),
      clock: [t('waiting {time}', { time: duration(Number.isFinite(waited) ? waited : 0) }),
        t('starts by itself, without competing for memory')].join(' · '),
      waited: Number.isFinite(waited) ? waited : 0,
      note: t('Not started yet: its own build time begins when it does.'),
      // Where the work it waits behind can be seen: Create's candidates for
      // a search, the Library (which shows a world being built) otherwise.
      link: behind ? { label: t('Show it'),
        target: behind.kind === 'candidate_search' ? 'candidates' : 'library' } : null,
    };
  }

  /* A picture of the world while it builds (world/live_preview.py): what
     it shows and that it is still taking shape, in the reader's language.
     Null when the job has no picture yet. The build window, the dock,
     Create's Build step and the World tab all caption it the same way. How
     far the build has come is the stage ladder's to say, not a "picture 2
     of 4" count. */
  function livePicture(frame, stageIndex = 0) {
    if (!frame || typeof frame !== 'object' || !frame.file) return null;
    const label = frame.label ? t(frame.label) : '';
    // The image can wait for the next rendering checkpoint. Its alt text
    // describes the picture, while the caption follows the stage ladder.
    const stage = stageIndex > (FRAME_FLOOR[frame.stage] || 0) ? STAGES[stageIndex] : null;
    return {
      stage: String(frame.stage || ''),
      file: String(frame.file),
      label: stage ? t(stage.line) : label,
      note: !stage && frame.note ? t(frame.note) : '',
      tag: t('Still taking shape'),
      alt: label ? t('{label}, drawn while the world builds', { label })
        : t('The world as it is being built'),
    };
  }

  return { describe, buildNotice, workerWarning, durationRange, timeLeft, plainTimeLeft, buildStage, queueText, stepText,
    livePicture, yieldsToAuthor, WORKER_IDLE_WARNING_SECONDS };
}));
