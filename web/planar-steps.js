/* The steps a stepped workshop walks: a step bar in the header, the step's
   lead over its fields, Back and Next round Build, and Build's summary with
   the way back to each step. The ringworld's, the flat world's and the
   doughnut planet's workshops walk them.

   The form stays one form: every field keeps its name, so the request each
   workshop sends is the one it always sent. A holder with `data-step` shows
   on the steps it names (space-separated) and is put away on the others.

   attach() must run before AtlasPlanarWorkshop.attach, so that Return and
   the form's submit move a step on before the workshop builds. */
(() => {
  'use strict';
  const t = (key, values = {}) => window.AtlasInterfaceLanguage?.t(key, values) ?? key;
  const element = (tag, text) => {
    const node = document.createElement(tag);
    if (text) node.textContent = t(text);
    return node;
  };
  function button(label, action) {
    const node = element('button', label);
    node.type = 'button';
    node.className = 'btn btn-ghost';
    node.addEventListener('click', action);
    return node;
  }

  function attachStory(dialog, form, brief, step, {shape, saved, presets}) {
    const holder = element('details');
    holder.dataset.step = step;
    holder.className = 'ring-wide workshop-story';
    const label = element('label', 'Describe your world in English (optional)');
    const input = element('textarea');
    input.rows = 2;
    input.maxLength = 4000;
    label.append(input);
    const use = button('Use description', apply);
    use.disabled = true;
    const status = element('p');
    status.setAttribute('role', 'status');
    holder.append(element('summary', 'Describe it'), label, use, status);
    brief.prepend(holder);

    const protectedFields = new Set(Object.keys(saved || {}));
    const aliases = [
      ['brightness', 'stellar_irradiance_wm2', 'torus_star'],
      ['torus_spin', 'torus_spin_hours', 'day_length_hours'],
      ['year_length_days', 'torus_year_earth_days'],
    ];
    let applying = false;
    const beforeEdit = new WeakMap();
    function protect(event) {
      const {name, value} = event.target;
      if (applying || !name) return;
      beforeEdit.set(event, [...form.elements].filter(control => control.name)
        .map(control => [control, control.value]));
      protectedFields.add(name);
      Object.keys(presets[name]?.[value] || {}).forEach(key => protectedFields.add(key));
    }
    form.addEventListener('input', protect, true);
    form.addEventListener('change', protect, true);
    // A preset or a linked physical control can also move a second field.
    for (const type of ['input', 'change']) form.addEventListener(type, event => {
      for (const [control, previous] of beforeEdit.get(event) || []) {
        if (control.value !== previous) protectedFields.add(control.name);
      }
    });
    function held(name) {
      return protectedFields.has(name) || aliases.some(group =>
        group.includes(name) && group.some(key => protectedFields.has(key)));
    }
    let revision = 0;
    dialog.addEventListener('close', () => {
      revision++;
      use.disabled = !input.value.trim();
    });
    input.addEventListener('input', event => {
      event.stopPropagation();
      revision++;
      use.disabled = !input.value.trim();
      status.textContent = '';
    });
    async function apply() {
      const thesis = input.value.trim();
      if (!thesis) return;
      const version = ++revision;
      use.disabled = true;
      try {
        const response = await fetch('/api/brief/reading', {method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({workshop_shape: shape, thesis})});
        if (!response.ok) throw new Error();
        const {proposals, unavailable} = await response.json();
        if (revision !== version || !dialog.open) return;
        const applied = [], kept = [];
        applying = true;
        for (const {words, fields} of proposals) {
          const entries = Object.entries(fields);
          if (entries.some(([key]) => held(key) && String(fields[key]) !== form.elements[key]?.value)) {
            kept.push(words);
            continue;
          }
          if (!entries.every(([key, value]) => {
            const control = form.elements[key];
            if (!control) return false;
            if (control.disabled && !(key === 'torus_spin_hours' && fields.torus_spin === 'override')
                && !(key === 'stellar_irradiance_wm2' && fields.torus_star === 'custom')) return false;
            if (control.options) return [...control.options].some(option => option.value === String(value));
            return Number.isFinite(Number(value)) && (!control.min || value >= Number(control.min))
              && (!control.max || value <= Number(control.max));
          })) {
            unavailable.push(words);
            continue;
          }
          for (const [key, value] of entries) {
            const control = form.elements[key];
            if (control.value === String(value)) continue;
            control.value = String(value);
            control.dispatchEvent(new Event('input', {bubbles: true}));
          }
          applied.push(words);
        }
        status.textContent = [
          applied.length && t('Settings from your words: {words}', {words: applied.join(', ')}),
          kept.length && t('Kept your settings for: {words}', {words: kept.join(', ')}),
          unavailable.length && t('No workshop setting for: {words}', {words: unavailable.join(', ')}),
        ].filter(Boolean).join(' · ') || t('No workshop settings matched these words.');
      } catch {
        if (revision === version) status.textContent = t('Could not read the description. Try again.');
      } finally {
        applying = false;
        if (revision === version) use.disabled = !input.value.trim();
      }
    }
  }

  /* `steps` is [[id, title, [lead sentences]], ...], the last one Build.
     `rows()` gives Build's summary: step id → its words. `onReveal(control)`
     brings back a control Simple put away, so its problem can be shown. */
  function attach({dialog, form, header, close, main, brief, footer, submit, steps, label,
    summaryTitle, rows, onReveal, onStep, story}) {
    dialog.classList.add('ring-steps');
    form.classList.add('ring-steps-form');
    const bar = element('nav');
    bar.className = 'ring-steps-bar';
    bar.setAttribute('aria-label', t(label));
    const list = element('ol');
    const items = {};
    steps.forEach(([id, title], index) => {
      const item = element('li');
      item.dataset.ringStep = id;
      const go = element('button');
      go.type = 'button';
      go.className = 'ring-step';
      const number = element('span');
      number.className = 'ring-step-num';
      number.textContent = String(index + 1);
      const name = element('span', title);
      name.className = 'ring-step-name';
      go.append(number, name);
      go.addEventListener('click', () => goTo(id));
      item.append(go);
      list.append(item);
      items[id] = item;
    });
    bar.append(list);
    header.insertBefore(bar, close);

    const intro = element('div');
    intro.className = 'ring-steps-intro';
    const count = element('p');
    count.className = 'ring-steps-count';
    const title = element('h3');
    title.tabIndex = -1;
    const lead = element('p');
    lead.className = 'ring-steps-lead';
    intro.append(count, title, lead);
    main.prepend(intro);
    if (story) attachStory(dialog, form, brief, steps[0][0], story);

    let summaryList = null;
    if (rows) {
      const summary = element('section');
      summary.className = 'ring-summary';
      summary.dataset.step = steps.at(-1)[0];
      const heading = element('h4', summaryTitle);
      heading.id = dialog.id + '-summary';
      summary.setAttribute('aria-labelledby', heading.id);
      summaryList = element('dl');
      summary.append(heading, summaryList);
      brief.append(summary);
    }

    const back = button('Back', () => goTo(steps[index() - 1][0]));
    back.classList.add('ring-steps-back');
    const forward = element('button');
    forward.type = 'button';
    forward.className = 'btn btn-primary';
    forward.addEventListener('click', advance);
    footer.insertBefore(back, submit);
    footer.insertBefore(forward, submit);

    let step = steps[0][0];
    const index = () => steps.findIndex(([id]) => id === step);
    const last = () => step === steps.at(-1)[0];

    function summarise() {
      if (!summaryList) return;
      const said = rows();
      summaryList.replaceChildren();
      for (const [id, name] of steps) {
        if (!said[id]) continue;
        const term = element('dt', name);
        const words = element('dd');
        const text = element('span');
        text.textContent = said[id].filter(Boolean).join(' · ');
        const change = button('Change', () => goTo(id));
        change.setAttribute('aria-label', t('Change {step}', {step: t(name)}));
        words.append(text, change);
        summaryList.append(term, words);
      }
    }

    function goTo(id, {focus = true} = {}) {
      step = id;
      form.dataset.step = id;
      for (const holder of dialog.querySelectorAll('[data-step]')) {
        holder.toggleAttribute('data-off', !holder.dataset.step.split(' ').includes(id));
      }
      const at = index();
      const [, name, sentences] = steps[at];
      steps.forEach(([other], position) => {
        const item = items[other];
        item.dataset.stepState = position < at ? 'done' : position === at ? 'current' : 'next';
        if (position === at) item.firstElementChild.setAttribute('aria-current', 'step');
        else item.firstElementChild.removeAttribute('aria-current');
      });
      count.textContent = t('Step {number} of {count}', {number: at + 1, count: steps.length});
      title.textContent = t(name);
      lead.textContent = sentences.map(sentence => t(sentence)).join(' ');
      back.hidden = at === 0;
      forward.hidden = last();
      submit.hidden = !last();
      if (!forward.hidden) forward.textContent = t('Next: {step} →', {step: t(steps[at + 1][1])});
      const chosen = footer.querySelector('output');
      if (chosen) chosen.hidden = id !== 'candidates' && !last();
      summarise();
      main.scrollTop = 0;
      onStep?.(id);
      if (focus) title.focus({preventScroll: true});
    }

    /* Next checks this step's own fields first; a field on another step,
       or put away by Simple, is brought back so its problem shows. */
    function reveal(control) {
      const home = control.closest('[data-step]')?.dataset.step.split(' ') || [];
      if (home.length && !home.includes(step)) goTo(home[0], {focus: false});
      onReveal?.(control);
    }
    function advance() {
      const own = [...dialog.querySelectorAll('[data-step]:not([data-off]) [name]')]
        .filter(control => !control.disabled && brief.contains(control));
      const invalid = own.find(control => !control.checkValidity());
      if (invalid) {
        reveal(invalid);
        invalid.reportValidity();
        return;
      }
      goTo(steps[index() + 1][0]);
    }
    let revealing = false;
    form.addEventListener('invalid', event => {
      if (revealing) return;
      revealing = true;
      queueMicrotask(() => { revealing = false; });
      reveal(event.target);
    }, true);
    // Return in a setting moves on a step (in a search filter it does
    // nothing); only Build's builds.
    form.addEventListener('keydown', event => {
      if (event.key !== 'Enter' || last() || !event.target.matches('input')) return;
      event.preventDefault();
      if (brief.contains(event.target)) advance();
    });
    form.addEventListener('submit', event => {
      if (last()) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      advance();
    });

    /* After the workshop is attached: what is chosen and the search's
       progress show between Back and the way on, on every step, and (unless
       `hints` is false) each control's explanation is a line under it
       rather than a hover tip. */
    function adopt(status, {hints = true} = {}) {
      const says = element('div');
      says.className = 'ring-steps-says';
      status.classList.add('ring-steps-status');
      const chosen = footer.querySelector('output');
      if (chosen) says.append(chosen);
      says.append(status);
      footer.insertBefore(says, forward);
      for (const control of hints ? brief.querySelectorAll('label > [name][aria-description]:not([name=controls])') : []) {
        const holder = control.closest('label');
        if (holder.querySelector('.planar-hint')) continue;
        const hint = element('span');
        hint.className = 'planar-hint';
        hint.textContent = control.getAttribute('aria-description');
        holder.append(hint);
        holder.removeAttribute('data-tip');
      }
      goTo(step, {focus: false});
    }

    return {goTo, advance, adopt, summarise, step: () => step};
  }

  window.AtlasPlanarSteps = Object.freeze({attach});
})();
