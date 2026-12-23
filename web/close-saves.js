/* A close is about recoverable edits, not whether a workspace can navigate.
   Register on construction so checking never loads an unopened workspace. */
(function (root) {
  'use strict';

  const editors = new Map();
  function watch(key, pending, flush) {
    const entry = { pending, flush, task: null };
    editors.set(key, entry);
    return () => { if (editors.get(key) === entry) editors.delete(key); };
  }

  // Track the tail of a serial command queue. A previous completion
  // cannot remove a newer tail registered under the same key.
  function follow(key, label, tail) {
    const release = watch(key, () => label, () => tail);
    tail.then(release, release);
  }

  function drain(key, flush) {
    editors.set(key, { flush, pending: () => '', auxiliary: true });
  }

  // Escape in a form dialog asks before typed changes go; its Cancel button
  // says that it discards them. The browser sends no cancel event for an
  // Escape that follows a refused one, so the key itself is read as well.
  // `closers` names close buttons that ask too, for a dialog with no Cancel.
  async function discard(dirty) {
    const ask = root.requestConfirmation;
    return !ask || !dirty() || Boolean(await ask({ title: translate('Discard changes?'),
      description: translate('Unsaved form edits'), confirmLabel: translate('Discard changes') }));
  }
  function guard(dialog, dirty, { closers = '', close = () => dialog.close() } = {}) {
    let asking = false;
    const hold = async event => {
      // The question is drawn inside this dialog, and answers its own Escape.
      if (asking || event.defaultPrevented || !root.requestConfirmation || !dirty()) return;
      event.preventDefault();
      if (closers) event.stopImmediatePropagation();
      asking = true;
      const leave = await discard(dirty);
      asking = false;
      if (leave) close();
    };
    dialog.addEventListener('keydown', event => { if (event.key === 'Escape') void hold(event); });
    dialog.addEventListener('cancel', event => { if (event.target === dialog) void hold(event); }, true);
    if (closers) dialog.addEventListener('click', event => { if (event.target.closest(closers)) void hold(event); }, true);
  }

  function entries() {
    const result = [...editors.values()];
    for (const id of ['settlement-frame', 'scenes-frame', 'tabletop-frame']) {
      const child = root.document?.getElementById(id)?.contentWindow;
      if (child?.CartoVoxClose) result.push(...child.CartoVoxClose.entries());
    }
    return result;
  }

  function translate(key, values = {}) {
    return root.AtlasInterfaceLanguage?.t?.(key, values)
      ?? key.replace(/\{(\w+)\}/g, (_, name) => values[name]);
  }

  function remaining() {
    const names = [];
    for (const entry of entries()) {
      const item = entry.pending();
      if (item) names.push(Array.isArray(item) ? translate(...item) : translate(item));
    }
    return names;
  }

  // Some existing editors expose a busy flag rather than a write promise.
  async function idle(busy) {
    const until = Date.now() + 1600;
    while (busy()) {
      if (Date.now() >= until) return false;
      await new Promise(resolve => setTimeout(resolve, 40));
    }
    return true;
  }

  async function check(manual = false, milliseconds = 1800) {
    // Each editor owns its debounce, conflicts and retry policy. A retry
    // joins a slow write rather than racing another copy against it.
    const checks = entries().filter(entry => entry.auxiliary || entry.pending()).map(entry => {
      if (!entry.task) {
        entry.task = Promise.resolve().then(() => entry.flush(manual))
          .finally(() => { entry.task = null; });
      }
      return entry.task;
    });
    let timer;
    await Promise.race([Promise.allSettled(checks),
      new Promise(resolve => { timer = setTimeout(resolve, milliseconds); })]);
    clearTimeout(timer);
    // A refusal may have been transient, or a new edit may have arrived.
    return remaining();
  }

  // The worker polls in short slices so even a renderer dying while the
  // dialog is up cannot leave the window permanently waiting to close.
  let decision;
  async function ask(items, retry) {
    if (!decision) {
      const doc = root.document;
      const dialog = doc.createElement('dialog');
      dialog.className = 'pub-dialog';
      dialog.id = 'close-saves';
      dialog.setAttribute('aria-labelledby', 'close-saves-title');
      dialog.setAttribute('aria-describedby', 'close-saves-items');
      const title = doc.createElement('h2');
      title.id = 'close-saves-title';
      title.textContent = translate(retry ? 'These changes are still unsaved' : 'Save before closing?');
      const list = doc.createElement('ul');
      list.id = 'close-saves-items';
      for (const item of items) {
        const row = doc.createElement('li');
        row.textContent = item;
        list.append(row);
      }
      const actions = doc.createElement('div');
      actions.className = 'pub-stack';
      for (const [value, label, tip] of [
        ['save', 'Save and close', 'Try saving these changes. Close only if they are saved.'],
        ['discard', 'Close anyway', 'Close without waiting for these changes to be saved.'],
        ['cancel', 'Cancel', 'Keep editing without closing CartoVox.'],
      ]) {
        const button = doc.createElement('button');
        button.type = 'button';
        button.className = value === 'save' ? 'btn btn-primary' : 'btn btn-ghost';
        button.textContent = translate(label);
        button.title = button.dataset.tip = translate(tip);
        button.autofocus = value === 'cancel';
        button.onclick = () => dialog.close(value);
        actions.append(button);
      }
      dialog.append(title, list, actions);
      doc.body.append(dialog);
      dialog.showModal();
      decision = new Promise(resolve => {
        dialog.onclose = () => {
          dialog.remove();
          resolve(dialog.returnValue || 'cancel');
        };
      });
    }
    const answer = await Promise.race([decision, new Promise(resolve => setTimeout(() => resolve('waiting'), 800))]);
    if (answer !== 'waiting') decision = null;
    return answer;
  }

  root.CartoVoxClose = Object.freeze({ watch, guard, discard, follow, drain, idle, entries, check, remaining, ask });
})(globalThis);
