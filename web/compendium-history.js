/* The text view of the Chronicle. All reads, edits and undo steps go through
   the same Chronicle controller that owns the map and the saved document. */
(function (root) {
  'use strict';
  const t = (key, values) => root.AtlasInterfaceLanguage.t(key, values);

  // The history's years, alone and inside its sentences, as the world's
  // calendar writes them (web/world-calendar.js); unset, as saved.
  const calendar = () => root.AtlasWorldCalendar;
  const year = value => calendar()?.year?.(value) ?? value;
  const told = (row, field) => calendar()?.told?.(row, field) ?? String(row?.[field] ?? '');
  const eraTitle = era => calendar()?.eraTitle?.(era.title) ?? era.title;

  function create({document, state, chronicle, host, confirm, related}) {
    let loading = null;
    const node = (tag, text) => {
      const element = document.createElement(tag);
      if (text != null) element.textContent = text;
      return element;
    };
    function button(parent, label, act) {
      const control = node('button', t(label));
      control.type = 'button';
      control.className = 'btn btn-ghost btn-sm';
      if (['Delete era', 'Delete event'].includes(label)) control.dataset.tip = 'Review this timeline item before removing it.';
      if (['Add era', 'Edit this era', 'Add an event', 'Edit event'].includes(label)) {
        control.dataset.tip = 'Open the timeline editor for this change.';
      }
      parent.append(control);
      control.addEventListener('click', act);
      return control;
    }
    function field(parent, key, label, value, type, limit) {
      const wrapper = node('label', t(label));
      const input = node(type === 'number' ? 'input' : 'textarea');
      if (type === 'number') {
        input.type = type;
        input.min = -10000000;
        input.max = 10000000;
      } else {
        input.rows = type === 'prose' ? 3 : 1;
        input.maxLength = limit;
      }
      input.required = key === 'title';
      input.name = key;
      input.value = value ?? '';
      wrapper.append(input);
      parent.append(wrapper);
      return input;
    }

    async function edit(kind, era, event) {
      const isEra = kind === 'era';
      const record = (isEra ? era : event) || {};
      const form = node('div');
      form.className = 'compendium-history-fields';
      const fields = [];
      const add = (key, label, type, limit) => fields.push(field(form, key, label, record[key], type, limit));
      add('title', isEra ? 'Era title' : 'Title', 'text', isEra ? 160 : 180);
      if (isEra) add('year_label', 'Date or age', 'text', 100);
      add(isEra ? 'start_year' : 'year', isEra ? 'From year' : 'Year', 'number');
      add('end_year', isEra ? 'To year' : 'Until', 'number');
      add(isEra ? 'summary' : 'description', isEra ? 'Era summary' : 'Description', 'prose', 3000);

      const heading = isEra ? (era ? 'Edit this era' : 'Add era') : (event ? 'Edit event' : 'Add an event');
      const accepted = await confirm({eyebrow: t('History'), title: t(heading), description: era?.title || '',
        confirmLabel: t(isEra ? 'Save era' : 'Save event'), content: form});
      if (!accepted) return;
      const values = Object.fromEntries(fields.map(input => [input.name,
        input.type === 'number' ? (input.value === '' ? null : input.valueAsNumber) : input.value.trim()]));
      if (!values.title) return;
      if (!isEra) return {action: 'save_event', era_id: era.id, event: {...event, ...values, canon_status: root.AtlasChronicle.editedStatus(event)}};
      return era ? {action: 'update_era', era_id: era.id, updates: values} : {action: 'add_era', era: values};
    }

    async function remove(era, event) {
      const accepted = await confirm({eyebrow: t('History'),
        title: event ? t('Delete the event “{title}”?', {title: told(event, 'title')})
          : t('Delete the “{title}” historical era?', {title: eraTitle(era)}),
        description: t(event ? 'It leaves this era of the chronicle.' : 'Its events go with it.'),
        confirmLabel: t(event ? 'Delete event' : 'Delete era')});
      if (accepted) return event ? {action: 'delete_event', era_id: era.id, event_id: event.id}
        : {action: 'delete_era', era_id: era.id};
    }

    function render() {
      const world = state.activeWorldId;
      const page = node('section');
      page.className = 'compendium-history';
      host.replaceChildren(page);
      page.append(node('h1', t('History')));
      const status = node('p');
      status.setAttribute('role', 'status');
      page.append(status);
      if (!world) {
        status.textContent = t('Open a world to read its Compendium.');
        return;
      }
      const data = state.historicalMapData;
      if (data?.worldId !== world) {
        status.textContent = t('Reading authored historical eras…');
        if (loading?.world !== world) loading = {world, promise: chronicle.load()};
        const read = loading;
        read.promise.catch(error => error).then(error => {
          if (loading === read) loading = null;
          if (!page.isConnected || state.activeWorldId !== world) return;
          if (state.historicalMapData?.worldId === world) return render();
          status.textContent = error?.message || t('Could not load historical map');
          button(page, 'Retry', render);
        });
        return;
      }
      const bar = parent => {
        const row = node('div');
        row.className = 'codex-page-actions';
        parent.append(row);
        return row;
      };
      const action = (parent, label, prepare) => button(parent, label, async () => {
        try {
          const command = await prepare();
          if (!command || state.activeWorldId !== world || page.inert) return;
          page.inert = true;
          await chronicle.editFromHistory(command, data);
        } catch (error) {
          if (state.activeWorldId === world) {
            const message = host.querySelector('.compendium-history [role="status"]');
            if (message) message.textContent = error.message;
          }
        } finally {
          page.inert = false;
        }
      });
      const toolbar = bar(page);
      action(toolbar, 'Add era', () => edit('era', null));
      action(toolbar, 'Undo', () => ({action: 'undo'})).disabled = !data.undo?.undo;
      action(toolbar, 'Redo', () => ({action: 'redo'})).disabled = !data.undo?.redo;
      if (data.branches.length > 1) {
        page.append(node('p', data.branches.find(line => line.id === data.branch_id)?.title));
      }
      if (data.draft) page.append(node('p', t('Suggested entries stay out of your canon until you accept them.')));
      if (!data.eras.length) page.append(node('p', t('No historical eras yet')));
      const query = state.codexSearchQuery?.toLowerCase() || '';
      const matches = (...words) => words.join(' ').toLowerCase().includes(query);
      const reading = data.eras[state.historicalEraIndex];
      if (!query && data.eras.length > 1) {
        const picker = bar(page);
        picker.setAttribute('role', 'group');
        picker.setAttribute('aria-label', t('Era'));
        for (const era of data.eras) {
          const choice = button(picker, 'Era', () => chronicle.selectEra(era.id, {readByEra: true}));
          choice.textContent = eraTitle(era);
          choice.setAttribute('aria-pressed', String(era === reading));
        }
      }
      for (const era of query ? data.eras : [reading].filter(Boolean)) {
        const events = matches(era.title, era.summary, era.year_label) ? era.events
          : era.events.filter(e => matches(e.title, e.description, told(e, 'title'), told(e, 'description'), e.year, year(e.year), ...e.participants));
        if (!events.length && !matches(era.title, era.summary, era.year_label)) continue;
        const section = node('section');
        section.append(node('h2', eraTitle(era)), node('p', [calendar()?.eraLabel?.(era.year_label) ?? era.year_label, told(era, 'summary')].filter(Boolean).join(' · ')));
        page.append(section);
        const controls = bar(section);
        action(controls, 'Add an event', () => edit('event', era));
        action(controls, 'Edit this era', () => edit('era', era));
        action(controls, 'Delete era', () => remove(era));
        for (const event of events) {
          const article = node('article');
          section.append(article);
          article.append(node('h3', told(event, 'title')));
          const origin = root.AtlasChronicle.provenance(event).label;
          article.append(node('p', [year(event.year), event.end_year == null ? '' : t('Until') + ' ' + year(event.end_year),
            origin, ...event.participants].filter(word => word != null && word !== '').join(' · ')));
          if (event.description) article.append(node('p', told(event, 'description')));
          if (event.author_question && !event.description.includes(event.author_question)) {
            article.append(node('p', event.author_question));
          }
          for (const item of event.measured_evidence) article.append(node('p', [item.label, told(item, 'value')].join(' · ')));
          const controls = bar(article);
          action(controls, 'Edit event', () => edit('event', era, event));
          action(controls, 'Delete event', () => remove(era, event));
        }
      }
      if (query && !page.querySelector('section')) status.textContent = t('No matching items. Try a different name or phrase.');
      const appendix = node('div');
      related(appendix);
      page.append(appendix);
    }
    return {render};
  }
  root.AtlasCompendiumHistory = {create};
})(globalThis);
