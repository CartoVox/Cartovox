/* Why this one: a chosen candidate's figures tied back to the words of the
   description that asked for them (candidate-view.js renderDetail).

   Only words whose suggestion is applied count, since they are what the
   search asked for, and only six figures are measured on a card. So a land
   shape, a land coverage or a coast is answered with this world's figure
   and where it stands among the others, and a climate or a people is said
   to wait for the build, which is true of every card.

   Loaded with the Create workspace, not at Library start. */
(function attachAtlasCandidateWhy(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.AtlasCandidateWhy = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function candidateWhyModule() {
  'use strict';

  //: [figure key, direction]: 1 more is the answer, -1 less is, 0 a count.
  const WHY_FIGURES = Object.freeze({
    'topology.archetype': { archipelago: ['islands', 1], inland_sea: ['seas', 1],
      pangaea: ['largest', 1], twin_hemispheres: ['continents', 0],
      fjordland: ['coast', 1], drowned: ['seas', 1], rifted: ['coast', 1] },
    'topology.land_fraction': { low: ['land', -1], high: ['land', 1],
      inland: ['land', 1], dry: ['land', 1] },
    'geology.coasts': { broken: ['coast', 1], fjorded: ['coast', 1],
      drowned: ['coast', 1], smooth: ['coast', -1] },
  });

  /* The list's rows as HTML. ``deps``: cues (the reading's), others (the
     visible worlds but this one), figureValues, figureLabel, formatFigure,
     t and escapeHtml, all from the candidate view. */
  function rows(world, deps) {
    const { figureValues, figureLabel, formatFigure, t, escapeHtml } = deps;
    const cues = (deps.cues || [])
      .filter(cue => cue?.agrees && !cue.dismissed && cue.source !== 'rules');
    if (!world || !cues.length) return [];
    const mine = figureValues(world) || {};
    const out = [];
    const seen = new Set();
    const later = [];
    cues.forEach(cue => {
      const figure = WHY_FIGURES[cue.field]?.[cue.value];
      const words = String(cue.evidence || '').trim();
      if (!words) return;
      if (!figure) {
        // A count or a rule is a check, listed with the checks below.
        if (!/^(must_have|prefer|avoid)\./.test(String(cue.field))) later.push(words);
        return;
      }
      const [key, direction] = figure;
      const value = mine[key];
      if (value === null || value === undefined || seen.has(key)) return;
      seen.add(key);
      const said = `${t(figureLabel(key).label)}: ${formatFigure(key, value)}`;
      const values = (deps.others || []).map(other => figureValues(other)?.[key])
        .filter(other => other !== null && other !== undefined);
      const beaten = direction > 0 ? values.filter(other => other < value).length
        : direction < 0 ? values.filter(other => other > value).length : 0;
      const rank = beaten && values.length
        ? t(direction > 0 ? 'more than {count} of the other {total}'
          : 'less than {count} of the other {total}', { count: beaten, total: values.length })
        : '';
      out.push(`<li><q>${escapeHtml(words)}</q> ${escapeHtml(rank ? `${said}, ${rank}` : said)}</li>`);
    });
    const waiting = [...new Set(later)].slice(0, 4);
    if (waiting.length) {
      out.push(`<li class="later">${escapeHtml(t(
        '{words}: made by the build; this preview shows only land and sea',
        { words: waiting.map(words => `“${words}”`).join(', ') }))}</li>`);
    }
    return out;
  }

  /* Fill the detail's list from the candidate view: ``node`` finds an
     element by id, ``deps`` carries the view's state, results and
     formatters. No world, or nothing to say, hides the list. */
  function render(node, world, deps) {
    const holder = node('candidate-detail-why');
    const list = node('candidate-detail-why-list');
    if (!holder || !list) return;
    const key = deps.candidateKey;
    const out = world ? rows(world, {
      ...deps,
      cues: deps.state?.briefReading?.cues,
      figureValues: deps.results.figureValues,
      others: (deps.results.visibleWorlds?.() || []).filter(other => key(other) !== key(world)),
    }) : [];
    list.innerHTML = out.join('');
    const changes = node('candidate-detail-why-controls');
    let links = '';
    if (changes) {
      const cues = world ? (deps.state?.briefReading?.cues || [])
        .filter(cue => cue.agrees && !cue.dismissed) : [];
      links = globalThis.AtlasCreateBriefControls?.links(cues, changes.ownerDocument, deps.state) || '';
      changes.hidden = !links;
      const options = changes.querySelector('[data-candidate-settings-links]');
      if (options) options.innerHTML = links || '';
    }
    holder.hidden = !out.length && !links;
  }

  return Object.freeze({ rows, render, WHY_FIGURES });
});
