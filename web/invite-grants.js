/* Who is at the table and what they may do, for the game master's invite
   panels (the tabletop's and the Campaign's): what everyone may do, each
   player's token, their own grants and a Remove button, the journeys players
   proposed and the notes they pinned (Campaign), and what players did.
   The server (world/tabletop_invite.py) holds and checks every grant; this
   only draws the panel and sends the game master's choices. */
(function attachInviteGrants(root) {
  'use strict';
  const GRANTS = Object.freeze([
    ['move', 'Move their own token'],
    ['mark', 'Pin notes on the map'],
    ['roll', 'Roll dice'],
    ['journey', 'Propose journeys'],
    ['sheet', 'See their own sheet'],
  ]);
  const ACTIVITY = {
    roll: '{name} rolled {text}.',
    move: '{name} moved {text}.',
    note: '{name} pinned “{text}”.',
    journey: '{name} proposed a journey to {text}.',
    accepted: 'The journey to {text} was accepted.',
    declined: 'The journey to {text} was declined.',
    removed: '{name} was removed from the table.',
  };

  function element(doc, tag, className, text) {
    const node = doc.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function checks(doc, t, granted, journeys, onChange, label) {
    const group = element(doc, 'div', 'invite-grants-checks');
    group.setAttribute('role', 'group');
    group.setAttribute('aria-label', label);
    for (const [id, words] of GRANTS) {
      if (id === 'journey' && !journeys) continue;
      const row = element(doc, 'label', 'invite-grants-check');
      const box = element(doc, 'input');
      box.type = 'checkbox'; box.checked = granted.includes(id); box.dataset.grant = id;
      box.addEventListener('change', () => onChange([...group.querySelectorAll('[data-grant]')].filter(item => item.checked).map(item => item.dataset.grant)));
      row.append(box, element(doc, 'span', '', t(words)));
      group.append(row);
    }
    return group;
  }

  /* A place-action row (web/place-actions.js) for an accepted journey:
     the app's own Travel opens with its ends, never a second planner. */
  function travelRow(doc, t, proposal) {
    const host = element(doc, 'div', 'place-actions invite-grants-travel');
    host.setAttribute('role', 'group');
    host.setAttribute('aria-label', t('Plan the journey to {place}', {place: proposal.to.name}));
    const ends = [['journey-to', proposal.to, 'Journey to here']];
    if (proposal.start) ends.unshift(['journey-from', proposal.start, 'Journey from here']);
    for (const [action, place, words] of ends) {
      const holder = element(doc, 'span', 'place-actions');
      Object.assign(holder.dataset, {placeId: place.id, placeName: place.name, placeLat: String(place.lat), placeLon: String(place.lon)});
      const button = element(doc, 'button', 'btn btn-ghost btn-sm place-action', `${t(words)} · ${place.name}`);
      button.type = 'button'; button.dataset.placeAction = action;
      holder.append(button); host.append(holder);
    }
    return host;
  }

  /* `invite` is the server's status. `places`: players (the list of who
     joined), everyone (what everyone may), extra (journeys, notes and what
     players did). `options`: t, tokens ([{id, name}]), journeys (whether the
     map takes journey proposals), command(body, message, values) and
     onJourney(proposal), which opens Travel with an accepted journey's ends. */
  function draw(places, invite, options) {
    const container = places.players;
    if (!container || !invite?.open) return;
    const doc = container.ownerDocument, t = options.t;
    const tokens = options.tokens || [];
    const key = JSON.stringify([invite.grants, invite.players, tokens, invite.proposals, invite.notes, invite.activity]);
    if (container.dataset.drawn === key) return;
    // Keep a focused control focused across the redraw the poll makes.
    const panel = [places.players, places.everyone, places.extra].filter(Boolean);
    const focused = panel.some(part => part.contains(doc.activeElement)) ? doc.activeElement.dataset.focusKey : '';
    container.dataset.drawn = key;
    panel.forEach(part => part.replaceChildren());
    const send = options.command;

    if (places.everyone) {
      const all = checks(doc, t, invite.grants || [], options.journeys, grants => send({action: 'grants', player: null, grants}, 'Saved for everyone at the table.'), t('Everyone may'));
      all.querySelectorAll('[data-grant]').forEach(box => {box.dataset.focusKey = 'all-' + box.dataset.grant;});
      places.everyone.append(element(doc, 'legend', '', t('Everyone may')), all);
    }

    const people = element(doc, 'div', 'invite-grants-players');
    people.setAttribute('role', 'list');
    people.setAttribute('aria-label', t('Who joined'));
    for (const row of invite.players || []) {
      const item = element(doc, 'div', 'invite-grants-player');
      item.setAttribute('role', 'listitem');
      const head = element(doc, 'div', 'invite-grants-player-head');
      const swatch = element(doc, 'span', 'tabletop-invite-swatch');
      swatch.style.setProperty('--player-color', row.color);
      head.append(swatch, element(doc, 'span', 'invite-grants-name', row.connected ? row.name : t('{name} · away', {name: row.name})));
      const select = element(doc, 'select');
      select.dataset.invitePlayer = row.id; select.dataset.focusKey = 'token-' + row.id;
      select.setAttribute('aria-label', t('Token for {name}', {name: row.name}));
      select.add(new Option(t('No token'), ''));
      for (const token of tokens) select.add(new Option(token.name, token.id));
      select.value = row.token || '';
      select.addEventListener('change', () => send({action: 'assign', player: row.id, token: select.value || null}, 'Token given to {name}.', {name: row.name}));
      const remove = element(doc, 'button', 'btn btn-ghost btn-sm', t('Remove'));
      remove.type = 'button'; remove.dataset.focusKey = 'remove-' + row.id;
      remove.title = t('Disconnect {name}; their device cannot join this invitation again', {name: row.name});
      remove.addEventListener('click', () => send({action: 'kick', player: row.id}, '{name} was removed from the table.', {name: row.name}));
      head.append(select, remove);
      const own = element(doc, 'details', 'invite-grants-own');
      own.open = Boolean(row.own_grants);
      own.append(element(doc, 'summary', '', t('What {name} may do', {name: row.name})));
      const same = element(doc, 'label', 'invite-grants-check');
      const follow = element(doc, 'input');
      follow.type = 'checkbox'; follow.checked = !row.own_grants; follow.dataset.focusKey = 'same-' + row.id;
      follow.addEventListener('change', () => send({action: 'grants', player: row.id, grants: follow.checked ? null : row.grants}, 'Saved for {name}.', {name: row.name}));
      same.append(follow, element(doc, 'span', '', t('Same as everyone')));
      const mine = checks(doc, t, row.grants || [], options.journeys, grants => send({action: 'grants', player: row.id, grants}, 'Saved for {name}.', {name: row.name}), t('What {name} may do', {name: row.name}));
      mine.querySelectorAll('[data-grant]').forEach(box => {box.dataset.focusKey = row.id + '-' + box.dataset.grant; box.disabled = !row.own_grants;});
      own.append(same, mine);
      item.append(head, own);
      people.append(item);
    }
    container.append(people);
    if (!(invite.players || []).length) container.textContent = t('No one has joined yet.');
    const extra = places.extra || container;

    const proposals = (invite.proposals || []).slice().reverse();
    if (options.journeys && proposals.length) {
      const list = element(doc, 'div', 'invite-grants-journeys');
      list.append(element(doc, 'h3', '', t('Journeys proposed')));
      for (const row of proposals.slice(0, 6)) {
        const item = element(doc, 'div', 'invite-grants-journey');
        item.append(element(doc, 'p', '', t('{name} proposes a journey to {place}.', {name: row.by, place: row.to.name})));
        if (row.note) item.append(element(doc, 'p', 'side-note', row.note));
        if (row.status === 'waiting') {
          const buttons = element(doc, 'div', 'btn-row');
          for (const [accept, words] of [[true, 'Accept'], [false, 'Decline']]) {
            const button = element(doc, 'button', accept ? 'btn btn-secondary btn-sm' : 'btn btn-ghost btn-sm', t(words));
            button.type = 'button'; button.dataset.focusKey = row.id + (accept ? '-yes' : '-no');
            button.addEventListener('click', () => send({action: 'journey', proposal: row.id, accept},
              accept ? 'Journey accepted. Plan it in Travel.' : 'Journey declined.'));
            buttons.append(button);
          }
          item.append(buttons);
        } else {
          item.append(element(doc, 'p', 'side-note', t(row.status === 'accepted' ? 'Accepted' : 'Declined')));
          if (row.status === 'accepted' && options.onJourney) {
            const plan = element(doc, 'button', 'btn btn-secondary btn-sm', t('Plan in Travel'));
            plan.type = 'button'; plan.dataset.focusKey = row.id + '-plan';
            plan.title = t('Open Travel with this journey’s ends');
            plan.addEventListener('click', () => options.onJourney(row));
            item.append(plan);
          } else if (row.status === 'accepted') item.append(travelRow(doc, t, row));
        }
        list.append(item);
      }
      extra.append(list);
    }

    if ((invite.notes || []).length) {
      const list = element(doc, 'div', 'invite-grants-notes');
      list.append(element(doc, 'h3', '', t('Notes players pinned')));
      for (const row of invite.notes.slice(-12).reverse()) {
        const item = element(doc, 'div', 'invite-grants-note');
        item.append(element(doc, 'span', '', row.by ? t('{title} · {name}', {title: row.title, name: row.by}) : row.title));
        const remove = element(doc, 'button', 'btn btn-ghost btn-sm', t('Remove'));
        remove.type = 'button'; remove.dataset.focusKey = 'note-' + row.id;
        remove.setAttribute('aria-label', t('Remove the note “{title}”', {title: row.title}));
        remove.addEventListener('click', async () => {
          const ask = options.requestConfirmation
            || globalThis.AtlasEditorBridge?.requestConfirmation
            || globalThis.requestConfirmation;
          if (typeof ask === 'function' && !await ask({
            title: t('Delete {name}? This cannot be undone.', { name: row.title }),
            confirmLabel: t('Delete'),
          })) return;
          send({action: 'remove-note', note: row.id}, 'Note removed.');
        });
        item.append(remove);
        list.append(item);
      }
      extra.append(list);
    }

    if ((invite.activity || []).length) {
      const list = element(doc, 'ol', 'invite-grants-activity');
      list.setAttribute('aria-label', t('What players did'));
      for (const row of invite.activity.slice(-8).reverse()) {
        const words = ACTIVITY[row.kind];
        if (words) list.append(element(doc, 'li', '', t(words, {name: row.name, text: row.text})));
      }
      const block = element(doc, 'div', 'invite-grants-log');
      block.append(element(doc, 'h3', '', t('What players did')), list);
      extra.append(block);
    }
    if (focused) panel.map(part => part.querySelector(`[data-focus-key="${CSS.escape(focused)}"]`)).find(Boolean)?.focus();
  }

  root.CartoVoxInviteGrants = Object.freeze({GRANTS, draw});
}(typeof globalThis !== 'undefined' ? globalThis : this));
