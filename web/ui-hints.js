/* CartoVox hover hints.

   Two jobs, one module:

     1. A single tooltip for the whole product. Any element with `data-tip`
        (or a native `title`, which is converted on sight) shows the same
        styled tip on hover and keyboard focus, positioned in the viewport.

     2. Explanations on demand. A note that used to stand under its control
        -- `.side-note`, `.settings-hint`, the `<em>` under a switch, the
        `<small>` under an action -- is folded behind a small "i" mark placed
        beside the control's own label. The note stays in the DOM with its id
        intact, so every controller that writes into it keeps working; the
        mark simply reads the note's current text when it is hovered.

   Notes that carry live state (`aria-live`, `role="status"`, `role="alert"`)
   are never folded, nor is anything that opts out with `data-keep-note`.
   A note the module cannot find a label for is left standing: losing an
   explanation is worse than showing one.

   One control, one tooltip. A control that cannot be used carries the reason
   in `data-disabled-reason`, and interaction-state gives that reason a tip of
   its own. This module stays silent for as long as the reason stands: what a
   control does matters less than why it will not, and the two tips are drawn
   from the same rectangle, so the one on top is not ranked above the other,
   it covers it. The words come back when the control does. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasUiHints = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const HINT_SELECTOR = [
    '.side-note',
    '.settings-hint',
    '.switch-text > em',
    '.create-action-choice > small',
    '.candidate-search-commit > small',
    '.side-head > p',
    '.brief-grid-section > span',
    '.field-help',
    '.popover-help > small',
    '.atlas-generation-options > small',
    '.checklist-step-note',
    '.setting-note',
    '.cartographer-pack > p',
    '.brief-field > small',
    '.history-start-summary > p',
    '.create-choice > em',
    '.render-layer-help',
    '[data-hint]',
  ].join(', ');

  const KEEP_SELECTOR = [
    '[aria-live]',
    '[role="status"]',
    '[role="alert"]',
    '[data-keep-note]',
    'summary *',
    '.ui-tip *',
    '.hint-mark',
    '[data-no-hints] *',
    '.modal-subtitle',
  ].join(', ');

  const ANCHOR_SELECTOR = 'h1, h2, h3, h4, h5, h6, label, legend, strong, .field-label, .side-label, .eyebrow, .setting-name';
  /* A control cannot hold a mark (a button inside a button is not HTML), so
     a note whose only label is the control itself becomes that control's
     own tooltip instead. */
  const CONTROL_ANCHOR_SELECTOR = 'button, a, .btn';
  const TIP_DELAY_MS = 220;

  /* When an explanation folds under Auto: once the author has used the
     control it explains. The notes exist for someone meeting a control for
     the first time, and a hover-only mark is invisible on a first pass and
     unreachable on a touch screen -- so a note stands until its own control
     has been clicked or changed, and folds from the next time CartoVox opens.

     Until Delta V5 every note folded together after five launches. Opening
     the app five times is not meeting the Erosion Lab; it took explanations
     away from tools the author had never touched and left them on ones used
     daily. What was used is the untried-tools record (`used`, in the usage
     counter's own `nameFor` names), so there is one record of what an author
     has touched, not a third scheme beside the usage counter and the tour.

     The fold is decided from the record as it stood when the page loaded, so
     nothing folds under the pointer: using a control never moves the page.
     `Settings > Explanations` overrides this in either direction, and notes
     with `data-keep-note` -- costs, what is saved and where, what cannot be
     undone -- never fold at all. */
  const FIELD_SELECTOR = [
    'label', 'fieldset', '.settings-field', '.setting-row', '[data-setting-row]',
    '.brief-field', '.switch', '.create-action-choice', '.candidate-search-commit',
    '.popover-help', '.brief-grid-section', '.checklist-step', '.cartographer-pack',
    '.history-start-summary', '.create-choice',
  ].join(', ');
  const SUBJECT_SELECTOR = 'button:not(.hint-mark), a[href], input, select, textarea, summary';
  /* Closing a panel is not using what the panel explains. */
  const CLOSE_SELECTOR = '[data-panel-close], .close-modal, .icon-btn';
  const PREFERENCES_EVENT = 'atlas:preferences-changed';

  function isHintSource(element) {
    if (!element || element.nodeType !== 1) return false;
    if (!element.matches(HINT_SELECTOR)) return false;
    if (element.matches(KEEP_SELECTOR)) return false;
    if (element.closest('summary, .ui-tip, [data-no-hints]')) return false;
    // A note that carries controls is content, not explanation. Its own
    // mark is not a control it carries: the mark is what folding made, and
    // counting it would fold the note, find a button inside, unfold it, and
    // fold it again on the next scan -- a note flickering at the scan rate.
    if (element.querySelector('button:not(.hint-mark), a, input, select, textarea')) return false;
    return true;
  }

  /* The label the mark should sit next to. Prefer the note's own previous
     sibling when it is a label-like thing, then the parent's heading, then
     a sibling `strong` inside the same wrapper (the switch and action-choice
     patterns). */
  function findAnchor(note) {
    const CAPTION = 'strong, legend, .field-label, .side-label, .setting-name, h1, h2, h3, h4, h5, h6';
    /* A note inside a control explains that control: it becomes the
       control's own tooltip rather than a mark nested inside a button. */
    const owner = note.parentElement?.closest(CONTROL_ANCHOR_SELECTOR);
    if (owner) return owner;
    let previous = note.previousElementSibling;
    while (previous) {
      if (previous.matches(ANCHOR_SELECTOR)) return previous;
      if (previous.matches('.hint-mark, .hint-collapsed')) { previous = previous.previousElementSibling; continue; }
      if (previous.matches('fieldset')) return previous.querySelector(':scope > legend') || null;
      if (previous.matches(CONTROL_ANCHOR_SELECTOR)) return previous;
      /* A wrapper between the note and its caption: take the caption nearest
         the note, so a hint under a row of options names that row. */
      const captions = previous.querySelectorAll(CAPTION);
      if (captions.length) return captions[captions.length - 1];
      previous = previous.previousElementSibling;
    }
    const parent = note.parentElement;
    if (!parent) return null;
    if (parent.matches('details')) {
      const summary = parent.querySelector(':scope > summary');
      return summary ? (summary.querySelector('strong, h2, h3, h4') || summary) : null;
    }
    if (parent.matches(CONTROL_ANCHOR_SELECTOR)) return parent;
    if (parent.matches('label, legend, .switch-text, .create-action-choice, .candidate-search-commit, .brief-grid-section, .side-head, .popover-help')) {
      const inner = Array.from(parent.children).find(child =>
        child !== note && child.matches(ANCHOR_SELECTOR));
      if (inner) return inner;
      /* A label with only a caption span: the label is the anchor and the
         mark lands beside the caption (see foldNote). */
      if (parent.matches('label, .switch-text')) return parent;
      const control = Array.from(parent.children).find(child =>
        child !== note && child.matches(CONTROL_ANCHOR_SELECTOR));
      if (control) return control;
    }
    const heading = Array.from(parent.children).find(child =>
      child !== note && child.matches('h1, h2, h3, h4, h5, h6, .field-label, legend, .side-label'));
    if (heading) return heading;
    return null;
  }

  function createApi(doc, win) {
    let tip = null;
    /* The controls this author had used when the page loaded. */
    let familiar = new Set();
    let tipTimer = 0;
    let tipOwner = null;
    let observer = null;
    let scanTimer = 0;
    let active = false;
    let lastNavKeyAt = 0;

    function store() {
      try { return win.localStorage; } catch (_error) { return null; }
    }

    /* Read once per load, never live: a note that folded the moment its
       control was clicked would move the page under the pointer. A blocked
       or missing record means nothing is familiar, which leaves the
       explanations standing -- the safer of the two failures. */
    function loadFamiliar() {
      const read = win.AtlasUntriedTools?.familiarNames;
      try {
        familiar = new Set(typeof read === 'function' ? read(store()) : []);
      } catch (_error) { familiar = new Set(); }
      return familiar;
    }

    function nameOf(element) {
      const nameFor = win.AtlasUsage?.nameFor;
      if (!element || typeof nameFor !== 'function') return null;
      try { return nameFor(element) || null; } catch (_error) { return null; }
    }

    /* The control a note explains, named as the usage counter names it. In
       order: the control the note is folded onto or labelled by; the first
       named control in the note's own field; the button that opens the
       floating panel the note sits in; the disclosure the note sits in.
       A note with none of these has no subject and stands under Auto. */
    function subjectName(note) {
      if (note.hintSubject !== undefined) return note.hintSubject;
      const candidates = [];
      const anchor = note.hintControl || findAnchor(note);
      if (anchor?.matches?.(CONTROL_ANCHOR_SELECTOR)) candidates.push(anchor);
      if (anchor?.matches?.('label')) candidates.push(anchor.control);
      const openerOf = panel => {
        if (!panel?.id) return null;
        const id = win.CSS?.escape ? win.CSS.escape(panel.id) : panel.id;
        const opener = doc.querySelector(`[aria-controls="${id}"]:not([data-collapse-toggle])`);
        return opener && !panel.contains(opener) ? opener : null;
      };
      const firstControl = scope => scope && Array.from(scope.querySelectorAll(SUBJECT_SELECTOR))
        .find(element => !note.contains(element) && !element.matches(CLOSE_SELECTOR)
          && nameOf(element));
      candidates.push(firstControl(note.closest(FIELD_SELECTOR)));
      /* A note standing directly in a panel describes the panel, not the
         first button in it -- which is often the panel's own close. */
      if (!openerOf(note.parentElement)) candidates.push(firstControl(note.parentElement));
      let panel = note.parentElement?.closest('[id]');
      while (panel && !candidates.some(nameOf)) {
        const opener = openerOf(panel);
        if (opener) { candidates.push(opener); break; }
        panel = panel.parentElement?.closest('[id]');
      }
      candidates.push(note.closest('details'));
      const named = candidates.map(nameOf).find(Boolean) || null;
      /* Kept on the note: the page rescans on every mutation, and a subject
         does not change while its note stands in the same place. */
      note.hintSubject = named;
      return named;
    }

    /* `always` and `folded` are the author's explicit answer and always win;
       `auto` folds a note once its own control has been used. */
    function shouldFold(note) {
      const choice = doc.documentElement?.getAttribute('data-explanations');
      if (choice === 'always') return false;
      if (choice === 'folded') return true;
      if (!familiar.size || !note) return false;
      const name = subjectName(note);
      return Boolean(name && familiar.has(name));
    }

    function onPreferences() { scan(); }

    function ensureTip() {
      if (tip) return tip;
      tip = doc.createElement('div');
      tip.className = 'ui-tip';
      tip.setAttribute('role', 'tooltip');
      tip.id = 'ui-tip';
      doc.body.appendChild(tip);
      return tip;
    }

    function noteText(note) {
      return note.hidden ? '' : note.textContent.replace(/\s+/g, ' ').trim();
    }

    function tipTextFor(element) {
      if (element.classList.contains('hint-mark')) {
        return (element.hintSources || []).map(noteText).filter(Boolean).join('\n\n');
      }
      return (element.getAttribute('data-tip') || '').trim();
    }

    /* Why a control cannot be used right now, if interaction-state has said
       so. A blocker outranks a description: it is the more urgent of the two
       and it is temporary, so the control's own words are not lost, only
       waiting. See yieldsToReason. */
    function disabledReason(element) {
      return (element.getAttribute?.('data-disabled-reason') || '').trim();
    }

    /* Whether this tip should stay down. A reason has a tooltip of its own,
       anchored to the same control and drawn from the same rectangle -- and
       ours is the higher layer, so showing both does not rank them, it hides
       the reason behind the description.

       An empty reason is not a reason: yielding to one would leave the control
       saying nothing at all. A mark never yields either. It is not a control
       with a reason to give, it is the affordance that gives reasons, and a
       mute one is a dead end; interaction-state spares it today by reading
       `.disabled` rather than `:disabled`, which a mark inside a disabled
       fieldset matches, so this keeps it spared if that ever changes. */
    function yieldsToReason(element) {
      return !element.classList.contains('hint-mark') && Boolean(disabledReason(element));
    }

    function place(element) {
      const box = element.getBoundingClientRect();
      const width = tip.offsetWidth;
      const height = tip.offsetHeight;
      const viewportW = win.innerWidth;
      const viewportH = win.innerHeight;
      let left = box.left + box.width / 2 - width / 2;
      left = Math.max(8, Math.min(left, viewportW - width - 8));
      let top = box.bottom + 8;
      if (top + height > viewportH - 8) top = box.top - height - 8;
      if (top < 8) top = 8;
      tip.style.left = `${Math.round(left)}px`;
      tip.style.top = `${Math.round(top)}px`;
    }

    function showTip(element, immediate) {
      if (yieldsToReason(element)) return;
      const text = tipTextFor(element);
      if (!text) return;
      win.clearTimeout(tipTimer);
      const reveal = () => {
        ensureTip();
        tip.textContent = text;
        tipOwner = element;
        tip.classList.add('is-visible');
        place(element);
      };
      if (immediate) reveal();
      else tipTimer = win.setTimeout(reveal, TIP_DELAY_MS);
    }

    function hideTip(element) {
      win.clearTimeout(tipTimer);
      if (element && tipOwner && element !== tipOwner) return;
      tipOwner = null;
      if (tip) tip.classList.remove('is-visible');
    }

    /* A tooltip's words can change while it is on screen: a count that
       climbs as the author writes, a figure that settles when a job ends.
       Every write goes through here so the open tip is rewritten instead of
       being left showing what it said when the pointer arrived. */
    function setTip(element, text) {
      if (element.getAttribute('data-tip') === text) return;
      element.setAttribute('data-tip', text);
      if (tipOwner === element && tip && tip.classList.contains('is-visible')) {
        tip.textContent = text;
        place(element);
      }
    }

    function clearTip(element) {
      if (!element.hasAttribute('data-tip')) return;
      element.removeAttribute('data-tip');
      if (tipOwner === element) hideTip(element);
    }

    function tipTarget(node) {
      if (!node || node.nodeType !== 1) return null;
      return node.closest('[data-tip], .hint-mark');
    }

    function onPointerOver(event) {
      const target = tipTarget(event.target);
      if (!target || target === tipOwner) return;
      showTip(target, target.classList.contains('hint-mark'));
    }
    function onPointerOut(event) {
      const target = tipTarget(event.target);
      if (!target) return;
      const next = tipTarget(event.relatedTarget);
      if (next === target) return;
      hideTip(target);
    }
    function onFocusIn(event) {
      const target = tipTarget(event.target);
      if (!target) return;
      /* Keyboard focus earns a tip; focus handed back after a dialog closes
         does not, or the launcher would explain itself every time. */
      const keyboard = (Date.now() - lastNavKeyAt) < 600;
      if (keyboard) showTip(target, true);
    }
    function onFocusOut(event) {
      const target = tipTarget(event.target);
      if (target) hideTip(target);
    }
    /* A tip must leave with the pointer. A disabled control never reports
       pointer-out, and a tab switch can hide the owner outright, so the
       pointer's position and the owner's visibility are checked directly. */
    let moveFrame = 0;
    function onPointerMove(event) {
      if (!tipOwner || moveFrame) return;
      moveFrame = win.requestAnimationFrame(() => {
        moveFrame = 0;
        const owner = tipOwner;
        if (!owner) return;
        const under = doc.elementFromPoint(event.clientX, event.clientY);
        if (!owner.isConnected || !owner.getClientRects().length
            || !(under && owner.contains(under))) hideTip();
      });
    }
    function onPointerDown() { hideTip(); }
    function ownerStillVisible() {
      if (!tipOwner) return;
      if (!tipOwner.isConnected || !tipOwner.getClientRects().length) hideTip();
      /* The pointer can be resting on a control at the moment it becomes
         unavailable -- a run starts, a selection empties. The tip that is
         already on screen has to leave for the reason arriving behind it. */
      else if (yieldsToReason(tipOwner)) hideTip();
    }

    function onKey(event) {
      if (event.key === 'Escape') { hideTip(); return; }
      if (event.key === 'Tab' || event.key.startsWith('Arrow')) lastNavKeyAt = Date.now();
    }
    function onScroll() { hideTip(); }

    /* Native titles become data-tip so every tooltip in the product looks
       the same. The accessible name is unaffected: a title was never a
       reliable one, and controls keep their aria-label or text.

       A title that is rewritten while the page is open -- a word count, a
       progress figure -- has to reach the tooltip every time, so a tip this
       function wrote before is refreshed rather than kept. What anyone else
       put in data-tip or aria-label, a folded hint note included, still
       wins: only what came from a title here is replaced by a later one.

       Setting the title to '' is how a control takes its tooltip back. It
       cannot take it back by removing the attribute, because this function
       already removed it: a second removeAttribute changes nothing, raises
       no mutation, and leaves the old words on screen. */
    function convertTitles(scope) {
      const nodes = scope.querySelectorAll('[title]');
      nodes.forEach(node => {
        if (node.namespaceURI && node.namespaceURI !== 'http://www.w3.org/1999/xhtml') return;
        if (node.matches('iframe, img, abbr, [data-keep-title]')) return;
        const title = node.getAttribute('title');
        const tipNow = node.getAttribute('data-tip');
        const ours = tipNow === null || tipNow === node.hintTipFromTitle;
        if (!title) {
          if (ours) {
            clearTip(node);
            node.hintTipFromTitle = undefined;
          }
          node.removeAttribute('title');
          return;
        }
        if (ours) {
          setTip(node, title);
          node.hintTipFromTitle = title;
        }
        // An icon-only control named itself by its title. Keep that name
        // where assistive technology reads it, up to the first colon, and
        // keep the rest as its description rather than dropping it: the
        // sentence after the colon is usually the one that says what the
        // control will do.
        const name = title.split(':')[0].trim() || title;
        const rest = title.slice(title.indexOf(':') + 1).trim();
        const labelNow = node.getAttribute('aria-label');
        if (!node.hasAttribute('aria-labelledby') && !(node.textContent || '').trim()
            && (labelNow === null || labelNow === node.hintLabelFromTitle)) {
          node.setAttribute('aria-label', name);
          node.hintLabelFromTitle = name;
          const describedNow = node.getAttribute('aria-description');
          const describedByUs = describedNow === null
            || describedNow === node.hintDescriptionFromTitle;
          if (describedByUs && !node.hasAttribute('aria-describedby')) {
            if (name !== title && rest) {
              node.setAttribute('aria-description', rest);
              node.hintDescriptionFromTitle = rest;
            } else if (describedNow !== null) {
              node.removeAttribute('aria-description');
              node.hintDescriptionFromTitle = undefined;
            }
          }
        }
        node.removeAttribute('title');
      });
    }

    function foldNote(note) {
      if (note.hintMark || note.hintControl) return;
      const anchor = findAnchor(note);
      if (!anchor) return;
      if (anchor.matches(CONTROL_ANCHOR_SELECTOR)) {
        note.hintControl = anchor;
        note.classList.add('hint-collapsed');
        syncControl(note);
        return;
      }
      /* A label usually wraps its caption in a span before the control; the
         mark belongs beside the caption, not after the input. */
      const caption = anchor.matches('label, .switch-text')
        ? Array.from(anchor.children).find(child =>
          child !== note && child.matches('span:not(.switch-track), strong'))
        : null;
      const host = caption || anchor;
      /* Several notes under one caption share one mark; the tip reads them
         in order, so nothing is lost and the caption is not studded. */
      let mark = host.hintMark && host.hintMark.isConnected ? host.hintMark : null;
      if (!mark) {
        mark = doc.createElement('button');
        mark.type = 'button';
        mark.className = 'hint-mark';
        mark.textContent = 'i';
        mark.setAttribute('aria-label', 'Explain');
        mark.hintSources = [];
        mark.addEventListener('click', event => {
          event.preventDefault();
          event.stopPropagation();
        });
        host.hintMark = mark;
        host.appendChild(mark);
      }
      mark.hintSources.push(note);
      note.hintMark = mark;
      note.classList.add('hint-collapsed');
      syncMark(note);
    }

    function syncControl(note) {
      const control = note.hintControl;
      if (!control) return;
      const text = note.textContent.replace(/\s+/g, ' ').trim();
      if (text && !note.hidden) setTip(control, text);
      else if (control.getAttribute('data-tip') === control.hintTipFromNote) clearTip(control);
      control.hintTipFromNote = text;
    }

    function syncMark(note) {
      if (note.hintControl) { syncControl(note); return; }
      const mark = note.hintMark;
      if (!mark) return;
      mark.hintSources = (mark.hintSources || []).filter(source => source.isConnected);
      mark.hidden = !mark.hintSources.some(source => noteText(source));
    }

    function unfoldNote(note) {
      if (note.hintControl) {
        clearTip(note.hintControl);
        note.hintControl = null;
        note.classList.remove('hint-collapsed');
        return;
      }
      const mark = note.hintMark;
      if (!mark) return;
      mark.hintSources = (mark.hintSources || []).filter(source => source !== note);
      note.hintMark = null;
      note.classList.remove('hint-collapsed');
      if (!mark.hintSources.length) mark.remove();
      else syncMark(mark.hintSources[0]);
    }

    function scan(scope) {
      const target = scope && scope.nodeType === 1 ? scope : doc.body;
      if (!target) return;
      convertTitles(target);
      target.querySelectorAll(HINT_SELECTOR).forEach(note => {
        if (isHintSource(note) && shouldFold(note)) foldNote(note);
        else if (note.hintMark || note.hintControl) unfoldNote(note);
        if (note.hintControl) syncControl(note);
        if (note.hintMark) {
          if (!note.hintMark.isConnected) {
            note.hintMark = null;
            note.classList.remove('hint-collapsed');
            foldNote(note);
          } else {
            syncMark(note);
          }
        }
      });
    }

    function scheduleScan() {
      if (scanTimer) return;
      scanTimer = win.setTimeout(() => {
        scanTimer = 0;
        scan();
        ownerStillVisible();
      }, 120);
    }

    function init() {
      if (active || !doc.body) return;
      active = true;
      loadFamiliar();
      scan();
      /* Changing the preference must move the page, not the next launch. */
      win.addEventListener?.(PREFERENCES_EVENT, onPreferences);
      doc.addEventListener('pointerover', onPointerOver, true);
      doc.addEventListener('pointerout', onPointerOut, true);
      doc.addEventListener('pointermove', onPointerMove, true);
      doc.addEventListener('pointerdown', onPointerDown, true);
      doc.addEventListener('focusin', onFocusIn, true);
      doc.addEventListener('focusout', onFocusOut, true);
      doc.addEventListener('keydown', onKey, true);
      win.addEventListener('scroll', onScroll, true);
      if (typeof win.MutationObserver === 'function') {
        observer = new win.MutationObserver(scheduleScan);
        observer.observe(doc.body, {
          childList: true,
          subtree: true,
          characterData: true,
          attributes: true,
          attributeFilter: ['title', 'class', 'hidden', 'data-disabled-reason'],
        });
      }
    }

    function dispose() {
      if (!active) return;
      active = false;
      doc.removeEventListener('pointerover', onPointerOver, true);
      doc.removeEventListener('pointerout', onPointerOut, true);
      doc.removeEventListener('pointermove', onPointerMove, true);
      doc.removeEventListener('pointerdown', onPointerDown, true);
      doc.removeEventListener('focusin', onFocusIn, true);
      doc.removeEventListener('focusout', onFocusOut, true);
      doc.removeEventListener('keydown', onKey, true);
      win.removeEventListener('scroll', onScroll, true);
      win.removeEventListener?.(PREFERENCES_EVENT, onPreferences);
      if (observer) observer.disconnect();
      observer = null;
      win.clearTimeout(scanTimer);
      scanTimer = 0;
      hideTip();
      if (tip) tip.remove();
      tip = null;
    }

    return Object.freeze({ init, dispose, refresh: scan, hide: hideTip });
  }

  const api = {
    HINT_SELECTOR,
    KEEP_SELECTOR,
    FIELD_SELECTOR,
    isHintSource,
    findAnchor,
    create: createApi,
  };

  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = createApi(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }

  return Object.freeze(api);
}));
