/* One choice for all three writing desks. The last world is a suggestion,
   never permission to attach a draft to the startup preload. */
(function (root) {
  'use strict';
  function create({ document: doc, state, continueWorld, openForWriting, switchTab,
                    escapeHtml: esc, loadDesk }) {
    const titles = { dossier: 'Compendium', manuscript: 'Manuscript', chronicle: 'Chronicle' };
    const t = (key, values) => root.AtlasInterfaceLanguage.t(key, values);
    const byId = id => doc.getElementById(id);
    const current = () => doc.body.dataset.activeTab;
    const selected = () => state.activeWorldId && state.activeWorldId !== state.quietWorldId;
    const opening = () => state.openingWorldId !== state.quietWorldId && state.openingWorldId;
    let request, failed, ticket = 0, timer;
    const panel = doc.createElement('div');
    panel.className = 'write-choice';
    function remove() {
      panel.parentElement?.classList.remove('write-awaiting-world');
      panel.remove();
      clearTimeout(timer);
    }
    function draw(tab, id) {
      const last = continueWorld();
      const name = state.savedWorlds?.find(item => item.id === id)?.name
        || (last?.id === id && last.name) || (state.activeWorldId === id && state.activeWorldData?.name);
      const label = (key, values) => esc(t(key, values));
      const action = (key, title, tip, primary = false) =>
        `<button type="button" class="btn ${primary ? 'btn-primary' : 'btn-ghost'}"
          data-write-${key} data-tip="${label(tip)}">${label(title)}</button>`;
      const intro = `<div class="eyebrow">${label('Write')} · ${label(titles[tab])}</div>`;
      let content;
      if (failed && !id) {
        content = `<h1>${label('Could not open {name}', {name: failed.name})}</h1>
          <div class="btn-row">${action('retry', 'Retry', 'Try opening this world again.', true)}
          ${action('library', 'Choose another world', 'Open the Library and show your saved worlds.')}</div>`;
      } else if (id) {
        content = `<h1 role="status" data-write-opening>${name ? label('Opening {name}', { name }) : label('Opening world')}</h1>
          <p>${label('You can explore the map while your writing loads.')}</p>
          ${action('map', 'Back to map', 'Go to the map while the world opens.')}`;
      } else {
        content = `<h1>${label(last ? 'Which world are you writing in?' : 'Create a home for your writing')}</h1>
          <p>${label('Your notes, timeline and manuscript stay with the world you choose.')}</p>
          ${last ? `<div class="write-recent">
            ${last.thumbnail ? `<img src="${esc(last.thumbnail)}" alt="">` : ''}
            <div><div class="eyebrow">${label('Last opened')}</div><strong>${esc(last.name)}</strong></div>
            ${action('open', 'Write in this world', 'Open the selected world and return to this tab.', true)}
          </div>` : ''}
          <div class="btn-row">
            ${last ? action('library', 'Open Library', 'Open the Library and show your saved worlds.') : ''}
            ${action('new', 'New world', 'Choose how to begin', !last)}
            ${last ? '' : action('discover', 'Discover', 'Browse example worlds to build in your Library.')
              + action('backup', 'Import project backup', 'Choose a CartoVox project backup to restore.')}
          </div>
          ${last ? '' : `<p class="side-note">${label('A restored project is saved as a new world in your Library.')}</p>`}`;
      }
      panel.innerHTML = `<section class="write-welcome" data-i18n-ignore>${intro}${content}</section>`;
      panel.querySelector('img')?.addEventListener('error', event => event.target.remove(), {once:true});
      const on = (key, fn) => panel.querySelector('[data-write-' + key + ']')?.addEventListener('click', fn);
      on('map', () => { request = null; switchTab('studio'); });
      on('open', () => open(tab, last));
      on('retry', () => open(tab, failed));
      for (const [key, dest] of Object.entries({library:'archive', new:'explorer', discover:'discover'})) {
        on(key, () => { failed = null; request = tab; switchTab(dest); });
      }
      on('backup', () => { request = tab; byId('project-backup-file').click(); });
      const host = byId('tab-' + tab);
      if (panel.parentElement !== host) {
        remove();
        host.classList.add('write-awaiting-world');
        host.append(panel);
      }
    }
    function settle(tab, world, serial) {
      if (serial !== ticket || current() !== tab) return;
      if (opening()) {
        // A joined map-first open resolves before the writing is available.
        timer = setTimeout(() => settle(tab, world, serial), 100);
        return;
      }
      failed = selected() && state.activeWorldId === world.id ? null : world;
      if (failed) draw(tab, null);
      else { remove(); loadDesk(tab); }
    }
    async function open(tab, world) {
      failed = null;
      const serial = ++ticket;
      draw(tab, world.id);
      try { await openForWriting(world.id); }
      catch {
        if (serial === ticket && current() === tab) { failed = world; draw(tab, null); }
        return;
      }
      settle(tab, world, serial);
    }
    function choose(tab) {
      if (current() !== tab) return false;
      const id = opening();
      if (!id && selected() && !failed) { remove(); return false; }
      draw(tab, id);
      if (id) {
        const serial = ++ticket;
        const name = state.savedWorlds?.find(row => row.id === id)?.name || t('World');
        clearTimeout(timer);
        timer = setTimeout(() => settle(tab, {id, name}, serial), 100);
      }
      return true;
    }
    function resume() {
      const tab = request;
      if (!tab || !selected()) return;
      request = null;
      failed = null;
      // A backup starts on the requesting tab itself. Retake that tab so
      // its navigation revision wins over the map loader’s default landing.
      switchTab(tab);
    }
    function changed() {
      const tab = current();
      if (tab === 'studio' && request && selected()) { resume(); return; }
      else if (!['archive', 'explorer', 'discover'].includes(tab)) request = null;
      if (!titles[tab]) { remove(); failed = null; }
    }
    function opened() {
      if (!selected()) return;
      failed = null;
      if (request) resume();
    }
    const observer = new MutationObserver(changed);
    observer.observe(doc.body, {attributes:true, attributeFilter:['data-active-tab']});
    root.addEventListener('cartovox:world-opened', opened);
    const cancel = () => { request = null; };
    byId('project-backup-file')?.addEventListener('cancel', cancel);
    return {choose, dispose() {
      observer.disconnect(); remove();
      root.removeEventListener('cartovox:world-opened', opened);
      byId('project-backup-file')?.removeEventListener('cancel', cancel);
    }};
  }
  root.AtlasWriteWorldChoice = {create};
}(globalThis));
