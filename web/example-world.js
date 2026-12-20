/* CartoVox example world: the finished world a newcomer can look at.

   Three states, one control. The example is absent until the author asks for
   it, because it spends their disk and a minute or more of building on this
   computer -- neither of which is ours to spend quietly, so the cost is
   stated before the click. Installers do not carry it built (CartoVox
   1.0.2 dropped the packed copy to keep the download small). The title
   screen's first door and its welcome card are where a newcomer asks
   (title-screen.js). While it builds the control reports progress through
   the ordinary build progress; once it exists the control opens it.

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
          tip: 'See how far the example world has been built.',
          note: 'Runs in the background; you can keep working.',
          disabled: true,
        },
        ready: {
          label: 'Open the example world',
          tip: 'Open the saved example world to explore its map and history.',
          note: '',
          disabled: false,
        },
        unusable: {
          label: 'Review the incomplete example',
          tip: 'An earlier attempt did not finish; move it to Trash to rebuild.',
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
          ? t('Example world · {tier} simulation', { tier: t(tier) })
          : t('Example world · {tier} simulation · {quality} atlas', { tier: t(tier), quality: t(quality) });
      }

      function costNote(cost) {
        const [referenceSeconds, slowerSeconds] = cost?.seconds || [];
        if (![referenceSeconds, slowerSeconds, cost?.estimated_mb].every(Number.isFinite)) return '';
        const number = globalThis.AtlasFormatting?.number || String;
        return t('Takes about {seconds} seconds on a 24-core Intel laptop, up to {minutes} minutes on slower machines, and about {disk} MB of disk.', {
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
        const copy = COPY[status] || {
          label: 'Build the example world',
          tip: 'Build the example world in the background and add it to your Library.',
          disabled: false,
        };
        /* The cost is stated before the click, not after it. */
        const note = copy.note === undefined ? costNote(state?.cost) : t(copy.note);
        buttons().forEach(action => {
          /* A card re-rendered while the example is opening must not wipe
             the "Opening…" state; the busy state restores the label itself. */
          if (action.classList?.contains?.('is-busy')) return;
          const canFollow = status === 'building' && state?.world_id && startJob;
          action.setAttribute('data-tip', copy.tip);
          action.disabled = Boolean(copy.disabled && !canFollow);
          action.textContent = canFollow ? t('View build progress') : t(copy.label);
        });
        doc.querySelector?.('[data-tour-example-plate]')?.setAttribute('data-tip', copy.tip);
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

      function followBuild(state) {
        try {
          startJob?.(state.world_id, {
            kind: 'generation',
            startText: t('Starting the example world…'),
            subtitle: exampleSubtitle(state.recipe),
            doneText: t('Example world ready — maps, illustrated plates, dossier, and lore vault are saved.'),
            onComplete: refresh, onFailure: refresh, onCancel: refresh,
          });
        } catch (_) {
          // The card keeps polling if the progress window is unavailable.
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
        if (state?.status === 'building') {
          if (state.world_id) followBuild(state);
          return;
        }
        startedAt = Date.now();
        buttons().forEach(action => {
          action.disabled = true;
          action.textContent = t('Starting…');
        });
        try {
          const response = await request('/api/example-world', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ open_existing: true }),
          });
          const body = await response.json().catch(() => ({}));
          if (!response.ok) {
            startedAt = 0;
            await refresh();
            notes().forEach(message => {
              message.textContent = globalThis.AtlasInterfaceLanguage?.say?.(body.i18n?.error, body.error) || body.error
                || t('The example world could not be started just now.');
            });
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
          if (['ready', 'unusable'].includes(body.status)) {
            startedAt = 0;
            render(body);
            await activate();
            return;
          }
          render({ ...body, status: 'building' });
          followBuild({ ...body, recipe: body.recipe || state?.recipe });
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
