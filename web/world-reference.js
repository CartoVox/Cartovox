/* One World reference page in Write (UF20): the world's charts, its facts
   and its physical dossier in place, one after another, with a short
   contents list. The three keep their own controllers -- world-charts.js,
   world-facts.js and the Compendium's Markdown renderer -- so nothing they
   read, sort, download, print or link to is reimplemented here; this page
   composes them and carries the reader to the section an old door named. */
(function attachAtlasWorldReference(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldReference = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function worldReferenceModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const SECTIONS = Object.freeze([
    Object.freeze({ key: 'charts', label: 'World charts' }),
    Object.freeze({ key: 'facts', label: 'World facts' }),
    Object.freeze({ key: 'dossier', label: 'Physical dossier' }),
  ]);
  /* The separate pages this one replaces. An old link, a saved Back entry,
     the tour or the palette still names one; it opens this page there. */
  const OLD_VIEWS = Object.freeze({
    charts: 'charts', world_facts: 'facts', raw_dossier: 'dossier',
  });

  /** The section an old Compendium page's name means, or ''. */
  function sectionFor(view) {
    return OLD_VIEWS[String(view)] || '';
  }

  function create(context = {}) {
    const doc = context.document;
    const state = context.state || {};
    const host = context.host;
    let article = null;

    function heading(level, label, id) {
      const node = doc.createElement('h' + level);
      node.textContent = t(label);
      node.setAttribute('data-i18n', label);
      if (id) node.id = id;
      return node;
    }

    function build() {
      const page = doc.createElement('article');
      page.id = 'world-reference';
      page.className = 'world-reference';
      page.append(heading(1, 'World', 'world-reference-title'));
      const contents = doc.createElement('nav');
      contents.className = 'world-reference-contents';
      contents.setAttribute('aria-label', t('Contents'));
      contents.setAttribute('data-i18n-attrs', 'aria-label');
      const caption = doc.createElement('span');
      caption.className = 'side-label';
      caption.textContent = t('Contents');
      caption.setAttribute('data-i18n', 'Contents');
      contents.append(caption);
      for (const section of SECTIONS) {
        const link = doc.createElement('a');
        link.className = 'btn btn-ghost btn-sm world-reference-jump';
        link.href = `#world-reference-${section.key}`;
        link.dataset.worldSection = section.key;
        link.textContent = t(section.label);
        link.setAttribute('data-i18n', section.label);
        contents.append(link);
      }
      page.append(contents);
      for (const section of SECTIONS) {
        const block = doc.createElement('section');
        block.className = 'world-reference-section';
        block.id = `world-reference-${section.key}`;
        block.setAttribute('aria-label', t(section.label));
        block.setAttribute('data-i18n-attrs', 'aria-label');
        const body = doc.createElement('div');
        body.className = 'world-reference-body';
        body.id = `world-reference-${section.key}-body`;
        block.append(body);
        page.append(block);
      }
      return page;
    }

    function reveal(key) {
      const section = SECTIONS.find(row => row.key === key) || SECTIONS[0];
      state.codexWorldSection = section.key;
      article?.querySelectorAll?.('[data-world-section]')?.forEach?.(link => {
        if (link.dataset.worldSection === section.key) link.setAttribute('aria-current', 'true');
        else link.removeAttribute('aria-current');
      });
      article?.querySelector?.(`#world-reference-${section.key}`)
        ?.scrollIntoView?.({ block: 'start' });
    }

    function localizeEarthDossier(container) {
      const intro = container.querySelector?.('blockquote p');
      const title = intro?.querySelector('strong')?.textContent;
      const mode = {'Observed Earth.': 'Observed Earth', 'Simulated Earth.': 'Simulated Earth'}[title];
      if (!mode) return;
      const label = (tag, key) => {
        const el = doc.createElement(tag);
        el.textContent = t(key);
        el.setAttribute('data-i18n', key);
        return el;
      };
      const explanation = mode === 'Observed Earth'
        ? 'Terrain, climate, rivers, lakes and land cover come from Earth data. Peoples, settlements and history are generated.'
        : 'Ground elevations come from NOAA ETOPO 2022 v1 (CC0). Climate is simulated rather than observed. Peoples, nations and settlements are generated.';
      // Only translate fixed text from the generated dossier. Authors' edits
      // and the providers’ required attribution stay exactly as written.
      if (intro.textContent.trim() !== title + ' ' + explanation) return;
      intro.replaceChildren(label('strong', mode), '. ', label('span', explanation));
      const fixed = new Set(['Sources', 'Matched physical features use names from Natural Earth (public domain).',
        'These named waters follow Natural Earth marine polygons. Area and extent use the water cells inside each boundary. The table lists the twelve largest.']);
      for (const element of container.querySelectorAll('h2, p')) {
        const key = element.textContent.trim();
        if (!element.childElementCount && fixed.has(key)) {
          element.textContent = t(key);
          element.setAttribute('data-i18n', key);
        }
      }
    }

    function render(section, options = {}) {
      if (!host) return null;
      const chosen = (SECTIONS.find(row => row.key === section) || SECTIONS[0]).key;
      const page = build();
      host.replaceChildren(page);
      article = page;
      const body = key => page.querySelector(`#world-reference-${key}-body`);
      const settling = [
        context.renderCharts?.(body('charts')),
        context.renderFacts?.(body('facts')),
      ].filter(result => result && typeof result.then === 'function');
      const dossier = body('dossier');
      dossier.append(heading(2, 'Physical dossier', 'world-reference-dossier-title'));
      const text = doc.createElement('div');
      text.className = 'world-reference-dossier-text';
      dossier.append(text);
      context.renderDossier?.(text, String(options.dossierMarkdown || ''));
      localizeEarthDossier(text);
      page.addEventListener('click', event => {
        const link = event.target?.closest?.('[data-world-section]');
        if (!link || !page.contains(link)) return;
        event.preventDefault();
        reveal(link.dataset.worldSection);
      });
      reveal(chosen);
      /* The charts and the facts read their values after the page is on
         screen and grow as they arrive; once they settle, put the section
         the reader asked for back at the top, unless they have chosen
         another meanwhile. */
      if (settling.length) {
        Promise.allSettled(settling).then(() => {
          if (article === page && state.codexWorldSection === chosen) reveal(chosen);
        });
      }
      return page;
    }

    return Object.freeze({ render });
  }

  return Object.freeze({ create, sectionFor, SECTIONS });
}));
