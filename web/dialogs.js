(function attachAtlasDialogs(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasDialogs = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function dialogModule() {
  'use strict';

  /* The words a caller passes, in the reader's language when they are a
     catalog message (web/interface-language.js): most callers pass English.
     Anything else -- an author's name, a sentence already said -- is shown
     as given. */
  const said = text => {
    const value = String(text ?? '');
    return value ? (globalThis.AtlasInterfaceLanguage?.t(value) ?? value) : value;
  };
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function create(context = {}) {
    const document = context.document || {};
    const elements = context.elements || {};
    const requestFrame = context.requestAnimationFrame
      || (callback => globalThis.requestAnimationFrame?.(callback));
    let initialized = false;
    const ownedListeners = [];

    function listen(target, type, handler, options) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler, options);
      ownedListeners.push({ target, type, handler, options });
    }

let textInputResolver = null;
let textInputReturnFocus = null;
let textInputUnderlay = null;
let textInputUnderlayState = null;
// 'text' resolves the typed value or null; 'confirm' resolves true or false.
// One dialog serves both so confirmation gets the focus handling, Escape,
// backdrop dismissal and aria wiring this modal already had — which the
// native confirm() it replaces could not be given at all.
let textInputMode = 'text';
// A second answer the text dialog may ask for (a name's meaning); when it
// does, it resolves { value, second } instead of the bare value.
let textInputSecond = false;
let assistButton = null;
let assistedName = null;
// Where the question lives while it is not asked from inside a native
// modal <dialog>, and that dialog's own content made inert meanwhile.
let textInputHome = null;
let textInputLifted = [];

/* The native modal <dialog> a question is asked over: the one holding its
   opener, or else the newest one open. */
function nativeDialogOver(opener) {
  const isModal = dialog => {
    try { return Boolean(dialog?.open && dialog.matches(':modal')); } catch (_error) { return false; }
  };
  const holder = opener?.closest?.('dialog');
  if (isModal(holder)) return holder;
  const open = [...(document.querySelectorAll?.('dialog[open]') || [])].filter(isModal);
  return open[open.length - 1] || null;
}

/* A native modal dialog sits in the browser's top layer, above every
   z-index, and makes the rest of the page inert: a question asked from one
   (the calendar designer's unsaved changes, a book tool's confirmation)
   was drawn behind it, where nothing could reach it, and focus fell to the
   document. While it is asked it lives inside that dialog instead, and the
   dialog's own content waits inert behind it. */
function liftOverNativeDialog(opener) {
  const modal = elements.textInputModal;
  const dialog = nativeDialogOver(opener);
  if (!modal || !dialog || dialog.contains(modal)) return;
  textInputHome = { parent: modal.parentNode, next: modal.nextSibling };
  for (const child of [...dialog.children]) {
    if (child.inert) continue;
    child.inert = true;
    textInputLifted.push(child);
  }
  dialog.appendChild(modal);
}

function settleTextInputHome() {
  for (const child of textInputLifted) child.inert = false;
  textInputLifted = [];
  const home = textInputHome;
  textInputHome = null;
  if (home?.parent) home.parent.insertBefore(elements.textInputModal, home.next?.parentNode === home.parent ? home.next : null);
}

function showAssist(assist) {
  assistButton?.remove?.();
  assistButton = null;
  if (!assist || !document.createElement) return;
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'btn btn-ghost btn-sm';
  button.textContent = t('Suggest names');
  button.setAttribute('data-text-input-assist', 'true');
  button.addEventListener('click', () => {
    const resolver = textInputResolver;
    assist(candidate => {
      if (!resolver || resolver !== textInputResolver) return;
      elements.textInputValue.value = candidate.name;
      if (textInputSecond) secondControls().input.value = candidate.meaning || '';
      assistedName = {name: candidate.name, meaning: candidate.meaning || ''};
      elements.textInputValue.focus();
    });
  });
  elements.textInputValue.after?.(button);
  assistButton = button;
}

/* Phrases the question understands, offered as chips under the answer: a
   click adds one, so the author need not copy them out of a paragraph.
   Each is said as given (the region reader's own English words). */
let suggestionRow = null;

function showSuggestions(suggestions, control) {
  suggestionRow?.remove?.();
  suggestionRow = null;
  const phrases = Array.isArray(suggestions) ? suggestions.filter(Boolean) : [];
  if (!phrases.length || !document.createElement) return;
  const row = document.createElement('div');
  row.className = 'text-input-suggestions';
  row.setAttribute('role', 'group');
  row.setAttribute('aria-label', t('Phrases it understands'));
  for (const entry of phrases) {
    const phrase = typeof entry === 'string' ? entry : String(entry.phrase || '');
    if (!phrase) continue;
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'pill-btn';
    button.textContent = phrase;
    if (entry.hint) button.title = said(entry.hint);
    button.addEventListener('click', () => {
      const current = control.value.replace(/[\s,]+$/, '');
      control.value = current ? `${current}, ${phrase}` : phrase;
      control.focus();
      control.setSelectionRange?.(control.value.length, control.value.length);
    });
    row.appendChild(button);
  }
  control.after?.(row);
  suggestionRow = row;
}

function secondControls() {
  return { label: document.getElementById?.('text-input-second-label') || null,
           input: document.getElementById?.('text-input-second') || null };
}

// A confirmation may offer a second way to go ahead ("Rebuild the whole world
// instead"); choosing it resolves 'alternative' rather than true.
function alternativeControl() {
  return document.getElementById?.('text-input-alternative') || null;
}

function showAlternative(label, separate = false) {
  const button = alternativeControl();
  if (!button) return;
  // A separate action (e.g. exporting before reset) precedes the
  // Cancel / Confirm pair in both visual order and keyboard order.
  if (separate) button.parentElement.prepend(button);
  else if (button.nextElementSibling !== elements.textInputSubmit) elements.textInputSubmit.before?.(button);
  button.textContent = said(label);
  button.classList.toggle('hidden', !label);
}

// A confirmation may carry more than its sentence: the rebuild review's
// facts and its folded details. The caller builds it; it goes when the
// dialog closes.
let extraContent = null;
function showContent(content, after = elements.textInputDescription) {
  extraContent?.remove?.();
  extraContent = content || null;
  if (extraContent) after.after?.(extraContent);
  // A caller's block with an id is part of what the dialog says (an
  // update's list of changes), so a screen reader reads it with the
  // description rather than only the lead line.
  elements.textInputModal?.setAttribute?.('aria-describedby', extraContent?.id
    ? `text-input-description ${extraContent.id}` : 'text-input-description');
}

function showSecond(second) {
  const { label, input } = secondControls();
  textInputSecond = Boolean(second && input);
  label?.classList?.toggle('hidden', !textInputSecond);
  input?.classList?.toggle('hidden', !textInputSecond);
  if (!textInputSecond) return;
  if (label) label.textContent = said(second.label) || t('Also');
  input.value = second.initial || '';
  input.placeholder = said(second.placeholder);
}

function closeTextInputModal(value = null) {
  if (!elements.textInputModal || !textInputResolver) return;
  const resolve = textInputResolver;
  textInputResolver = null;
  assistedName = null;
  showAssist(null);
  showSuggestions(null);
  showAlternative('');
  showContent(null);
  elements.textInputModal.classList.add('hidden');
  elements.textInputModal.setAttribute('aria-hidden', 'true');
  settleTextInputHome();
  resolve(textInputMode === 'confirm'
    ? (value === 'alternative' ? 'alternative' : value === true) : value);
  if (textInputUnderlay) {
    textInputUnderlay.inert = textInputUnderlayState?.inert || false;
    if (textInputUnderlayState?.ariaHidden == null) {
      textInputUnderlay.removeAttribute('aria-hidden');
    } else {
      textInputUnderlay.setAttribute('aria-hidden', textInputUnderlayState.ariaHidden);
    }
  }
  textInputUnderlay = null;
  textInputUnderlayState = null;
  const focusTarget = textInputReturnFocus;
  textInputReturnFocus = null;
  focusTarget?.focus?.();
  // The app behind this dialog is inert while it is open (modal-focus.js),
  // and that lifts on a mutation callback, after this returns: focus on an
  // inert control does not take, and Escape left focus on nothing. Try again
  // once the app is live, unless something else has taken focus by then.
  if (focusTarget && document.activeElement !== focusTarget) {
    const retry = () => {
      // The closed dialog's own button can still hold focus until the
      // browser notices it is hidden; that is not focus taken elsewhere.
      const current = document.activeElement;
      const lost = !current || current === document.body
        || elements.textInputModal?.contains?.(current);
      if (focusTarget.isConnected && lost) focusTarget.focus?.();
    };
    Promise.resolve().then(retry);
    requestFrame(retry);
  }
}

/* What focus returns to when the dialog closes. A question that replaces
   one still open (a review re-asked with its estimate, say) is asked from
   inside the dialog, so it inherits the first question's opener rather than
   a control that is about to be hidden. */
function textInputOpener() {
  const active = document.activeElement;
  const inside = active && elements.textInputModal?.contains?.(active);
  if (inside || !active || active === document.body) return textInputReturnFocus || active;
  return active;
}

function setupTextInputModal() {
  if (initialized) return controller;
  if (!elements.textInputModal || !elements.textInputForm) return controller;
  initialized = true;
  listen(elements.textInputValue, 'input', () => {
    if (!assistedName || elements.textInputValue.value === assistedName.name) return;
    const second = secondControls().input;
    if (textInputSecond && second?.value === assistedName.meaning) second.value = '';
    assistedName = null;
  });
  listen(elements.textInputForm, 'submit', event => {
    event.preventDefault();
    if (textInputMode === 'confirm') return closeTextInputModal(true);
    const control = elements.textInputTextarea.classList.contains('hidden')
      ? elements.textInputValue : elements.textInputTextarea;
    if (textInputSecond) {
      closeTextInputModal({ value: control.value, second: secondControls().input?.value || '' });
      return;
    }
    closeTextInputModal(control.value);
  });
  elements.textInputModal.querySelectorAll('[data-cancel-text-input]').forEach(button => {
    listen(button, 'click', () => closeTextInputModal(null));
  });
  listen(alternativeControl(), 'click', () => closeTextInputModal('alternative'));
  listen(elements.textInputModal, 'click', event => {
    if (event.target === elements.textInputModal) closeTextInputModal(null);
  });
  listen(document, 'keydown', event => {
    if (event.key === 'Escape' && !event.defaultPrevented && !elements.textInputModal.inert && !elements.textInputModal.classList.contains('hidden')) {
      event.preventDefault();
      // The dialog owns this Escape: the surface beneath it (the blank
      // canvas, the trace viewer) must not close on the same key.
      event.stopImmediatePropagation?.();
      closeTextInputModal(null);
    }
  });
  return controller;
}

function requestConfirmation({ title, description, confirmLabel = title || 'Confirm',
                              eyebrow = 'Confirm', alternativeLabel = '', content = null,
                              wide = false, actionHelp = null, focusCancel = true,
                              separateAlternative = false }) {
  // The app styles every other surface itself; these were the last native
  // dialogs. A native confirm() also cannot be styled, cannot carry the
  // app's own copy formatting, and blocks assistive and automated use — a
  // click on "Adopt safely" simply did nothing with no feedback at all.
  if (!elements.textInputModal) return Promise.resolve(false);
  const opener = textInputOpener();
  if (textInputResolver) closeTextInputModal(null);
  const helpButtons = new Map();
  if (actionHelp) {
    helpButtons.set(elements.textInputSubmit, actionHelp.confirm);
    for (const cancel of elements.textInputModal.querySelectorAll('[data-cancel-text-input]')) {
      helpButtons.set(cancel, actionHelp.cancel);
    }
    for (const [button, text] of helpButtons) button.setAttribute('data-tip', text);
  }
  textInputMode = 'confirm';
  textInputReturnFocus = opener;
  const parentDialog = textInputReturnFocus?.closest?.('[role="dialog"][aria-modal="true"]');
  if (parentDialog && parentDialog !== elements.textInputModal) {
    textInputUnderlay = parentDialog;
    textInputUnderlayState = {
      inert: Boolean(parentDialog.inert),
      ariaHidden: parentDialog.getAttribute('aria-hidden'),
    };
    parentDialog.inert = true;
    parentDialog.setAttribute('aria-hidden', 'true');
  }
  if (elements.textInputEyebrow) elements.textInputEyebrow.textContent = said(eyebrow);
  elements.textInputTitle.textContent = said(title) || t('Are you sure?');
  elements.textInputDescription.textContent = said(description);
  elements.textInputSubmit.textContent = said(confirmLabel);
  elements.textInputValue.classList.add('hidden');
  elements.textInputTextarea.classList.add('hidden');
  showSecond(null);
  showAssist(null);
  showSuggestions(null);
  showAlternative(alternativeLabel, separateAlternative);
  showContent(content);
  // A confirmation that lists things (an update's generator changes) is
  // wider and taller, so the list reads without scrolling on a laptop.
  elements.textInputModal.classList.toggle('text-input-wide', Boolean(wide));
  liftOverNativeDialog(opener);
  elements.textInputModal.classList.remove('hidden');
  elements.textInputModal.setAttribute('aria-hidden', 'false');
  const cancel = focusCancel && elements.textInputModal.querySelector?.('.modal-foot [data-cancel-text-input]');
  focusWhenShown(cancel || elements.textInputSubmit);
  return new Promise(resolve => {
    textInputResolver = value => {
      for (const button of helpButtons.keys()) button.removeAttribute('data-tip');
      resolve(value);
    };
  });
}
function focusWhenShown(control, select = false) {
  // Focus the moment the dialog is shown, not a frame later.
  //
  // `.hidden` is a plain `display: none` toggle with no transition, so the
  // control is focusable as soon as the class comes off — synchronously. The
  // old code deferred to requestAnimationFrame, and the callback did not take:
  // both this dialog and the text one opened with focus left on <body>, which
  // is a keyboard trap in a modal. Retried on a frame only as a fallback for
  // a caller that shows the dialog after this returns.
  if (!control) return;
  const apply = () => {
    control.focus();
    // One line opens selected, so typing replaces "Untitled book" or the old
    // name; a longer text opens at its end.
    if (select && typeof control.setSelectionRange === 'function') {
      control.setSelectionRange(control === elements.textInputTextarea ? control.value.length : 0, control.value.length);
    }
  };
  apply();
  if (document.activeElement !== control) requestFrame(apply);
}

function requestTextInput({ title, description, initial = '', confirmLabel = 'Save', multiline = false, second = null, assist = null,
                            suggestions = null, content = null }) {
  if (!elements.textInputModal) return Promise.resolve(null);
  const opener = textInputOpener();
  if (textInputResolver) closeTextInputModal(null);
  textInputMode = 'text';
  if (elements.textInputEyebrow) {
    elements.textInputEyebrow.textContent = t('Author input');
  }
  textInputReturnFocus = opener;
  elements.textInputTitle.textContent = said(title) || t('Author input');
  elements.textInputDescription.textContent = said(description) || t('Enter a value');
  elements.textInputSubmit.textContent = said(confirmLabel);
  elements.textInputValue.classList.toggle('hidden', multiline);
  elements.textInputTextarea.classList.toggle('hidden', !multiline);
  const control = multiline ? elements.textInputTextarea : elements.textInputValue;
  control.value = initial || '';
  showSecond(second);
  showContent(content, control);
  showAssist(assist);
  showSuggestions(suggestions, control);
  showAlternative('');
  elements.textInputModal.classList.remove('text-input-wide');
  liftOverNativeDialog(opener);
  elements.textInputModal.classList.remove('hidden');
  elements.textInputModal.setAttribute('aria-hidden', 'false');
  focusWhenShown(control, true);
  return new Promise(resolve => { textInputResolver = resolve; });
}

    function render() {
      return controller;
    }

    function dispose() {
      closeTextInputModal(null);
      while (ownedListeners.length) {
        const listener = ownedListeners.pop();
        listener.target.removeEventListener?.(
          listener.type, listener.handler, listener.options);
      }
      initialized = false;
    }

    const controller = Object.freeze({
      init: setupTextInputModal,
      render,
      dispose,
      close: closeTextInputModal,
      confirm: requestConfirmation,
      text: requestTextInput,
      focusWhenShown,
    });
    return controller;
  }

  return { create };
}));
