/* Events beside the Deep Time slider, and the same notes over playback. */
(function attachAtlasDeepTimeEvents(root) {
  'use strict';

  const KINDS = ['rift', 'collision', 'mountain', 'supercontinent', 'ice'];
  const known = event => KINDS.includes(event?.kind);
  const caption = event => root.AtlasInterfaceLanguage?.say(event.i18n?.caption, event.caption)
    ?? event.caption;

  function create({document: doc, say, jump, listen}) {
    const panel = doc.getElementById('history-timeline-events');
    if (!panel) return null;
    const track = doc.getElementById('history-event-track');
    const list = doc.getElementById('history-event-list');
    const empty = doc.getElementById('history-event-empty');
    const overMap = doc.getElementById('history-event-caption');
    let activeHistory;
    let index = 0;
    let filter = 'all';
    let timeline = [];
    let buttons = [];

    function createButton(index, events, age, marker) {
      const button = doc.createElement('button');
      button.type = 'button';
      button.dataset.eventEra = String(index);
      button.className = marker
        ? 'history-event-marker is-' + (events.length > 1 ? 'mixed' : events[0].kind)
        : 'history-event-entry';
      if (marker) {
        button.tabIndex = -1;
        button.style.left = (100 * index / Math.max(activeHistory.snapshots.length - 1, 1)) + '%';
        button.title = age + ' · ' + events.map(caption).join(' ');
        button.setAttribute('aria-label', button.title);
      } else {
        const heading = doc.createElement('strong');
        heading.textContent = age;
        button.appendChild(heading);
        for (const event of events) {
          const text = doc.createElement('span');
          text.className = 'history-event-entry-caption is-' + event.kind;
          text.textContent = caption(event);
          button.appendChild(text);
        }
      }
      return button;
    }

    function showCurrent() {
      for (const button of buttons) {
        if (Number(button.dataset.eventEra) === index) button.setAttribute('aria-current', 'true');
        else button.removeAttribute('aria-current');
      }
      const events = timeline.find(row => row.index === index)?.events || [];
      overMap.textContent = events.map(caption).join(' ');
      overMap.hidden = !overMap.textContent;
    }

    function draw() {
      const markers = [];
      const entries = [];
      buttons = [];
      for (const row of timeline) {
        const events = row.events.filter(event => filter === 'all' || filter === event.kind);
        if (!events.length) continue;
        const age = say('{age} million years', { age: Math.round(row.age_myr) });
        const marker = createButton(row.index, events, age, true);
        const entry = createButton(row.index, events, age, false);
        const item = doc.createElement('li');
        item.appendChild(entry);
        markers.push(marker);
        entries.push(item);
        buttons.push(marker, entry);
      }
      track.replaceChildren(...markers);
      list.replaceChildren(...entries);
      empty.hidden = entries.length > 0;
      showCurrent();
    }

    function onClick(event) {
      const choice = event.target.closest('[data-history-event-filter]');
      if (choice) {
        filter = choice.dataset.historyEventFilter;
        for (const button of panel.querySelectorAll('[data-history-event-filter]')) {
          button.setAttribute('aria-pressed', String(button === choice));
        }
        draw();
        return;
      }
      const marker = event.target.closest('[data-event-era]');
      if (marker) jump(Number(marker.dataset.eventEra));
    }

    function render(history, nextIndex) {
      index = nextIndex;
      if (history === activeHistory) {
        showCurrent();
        return;
      }
      activeHistory = history;
      timeline = (Array.isArray(history.timeline_events) ? history.timeline_events : [])
        .filter(row => Number.isInteger(row?.index) && row.index >= 0
          && row.index < history.snapshots.length && Array.isArray(row.events))
        .map(row => ({ ...row, events: row.events.filter(known) }))
        .filter(row => row.events.length);
      panel.hidden = !timeline.length;
      draw();
    }

    return Object.freeze({ init: () => listen(panel, 'click', onClick), render, relabel: draw });
  }

  root.AtlasDeepTimeEvents = Object.freeze({ create });
}(globalThis));

