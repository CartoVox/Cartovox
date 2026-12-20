/* CartoVox: what Create's steps 2 and 3 show beside the choice itself.

   Step 2 (Candidates): the spread -- every card of the set placed by the two
   figures that differ most across it, a dot choosing its card -- the chosen
   world's detail in the side panel (or, before one is chosen, what the set
   spans), and a larger look at the card under the pointer or focus.

   Step 3 (Choose): the map made sharp on arrival (the quick rough preview,
   with the card's soft image standing in until it lands, in the same box),
   a globe of the same map, and the neighbours strip -- the rest of the set,
   to swap to without going back.

   candidate-results.js owns the sets and the card markup, candidate-choice.js
   owns the selection and Choose's facts; this module only draws. */
(function attachAtlasCandidateView(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCandidateView = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function candidateViewModule() {
    'use strict';
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
    const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    // How long the pointer rests on a card before its larger look opens.
    const PEEK_DELAY_MS = 260;
    // A typed seed is previewed once typing pauses.
    const SEED_PAUSE_MS = 500;
    // Sharp previews kept for swapping back and forth on Choose.
    const SHARP_CACHE = 12;
    // Legacy passes; tier-aware requests use the selected build grid below.
    const SHARP_PASSES = Object.freeze([
      Object.freeze({ width: 480, height: 240 }),
      Object.freeze({ width: 720, height: 360 }),
    ]);

    const { candidateKey, candidateSource } = typeof module !== 'undefined' && module.exports
      ? require('./create-workflow.js') : globalThis.AtlasCreateWorkflow;

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const results = context.results || {};
      const escapeHtml = context.escapeHtml || (value => String(value));
      const request = context.fetch;
      const ImageConstructor = context.Image;
      const select = context.select || (() => false);
      // The build's structural inputs (AtlasCreateWorkflow.generationInputs):
      // Choose's sharp map, and its checks, are the world the build makes.
      const generationInputs = context.generationInputs || (() => ({}));
      const briefSignature = context.briefSignature || (() => '');
      const seedValue = context.seedValue || (() => null);
      const onSharp = context.onSharp || (() => {});
      const strait = globalThis.AtlasCandidateStrait?.create({document: doc, fetch: request, inputs: generationInputs});
      const listeners = [];
      const sharpCache = new Map();
      let initialized = false;
      let peekTimer = null;
      let peekCard = null;
      // The card the pointer rests on, whether or not its larger look is open.
      let hoverCard = null;
      let seedTimer = null;
      // The sharp map on screen (seed+brief and width), the world Choose
      // shows, the one last asked for, and the queue of one.
      let shown = { key: '', width: 0 };
      let subjectKey = '';
      let requestedKey = '';
      let queued = null;
      let pumping = false;
      let chooseSubject = null;
      let globe = null;
      let globeTexture = '';
      let requestedGlobeTexture = '';
      let chooseObserver = null;
      let resizeObserver = null;
      let globeObserver = null;

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function listen(target, type, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler, options);
        listeners.push([target, type, handler, options]);
      }

      function reducedMotion() {
        return doc.documentElement?.getAttribute?.('data-motion') === 'reduced'
          || Boolean(win.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
      }

      function nameOf(world) {
        return world ? results.candidateName?.(world) || 'This world' : '';
      }

      function chosen() {
        return results.findCandidate?.(state.candidateSelected) || null;
      }

      function figureLabel(key) {
        return (results.FIGURE_KEYS || []).find(item => item.key === key) || { key, label: key, short: key };
      }

      /* The spread ------------------------------------------------------- */

      /* The two figures that tell this set apart best: a figure scores by
         how widely the middle half of its values spreads around their median
         (so one outlier cannot carry an axis), discounted by how many worlds
         share a value (ten worlds with no inner sea would put ten dots on a
         single point). */
      function spreadAxes(worlds) {
        const keys = (results.FIGURE_KEYS || []).map(item => item.key);
        const scored = keys.map(key => {
          const values = worlds.map(world => results.figureValues?.(world)?.[key])
            .filter(value => value !== null && value !== undefined && Number.isFinite(value));
          if (values.length < Math.max(3, worlds.length - 1)) return { key, score: 0 };
          const sorted = values.slice().sort((a, b) => a - b);
          const at = share => {
            const index = (sorted.length - 1) * share;
            const low = Math.floor(index);
            return sorted[low] + (sorted[Math.ceil(index)] - sorted[low]) * (index - low);
          };
          const spread = at(0.75) - at(0.25);
          const distinct = new Set(values.map(value => Number(value.toPrecision(3)))).size;
          const variation = spread / Math.max(Math.abs(at(0.5)), 1e-6);
          return { key, score: distinct < 3 ? 0 : variation * (distinct / values.length) };
        }).filter(item => item.score > 0.04)
          .sort((left, right) => right.score - left.score);
        return scored.length >= 2 ? [scored[0].key, scored[1].key] : null;
      }

      function formatFigure(key, value, unit = true) {
        if (value === null || value === undefined) return '—';
        const label = figureLabel(key);
        const rounded = Math.abs(value) >= 10 || Number.isInteger(value)
          ? String(Math.round(value)) : decimalText(unsignedZero(value.toFixed(1)));
        return `${rounded}${unit ? label.unit || '' : ''}`;
      }

      /* "8–63", "27–73%", "0.9–10 M km²": the unit once, at the end. */
      function formatRange(key, low, high) {
        // Ends that round to one figure ("30–30%") are one figure.
        return formatFigure(key, low) === formatFigure(key, high) ? formatFigure(key, low)
          : `${formatFigure(key, low, false)}–${formatFigure(key, high)}`;
      }

      function renderSpread() {
        const figure = node('candidate-spread');
        const plot = node('candidate-spread-plot');
        if (!figure || !plot) return false;
        const worlds = results.visibleWorlds?.() || [];
        const axes = worlds.length >= 3 ? spreadAxes(worlds) : null;
        figure.hidden = !axes;
        const disclosure = node('compare-spread');
        if (disclosure) disclosure.hidden = !axes;
        if (!axes) {
          plot.innerHTML = '';
          return false;
        }
        const [xKey, yKey] = axes;
        const points = worlds.map(world => ({ world, values: results.figureValues(world) }))
          .filter(point => point.values[xKey] !== null && point.values[yKey] !== null);
        const range = key => {
          const values = points.map(point => point.values[key]);
          return [Math.min(...values), Math.max(...values)];
        };
        const [xMin, xMax] = range(xKey);
        const [yMin, yMax] = range(yKey);
        const place = (value, low, high) => (high > low ? (value - low) / (high - low) : 0.5);
        /* Dots that would land on one another step aside along the row.
           Closeness is judged on screen, not by grid cell: two worlds a
           whisker apart either side of a cell edge still covered each other,
           and the one drawn first could not be clicked. A dot's target is
           twice its size, so centres keep a target's radius and a little
           more apart. */
        const width = plot.clientWidth || 320;
        const height = plot.clientHeight || 92;
        const apart = 12;
        const placed = [];
        const crowded = (left, top) => placed.some(other =>
          Math.hypot((left - other.left) * width / 100, (top - other.top) * height / 100) < apart);
        const chosenSeed = Number(state.candidateSelected);
        const anyChosen = points.some(point => candidateKey(point.world) === chosenSeed);
        plot.innerHTML = points.map((point, index) => {
          const x = place(point.values[xKey], xMin, xMax);
          const y = place(point.values[yKey], yMin, yMax);
          const home = 4 + x * 92;
          const top = 6 + (1 - y) * 86;
          let left = home;
          for (let step = 1; crowded(left, top) && step <= 2 * points.length; step += 1) {
            const nudge = (step % 2 ? 1 : -1) * Math.ceil(step / 2) * apart * 100 / width;
            left = Math.min(100, Math.max(0, home + nudge));
          }
          placed.push({ left, top });
          const seed = escapeHtml(candidateKey(point.world));
          const name = nameOf(point.world);
          const selected = candidateKey(point.world) === chosenSeed;
          const decision = state.candidateCuration?.[String(candidateKey(point.world))] || {};
          const label = `${name}: ${figureLabel(xKey).label} ${formatFigure(xKey, point.values[xKey])}, ${
            figureLabel(yKey).label} ${formatFigure(yKey, point.values[yKey])}`;
          return `<button type="button" class="candidate-spread-dot${selected ? ' is-selected' : ''}${
            decision.rejected ? ' is-rejected' : ''}${decision.favorite ? ' is-favourite' : ''}"
            role="radio" aria-checked="${selected}" tabindex="${selected || (!anyChosen && index === 0) ? 0 : -1}"
            data-seed="${seed}" style="left:${left.toFixed(2)}%;top:${top.toFixed(2)}%"
            aria-label="${escapeHtml(label)}" data-tip="${escapeHtml(label)}"></button>`;
        }).join('');
        const axis = (id, key, low, high) => {
          const out = node(id);
          if (out) {
            out.textContent = `${figureLabel(key).short} ${formatRange(key, low, high)}`;
          }
        };
        axis('candidate-spread-x', xKey, xMin, xMax);
        axis('candidate-spread-y', yKey, yMin, yMax);
        /* Unlabelled dots read as decoration. The caption says what a dot
           is and what places it, in the reader's words. */
        let caption = figure.querySelector?.('.candidate-spread-caption');
        if (!caption && doc.createElement) {
          caption = doc.createElement('p');
          caption.className = 'candidate-spread-caption';
          figure.insertBefore?.(caption, figure.firstChild);
        }
        if (caption) {
          caption.textContent = t('Each dot is a candidate. Up: {y}. Across: {x}. Click a dot to choose it.', {
            y: t(figureLabel(yKey).label), x: t(figureLabel(xKey).label) });
        }
        if (figure.dataset) {
          figure.dataset.x = xKey;
          figure.dataset.y = yKey;
        }
        return true;
      }

      function onSpreadClick(event) {
        const dot = event.target?.closest?.('.candidate-spread-dot');
        if (dot) select(dot.dataset.seed, { from: 'spread' });
      }

      function onSpreadKey(event) {
        const dot = event.target?.closest?.('.candidate-spread-dot');
        if (!dot) return;
        const dots = [...(node('candidate-spread-plot')?.querySelectorAll?.('.candidate-spread-dot') || [])];
        const index = dots.indexOf(dot);
        const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
        if (!step) return;
        event.preventDefault?.();
        const next = dots[(index + step + dots.length) % dots.length];
        if (!next) return;
        select(next.dataset.seed, { from: 'spread' });
        node('candidate-spread-plot')?.querySelector?.(
          `.candidate-spread-dot[data-seed="${next.dataset.seed}"]`)?.focus?.();
      }

      /* A dot and its card answer to each other under the pointer. */
      function spotlight(seed, on) {
        const key = String(seed);
        for (const item of doc.querySelectorAll?.(
          '#seed-grid .candidate-card, #candidate-spread-plot .candidate-spread-dot') || []) {
          if (item.dataset.seed === key) item.classList.toggle('is-spotlit', on);
        }
      }

      /* The side panel's detail ------------------------------------------- */

      function figureRows(subject) {
        const facts = results.figures?.(subject);
        if (!facts) return '';
        const rows = [
          ['Major continents', facts.continents ?? '—'],
          ['Largest landmass', facts.largest],
          ['Land', facts.land],
          ['Islands', facts.islands],
          ['Inner seas', facts.seas],
          ['Coast complexity', facts.coast],
        ];
        return rows.map(([label, value]) => `<div><dt>${escapeHtml(t(label))}</dt><dd>${
          escapeHtml(value)}</dd></div>`).join('');
      }

      /* What a set spans, figure by figure: the side panel before a world
         is chosen. */
      function rangeRows(worlds) {
        return (results.FIGURE_KEYS || []).map(item => {
          const values = worlds.map(world => results.figureValues?.(world)?.[item.key])
            .filter(value => value !== null && value !== undefined);
          if (!values.length) return '';
          const text = formatRange(item.key, Math.min(...values), Math.max(...values));
          return `<div><dt>${escapeHtml(t(item.label))}</dt><dd>${escapeHtml(text)}</dd></div>`;
        }).join('');
      }

      // Why this one (candidate-why.js, with the Create workspace).
      const renderWhy = world => globalThis.AtlasCandidateWhy?.render(node, world,
        { state, results, candidateKey, figureLabel, formatFigure, t, escapeHtml });

      function renderDetail() {
        const host = node('candidate-detail');
        if (!host) return null;
        const world = chosen();
        const image = node('candidate-detail-image');
        const name = node('candidate-detail-name');
        const fit = node('candidate-detail-fit');
        const figures = node('candidate-detail-figures');
        const checks = node('candidate-detail-checks');
        const stories = node('candidate-detail-stories');
        const note = node('candidate-detail-note');
        if (host.dataset) host.dataset.detail = world ? 'chosen' : 'set';
        if (!world) {
          const worlds = results.visibleWorlds?.() || [];
          if (image) {
            image.hidden = true;
            image.removeAttribute?.('src');
          }
          if (name) name.textContent = worlds.length ? t('Across the {count}', { count: worlds.length }) : '';
          if (fit) {
            fit.textContent = '';
            fit.className = 'candidate-fit';
          }
          if (figures) figures.innerHTML = rangeRows(worlds);
          if (checks) checks.innerHTML = '';
          if (stories) stories.innerHTML = '';
          if (note) note.hidden = true;
          renderWhy(null);
          return 'set';
        }
        const edited = globalThis.AtlasShapeEditor?.version?.(state, world);
        const picture = edited?.picture || world.thumbnail || '';
        if (image) {
          image.hidden = !picture;
          if (picture && image.getAttribute?.('src') !== picture) image.src = picture;
          image.alt = picture ? t('Map of {name}', { name: nameOf(world) }) : '';
        }
        if (name) name.textContent = nameOf(world) + (edited ? ' · ' + t('Edited') : '');
        const summary = results.fitSummary?.(world.contract || {});
        if (fit) {
          // The chosen card's meter, with the checks listed whole below it.
          const meter = results.meterMarkup?.(world.contract || {}) || '';
          if (meter) {
            fit.innerHTML = meter;
            fit.className = 'candidate-fit has-meter';
          } else {
            fit.textContent = summary?.text || '';
            fit.className = `candidate-fit ${summary?.tone || ''}`.trim();
          }
        }
        if (figures) figures.innerHTML = figureRows(world);
        renderWhy(world);
        if (checks) {
          checks.innerHTML = (world.contract?.checks || [])
            .map(check => results.checkRow?.(check) || '').join('')
            + (results.leftOutRow?.(world.contract) || '');
        }
        if (stories) {
          stories.innerHTML = (world.story_affordances || []).map(story =>
            `<li>${escapeHtml(story)}</li>`).join('')
            + (world.placed_regions || []).map(region => `<li data-placed-region-report><strong>${escapeHtml(region.name || t('Authored area'))}:</strong> ${
              escapeHtml(Number(region.land_cells) === 0 ? t('This area has no land in this candidate. Move it in Describe to affect generation.')
                : t('{land} land cells in the approximate preview; {compatible} compatible with its description.', {
                  land: Number(region.land_cells), compatible: Number(region.climate_compatible_cells) }))
              }</li>`).join('');
        }
        if (note) {
          const decision = state.candidateCuration?.[String(candidateKey(world))] || {};
          const taste = world.taste?.applied ? world.taste.explanation : '';
          const text = decision.rejected
            ? (decision.reason ? t('Rejected: {reason}', { reason: decision.reason }) : t('Rejected'))
            : decision.note || taste || '';
          note.textContent = text;
          note.hidden = !text;
        }
        return 'chosen';
      }

      /* The larger look --------------------------------------------------- */

      function peekHost() {
        return node('candidate-peek');
      }

      function hidePeek() {
        if (peekTimer) win.clearTimeout?.(peekTimer);
        peekTimer = null;
        peekCard = null;
        const peek = peekHost();
        if (peek && !peek.hidden) {
          peek.hidden = true;
          peek.classList?.remove('is-open');
        }
      }

      function showPeek(card) {
        const peek = peekHost();
        const pane = peek?.parentElement;
        const world = results.findCandidate?.(card?.dataset?.seed);
        if (!peek || !pane || !world || state.candidateCompareOpen) return false;
        const facts = results.figures?.(world) || {};
        const summary = results.fitSummary?.(world.contract || {});
        peek.innerHTML = `${world.thumbnail
          ? `<img src="${escapeHtml(world.thumbnail)}" alt="">` : ''}<span class="candidate-peek-head"><strong>${
          escapeHtml(nameOf(world))}</strong>${results.meterMarkup?.(world.contract || {})
          || `<span class="candidate-fit ${escapeHtml(summary?.tone || '')}">${escapeHtml(summary?.text || '')}</span>`}</span><span class="candidate-peek-numbers">${
          escapeHtml(t('{continents} continents · {islands} islands · {largest} in the largest landmass · {land} land', {
            continents: facts.continents ?? '—', islands: facts.islands, largest: facts.largest, land: facts.land }))}</span>`;
        // Prefer beside the card, then above or below when the middle
        // column leaves neither side enough room for a larger preview.
        const paneBox = pane.getBoundingClientRect();
        const cardBox = card.getBoundingClientRect();
        const width = Math.round(Math.min(cardBox.width * 2, paneBox.width * 0.56, 520));
        peek.style.width = `${width}px`;
        peek.hidden = false;
        const height = peek.offsetHeight || Math.round(width / 2 + 56);
        const gap = 12;
        const cardLeft = cardBox.left - paneBox.left + pane.scrollLeft;
        const cardTop = cardBox.top - paneBox.top + pane.scrollTop;
        let left = cardLeft + cardBox.width + gap;
        if (left + width > pane.scrollLeft + pane.clientWidth) left = cardLeft - width - gap;
        const lowest = pane.scrollTop + pane.clientHeight - height - 4;
        let top = Math.max(pane.scrollTop + 4, Math.min(cardTop, lowest));
        if (left < pane.scrollLeft) {
          left = Math.max(pane.scrollLeft, Math.min(cardLeft + (cardBox.width - width) / 2,
            pane.scrollLeft + pane.clientWidth - width));
          if (cardTop + cardBox.height + gap <= lowest) {
            top = cardTop + cardBox.height + gap;
          } else if (cardTop - height - gap >= pane.scrollTop + 4) {
            top = cardTop - height - gap;
          } else {
            hidePeek();
            return false;
          }
        }
        peek.style.left = `${Math.round(left)}px`;
        peek.style.top = `${Math.round(top)}px`;
        peek.classList?.toggle('is-instant', reducedMotion());
        peek.classList?.add('is-open');
        peekCard = card;
        return true;
      }

      function onCardOver(event) {
        if (event.pointerType === 'touch') return;
        const card = event.target?.closest?.('.candidate-card');
        if (card) hoverCard = card;
        if (!card || card === peekCard) return;
        if (peekTimer) win.clearTimeout?.(peekTimer);
        spotlight(card.dataset.seed, true);
        // Already open: follow the pointer at once, the way a tooltip does.
        if (peekCard) {
          showPeek(card);
          return;
        }
        peekTimer = win.setTimeout?.(() => showPeek(card), PEEK_DELAY_MS);
      }

      function onCardOut(event) {
        const card = event.target?.closest?.('.candidate-card');
        if (!card) return;
        const into = event.relatedTarget?.closest?.('.candidate-card');
        if (into === card) return;
        if (hoverCard === card) hoverCard = null;
        spotlight(card.dataset.seed, false);
        if (!into) hidePeek();
      }

      /* A scroll moves the cards, so an open look is in the wrong place: hide
         it. But the card still under a resting pointer keeps its look, as if
         newly pointed at. The browser reports the scroll a frame after the
         pointer lands, so a card scrolled under the pointer -- by the wheel,
         or by being brought into view -- used to lose its look until the
         pointer moved again. */
      function onPaneScroll() {
        const card = hoverCard;
        hidePeek();
        if (card?.isConnected && card.matches?.(':hover')) {
          peekTimer = win.setTimeout?.(() => showPeek(card), PEEK_DELAY_MS);
        }
      }

      function onCardFocus(event) {
        const pick = event.target?.closest?.('.candidate-pick');
        if (!pick || !pick.matches?.(':focus-visible')) return;
        const card = pick.closest('.candidate-card');
        if (card) showPeek(card);
      }

      function onCardBlur(event) {
        const into = event.relatedTarget?.closest?.('#seed-grid .candidate-pick');
        if (!into) hidePeek();
      }

      /* Step 3: sharp map, globe, neighbours ------------------------------ */

      /* On screen: its stage shown, and Create itself the tab in view. */
      function chooseVisible() {
        const stage = node('create-stage-build');
        return Boolean(stage && !stage.hidden && stage.getClientRects?.().length);
      }

      function selectedTier() {
        const value = doc.querySelector?.('input[name="header-tier"]:checked')?.value;
        return ['sketch', 'quick', 'full'].includes(value) ? value : null;
      }

      function targetWidth(tier) {
        return ({ sketch: 360, quick: 720, full: 1440 })[tier] || 720;
      }

      function sharpKeyFor(subject) {
        return subject ? `${candidateKey(subject)}|${subject.inputs_hash || ''}|${subject.preset}|${briefSignature()}|${subject.tier || ""}` : '';
      }

      /* Cache each tier separately. Draft images can appear early; measured
         facts come from the pass using the build's own numerical grid. */
      function remember(key, width, data) {
        const entry = Object.assign({}, sharpCache.get(key) || {}, { [width]: data });
        sharpCache.delete(key);
        sharpCache.set(key, entry);
        while (sharpCache.size > SHARP_CACHE) sharpCache.delete(sharpCache.keys().next().value);
      }

      function largest(entry) {
        const widths = Object.keys(entry || {}).map(Number).sort((a, b) => b - a);
        return widths.length ? { width: widths[0], data: entry[widths[0]] } : null;
      }

      function seedEntry(seed) {
        if (seed === null || seed === undefined) return null;
        const preset = state.activePreset || 'balanced';
        const tier = selectedTier();
        return sharpCache.get(sharpKeyFor({ seed, preset, tier }));
      }

      function sharpFor(seed) {
        return seedEntry(seed)?.[targetWidth(selectedTier())] || null;
      }

      function previewImageFor(seed) {
        return largest(seedEntry(seed))?.data?.thumbnail || '';
      }

      /* A chosen candidate measured at its selected build tier, once that
         pass has landed. It estimates the structure
         at that grid; the finished simulation is checked again after build.
         Null before it lands. */
      function detailFor(world) {
        if (!world) return null;
        const key = sharpKeyFor({ ...candidateSource(world),
          preset: world.preset || state.activePreset || 'balanced', tier: selectedTier() });
        return sharpCache.get(key)?.[targetWidth(selectedTier())] || null;
      }

      function openingImageFor(world) {
        if (!world) return null;
        const sharp = node('create-choose-sharp');
        const readySharp = () => {
          const detail = detailFor(world);
          return detail?.thumbnail && sharp?.complete && sharp.naturalWidth
            && !sharp.hidden && sharp.getAttribute('src') === detail.thumbnail;
        };
        if (readySharp()) return { image: sharp };
        const card = node('create-choose-image');
        if (!world.thumbnail || !card?.complete || !card.naturalWidth
            || card.hidden || card.getAttribute('src') !== world.thumbnail) return null;
        return {
          image: card,
          refine(callback) {
            const loaded = () => {
              if (readySharp()) callback(sharp);
            };
            sharp?.addEventListener('load', loaded);
            return () => sharp?.removeEventListener('load', loaded);
          },
        };
      }

      function checkText(check) {
        if (check?.actual) return String(check.actual);
        const value = Number(check?.value);
        if (check?.value === null || check?.value === undefined || !Number.isFinite(value)) return '—';
        if (check.unit === '%') {
          const digits = Math.abs(value) >= 100 ? 0 : Math.abs(value) >= 10 ? 1 : 2;
          return `${Number(value.toFixed(digits))}%`;
        }
        const text = Math.abs(value) >= 10 || Number.isInteger(value)
          ? String(Math.round(value)) : decimalText(unsignedZero(value.toFixed(1)));
        return `${text}${check.unit || ''}`;
      }

      /* One plain line for each check the sharper map answers differently
         from the card, kind 'changed': one that passed there and fails here
         or the other way, or a continent count that moved. A measured number
         that visibly moved while its answer held is kind 'moved', and says
         the bound held: it is disclosed, not a change. */
      function changedChecks(cardContract, detailContract) {
        const card = new Map((cardContract?.checks || [])
          .filter(check => check?.scored !== false && check.id).map(check => [check.id, check]));
        return (detailContract?.checks || []).flatMap(check => {
          const before = check?.scored === false ? null : card.get(check?.id);
          if (!before) return [];
          const flipped = Boolean(before.passed) !== Boolean(check.passed);
          const measured = value => typeof value === 'number' && Number.isFinite(value);
          const moved = before.metric === check.metric && before.unit === check.unit
            && measured(before.value) && measured(check.value)
            && checkText(before) !== checkText(check);
          const line = t('{label}: {card} on the card, {now} at this size', {
            label: check.label, card: checkText(before), now: checkText(check) });
          if (flipped || (moved && check.metric === 'major_continent_count')) return [{ kind: 'changed', line }];
          return moved ? [{ kind: 'moved',
            line: `${line} ${check.passed ? t('(still what you asked for)') : t('(still not what you asked for)')}` }] : [];
        });
      }

      /* A draft may arrive first; facts wait for the selected build grid.
         Standalone callers without a tier retain the older two-pass sizing. */
      function passesFor(subject) {
        if (subject?.tier) {
          const width = targetWidth(subject.tier);
          const final = { width, height: width / 2, tier: subject.tier };
          return width <= 480 ? [final] : [SHARP_PASSES[0], final];
        }
        if (subject?.candidate) return SHARP_PASSES;
        const box = node('create-choose-image')?.parentElement?.clientWidth || 0;
        return box * (win.devicePixelRatio || 1) > SHARP_PASSES[0].width * 1.2
          ? SHARP_PASSES : SHARP_PASSES.slice(0, 1);
      }

      function setPreviewState(mode, text = '') {
        const host = node('create-choose');
        if (host?.dataset) host.dataset.preview = mode;
        const line = node('create-choose-preview-state');
        if (!line) return;
        line.textContent = text;
        if (mode === 'failed') {
          const retry = doc.createElement?.('button');
          if (retry) {
            retry.type = 'button';
            retry.className = 'text-btn create-choose-retry';
            retry.textContent = t('Try again');
            line.appendChild(retry);
          }
        }
      }

      function showSharp(data, key, width) {
        const sharp = node('create-choose-sharp');
        if (!sharp || !data?.thumbnail) return;
        if (shown.key === key && shown.width === width && !sharp.hidden) return;
        const refining = shown.key === key && !sharp.hidden;
        shown = { key, width };
        sharp.src = data.thumbnail;
        sharp.alt = node('create-choose-image')?.alt || t('Map of this seed');
        sharp.hidden = false;
        if (!refining) {
          // From the soft image beneath, on the next frame; a larger pass of
          // the same map replaces the smaller one in place.
          sharp.classList?.toggle('is-instant', reducedMotion());
          sharp.classList?.remove('is-in');
          const reveal = () => sharp.classList?.add('is-in');
          if (win.requestAnimationFrame) win.requestAnimationFrame(reveal);
          else reveal();
        }
        node('create-choose-empty')?.setAttribute?.('hidden', '');
        if (host()?.dataset?.preview !== 'sharp') setPreviewState('sharp');
        wrapGlobe(data.thumbnail);
      }

      function host() {
        return node('create-choose');
      }

      function clearSharp() {
        shown = { key: '', width: 0 };
        const sharp = node('create-choose-sharp');
        if (sharp) {
          sharp.hidden = true;
          sharp.classList?.remove('is-in');
          sharp.removeAttribute?.('src');
        }
      }

      async function decode(url) {
        if (!ImageConstructor) return;
        await new Promise((resolve, reject) => {
          const image = new ImageConstructor();
          image.onload = resolve;
          image.onerror = () => reject(new Error(t('The preview image could not be decoded.')));
          image.src = url;
        });
      }

      /* The width Choose's picture shows at, in device pixels, so the build
         size's map is drawn for this screen rather than enlarged (a 2560
         screen used to see a 720-wide picture stretched to 1,700 px). */
      function pictureWidth() {
        const box = node('create-choose-image')?.parentElement?.clientWidth || 0;
        return Math.round(box * (win.devicePixelRatio || 1));
      }

      async function fetchPreview(subject, pass) {
        const picture = pass.tier ? pictureWidth() : 0;
        const response = await request('/api/preview', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            seed: subject.seed,
            preset: subject.preset,
            width: pass.width,
            height: pass.height,
            ...(pass.tier ? { tier: pass.tier } : {}),
            ...(picture > 0 ? { picture_width: picture } : {}),
            ...generationInputs({ candidate: subject.choice_id ?? (subject.candidate ? subject.seed : null) }),
          }),
        });
        const data = await response.json();
        if (!response.ok || typeof data?.thumbnail !== 'string'
            || !data.thumbnail.startsWith('data:image/')) {
          throw new Error(data?.error || t('The preview returned no map.'));
        }
        await decode(data.thumbnail);
        // The device pixels it was drawn for: a wider stage asks again.
        data.picture_px = picture;
        return data;
      }

      /* The stage grew past the pixels its picture was drawn for (a window
         maximised onto a 2560 screen): the selected size's map is drawn
         again for the new width and swapped in place, never through the
         rougher draft. */
      let refitTimer = null;
      let refitting = false;

      function refit() {
        refitTimer = null;
        const subject = chooseSubject;
        if (refitting || !subject?.tier || !chooseVisible()) return;
        const key = sharpKeyFor(subject);
        const width = targetWidth(subject.tier);
        const data = sharpCache.get(key)?.[width];
        if (!data || shown.key !== key || pictureWidth() <= (Number(data.picture_px) || 0) * 1.15) return;
        refitting = true;
        fetchPreview(subject, { width, height: width / 2, tier: subject.tier }).then(fresh => {
          remember(key, width, fresh);
          if (initialized && sharpKeyFor(chooseSubject) === key) {
            shown = { key, width: 0 };
            showSharp(fresh, key, width);
          }
        }).catch(() => {}).finally(() => { refitting = false; });
      }

      function onChooseResize() {
        if (refitTimer) win.clearTimeout?.(refitTimer);
        refitTimer = win.setTimeout?.(refit, 400) ?? null;
      }

      /* Each size under "What to make" shows this world at that size: one
         close stretch of its coast and high ground (the server's
         detail_focus), cut from the size's own preview, so Sketch is
         visibly coarser than Full. The sizes not chosen are previewed after
         the chosen one, smallest first, and kept: choosing one then shows
         its map at once. The atlas keeps its plate picture. */
      const MAKE_TIERS = Object.freeze(['sketch', 'quick', 'full']);
      // The share of the world's width a close-up shows (world/preview.py).
      const DETAIL_SHARE = 1 / 12;
      let tierFocus = null;
      let tierArtWorld = '';

      function makeArt(tier) {
        return doc.getElementById?.(`create-make-${tier}`)?.closest?.('.create-make-option')
          ?.querySelector?.('.create-make-art') || null;
      }

      function clearTierArt() {
        tierFocus = null;
        for (const tier of MAKE_TIERS) {
          const art = makeArt(tier);
          if (!art) continue;
          art.classList?.remove('has-world');
          art.querySelector?.('canvas.create-make-world')?.remove?.();
        }
      }

      function loadedImage(src) {
        return new Promise((resolve, reject) => {
          const image = new ImageConstructor();
          image.onload = () => resolve(image);
          image.onerror = reject;
          image.src = src;
        });
      }

      async function paintTierArt(tier, data) {
        const art = makeArt(tier);
        if (!art || !ImageConstructor || !data?.thumbnail || typeof doc.createElement !== 'function') return;
        tierFocus = tierFocus || data.preview?.detail_focus || [0.5, 0.5];
        const image = await loadedImage(data.thumbnail);
        const across = image.naturalWidth || image.width;
        const down = image.naturalHeight || image.height;
        if (!across || !down) return;
        const box = art.getBoundingClientRect?.() || {};
        const scale = win.devicePixelRatio || 1;
        const width = Math.max(2, Math.round((Number(box.width) || 80) * scale));
        let canvas = art.querySelector?.('canvas.create-make-world');
        if (!canvas) {
          canvas = doc.createElement('canvas');
          canvas.className = 'create-make-world';
          canvas.setAttribute('aria-hidden', 'true');
          art.appendChild(canvas);
        }
        canvas.width = width;
        canvas.height = Math.round(width / 2);
        const cropWidth = across * DETAIL_SHARE;
        const cropHeight = cropWidth / 2;
        const left = Math.min(Math.max(0, tierFocus[0] * across - cropWidth / 2), across - cropWidth);
        const top = Math.min(Math.max(0, tierFocus[1] * down - cropHeight / 2), down - cropHeight);
        const ctx = canvas.getContext('2d');
        ctx.imageSmoothingQuality = 'high';
        ctx.drawImage(image, left, top, cropWidth, cropHeight, 0, 0, canvas.width, canvas.height);
        art.classList?.add('has-world');
      }

      async function sampleTiers(subject) {
        const key = sharpKeyFor(subject);
        const still = () => initialized && !queued && sharpKeyFor(chooseSubject) === key;
        // The chosen size first (it is cached), then the rest, smallest first.
        const order = [subject.tier, ...MAKE_TIERS.filter(tier => tier !== subject.tier)];
        for (const tier of order) {
          if (!still()) return;
          // Only a size with a picture to show is previewed for it.
          if (!makeArt(tier)?.getClientRects?.().length) continue;
          const sized = { ...subject, tier };
          const width = targetWidth(tier);
          let data = sharpCache.get(sharpKeyFor(sized))?.[width] || null;
          if (!data) {
            try {
              data = await fetchPreview(sized, { width, height: width / 2, tier });
              remember(sharpKeyFor(sized), width, data);
            } catch (_error) {
              continue;
            }
          }
          if (!still()) return;
          try { await paintTierArt(tier, data); } catch (_error) { /* the plate picture stays */ }
        }
      }

      /* The quick rough map (the request "Preview this seed" makes), drawn
         for the world on screen and swapped into the soft image's box, so
         nothing moves when it lands. One request at a time: swapping
         through the neighbours queues only the last one, and a map that
         lands after the author moved on is kept for when they come back. */
      function sharpen(subject) {
        if (!subject || !request || !initialized) return false;
        queued = Object.hasOwn(subject, 'tier') ? subject : { ...subject, tier: selectedTier() };
        if (!pumping) pump();
        return true;
      }

      async function pump() {
        pumping = true;
        try {
          while (queued && initialized) {
            const subject = queued;
            queued = null;
            const key = sharpKeyFor(subject);
            const current = () => initialized && sharpKeyFor(chooseSubject) === key;
            const passes = passesFor(subject);
            for (const pass of passes) {
              if (queued && sharpKeyFor(queued) !== key) break;
              let data = sharpCache.get(key)?.[pass.width] || null;
              if (!data) {
                if (current() && shown.key !== key) setPreviewState('loading', t('Sharpening…'));
                try {
                  data = await fetchPreview(subject, pass);
                  remember(key, pass.width, data);
                } catch (_error) {
                  // A larger pass that fails leaves the smaller one standing.
                  if (current()) {
                    setPreviewState('failed', pass.tier
                      ? t('Could not check this map at the selected build detail.')
                      : t('Could not sharpen this map.'));
                  }
                  break;
                }
              }
              if (!current()) break;
              showSharp(data, key, pass.width);
              // Redraw after every image; facts resolve from the cached
              // selected-tier pass, and remain pending during the draft.
              onSharp({ seed: Number(subject.seed), preset: subject.preset, data });
            }
            // The sizes' own pictures, once the chosen size's map is up.
            if (subject.tier && current() && !queued && shown.key === key) await sampleTiers(subject);
          }
        } finally {
          pumping = false;
        }
      }

      async function wrapGlobe(url) {
        const host = node('create-choose-globe');
        if (!host || !url || !chooseVisible()) return false;
        requestedGlobeTexture = url;
        if (!context.Globe) {
          // The Library prepares Create's routes. Only a visible candidate
          // picture needs its globe, and its texture can change during load.
          const key = subjectKey;
          try { await context.ensurePlanet?.(); }
          catch (_error) { return false; }
          if (!initialized || subjectKey !== key || requestedGlobeTexture !== url || !chooseVisible()) return false;
        }
        const Globe = context.Globe;
        if (!Globe) return false;
        host.hidden = false;
        if (!globe) {
          if (win.ResizeObserver) {
            globeObserver = new win.ResizeObserver(() => globe?.onResize?.());
            globeObserver.observe(host);
          }
          try {
            globe = new Globe('create-choose-globe-canvas', 'create-choose-globe', {
              ids: { status: null, hud: null, spin: null, background: null, mode: null, reset: null,
                postcard: 'create-choose-postcard' },
              wheel: false,
              // The picture is named for the world on show, not the one open.
              postcardName: () => (chosen() ? nameOf(chosen())
                : chooseSubject ? `seed-${chooseSubject.seed}` : ''),
            });
          } catch (_error) {
            globe = null;
          }
          if (!globe?.ready) {
            // No WebGL here: the map beside it says everything the globe would.
            host.hidden = true;
            globe = null;
            return false;
          }
        }
        // Sized to its box now that the box is on screen.
        globe.onResize?.();
        if (globeTexture !== url) {
          globeTexture = url;
          globe.updateTexture?.(url);
        }
        return true;
      }

      function neighbourSet(world) {
        if (!world) return { worlds: [], title: '' };
        const seed = candidateKey(world);
        const more = Array.isArray(state.candidateVariations) ? state.candidateVariations : [];
        if (more.some(item => candidateKey(item) === seed)) {
          const worlds = results.visibleWorlds?.(more) || more;
          return { worlds, title: t('{count} nearby variations', { count: worlds.length }) };
        }
        const matches = Array.isArray(state.candidateWorlds) ? state.candidateWorlds : [];
        const shown = results.visibleWorlds?.(matches) || matches;
        // A chosen world the shortlist filter hides is still its own set's.
        const worlds = shown.some(item => candidateKey(item) === seed)
          ? shown : matches;
        return { worlds, title: worlds.length === 1 ? t('The 1 match') : t('The {count} matches', { count: worlds.length }) };
      }

      function renderNeighbours(world) {
        const section = node('create-choose-neighbours');
        const strip = node('create-choose-strip');
        if (!section || !strip) return 0;
        const { worlds, title } = neighbourSet(world);
        section.hidden = worlds.length < 2;
        if (section.hidden) {
          strip.innerHTML = '';
          return 0;
        }
        const heading = node('create-choose-neighbours-title');
        if (heading) heading.textContent = title;
        const chosenSeed = candidateKey(world);
        strip.innerHTML = worlds.map(item => {
          const seed = escapeHtml(candidateKey(item));
          const edited = globalThis.AtlasShapeEditor?.version?.(state, item);
          const selected = candidateKey(item) === chosenSeed;
          const decision = state.candidateCuration?.[String(candidateKey(item))] || {};
          const fit = results.fitSummary?.(item.contract || {});
          return `<button type="button" class="create-choose-neighbour${selected ? ' is-selected' : ''}${
            decision.rejected ? ' is-rejected' : ''}" role="radio" aria-checked="${selected}"
            tabindex="${selected ? 0 : -1}" data-i18n-attrs="data-tip" data-tip="Select this world to see its map and build options." data-seed="${seed}"><span class="create-choose-neighbour-map">${
            edited || item.thumbnail ? `<img src="${escapeHtml(edited?.picture || item.thumbnail)}" alt="">` : ''}</span><span
            class="create-choose-neighbour-name">${escapeHtml(nameOf(item))}${edited ? ' · '+escapeHtml(t('Edited')) : ''}</span>${
            results.meterMarkup?.(item.contract || {})
            || `<span class="candidate-fit ${escapeHtml(fit?.tone || '')}">${escapeHtml(fit?.text || '')}</span>`}</button>`;
        }).join('');
        // The chosen one in view, centred where the strip allows, by
        // scrolling the strip alone (never the page).
        const current = strip.querySelector?.('.create-choose-neighbour.is-selected');
        if (current && strip.clientWidth && strip.scrollWidth > strip.clientWidth) {
          const start = current.offsetLeft - strip.offsetLeft;
          const end = start + current.offsetWidth;
          if (start < strip.scrollLeft || end > strip.scrollLeft + strip.clientWidth) {
            strip.scrollLeft = Math.max(0, start - (strip.clientWidth - current.offsetWidth) / 2);
          }
        }
        return worlds.length;
      }

      function onNeighbourClick(event) {
        const item = event.target?.closest?.('.create-choose-neighbour');
        if (!item || item.classList.contains('is-selected')) return;
        select(item.dataset.seed, { from: 'neighbours' });
        node('create-choose-strip')?.querySelector?.(
          `.create-choose-neighbour[data-seed="${item.dataset.seed}"]`)?.focus?.({ preventScroll: true });
      }

      function onNeighbourKey(event) {
        const item = event.target?.closest?.('.create-choose-neighbour');
        if (!item) return;
        const items = [...(node('create-choose-strip')?.querySelectorAll?.('.create-choose-neighbour') || [])];
        const index = items.indexOf(item);
        const next = { ArrowRight: items[index + 1], ArrowLeft: items[index - 1],
          Home: items[0], End: items[items.length - 1] }[event.key];
        if (!next) return;
        event.preventDefault?.();
        select(next.dataset.seed, { from: 'neighbours' });
        node('create-choose-strip')?.querySelector?.(
          `.create-choose-neighbour[data-seed="${next.dataset.seed}"]`)?.focus?.({ preventScroll: true });
      }

      /* Choose was redrawn: `subject` is the world or seed it shows. */
      function syncChoose(kind, world) {
        let subject = null;
        if (kind === 'candidate' && world) {
          subject = { ...candidateSource(world), preset: world.preset || state.activePreset || 'balanced',
            candidate: true };
        } else if (kind === 'seed') {
          const seed = seedValue();
          if (seed !== null && seed !== undefined && Number.isFinite(Number(seed))) {
            subject = { seed: Number(seed), preset: state.activePreset || 'balanced' };
          }
        }
        if (subject) subject.tier = selectedTier();
        const previous = chooseSubject;
        chooseSubject = subject;
        if (kind === 'map') {
          const globeHost = node('create-choose-globe');
          if (globeHost) globeHost.hidden = true;
          globeTexture = '';
        }
        renderNeighbours(kind === 'candidate' ? world : null);
        const key = sharpKeyFor(subject);
        const shape = globalThis.AtlasShapeEditor?.version?.(state, world);
        const edited = shape && node('create-choose')?.classList?.contains('shape-edited') ? shape : null;
        const shortlist = world?.preview?.resolution;
        const detail = world && detailFor(world);
        strait?.sync(subject?.candidate && subject.tier && world.inputs_hash
          && Array.isArray(shortlist) && detail?.inputs_hash === world.inputs_hash
          && detail?.preview?.tier === subject.tier
          && detail.preview.resolution?.[0] > shortlist[0] && detail.preview.resolution?.[1] > shortlist[1]
          ? {...subject, key: edited ? key + edited.accepted.digest : key, choice: subject.choice_id ?? subject.seed, shortlist,
              hash: world.inputs_hash, preview: edited ? {...detail, thumbnail:edited.picture} : detail,
              edited} : null, Boolean(subject?.candidate));
        if (key !== subjectKey) {
          subjectKey = key;
          // Another world (not another size of this one): its sizes'
          // pictures are its own, so the last world's are taken down.
          const world = subject ? sharpKeyFor({ ...subject, tier: '' }) : '';
          if (world !== tierArtWorld) {
            tierArtWorld = world;
            clearTierArt();
          }
          if (seedTimer) {
            win.clearTimeout?.(seedTimer);
            seedTimer = null;
          }
          // Its own sharp map at once if it was drawn before, else its soft
          // one until the sharp one lands.
          const best = largest(sharpCache.get(key));
          if (best) showSharp(best.data, key, best.width);
          else {
            clearSharp();
            setPreviewState(subject ? 'soft' : 'none');
            // No picture of this one yet: the globe does not go on showing
            // the last.
            const soft = node('create-choose-image');
            const globeHost = node('create-choose-globe');
            if (globeHost && !(soft && !soft.hidden && soft.getAttribute?.('src'))) {
              globeHost.hidden = true;
              globeTexture = '';
            }
          }
        }
        if (!subject || !chooseVisible()) return subject;
        const soft = node('create-choose-image');
        if (!shown.key && soft && !soft.hidden && soft.getAttribute?.('src')) {
          wrapGlobe(soft.getAttribute('src'));
        }
        if (requestedKey === key) return subject;
        const go = () => {
          requestedKey = key;
          sharpen(subject);
        };
        if (kind === 'candidate' || !previous || previous.seed === subject.seed && previous.choice_id === subject.choice_id) go();
        else {
          // A seed being typed: once the typing pauses.
          seedTimer = win.setTimeout?.(() => {
            seedTimer = null;
            if (chooseVisible() && sharpKeyFor(chooseSubject) === key) go();
          }, SEED_PAUSE_MS);
        }
        return subject;
      }

      function onChooseShown() {
        if (!chooseVisible()) return;
        context.onChooseShown?.();
        if (globe) globe.onResize?.();
      }

      /* Step 2 was redrawn. */
      function syncCandidates() {
        renderSpread();
        renderDetail();
        if (peekCard && !peekCard.isConnected) hidePeek();
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        strait?.init(listen);
        const grid = elements.seedGrid || node('seed-grid');
        listen(grid, 'pointerover', onCardOver);
        listen(grid, 'pointerout', onCardOut);
        listen(grid, 'focusin', onCardFocus);
        listen(grid, 'focusout', onCardBlur);
        listen(grid, 'click', () => hidePeek());
        listen(grid?.parentElement, 'scroll', onPaneScroll);
        const plot = node('candidate-spread-plot');
        listen(plot, 'click', onSpreadClick);
        listen(plot, 'keydown', onSpreadKey);
        listen(plot, 'pointerover', event => {
          const dot = event.target?.closest?.('.candidate-spread-dot');
          if (dot) spotlight(dot.dataset.seed, true);
        });
        listen(plot, 'pointerout', event => {
          const dot = event.target?.closest?.('.candidate-spread-dot');
          if (dot) spotlight(dot.dataset.seed, false);
        });
        const strip = node('create-choose-strip');
        listen(strip, 'click', onNeighbourClick);
        listen(strip, 'keydown', onNeighbourKey);
        const refreshTier = () => Promise.resolve().then(() => {
          if (initialized && chooseSubject && chooseSubject.tier !== selectedTier()) {
            syncChoose(chooseSubject.candidate ? 'candidate' : 'seed', chosen());
          }
        });
        for (const radio of doc.querySelectorAll?.('input[name="header-tier"]') || []) {
          listen(radio, 'change', refreshTier);
        }
        listen(node('header-memory-profile'), 'change', refreshTier);
        listen(node('header-atlas'), 'change', refreshTier);
        listen(node('create-choose-preview-state'), 'click', event => {
          if (event.target?.closest?.('.create-choose-retry') && chooseSubject) {
            requestedKey = sharpKeyFor(chooseSubject);
            sharpen(chooseSubject);
          }
        });
        // Choose comes into view by its step or by Create's tab: either way
        // its map is drawn sharp then, and not while nobody can see it.
        const frame = node('create-choose');
        if (frame && win.IntersectionObserver) {
          chooseObserver = new win.IntersectionObserver(entries => {
            if (entries.some(entry => entry.isIntersecting)) onChooseShown();
          });
          chooseObserver.observe(frame);
        }
        const figure = node('create-choose-image')?.parentElement;
        if (figure && win.ResizeObserver) {
          resizeObserver = new win.ResizeObserver(onChooseResize);
          resizeObserver.observe(figure);
        }
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        strait?.close();
        queued = null;
        hidePeek();
        if (seedTimer) win.clearTimeout?.(seedTimer);
        chooseObserver?.disconnect?.();
        chooseObserver = null;
        resizeObserver?.disconnect?.();
        resizeObserver = null;
        if (refitTimer) win.clearTimeout?.(refitTimer);
        globeObserver?.disconnect?.();
        globeObserver = null;
        listeners.splice(0).forEach(([target, type, handler, options]) =>
          target.removeEventListener?.(type, handler, options));
      }

      const controller = Object.freeze({
        init,
        dispose,
        syncCandidates,
        syncChoose,
        renderSpread,
        renderDetail,
        showPeek,
        hidePeek,
        sharpen,
        sharpFor,
        previewImageFor,
        openingImageFor,
        detailFor,
        changedChecks,
        spreadAxes,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, PEEK_DELAY_MS, SHARP_PASSES };
  }));
