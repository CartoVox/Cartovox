/* Start from a genre (world/brief.py GENRE_STARTS): one chip per genre
   under the description. A genre is a description written in words the
   reader acts on, so choosing one writes it into the box and applies its
   reading through "Use an example" (world-brief.js useExample), and every
   setting it moves is a suggestion the author can see and undo. Replacing
   words the author wrote asks first; replacing an example or another genre
   does not.

   Loaded with the Create workspace, not at Library start; world-brief.js
   keeps the genres the starters request returned in state.briefGenres. */
(function attachAtlasBriefGenres(root, factory) {
  const api = factory(root);
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.AtlasBriefGenres = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function briefGenresModule(root) {
  'use strict';

  const t = (key, values = {}) => root.AtlasInterfaceLanguage?.t?.(key, values) ?? key;
  const escapeHtml = value => String(value).replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[char]);

  // The page's services, through its one published surface (app.js).
  const bridge = () => root.AtlasEditorBridge || {};
  const page = {
    state: () => bridge().state || null,
    confirm: options => bridge().requestConfirmation?.(options) ?? Promise.resolve(true),
  };

  function genres() {
    return page.state()?.briefGenres || [];
  }

  function render(doc = root.document) {
    const holder = doc?.getElementById?.('brief-genres');
    const list = doc?.getElementById?.('brief-genre-list');
    if (!holder || !list) return;
    // The tip says the genre in the reader's language; choosing it still
    // writes the English the reading acts on (world/brief.py GENRE_STARTS).
    holder.hidden = !genres().length;
    list.innerHTML = genres().map(genre => `<button type="button" class="brief-genre-chip"
        data-brief-genre="${escapeHtml(genre.id)}" data-tip="${escapeHtml(t(genre.thesis))}">${
        escapeHtml(t(genre.name))}</button>`).join('');
  }

  /* Text the app wrote: an example or a genre. */
  function writtenByApp(written) {
    const current = page.state() || {};
    return (current.briefStarters || []).some(item => item.example_thesis === written)
      || genres().some(item => item.thesis === written);
  }

  async function use(id, doc = root.document) {
    const genre = genres().find(item => item.id === id);
    const written = String(doc?.getElementById?.('brief-thesis')?.value || '').trim();
    if (!genre || !bridge().useBriefExample) return false;
    if (written && !writtenByApp(written)) {
      const confirmed = await page.confirm({
        eyebrow: t('Start from a genre'),
        title: t('Replace what you wrote with this genre?'),
        description: t('Its description goes into the box and its suggestions are applied. What you have written here will be replaced.'),
        confirmLabel: t('Use this genre'),
      });
      if (!confirmed) return false;
    }
    return bridge().useBriefExample(genre.thesis);
  }

  function onClick(event) {
    const button = event.target?.closest?.('[data-brief-genre]');
    if (button) use(button.dataset.briefGenre);
  }

  if (root.document?.addEventListener) {
    root.document.addEventListener('click', onClick);
    root.addEventListener?.('atlas:interface-language-changed', () => render());
    render();
  }

  return Object.freeze({ render, use, writtenByApp });
});
