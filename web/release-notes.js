/* Release history is loaded on demand; only Refresh contacts GitHub. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasReleaseNotes = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const LABELS = { current: 'Current version', previous: 'Previous version',
    newer: 'Newer version', upcoming: 'Upcoming · not released' };
  const TAGS = new Set(['P', 'BR', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6',
    'UL', 'OL', 'LI', 'STRONG', 'B', 'EM', 'I', 'DEL', 'CODE', 'PRE',
    'BLOCKQUOTE', 'HR', 'A', 'TABLE', 'THEAD', 'TBODY', 'TR', 'TH', 'TD']);

  function renderMarkdown(context, target, text) {
    if (!context.marked?.parse) { target.textContent = text; return; }
    // A template is inert: release text cannot load images or run scripts.
    const template = context.document.createElement('template');
    template.innerHTML = context.marked.parse(text);
    template.content.querySelectorAll('*').forEach(node => {
      if (!TAGS.has(node.tagName)
          || node.namespaceURI !== 'http://www.w3.org/1999/xhtml') {
        node.remove();
        return;
      }
      const href = node.tagName === 'A' ? node.getAttribute('href') || '' : '';
      [...node.attributes].forEach(attribute => node.removeAttribute(attribute.name));
      if (/^https?:\/\//i.test(href) && !/[\u0000-\u0020\u007f]/.test(href)) {
        node.setAttribute('href', href);
        node.setAttribute('target', '_blank');
        node.setAttribute('rel', 'noopener noreferrer');
      }
    });
    target.replaceChildren(template.content);
  }

  function mount(context) {
    const doc = context.document;
    const panel = doc.getElementById('settings-panel-releases');
    if (!panel) return null;
    const select = doc.getElementById('release-notes-version');
    const status = doc.getElementById('release-notes-status');
    const refresh = doc.getElementById('release-notes-refresh');
    const older = doc.getElementById('release-notes-older');
    const newer = doc.getElementById('release-notes-newer');
    const article = doc.getElementById('release-notes-article');
    const title = doc.getElementById('release-notes-title');
    const meta = doc.getElementById('release-notes-meta');
    const body = doc.getElementById('release-notes-body');
    let releases = [], loaded = false, pending = false;

    function showVersion() {
      const index = releases.findIndex(note => note.version === select.value);
      const note = releases[index];
      article.hidden = !note;
      older.disabled = index < 0 || index >= releases.length - 1;
      newer.disabled = index <= 0;
      if (!note) return;
      title.textContent = note.title;
      const date = new Date(note.published_at);
      meta.textContent = [LABELS[note.status] || 'Release',
        note.prerelease ? 'Prerelease' : '',
        Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString(),
      ].filter(Boolean).join(' · ');
      renderMarkdown(context, body, note.body);
    }

    async function load(fromNetwork = false) {
      if (pending || (loaded && !fromNetwork)) return;
      pending = true;
      refresh.disabled = true;
      panel.setAttribute('aria-busy', 'true');
      status.textContent = fromNetwork ? 'Checking GitHub for newer notes…'
        : 'Loading saved release notes…';
      try {
        const response = await context.fetch(fromNetwork
          ? '/api/release-notes/refresh' : '/api/release-notes',
        fromNetwork ? { method: 'POST' } : {});
        if (!response.ok) throw new Error('Release notes request failed');
        const data = await response.json();
        if (!Array.isArray(data.releases)) throw new Error('Invalid release history');
        const previous = select.value;
        releases = data.releases;
        select.replaceChildren(...releases.map(note => {
          const option = doc.createElement('option');
          option.value = note.version;
          option.textContent = `${note.version === 'unreleased' ? 'Upcoming'
            : 'v' + note.version} — ${LABELS[note.status] || 'Release'}`;
          return option;
        }));
        select.disabled = !releases.length;
        select.value = releases.some(note => note.version === previous) ? previous
          : releases.some(note => note.version === data.current_version)
            ? data.current_version : releases[0]?.version || '';
        loaded = true;
        showVersion();
        const checked = new Date(data.checked_at);
        const count = releases.filter(note => note.status !== 'upcoming').length;
        const summary = `${count} ${count === 1 ? 'release' : 'releases'}`
          + (releases.some(note => note.status === 'upcoming') ? ' + upcoming notes' : '');
        status.textContent = data.warning || (releases.length
          ? `${summary} available. ` + (Number.isNaN(checked.getTime())
            ? 'Bundled notes are available offline.'
            : `Last checked ${checked.toLocaleString()}.`)
          : 'No release notes saved yet. Check for newer notes to load published history.');
      } catch (_error) {
        status.textContent = 'Could not load release notes. '
          + (releases.length ? 'Your open notes are still available. ' : '')
          + 'Select Check for newer notes to try again.';
      } finally {
        refresh.disabled = false;
        pending = false;
        panel.setAttribute('aria-busy', 'false');
      }
    }

    select.addEventListener('change', showVersion);
    refresh.addEventListener('click', () => load(true));
    older.addEventListener('click', () => { select.selectedIndex += 1; showVersion(); });
    newer.addEventListener('click', () => { select.selectedIndex -= 1; showVersion(); });
    return { load };
  }

  return { mount, renderMarkdown };
}));
