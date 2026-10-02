/*
 * CartoVox Library and recoverable-trash domain.
 *
 * The controller owns Library rendering, trash commands, and the listeners on
 * the Trash surface. Dependencies that cross into another domain are injected
 * so this file does not acquire app.js's global state by accident.
 */
(function (root, factory) {
  'use strict';
  const formatting = typeof module !== 'undefined' && module.exports
    ? require('./formatting.js') : root?.AtlasFormatting;
  const design = typeof module !== 'undefined' && module.exports ? require('./manuscript-design.js') : root?.AtlasManuscriptDesign;
  const api = Object.freeze(factory(formatting, design));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasLibrary = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (formatting, design) {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  function create(context = {}) {
    const doc = context.document;
    const state = context.state || {};
    const elements = context.elements || {};
    const request = context.fetch;
    let initialized = false;

    /* Every Library action that waits on the server says so on the control
       that started it. Node tests run this module with no window, so the
       task simply runs there. */
    const trackWork = (task, options) => Helpers.trackWork(task, options);

    function cardControl(action, worldId) {
      const id = typeof CSS !== 'undefined' && CSS.escape
        ? CSS.escape(String(worldId)) : String(worldId).replace(/"/g, '\\"');
      return elements.archiveGrid?.querySelector?.(
        `[data-ui-action="${action}"][data-world-id="${id}"]`) || null;
    }

    function escapeHtml(value) {
      return formatting.escapeHtml(value);
    }

    function formatBytes(bytes) {
      return formatting.bytes(bytes);
    }

    function formatExpiry(entry) {
      return formatting.expiry(entry);
    }

    function trashElements() {
      return {
        list: doc?.getElementById('trash-list'),
        status: doc?.getElementById('trash-status'),
        policy: doc?.getElementById('trash-policy'),
        warning: doc?.getElementById('trash-warning'),
        empty: doc?.getElementById('btn-trash-empty'),
        refresh: doc?.getElementById('btn-trash-refresh'),
      };
    }

    function renderQuickstartCard() {
      const card = doc?.getElementById('quickstart-card');
      if (!card) return;
      // Someone whose only world is the example has not built one yet, so the
      // first-world card stays until a world of their own exists. It also
      // keeps the example reachable from Create once it is ready.
      card.hidden = (state.savedWorlds || [])
        .some(world => !world?.manifest?.example_world);
      doc?.dispatchEvent?.(new CustomEvent('cartovox:example-world-mount'));
    }

    /* A failed run keeps what went wrong in its checkpoint, so the card can
       still say it after CartoVox restarts. */
    function failureSentence(failure) {
      const stage = String(failure.stage || '').replace(/…$/, '').trim();
      return `It stopped${stage ? ` during “${stage}”` : ''}: ${failure.error}`
        + (failure.advice ? ` ${failure.advice}` : '');
    }

    function renderArchiveGrid(worlds) {
      if (!elements.archiveGrid) return;
      if (!worlds || worlds.length === 0) {
        // The one screen a newcomer reaches before deciding whether any of
        // this is worth their afternoon. The offer belongs here, not only
        // behind Create's third step.
        elements.archiveGrid.innerHTML = `
          <div class="empty-state">
            <p>Nothing here yet. Find a few candidates in Create, then
               build one — finished worlds are kept here with all their plates.</p>
            <p>Or look at a finished one first:</p>
            <button type="button" class="btn btn-ghost btn-sm"
                    data-example-world-action>Build the example world</button>
            <p class="side-note" data-example-world-note aria-live="polite"></p>
          </div>
        `;
        // The offer was just drawn into fresh markup; ask its owner to fill in
        // the label and the cost rather than leaving a blank button behind.
        doc?.dispatchEvent?.(new CustomEvent('cartovox:example-world-mount'));
        return;
      }

      // The newest generation wears a stamp, and every card says when it was
      // generated in the device's own clock, so a shelf of worlds reads in order.
      const newestCreated = Math.max(0, ...worlds
        .filter(w => !['generating', 'editing', 'interrupted', 'failed', 'incomplete'].includes(w.project_status))
        .map(w => Number(w.created_at) || 0));
      const generatedAt = w => {
        const stamp = Number(w.created_at) || 0;
        if (!stamp) return '';
        try {
          return new Date(stamp * 1000).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
        } catch (_error) { return new Date(stamp * 1000).toLocaleString(); }
      };
      elements.archiveGrid.innerHTML = worlds.map(w => {
        const stats = w.stats || {};
        const isNewest = newestCreated > 0 && Number(w.created_at) === newestCreated;
        const encodedWorldId = encodeURIComponent(w.id);
        const worldId = escapeHtml(w.id);
        // Every card shows the same picture of its world: the biomes sheet,
        // stretched edge to edge and without its title band. It used to be
        // the relief in the world's chosen projection and style, so the card
        // changed whenever the author tried another lens in the map viewer.
        const showcase = w.showcase;
        const coverUrl = showcase && design?.imageUrl(w.id, showcase.style?.cover_image);
        const thumbUrl = escapeHtml(coverUrl ||
          `/api/worlds/${encodedWorldId}/file/02_biomes.png?caption=0`);
        const fallbackUrl = escapeHtml(
          `/api/worlds/${encodedWorldId}/file/01_relief.png?caption=0`);
        const pending = ['generating', 'editing', 'interrupted', 'failed',
          'incomplete'].includes(w.project_status);
        const statusLabel = w.project_status === 'generating'
          ? 'Generation in progress'
          : w.project_status === 'editing' ? 'Rebuilding edits'
          : w.project_status === 'interrupted' ? 'Generation interrupted'
          : w.project_status === 'failed' ? 'Generation failed'
          : w.project_status === 'incomplete' ? 'Incomplete project'
          : w.legacy ? 'Migration ready' : 'Saved';
        const continentLabel = Number(stats.continent_count) === 1
          ? 'Continent' : 'Continents';
        return `
          <article class="world-card${pending ? ' world-card-pending' : ''}">
            <div class="card-media${showcase?.kind === 'book' ? ' has-book-cover' : ''}">
              ${pending ? `<div class="world-card-progress">${w.project_status === 'generating' || w.project_status === 'editing' ? '<span class="spinner"></span>' : ''}<strong>${escapeHtml(statusLabel)}</strong><span>${w.project_status === 'generating' ? 'The simulation is still building this project.' : w.project_status === 'editing' ? 'The simulation is rewriting this world with your edits. Its maps and archive disagree until it finishes.' : w.project_status === 'interrupted' ? 'CartoVox closed before the first save completed. You can move this incomplete project to Trash.' : w.project_status === 'failed' && w.last_failure?.error ? escapeHtml(failureSentence(w.last_failure)) : 'This project did not reach a usable saved state.'}</span></div>`
                : `<button class="card-media-open" type="button"
                           aria-label="Open ${escapeHtml(w.name)}"
                           data-ui-action="open-world" data-world-id="${worldId}">
                     ${showcase?.kind === 'book' && design ? design.coverHtml(w.id, showcase, showcase.style) : `<img src="${thumbUrl}" alt="" data-thumb-fallback="${fallbackUrl}">`}
                   </button>`}
              ${pending ? '' : `<button class="card-fav ${w.is_favorite ? 'starred' : ''}"
                      title="${w.is_favorite ? 'Remove from favourites' : 'Add to favourites'}"
                      aria-label="${w.is_favorite ? 'Remove from favourites' : 'Add to favourites'}"
                      data-ui-action="favorite-world" data-world-id="${worldId}" data-favorite="${!w.is_favorite}">
                <svg class="icon"><use href="#i-star"/></svg>
              </button>`}
            </div>
            <div class="card-body">
              <div class="card-title-row">
                <h3 class="card-title">${escapeHtml(w.name)}${isNewest ? ' <span class="card-new" title="The most recently generated world">New</span>' : ''}</h3>
                ${w.seed === null || w.seed === undefined ? ''
                  : `<span class="card-sub">#${escapeHtml(w.seed)}</span>`}
              </div>
              <div class="figures">
                ${context.figure(continentLabel, context.value(stats.continent_count))}
                ${context.figure('Land area', context.displayUnit(
                  'million-area-km2', stats.total_land_mkm2, 2))}
                ${context.figure('Status', statusLabel)}
                ${generatedAt(w) ? context.figure('Generated', generatedAt(w)) : ''}
              </div>
              <div class="card-actions">
                ${pending ? '<button class="btn btn-primary" disabled>Unavailable until committed</button>'
                  : `<button class="btn btn-primary" data-ui-action="open-world" data-world-id="${worldId}">Open</button>`}
                ${w.legacy && !pending ? `<button class="btn btn-ghost" data-ui-action="migrate-world" data-world-id="${worldId}">Adopt safely</button>` : ''}
                ${w.project_status === 'generating'
                  ? `<button class="icon-btn" title="Cancel generation before removing this project" aria-label="Delete unavailable while ${escapeHtml(w.name)} is generating" disabled>
                      <svg class="icon"><use href="#i-trash"/></svg>
                    </button>`
                  : `<button class="icon-btn" title="Delete world" aria-label="Delete ${escapeHtml(w.name)}"
                        data-ui-action="delete-world" data-world-id="${worldId}">
                      <svg class="icon"><use href="#i-trash"/></svg>
                    </button>`}
              </div>
            </div>
          </article>
        `;
      }).join('');

      // One fallback, then stop. A partial project with neither image must not
      // turn its card into an unbounded request loop.
      elements.archiveGrid.querySelectorAll('img[data-thumb-fallback]')
        .forEach(img => {
          img.addEventListener('error', () => {
            const fallback = img.getAttribute('data-thumb-fallback');
            img.removeAttribute('data-thumb-fallback');
            if (fallback && img.getAttribute('src') !== fallback) {
              img.src = fallback;
              return;
            }
            img.removeAttribute('src');
            img.closest('.card-media')?.classList.add('card-media-missing');
          }, { once: false });
        });
    }

    function render(worlds) {
      state.savedWorlds = Array.isArray(worlds) ? worlds : [];
      if (elements.archiveCount) {
        elements.archiveCount.textContent = state.savedWorlds.length;
      }
      renderArchiveGrid(state.savedWorlds);
      renderQuickstartCard();
    }

    function renderTrash(data) {
      const el = trashElements();
      if (!el.list) return;
      state.trashData = data;
      const entries = data?.entries || [];
      const retention = data?.retention || {};

      if (el.policy) {
        el.policy.textContent = `Deleted worlds are recoverable for `
          + `${retention.completed_days || 30} days; cancelled or incomplete `
          + `generations for ${retention.incomplete_days || 7}. Nothing is removed `
          + `early to save space.`;
      }
      if (el.warning) {
        el.warning.textContent = data?.warning || '';
        el.warning.classList.toggle('hidden', !data?.warning);
      }
      if (el.empty) el.empty.disabled = !entries.length;

      if (!entries.length) {
        el.list.innerHTML = '<p class="side-note">Trash is empty.</p>';
        if (el.status) el.status.textContent = '';
        return;
      }

      el.list.innerHTML = entries.map(entry => `
        <div class="trash-row">
          <div class="trash-row-main">
            <strong>${escapeHtml(entry.name || entry.world_id)}</strong>
            <span>${escapeHtml(entry.project_status)} · ${formatBytes(entry.size_bytes)} · ${escapeHtml(formatExpiry(entry))}</span>
          </div>
          <div class="btn-row">
            <button type="button" class="btn btn-ghost btn-sm" data-trash-restore="${escapeHtml(entry.entry_id)}">Restore</button>
            <button type="button" class="btn btn-ghost btn-sm" data-trash-delete="${escapeHtml(entry.entry_id)}">Delete permanently</button>
          </div>
        </div>`).join('');

      if (el.status) {
        const expired = data?.expired_now?.length || 0;
        el.status.textContent =
          `${entries.length} deleted project${entries.length === 1 ? '' : 's'} · `
          + `${formatBytes(data.total_bytes)} recoverable`
          + (expired
            ? ` · ${expired} past its retention window was removed just now` : '');
      }
    }

    async function loadTrash() {
      const el = trashElements();
      if (!el.list) return;
      try {
        const response = await request('/api/trash');
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'Could not read the trash');
        renderTrash(data);
        return data;
      } catch (error) {
        if (el.status) el.status.textContent = error.message;
        return null;
      }
    }

    /* The shelf says it is still being read, and says so if it could not be:
       a list that failed used to leave an empty shelf with no word, which
       reads as "your worlds are gone". A refresh that fails after a good
       read keeps the cards already shown. */
    let listed = false;
    function renderLoadFailure(error) {
      if (!elements.archiveGrid || listed) return;
      elements.archiveGrid.innerHTML = `
        <div class="empty-state" role="alert">
          <p>Your worlds could not be listed just now${error?.message ? `: ${escapeHtml(error.message)}` : ''}.
             Nothing has been deleted; they are still in the library folder.</p>
          <button type="button" class="btn btn-ghost btn-sm" data-library-retry>Try again</button>
        </div>
      `;
      elements.archiveGrid.querySelector('[data-library-retry]')
        ?.addEventListener('click', () => loadArchive());
    }

    async function loadArchive() {
      let worlds = null;
      elements.archiveGrid?.setAttribute?.('aria-busy', 'true');
      // The shelf already on screen breathes while it is re-listed, so a
      // refresh after a delete or restore is not a silent pause.
      elements.archiveGrid?.classList?.add?.('busy-region');
      try {
        const response = await request('/api/worlds');
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || `the server answered ${response.status}`);
        render(data.worlds || []);
        listed = true;
        worlds = data.worlds || [];
      } catch (error) {
        context.logError?.('Failed to load archive:', error);
        renderLoadFailure(error);
      } finally {
        elements.archiveGrid?.removeAttribute?.('aria-busy');
        elements.archiveGrid?.classList?.remove?.('busy-region');
      }
      const trash = await loadTrash();
      // Undo histories kept for a world that is neither in the library nor
      // in its trash belong to nothing any more (persistent-undo.js). Only
      // when both lists were read: a failed read is not an empty library.
      if (worlds && trash) {
        globalThis.AtlasPersistentUndo?.store?.().keepWorlds([
          ...worlds.map(world => world.id),
          ...(trash.entries || []).map(entry => entry.world_id),
        ].filter(Boolean));
      }
    }

    async function trashCommand(action, body = {}, feedback = {}) {
      const el = trashElements();
      try {
        const data = await trackWork(async () => {
          const response = await request(`/api/trash/${action}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
          });
          const answer = await response.json();
          if (!response.ok) throw new Error(answer.error || 'That trash action failed');
          return answer;
        }, {
          control: feedback.control, working: feedback.working,
          notice: feedback.notice
            || { title: 'Still working on the trash', detail: 'Moving project folders takes a moment on a slow disk. The trash is being updated.' },
        });
        renderTrash(data.trash);
        return data;
      } catch (error) {
        if (el.status) el.status.textContent = error.message;
        return null;
      }
    }

    async function emptyTrash() {
      const el = trashElements();
      const total = formatBytes(state.trashData?.total_bytes || 0);
      const count = state.trashData?.entries?.length || 0;
      if (!count) return;
      if (!await context.requestConfirmation({
        eyebrow: 'Permanent deletion',
        title: `Permanently delete ${count} project${count === 1 ? '' : 's'}?`,
        description: `This frees ${total} and cannot be undone.`,
        confirmLabel: 'Delete permanently',
      })) return;
      const result = await trashCommand('empty', {}, {
        control: el.empty, working: 'Emptying…',
        notice: { title: 'Still emptying the trash', detail: 'Deleting the project folders takes a moment on a slow disk. Nothing else is touched.' },
      });
      // The busy state hands the button back as it was; the trash it just
      // emptied is what decides whether it stays usable.
      if (el.empty) el.empty.disabled = !(state.trashData?.entries?.length);
      if (result && el.status) {
        el.status.textContent =
          `Removed ${result.removed} project${result.removed === 1 ? '' : 's'} · `
          + `${formatBytes(result.freed_bytes)} freed`;
      }
    }

    async function handleTrashClick(event) {
      const el = trashElements();
      const restore = event.target.closest('[data-trash-restore]');
      if (restore) {
        const result = await trashCommand(
          'restore', { entry_id: restore.getAttribute('data-trash-restore') },
          { control: restore, working: 'Restoring…',
            notice: { title: 'Still restoring the project', detail: 'Its folder is being moved back into the library.' } });
        if (result) {
          // Both surfaces finish before the result is announced, so the
          // background trash refresh cannot erase the confirmation.
          if (el.status) el.status.textContent = 'Restored; listing the library again…';
          await loadArchive();
          if (el.status) {
            el.status.textContent = result.renamed
              ? `Restored under a new id (${result.world_id}) because the original was taken.`
              : 'Restored to the library.';
          }
        }
        return;
      }
      const remove = event.target.closest('[data-trash-delete]');
      if (!remove) return;
      const entryId = remove.getAttribute('data-trash-delete');
      const entry = (state.trashData?.entries || [])
        .find(row => row.entry_id === entryId);
      if (!await context.requestConfirmation({
        eyebrow: 'Permanent deletion',
        title: `Permanently delete “${entry?.name || entryId}”?`,
        description: `This frees ${formatBytes(entry?.size_bytes)} and cannot `
          + 'be undone.',
        confirmLabel: 'Delete permanently',
      })) return;
      await trashCommand('delete', { entry_id: entryId },
        { control: remove, working: 'Deleting…',
          notice: { title: 'Still deleting the project', detail: 'Its folder is being removed for good.' } });
    }

    const handlers = {
      refresh: () => trackWork(loadTrash, {
        control: trashElements().refresh, working: 'Refreshing…', notice: false,
      }),
      empty: () => emptyTrash(),
      list: event => handleTrashClick(event),
    };

    function init() {
      if (initialized) return controller;
      const el = trashElements();
      if (!el.list) return controller;
      el.refresh?.addEventListener('click', handlers.refresh);
      el.empty?.addEventListener('click', handlers.empty);
      el.list.addEventListener('click', handlers.list);
      doc?.addEventListener?.('atlas:manuscript-cover-changed', loadArchive);
      initialized = true;
      return controller;
    }

    function dispose() {
      if (!initialized) return;
      const el = trashElements();
      el.refresh?.removeEventListener('click', handlers.refresh);
      el.empty?.removeEventListener('click', handlers.empty);
      el.list?.removeEventListener('click', handlers.list);
      doc?.removeEventListener?.('atlas:manuscript-cover-changed', loadArchive);
      initialized = false;
    }

    async function migrateLegacyWorld(worldId) {
      const entry = (state.savedWorlds || []).find(w => w.id === worldId);
      const platesCaveat = entry && entry.has_atlas_source === false
        ? ' This world has no saved atlas source, so illustrated plates will still '
          + 'need one re-simulation; everything else works immediately.'
        : '';
      if (!await context.requestConfirmation({
        eyebrow: 'Adopt world',
        title: 'Adopt this legacy world into the current saved-world format?',
        description: 'Its source files are backed up inside the world folder '
          + 'first, and rendered maps are not changed.' + platesCaveat,
        confirmLabel: 'Adopt safely',
      })) return;
      try {
        await trackWork(async () => {
          const response = await request(`/api/worlds/${worldId}/migrate`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
          });
          const result = await response.json();
          if (!response.ok) throw new Error(result.error || 'migration failed');
          await loadArchive();
          await context.openWorld(worldId);
        }, {
          control: cardControl('migrate-world', worldId), working: 'Adopting…',
          notice: { title: 'Still adopting the world', detail: 'Its source files are being backed up and rewritten in the current format, then the world opens.' },
        });
      } catch (error) {
        context.announce(
          'failed', 'World could not be adopted', error.message,
          'The source project remains recoverable and no committed world was replaced.');
      }
    }

    async function toggleFavorite(worldId, isFavorite) {
      try {
        // Icon-only, so the spinner alone says the star is being saved and
        // the shelf re-listed.
        await trackWork(async () => {
          await request(`/api/worlds/${worldId}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ is_favorite: isFavorite }),
          });
          await loadArchive();
        }, { control: cardControl('favorite-world', worldId), notice: false });
      } catch (error) {
        context.logError?.('Failed to toggle favorite:', error);
      }
    }

    async function deleteArchivedWorld(worldId) {
      if (!await context.requestConfirmation({
        title: 'Move this project to trash?',
        description: `${worldId} goes to the project's recoverable trash, where it `
          + 'can be restored until it ages out.',
        confirmLabel: 'Move to trash',
      })) return;
      try {
        await trackWork(async () => {
          const response = await request(`/api/worlds/${worldId}`, {
            method: 'DELETE',
          });
          const result = await response.json();
          if (!response.ok || !result.success) {
            throw new Error(result.error || 'The project could not be moved to trash');
          }
          if (state.activeWorldId === worldId) context.clearActiveWorld();
          await loadArchive();
        }, {
          control: cardControl('delete-world', worldId),
          notice: { title: 'Still moving the project to Trash', detail: 'A large project folder takes a moment to move. It stays recoverable from Trash.' },
        });
      } catch (error) {
        context.logError?.('Failed to delete world:', error);
        context.announce(
          'failed', 'Project was not moved to Trash', error.message,
          'The project remains in the Library. Check the Studio connection and try again.');
      }
    }

    const controller = Object.freeze({
      init,
      render,
      dispose,
      renderQuickstartCard,
      renderArchiveGrid,
      trashElements,
      formatBytes,
      formatExpiry,
      renderTrash,
      loadTrash,
      loadArchive,
      trashCommand,
      migrateLegacyWorld,
      toggleFavorite,
      deleteArchivedWorld,
    });
    return controller;
  }

  return { create };
}));
