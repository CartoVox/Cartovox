/* CartoVox example world: the finished world a newcomer can look at.

   Three states, one control. The example is absent until the author asks for
   it, because it spends their disk (and, in a copy without the shipped
   archive, a minute and a half of building) -- neither of which is ours to
   spend quietly. An installer ships it built, so asking unpacks and opens it
   in seconds; the title screen's first door and its welcome card are where
   a newcomer asks (title-screen.js). While it builds the control reports
   progress; once it exists the control opens it.

   The server owns the recipe, the cost and the answer to "does one exist"; this
   module only asks and renders. That keeps the disclosed cost and the recipe in
   one place rather than two that can drift. */
(function attachCartoVoxExampleWorld(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.CartoVoxExampleWorld = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function exampleWorldModule() {
    'use strict';
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

    /* Slow enough not to matter, fast enough that the button stops lying
       within a couple of seconds of the build finishing. */
    const POLL_MS = 3000;
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    /* Dispatched on `document` by any view that has just drawn a mount point
       into fresh markup. */
    const MOUNT_EVENT = 'cartovox:example-world-mount';
    /* Dispatched on `document` when a click on the example's button has
       done all it will (opened, started building, or refused), so a view
       that showed it as busy (the title screen) can stop. */
    const SETTLED_EVENT = 'cartovox:example-world-settled';

    /* How long after starting a build we keep asking even when the answer is
       still "absent". Comfortably longer than the few seconds the generator
       takes to resolve a config and write its first manifest. */
    const SETTLE_MS = 30000;

    function create(context = {}) {
      const doc = context.document || {};
      const request = context.fetch;
      const openWorld = context.openWorld || (() => {});
      const startJob = context.startJob || null;
      const reviewUnusable = context.reviewUnusable || (() => {});
      const setTimer = context.setTimeout || (() => 0);
      const clearTimer = context.clearTimeout || (() => {});

      const win = doc.defaultView || {};
      let initialized = false;
      let timer = 0;
      let latest = null;
      let startedAt = 0;

      /* Opening the example is the one wait this control does not report
         itself; the shared busy state does. Node tests have no window, so
         the task simply runs there. */
      const trackWork = (task, options) => Helpers.trackWork(task, options);

      /* Addressed by attribute rather than by id, because the same offer
         belongs in more than one place: the Create screen's first-world card,
         and the empty Library a newcomer actually lands on. Both stay in step
         because both are rendered from the same answer. */
      function buttons() {
        return Array.from(doc.querySelectorAll?.('[data-example-world-action]') || []);
      }

      function notes() {
        return Array.from(doc.querySelectorAll?.('[data-example-world-note]') || []);
      }

      const COPY = {
        building: {
          label: 'Building the example world…',
          note: 'Runs in the background; you can keep working.',
          disabled: true,
        },
        ready: {
          label: 'Open the example world',
          note: '',
          disabled: false,
        },
        unusable: {
          label: 'Review the incomplete example',
          note: 'An earlier attempt did not finish; move it to Trash to rebuild.',
          disabled: false,
        },
      };

      /* The tier and plate finish the server's recipe builds, said as the
         Create screen names them. */
      function exampleSubtitle(recipe) {
        const tier = { sketch: 'Sketch', quick: 'Quick', full: 'Full' }[recipe?.tier] || 'Quick';
        const quality = recipe?.atlas_options?.quality === 'publication' ? 'Publication' : 'Draft';
        return recipe?.atlas === false
          ? `Example world · ${tier} simulation`
          : `Example world · ${tier} simulation · ${quality} atlas`;
      }

      function costNote(cost) {
        const [referenceSeconds, slowerSeconds] = cost?.seconds || [];
        if (![referenceSeconds, slowerSeconds, cost?.estimated_mb].every(Number.isFinite)) return '';
        const number = globalThis.AtlasFormatting?.number || String;
        return t('Takes about {seconds} seconds on an M5 Pro Mac, up to {minutes} minutes on slower machines, and about {disk} MB of disk.', {
          seconds: number(referenceSeconds), minutes: number(slowerSeconds / 60), disk: number(cost.estimated_mb),
        });
      }

      function render(state) {
        latest = state || null;
        let status = state?.status || 'absent';
        /* We started a build moments ago and the server has not caught up.
           Reporting "absent" here would invite a second click on work that is
           already running. */
        if (status === 'absent' && startedAt
            && (Date.now() - startedAt) < SETTLE_MS) {
          status = 'building';
        }
        /* An installer ships the example built: opening it is the whole
           cost, and its plates arrive while the author looks around. */
        const copy = COPY[status] || (state?.bundled ? {
          label: 'Open the example world',
          note: 'Opens in a few seconds. Its illustrated plates are drawn while you look around.',
          disabled: false,
        } : {
          label: 'Build the example world',
          disabled: false,
        });
        /* The cost is stated before the click, not after it. */
        const note = copy.note === undefined ? costNote(state?.cost) : t(copy.note);
        buttons().forEach(action => {
          /* A card re-rendered while the example is opening must not wipe
             the "Opening…" state; the busy state restores the label itself. */
          if (action.classList?.contains?.('is-busy')) return;
          action.disabled = copy.disabled;
          action.textContent = t(copy.label);
        });
        notes().forEach(message => { message.textContent = note; });
      }

      async function refresh() {
        if (!request) return null;
        try {
          const response = await request('/api/example-world');
          if (!response?.ok) return null;
          const state = await response.json();
          render(state);
          schedule(state);
          return state;
        } catch (_error) {
          /* A library that cannot be read is not worth an error dialog on the
             Create screen; the control simply keeps its last honest state. */
          return null;
        }
      }

      /* Poll while a build is in flight, and also for a short while after we
         have started one: the server marks the project as soon as it accepts
         the job, but a status read can still overtake that write, and a module
         that stopped asking on a single "absent" would never recover. */
      function schedule(state) {
        clearTimer(timer);
        timer = 0;
        const settling = startedAt
          && (Date.now() - startedAt) < SETTLE_MS
          && state?.status !== 'ready';
        if (state?.status === 'building' || settling) {
          timer = setTimer(refresh, POLL_MS);
        }
      }

      async function activate() {
        const state = latest;
        if (state?.status === 'ready' && state.world_id) {
          await trackWork(() => openWorld(state.world_id), {
            control: buttons(), working: 'Opening…',
            notice: { title: 'Still opening the example world', detail: 'Its maps and dossier are being read from the library.' },
          });
          return;
        }
        if (state?.status === 'unusable' && state.world_id) {
          reviewUnusable(state.world_id);
          return;
        }
        if (state?.status === 'building') return;
        startedAt = Date.now();
        buttons().forEach(action => {
          action.disabled = true;
          action.textContent = t('Starting…');
        });
        try {
          const installation = request('/api/example-world', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: '{}',
          });
          // Start the unpack first, then get the World workspace ready in parallel.
          if (state?.bundled) context.prepareWorld?.().catch(() => {});
          const response = await installation;
          const body = await response.json().catch(() => ({}));
          if (!response.ok) {
            startedAt = 0;
            await refresh();
            notes().forEach(message => {
              message.textContent = body.error
                || t('The example world could not be started just now.');
            });
            return;
          }
          if (body.status === 'installed' && body.world_id) {
            /* Unpacked already: open it, as a finished example opens. */
            startedAt = 0;
            render({ ...state, ...body, status: 'ready' });
            await trackWork(() => openWorld(body.world_id, { installedExample: true }), {
              control: buttons(), working: 'Opening…',
              notice: { title: 'Still opening the example world', detail: 'Its maps and dossier are being read from the library.' },
            });
            if (body.plates === 'missing') {
              // Drawing shares the CPU with the first map. The Atlas also
              // offers missing plates when a build could not be admitted.
              await request(`/api/worlds/${encodeURIComponent(body.world_id)}/atlas/render-variants`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ label_output: 'both', missing_only: true }),
              }).catch(() => {});
            }
            return;
          }
          if (!body.world_id) {
            startedAt = 0;
            await refresh();
            notes().forEach(message => {
              message.textContent =
                t('The server accepted the request without identifying its job.');
            });
            return;
          }
          render({ ...body, status: 'building' });
          try {
            startJob?.(body.world_id, {
              kind: 'generation',
              startText: t('Starting the example world…'),
              subtitle: exampleSubtitle(state?.recipe),
              doneText: t('Example world ready — maps, illustrated plates, dossier, and lore vault are saved.'),
              onComplete: () => refresh(),
              onFailure: () => refresh(),
              onCancel: () => refresh(),
            });
          } catch (_error) {
            /* The card's own status polling remains a safe fallback. The job
               is already running, so a UI handoff failure must never invite
               a duplicate server request. */
          }
        } catch (_error) {
          startedAt = 0;
          await refresh();
          notes().forEach(message => {
            message.textContent =
              t('The example world could not be started just now.');
          });
          return;
        }
        await refresh();
      }

      /* One delegated listener rather than one per mount, so a card the
         Library re-renders keeps working without being re-bound.

         A mount that appears later announces itself with `MOUNT_EVENT`; the
         module answers from the state it already has, so a re-rendered card is
         never briefly blank or briefly wrong. */
      function onClick(event) {
        const action = event.target?.closest?.('[data-example-world-action]');
        if (!action) return;
        event.preventDefault();
        activate().finally(() => {
          if (typeof globalThis.CustomEvent === 'function') {
            doc.dispatchEvent?.(new globalThis.CustomEvent(SETTLED_EVENT));
          }
        });
      }

      function onMount() {
        if (latest) render(latest); else refresh();
      }

      function onLanguageChange() {
        if (latest) render(latest);
      }

      function init() {
        if (initialized) return;
        initialized = true;
        doc.addEventListener?.('click', onClick);
        doc.addEventListener?.(MOUNT_EVENT, onMount);
        win.addEventListener?.('atlas:interface-language-changed', onLanguageChange);
        refresh();
      }

      function dispose() {
        initialized = false;
        doc.removeEventListener?.('click', onClick);
        doc.removeEventListener?.(MOUNT_EVENT, onMount);
        win.removeEventListener?.('atlas:interface-language-changed', onLanguageChange);
        clearTimer(timer);
        timer = 0;
      }

      return { init, refresh, render, activate, dispose,
               state: () => latest };
    }

    return { create, POLL_MS, MOUNT_EVENT, SETTLED_EVENT, SETTLE_MS };
  }));
