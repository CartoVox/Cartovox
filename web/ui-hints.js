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

  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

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

  // Write builds these controls as chapters, dossiers and filters change.
  // Resolve their help at hover time in the reader's current language.
  const WRITE_FIELD_HELP = Object.freeze({
    "manuscript-insights-stop": "Choose whether common grammatical words appear in the counts.",
    "manuscript-words-common": "Choose whether common grammatical words appear in the counts.",
    "manuscript-words-csv": "Download the figures for use in a spreadsheet.",
    "manuscript-words-chapter": "Choose which chapters to include in the word counts.",
    "manuscript-words-sort": "Change the order of the word-frequency list.",
    "book-map-dpi": "Set {name} for the map printed in the book.",
    "book-map-focus": "Set {name} for the map printed in the book.",
    "book-map-ink": "Set {name} for the map printed in the book.",
    "book-map-page": "Set {name} for the map printed in the book.",
    "book-map-trim": "Set {name} for the map printed in the book.",
    "author-tag-cancel": "Discard these tag edits and return to the list.",
    "author-tag-colour": "Choose the colour used to mark this tag throughout the world.",
    "author-tag-new": "Give a new tag a name, colour and meaning.",
    "lore-catalog-write": "Start a new lore page for this world.",
    "lore-source-tool": "Choose how to interpret the imported lore files.",
    "reader-select-all": "Change which pages and extras go into the reader’s companion.",
    "reader-clear": "Change which pages and extras go into the reader’s companion.",
    "reader-download": "Save a reader’s companion with the selected pages.",
    "reader-download-free": "Save the standalone app for reading companions offline.",
    "relations-add": "Save a tie between the two selected entries.",
    "relations-add-from": "Choose one end of the relationship to add.",
    "relations-add-to": "Choose one end of the relationship to add.",
    "relations-focus": "Choose which relationships appear in the diagram.",
    "relations-friendly": "Choose which relationships appear in the diagram.",
    "world-chart-metric": "Choose the data or presentation of the world chart.",
    "world-chart-type": "Choose the data or presentation of the world chart.",
  });
  const WRITE_ACTION_HELP = Object.freeze({
    "authorTagOpen": "See everything that carries this tag.",
    "authorTagEdit": "Change the colour or meaning of this tag.",
    "authorTagDelete": "Delete this tag if nothing carries it.",
    "authorTagAll": "Browse this world’s tags and the things they mark.",
    "gazetteerTagEdit": "Choose the tags carried by this entry.",
    "authorTagScene": "Open this scene in its chapter.",
    "sceneJump": "Open this scene in its chapter.",
    "authorTagGazetteer": "Read the Compendium page for {name}.",
    "gazetteerOpen": "Read the Compendium page for {name}.",
    "landRegion": "Read the Compendium page for {name}.",
    "speciesSpecies": "Read the Compendium page for {name}.",
    "gazetteerGroup": "Filter the index by the selected group.",
    "gazetteerKind": "Browse entries of this kind in alphabetical order.",
    "msJump": "Scroll to {name} on this page.",
    "dossierEdit": "Open the editable fields for this entry.",
    "compendiumMapView": "Open this view on the world map.",
    "landRename": "Give this natural region a new name.",
    "speciesNewCreature": "Create an entry for a creature of your own.",
    "styleKey": "Adjust {name} in the book’s typography and layout.",
    "insightsScope": "Calculate writing statistics for the selected scope.",
    "insightsOpen": "Open the full writing statistics and charts.",
    "versionName": "Give this saved chapter version a label.",
    "versionCompare": "Compare the saved version with the current chapter.",
    "versionRestore": "Replace the editor text with this earlier copy?",
    "bookPaths": "See where the book’s characters travel on the world map.",
    "describeInsertName": "Insert a world name into this description.",
    "describeField": "Choose the value to save with this entry.",
    "describeHistory": "Review previous saved descriptions for this entry.",
    "describeFilter": "Limit the editing list to the selected kind of entry.",
    "describeBlanks": "List only entries that still need a description.",
    "readerEntry": "Change which pages and extras go into the reader’s companion.",
    "readerPart": "Change which pages and extras go into the reader’s companion.",
    "relationsKind": "Choose which relationships appear in the diagram.",
    "relationsSection": "Choose which relationships appear in the diagram.",
    "gazetteerAction=random": "Open a randomly chosen Gazetteer entry.",
    "gazetteerAction=home": "Return to the index of named things.",
    "gazetteerAction=make-rumours": "Build a table of rumours about this entry.",
    "gazetteerAction=species-map": "See where this species lives on the world map.",
    "gazetteerAction=city-area": "Set the area occupied by this settlement.",
    "cityArea": "Set the area occupied by this settlement.",
    "impactReview=names": "Review renamed places where they appear in the manuscript.",
    "impactReview=maps": "Update embedded chapter maps from the saved world.",
    "relationsZoom": "Change the scale of the relationship diagram.",
    "treeFold=open": "Expand the tree to show all nested groups.",
    "treeFold=close": "Collapse the tree to its top-level groups.",
    "loreStarterSet": "Preview the pages in this set before adding them.",
    "sceneMove=-1": "Move this scene up",
    "sceneMove=1": "Move this scene down",
    "bookMap=insert": "Insert the printable map at the cursor in this chapter.",
    "bookMap": "Save the printable book map in the chosen file format.",
  });

  const ANCHOR_SELECTOR = 'h1, h2, h3, h4, h5, h6, label, legend, strong, .field-label, .side-label, .eyebrow, .setting-name';
  /* A control cannot hold a mark (a button inside a button is not HTML), so
     a note whose only label is the control itself becomes that control's
     own tooltip instead. */
  const CONTROL_ANCHOR_SELECTOR = 'button, a, .btn, summary';
  const TIP_DELAY_MS = 220;

  /* Explanations live on hover (Delta V5: "trust people to understand
     options automatically ... if we have something unique, explain them on
     hover, not blasting text at their faces"). Every note folds behind its
     mark unless `Settings > Explanations` says Always show; notes with
     `data-keep-note` -- costs, what is saved and where, what cannot be
     undone -- never fold. Until then a note stood until its own control had
     been used, which meant every first visit to a panel opened onto
     paragraphs. */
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
    // A note that is the only thing in its container is the container's
    // content -- "No sessions yet.", "Reading the tongues…", "Trash is
    // empty." -- a state, not an explanation of a control beside it. Folded,
    // a list said nothing at all (the gate caught one: Narrative impact).
    if (isSoleContent(element)) return false;
    return true;
  }

  function isSoleContent(note) {
    const parent = note.parentElement;
    if (!parent) return false;
    // The parent's own words ("How did you get there?" before an "optional" note,
    // a button's label) make the note an aside to them.
    const ownText = Array.from(parent.childNodes).some(node =>
      node.nodeType === 3 && node.textContent.trim());
    if (ownText) return false;
    return Array.from(parent.children).every(child => child === note
      || child.matches('.hint-mark, [hidden], template, script, style')
      || (!child.textContent.trim() && !child.querySelector('img, svg, canvas, input, select, textarea, button')));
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
    let tipTimer = 0;
    let tipOwner = null;
    let describedOwner = null;
    let pendingTipOwner = null;
    let observer = null;
    let scanTimer = 0;
    let active = false;
    let lastNavKeyAt = 0;
    /* Where the last press landed, until the pointer moves away from it.
       A press often swaps the page under a resting pointer (Search
       candidates opens the Candidates step with Taste right under it), and
       the browser reports that as the pointer arriving: a tip then sat over
       the controls after every search. Only a moving pointer earns one. */
    let pressedAt = null;

    function shouldFold() {
      return doc.documentElement?.getAttribute('data-explanations') !== 'always';
    }

    function onPreferences() { scan(); }

    function mountTip(owner) {
      if (!tip) {
        tip = doc.createElement('div');
        tip.className = 'ui-tip';
        tip.setAttribute('role', 'tooltip');
        tip.id = 'ui-tip';
      }
      // A native modal makes the rest of the document inert. Its tooltip
      // belongs inside the dialog, above its content and scroll clipping.
      const modal = owner.closest('dialog:modal, [role="dialog"][aria-modal="true"]');
      const host = modal || doc.body;
      if (tip.parentElement !== host) host.appendChild(tip);
      if (modal) tip.setAttribute('popover', 'manual');
      else tip.removeAttribute('popover');
    }

    function dismissTip() {
      if (!tip) return;
      if (describedOwner) {
        const ids = (describedOwner.getAttribute('aria-describedby') || '').split(/\s+/)
          .filter(id => id && id !== tip.id);
        if (ids.length) describedOwner.setAttribute('aria-describedby', ids.join(' '));
        else describedOwner.removeAttribute('aria-describedby');
        describedOwner = null;
      }
      tip.classList.remove('is-visible');
      if (tip.matches(':popover-open')) tip.hidePopover();
    }

    function noteText(note) {
      return note.hidden ? '' : note.textContent.replace(/\s+/g, ' ').trim();
    }

    /* A tip is read when it is shown, so it is said in the interface
       language then (web/interface-language.js): a tip that is a catalog
       message reads in the reader's language, anything else -- a name, a
       count -- as written. A title becomes a tip before the catalog has
       loaded, which is why this is not left to the page's own markers.
       Author content (data-i18n-ignore) is never translated. */
    function said(element, text) {
      const language = win.AtlasInterfaceLanguage;
      if (!text || !language?.t || element.closest?.('[data-i18n-ignore]')) return text;
      // A map tool's tip ends with its key (atlas-command.js decorateTooltips).
      const keyed = /^(.*\S)  ·  key (\S+)$/.exec(text);
      if (keyed) return `${language.t(keyed[1])}  ·  ${language.t('key {key}', { key: keyed[2] })}`;
      return language.t(text);
    }

    // A control and its caption share one explanation. Read linked field help
    // at hover time so rebuilt rows and language changes cannot leave a stale tip.
    function fieldCaption(label) {
      if (!label) return '';
      if (label.dataset.i18n) return t(label.dataset.i18n);
      const caption = label.querySelector(':scope > span:not(.switch-track), :scope > strong');
      if (caption?.dataset.i18n) return t(caption.dataset.i18n);
      const text = Array.from((caption || label).childNodes)
        .filter(node => node.nodeType === 3).map(node => node.textContent).join(' ').trim();
      return text;
    }

    function fieldHelp(control) {
      const description = control.getAttribute('aria-description');
      if (description) return said(control, description);
      const ids = control.getAttribute('aria-describedby');
      if (ids) {
        const notes = ids.split(/\s+/).map(id => doc.getElementById(id)).filter(node =>
          // Help written inside the control is already on the screen: a tip
          // would only repeat it, over what stands below.
          node && !control.contains(node) && !node.matches('[aria-live], [role="status"], [role="alert"], .ui-tip'));
        const text = notes.map(noteText).filter(Boolean).join(' ');
        if (text) return text;
      }
      if (!control.matches('input, select, textarea')) return '';
      const label = control.closest('label') || control.labels?.[0];
      const detail = label?.querySelector('[data-control-help], .switch-text > small, .switch-text > em, .brief-field > small, .composer-field > small:not([role=status]), .field > small:not([role=status])');
      if (detail && noteText(detail)) return noteText(detail);
      const ownTip = label?.getAttribute('data-tip');
      if (ownTip) return said(label, ownTip);
      const mark = label?.querySelector('.hint-mark');
      const folded = (mark?.hintSources || []).map(noteText).filter(Boolean).join(' ');
      if (folded) return folded;
      const labelled = control.getAttribute('aria-labelledby')?.split(/\s+/)
        .map(id => doc.getElementById(id)?.textContent.trim()).filter(Boolean).join(' ');
      const field = control.getAttribute('aria-label') || labelled || fieldCaption(label);
      if (control.matches('.settings-option input[type=radio], .theme-choice input[type=radio]')) {
        const legend = control.closest('fieldset')?.querySelector(':scope > legend');
        const setting = legend?.dataset.i18n ? t(legend.dataset.i18n) : '';
        const option = label?.querySelector('strong')?.textContent || field;
        if (setting && option) return t('Set {setting} to {option} on this computer.', {setting, option});
      }
      const scope = control.closest('[data-field-tip]');
      return scope && field ? t(scope.dataset.fieldTip, {field}) : '';
    }

    // A native picker is outside the document. Give its options native
    // titles before it opens, retaining any explanation of the actual value.
    function optionText(option, help) {
      const own = option.title === option.hintPickerTitle ? option.hintPickerSource : option.title;
      if (own && own !== option.label) return said(option, own);
      return help ? t('Choose {choice}. {help}', {choice: option.label, help}) : '';
    }

    function preparePicker(select) {
      if (!select?.matches?.('select')) return;
      const help = tipTextFor(select);
      for (const option of select.options) {
        if (option.title !== option.hintPickerTitle) option.hintPickerSource = option.title;
        const text = optionText(option, help);
        if (option.title !== text) option.title = text;
        option.hintPickerTitle = text;
      }
    }

    function tipTextFor(element) {
      if (element.matches('option')) {
        const select = element.closest('select');
        return optionText(element, select ? tipTextFor(select) : '');
      }
      if (element.classList.contains('hint-mark')) {
        return (element.hintSources || []).map(noteText).filter(Boolean).join('\n\n');
      }
      const explicit = element.getAttribute('data-tip');
      if (explicit) return said(element, explicit.trim());
      if (element.matches('.import-export-kind [data-import-target], .import-export-kind [data-import-selector]')) {
        const name = fieldCaption(element.closest('.import-export-kind').querySelector('label'));
        if (name) return t('Open the tools for importing {name}.', {name});
      }
      if (element.matches('[data-open-import-export]')) {
        return t('Review the import and export formats for this part of the world.');
      }
      if (element.matches('[data-gazetteer-id], [data-compendium-open]')) {
        const name = element.querySelector('strong, .manuscript-link-title')?.textContent || element.dataset.title || element.firstChild?.textContent.trim()
          || element.getAttribute('aria-label');
        if (name) return t('Read the Compendium page for {name}.', {name});
      }
      if (element.matches('[data-colour-ramps-open]')) return t('Open the colour scale editor to change the colours used for map values.');
      if (element.matches('[data-open-manual]')) return t('Read the manual and its illustrated introductions to the tools.');
      if (element.matches('[data-start-tutorial]')) {
        return t('Follow the guided steps for {name}.', {name: element.textContent.trim()});
      }
      if (element.matches('[data-settings-reset-section]')) {
        const name = element.closest('[data-settings-panel]')?.querySelector('h3')?.textContent;
        if (name) return t('Restore the original settings in {name}.', {name});
      }
      if (element.matches('[data-panel-close]')) return t('Dismiss this panel to return to the view beneath it.');
      const help = fieldHelp(element);
      if (help) return help;
      // Always-show mode leaves the note in the button. Hover and focus
      // still read it, just as they do when the same note is folded.
      if (!shouldFold() && element.matches(CONTROL_ANCHOR_SELECTOR)) {
        const notes = [...element.querySelectorAll(HINT_SELECTOR)].filter(note =>
          note.closest(CONTROL_ANCHOR_SELECTOR) === element && isHintSource(note));
        const text = notes.map(noteText).filter(Boolean).join(' ');
        if (text) return text;
      }
      if (element.matches('a[download]')) return t('Save a local copy of the linked file.');
      if (element.matches('a[href]')) {
        const href = element.getAttribute('href');
        const name = element.textContent.trim() || element.getAttribute('aria-label');
        if (name && href.startsWith('#') && doc.getElementById(href.slice(1))) {
          return t('Scroll to {name} on this page.', {name});
        }
        if (element.target === '_blank' && element.host && element.host !== win.location.host
            && ['https:', 'http:'].includes(element.protocol)) {
          return t('Open {site} in a separate tab.', {site: element.host});
        }
      }
      if (element.matches('details > summary')) {
        return element.parentElement.open ? t('Fold this section to put its contents away.')
          : t('Expand this section to see its contents.');
      }
      if (element.matches('[aria-expanded][aria-controls]')) {
        const target = doc.getElementById(element.getAttribute('aria-controls').split(/\s+/)[0]);
        const name = element.getAttribute('aria-label') || element.textContent.trim();
        // A label that is already a sentence says what the button does.
        if (target && /[.!?]$/.test(name)) return name;
        if (target && name) return element.getAttribute('aria-expanded') === 'true'
          ? t('Fold the options for {name}.', {name})
          : t('Show the options for {name}.', {name});
      }
      if (element.matches('[role=tab]')) {
        const name = element.getAttribute('aria-label') || element.textContent.trim();
        return t('Display the {name} tab in this panel.', {name});
      }
      if (element.closest('#tab-manuscript, #tab-dossier')) {
        let help = WRITE_FIELD_HELP[element.id];
        if (!help) {
          for (const [key, value] of Object.entries(element.dataset)) {
            help = WRITE_ACTION_HELP[`${key}=${value}`] || WRITE_ACTION_HELP[key];
            if (help) break;
          }
        }
        if (help) {
          const name = fieldCaption(element.closest('label')) || element.querySelector('strong')?.textContent
            || element.getAttribute('aria-label') || element.textContent.trim();
          return t(help, {name});
        }
      }
      return '';
    }

    /* An icon-only control shows no words of its own, so its tip leads with
       its name (`data-tip-name`) above what it does. */
    function tipNameFor(element) {
      return said(element, (element.getAttribute('data-tip-name') || '').trim());
    }

    function fillTip(element, text) {
      const name = tipNameFor(element);
      if (!name) {
        tip.textContent = text;
        return;
      }
      const heading = doc.createElement('strong');
      heading.textContent = name;
      tip.replaceChildren(heading, ...(text && text !== name ? [doc.createTextNode(text)] : []));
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
      // Leave neighbouring tools legible while a row is hovered or focused:
      // a tip under a tool in a column covers the next tool down. The studio
      // pages' tool rails (City Builder, Scene Studio) are such columns.
      // A narrow window can still use the usual above/below placement.
      const tools = element.closest?.('#map-tools-menu .map-dock-tool-list, '
        + '.canvas-tool-column, [role="toolbar"][aria-orientation="vertical"]');
      if (tools) {
        const menu = tools.getBoundingClientRect();
        const before = menu.left - width - 8;
        const after = menu.right + 8;
        if (before >= 8 || after + width <= viewportW - 8) {
          left = before >= 8 ? before : after;
          top = Math.max(8, Math.min(box.top + (box.height - height) / 2, viewportH - height - 8));
        }
      }
      tip.style.left = `${Math.round(left)}px`;
      tip.style.top = `${Math.round(top)}px`;
    }

    function showTip(element, immediate) {
      if (yieldsToReason(element)) return;
      if (!tipTextFor(element) && !tipNameFor(element)) return;
      win.clearTimeout(tipTimer);
      pendingTipOwner = element;
      if (tipOwner !== element) {
        tipOwner = null;
        dismissTip();
      }
      const reveal = () => {
        if (pendingTipOwner !== element) return;
        // The words can be gone by the time the delay ends (a mark whose
        // notes were hidden, a tip emptied under the pointer): an empty box
        // is not a tip, and a tooltip with no words fails a screen reader.
        if (!element.isConnected || !element.getClientRects().length || yieldsToReason(element)
            || (!tipTextFor(element) && !tipNameFor(element))) {
          hideTip(element);
          return;
        }
        pendingTipOwner = null;
        mountTip(element);
        fillTip(element, tipTextFor(element));
        tipOwner = element;
        if (element === doc.activeElement && !element.getAttribute('aria-description')) {
          // The tooltip supplements the focused control's accessible name.
          // Preserve authored descriptions and avoid reading folded help twice.
          const ids = (element.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean);
          const existing = ids.map(id => doc.getElementById(id)?.textContent.trim()).join(' ');
          if (!ids.includes(tip.id) && !existing.includes(tip.textContent.trim())) {
            element.setAttribute('aria-describedby', [...ids, tip.id].join(' '));
            describedOwner = element;
          }
        }
        if (tip.hasAttribute('popover') && !tip.matches(':popover-open')) tip.showPopover();
        tip.classList.add('is-visible');
        place(element);
      };
      if (immediate) reveal();
      else tipTimer = win.setTimeout(reveal, TIP_DELAY_MS);
    }

    function hideTip(element) {
      if (element && element !== tipOwner && element !== pendingTipOwner) return;
      win.clearTimeout(tipTimer);
      pendingTipOwner = null;
      tipOwner = null;
      dismissTip();
    }

    /* A tooltip's words can change while it is on screen: a count that
       climbs as the author writes, a figure that settles when a job ends.
       Every write goes through here so the open tip is rewritten instead of
       being left showing what it said when the pointer arrived. */
    function setTip(element, text) {
      if (element.getAttribute('data-tip') === text) return;
      element.setAttribute('data-tip', text);
      if (tipOwner === element && tip && tip.classList.contains('is-visible')) {
        // Emptied under the pointer (a disabled reason withdrawn as a
        // search finishes, by `title = ''`): an empty box is not a tip.
        if (!tipTextFor(element) && !tipNameFor(element)) {
          hideTip(element);
          return;
        }
        fillTip(element, said(element, text));
        place(element);
      }
    }

    function clearTip(element) {
      if (!element.hasAttribute('data-tip')) return;
      element.removeAttribute('data-tip');
      if (tipOwner === element) hideTip(element);
    }

    function tipTarget(node) {
      // Start already reserves a caption for the highlighted command.
      if (node?.closest?.('.title-menu .title-item')) return null;
      if (!node || node.nodeType !== 1) return null;
      // A newly inserted control can receive hover or focus before the batched
      // scan. Convert titles on this path before deciding which element owns the tip.
      for (let titled = node.closest('[title]'); titled; titled = titled.parentElement?.closest('[title]')) {
        convertTitle(titled);
      }
      const target = node.closest('[data-tip], [data-tip-name], .hint-mark, [data-panel-close], '
        + '[aria-description], [aria-describedby], button, a, summary, [role=tab], [role=button], input, select, option, textarea, label');
      // A dialog's description is its visible body. Hovering the body
      // must not turn the whole document into a tooltip over itself.
      if (target?.matches('dialog, [role="dialog"]') && !target.hasAttribute('data-tip')) return null;
      if (target?.matches('label') && !target.hasAttribute('data-tip')) {
        const control = target.control;
        if (control?.hasAttribute('title')) convertTitle(control);
        return control || target;
      }
      return target;
    }

    function onPointerOver(event) {
      const target = tipTarget(event.target);
      if (!target || target === tipOwner || pressedAt) return;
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
      if (keyboard) {
        preparePicker(target);
        showTip(target, true);
      }
    }
    function onFocusOut(event) {
      const target = tipTarget(event.target);
      if (target) hideTip(target);
    }
    /* A tip must leave with the pointer. A disabled control never reports
       pointer-out, and a tab switch can hide the owner outright, so the
       pointer's position and the owner's visibility are checked directly. */
    let moveFrame = 0;
    let pointerLocation = null;
    function onPointerMove(event) {
      pointerLocation = { x: event.clientX, y: event.clientY };
      // A drag is not a hover: a token or a stroke carried under a held button
      // earns no tip until the button is let go (the studio canvases).
      if (pressedAt && !event.buttons
          && Math.hypot(event.clientX - pressedAt.x, event.clientY - pressedAt.y) > 3) {
        pressedAt = null;
        const target = tipTarget(event.target);
        if (target && target !== tipOwner) showTip(target, target.classList.contains('hint-mark'));
      }
      if (!(tipOwner || pendingTipOwner) || moveFrame) return;
      moveFrame = win.requestAnimationFrame(() => {
        moveFrame = 0;
        const owner = tipOwner || pendingTipOwner;
        if (!owner) return;
        // Several moves can arrive in one frame while a popover reflows.
        // The old owner's coordinates must not cancel the next pending tip.
        const under = doc.elementFromPoint(pointerLocation.x, pointerLocation.y);
        if (!owner.isConnected || !owner.getClientRects().length
            || !(under && (owner.contains(under) || tipTarget(under) === owner))) hideTip();
      });
    }
    function onPointerDown(event) {
      preparePicker(event.target?.closest?.('select'));
      pressedAt = Number.isFinite(event?.clientX) ? { x: event.clientX, y: event.clientY } : null;
      hideTip();
    }
    function ownerStillVisible() {
      if (!tipOwner) return;
      if (!tipOwner.isConnected || !tipOwner.getClientRects().length) hideTip();
      /* The pointer can be resting on a control at the moment it becomes
         unavailable -- a run starts, a selection empties. The tip that is
         already on screen has to leave for the reason arriving behind it. */
      else if (yieldsToReason(tipOwner)) hideTip();
      /* And when the work ends its reason is withdrawn under the pointer:
         with no words left, an empty box is not a tip. */
      else if (!tipTextFor(tipOwner) && !tipNameFor(tipOwner)) hideTip();
    }

    function onKey(event) {
      if (event.key === 'Escape') { hideTip(); return; }
      if (event.key === 'Tab' || event.key.startsWith('Arrow')) lastNavKeyAt = Date.now();
    }
    /* A scroll carries the owner away from its tip, so the tip leaves --
       except for the focused control's. Keyboard focus in a scrolled pane
       scrolls the control into view just after its tip appears, and that
       scroll took the tip away as it arrived; it follows its control while
       the control is on screen. */
    function onScroll() {
      const owner = tipOwner || pendingTipOwner;
      const box = owner && owner === doc.activeElement && owner.isConnected ? owner.getBoundingClientRect() : null;
      if (box && box.height && box.bottom > 0 && box.top < win.innerHeight) {
        if (tipOwner) place(owner);
        return;
      }
      hideTip();
    }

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
    function convertTitle(node) {
      if (node.namespaceURI && node.namespaceURI !== 'http://www.w3.org/1999/xhtml') return;
      if (node.matches('option, iframe, img, abbr, [data-keep-title]')) return;
      const title = node.getAttribute('title');
      const tipNow = node.getAttribute('data-tip');
      const ours = tipNow === null || tipNow === node.hintTipFromTitle;
      if (!title) {
        if (ours) {
          clearTip(node);
          node.hintTipFromTitle = undefined;
        }
        if (node.hintLabelFromTitle && node.getAttribute('aria-label') === node.hintLabelFromTitle) {
          node.removeAttribute('aria-label');
          node.hintLabelFromTitle = undefined;
        }
        node.hintAccessibleTitle = undefined;
        if (node.hintDescriptionFromTitle && node.getAttribute('aria-description') === node.hintDescriptionFromTitle) {
          node.removeAttribute('aria-description');
          node.hintDescriptionFromTitle = undefined;
        }
        node.removeAttribute('title');
        return;
      }
      if (ours) {
        setTip(node, title);
        node.hintTipFromTitle = title;
      }
      syncTitleAccessibility(node, title);
      node.removeAttribute('title');
    }

    function syncTitleAccessibility(node, title) {
      // A paragraph awaiting its text (such as the shortlist seed) is
      // still a paragraph. Its tooltip must never become an aria-label.
      if (node.matches('p:not([role])')) return;
      // An icon-only control named itself by its title. Keep that name
      // where assistive technology reads it, up to the first colon, and
      // keep the rest as its description rather than dropping it: the
      // sentence after the colon is usually the one that says what the
      // control will do.
      const spoken = said(node, node.getAttribute('data-i18n-title') || title);
      const name = spoken.split(':')[0].trim() || spoken;
      const rest = spoken.slice(spoken.indexOf(':') + 1).trim();
      const labelNow = node.getAttribute('aria-label');
      // `labels` is read last: for a form control it walks the whole
      // document, and most titled controls have words of their own.
      if (!node.hasAttribute('aria-labelledby')
          && !node.dataset.disabledReason && !(node.textContent || '').trim()
          && (labelNow === null || labelNow === node.hintLabelFromTitle || (node.hintAccessibleTitle && labelNow === name))
          && !node.labels?.length) {
        node.setAttribute('aria-label', name);
        node.hintLabelFromTitle = name;
        node.hintAccessibleTitle = title;
        const describedNow = node.getAttribute('aria-description');
        const describedByUs = describedNow === null
          || describedNow === node.hintDescriptionFromTitle
          || (node.hintDescriptionFromTitle !== undefined && describedNow === rest);
        if (describedByUs && !node.hasAttribute('aria-describedby')) {
          if (name !== spoken && rest) {
            node.setAttribute('aria-description', rest);
            node.hintDescriptionFromTitle = rest;
          } else if (describedNow !== null) {
            node.removeAttribute('aria-description');
            node.hintDescriptionFromTitle = undefined;
          }
        }
      }
    }

    function foldNote(note) {
      if (note.hintMark || note.hintControl) return;
      const anchor = findAnchor(note);
      if (!anchor) return;
      const control = anchor.closest('summary') || anchor;
      if (control.matches(CONTROL_ANCHOR_SELECTOR)) {
        note.hintControl = control;
        if (!control.hintNotes?.length) control.hintBeforeFold = control.getAttribute('data-tip');
        control.hintNotes = [...(control.hintNotes || []).filter(source => source.isConnected), note];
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
        mark.setAttribute('aria-label', t('Explain'));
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

    /* A control's tip reads every note folded on to it, in order. Each
       note wrote its own words before, so a summary holding four notes
       flipped its tip four times a scan, and each flip is an attribute
       write: some sixteen a second at rest while the map was zoomed in. */
    function syncControl(note) {
      const control = note.hintControl;
      if (!control) return;
      control.hintNotes = (control.hintNotes || [note])
        .filter(source => source.isConnected && source.hintControl === control);
      const text = control.hintNotes.map(noteText).filter(Boolean).join(' ');
      if (text) setTip(control, text);
      else if (control.getAttribute('data-tip') === control.hintTipFromNote) clearTip(control);
      control.hintTipFromNote = text;
    }

    function syncMark(note) {
      if (note.hintControl) { syncControl(note); return; }
      const mark = note.hintMark;
      if (!mark) return;
      mark.hintSources = (mark.hintSources || []).filter(source => source.isConnected);
      // Written only when it changes: `hidden` is one of the attributes this
      // module observes, so rewriting it on every scan scheduled the next
      // scan, and the whole page was rescanned eight times a second forever.
      const hidden = !mark.hintSources.some(source => noteText(source));
      if (mark.hidden !== hidden) mark.hidden = hidden;
    }

    function unfoldNote(note) {
      if (note.hintControl) {
        const control = note.hintControl;
        note.hintControl = null;
        note.classList.remove('hint-collapsed');
        const rest = (control.hintNotes || []).filter(source => source !== note && source.hintControl === control);
        control.hintNotes = rest;
        if (rest.length) syncControl(rest[0]);
        else {
          if (control.getAttribute('data-tip') === control.hintTipFromNote) {
            if (control.hintBeforeFold) setTip(control, control.hintBeforeFold);
            else clearTip(control);
          }
          delete control.hintBeforeFold;
          delete control.hintTipFromNote;
        }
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

    // A note depends on its own text and on siblings (caption, control,
    // sole content). Index those dependencies as we discover notes. A tile
    // or coordinate changing need never search the map, much less the page.
    const notesByParent = new WeakMap();
    function updateNote(note) {
      const parent = note.parentElement;
      if (!parent || !note.matches(HINT_SELECTOR)) {
        notesByParent.get(parent)?.delete(note);
        unfoldNote(note);
        return;
      }
      if (!notesByParent.has(parent)) notesByParent.set(parent, new Set());
      notesByParent.get(parent).add(note);
      if (note.hintControl?.isConnected === false || note.hintMark?.isConnected === false) {
        unfoldNote(note);
      }
      if (isHintSource(note) && shouldFold(note)) foldNote(note);
      else unfoldNote(note);
      if (note.hintControl) syncControl(note);
      if (note.hintMark) syncMark(note);
    }

    function scan(scope) {
      const target = scope?.nodeType === 1 ? scope : doc.body;
      if (!target) return;
      if (target.hasAttribute('title')) convertTitle(target);
      if (target.matches(HINT_SELECTOR)) updateNote(target);
      if (!target.childElementCount) return;
      target.querySelectorAll('[title]').forEach(convertTitle);
      target.querySelectorAll(HINT_SELECTOR).forEach(updateNote);
    }

    function onMutations(records) {
      const roots = new Set();
      const changed = new Set();
      const notes = new Set();
      for (const record of records) {
        const target = record.target.nodeType === 1 ? record.target : record.target.parentElement;
        if (!target) continue;
        if (record.attributeName === 'title') {
          if (target.isConnected && target.hasAttribute('title')) convertTitle(target);
          continue;
        }
        if (record.type === 'childList') {
          for (const child of record.removedNodes) {
            if (notesByParent.get(target)?.delete(child)) unfoldNote(child);
          }
          for (const child of record.addedNodes) {
            if (child.nodeType === 1 && child.isConnected) roots.add(child);
          }
        }
        if (!target.isConnected || changed.has(target)) continue;
        if (record.attributeName === 'class' && target.matches(HINT_SELECTOR)) notes.add(target);
        for (let node = target; node && !changed.has(node); node = node.parentElement) {
          changed.add(node);
          notesByParent.get(node)?.forEach(note => notes.add(note));
        }
      }
      // A fragment may have grown again in the same observer delivery.
      for (const root of roots) {
        let parent = root.parentElement;
        while (parent && !roots.has(parent)) parent = parent.parentElement;
        if (!parent) scan(root);
      }
      for (const note of notes) if (note.isConnected) updateNote(note);
      if (tipOwner && (!tipOwner.isConnected || yieldsToReason(tipOwner))) hideTip();
      if (tipOwner && !scanTimer) {
        scanTimer = win.setTimeout(() => {
          scanTimer = 0;
          ownerStillVisible();
        }, 120);
      }
    }

    /* Marks made before the reader's language loaded still say Explain in
       English; they are relabelled whenever the language arrives or changes. */
    function onLanguage() {
      doc.querySelectorAll('[aria-label]').forEach(node => {
        if (node.hintAccessibleTitle) syncTitleAccessibility(node, node.hintAccessibleTitle);
      });
      doc.querySelectorAll('.hint-mark').forEach(mark => mark.setAttribute('aria-label', t('Explain')));
      // A tip on screen was said when it opened: say it again in the new language.
      if (tipOwner && tip?.classList.contains('is-visible')) {
        if (!tipTextFor(tipOwner) && !tipNameFor(tipOwner)) hideTip(tipOwner);
        else fillTip(tipOwner, tipTextFor(tipOwner));
      }
    }

    function init() {
      if (active || !doc.body) return;
      active = true;
      scan();
      /* Changing the preference must move the page, not the next launch. */
      win.addEventListener?.(PREFERENCES_EVENT, onPreferences);
      win.addEventListener?.('atlas:interface-language-changed', onLanguage);
      doc.addEventListener('pointerover', onPointerOver, true);
      doc.addEventListener('pointerout', onPointerOut, true);
      doc.addEventListener('pointermove', onPointerMove, true);
      doc.addEventListener('pointerdown', onPointerDown, true);
      doc.addEventListener('focusin', onFocusIn, true);
      doc.addEventListener('focusout', onFocusOut, true);
      doc.addEventListener('keydown', onKey, true);
      win.addEventListener('scroll', onScroll, true);
      if (typeof win.MutationObserver === 'function') {
        observer = new win.MutationObserver(onMutations);
        observer.observe(doc.body, {
          childList: true,
          subtree: true,
          characterData: true,
          attributes: true,
          attributeFilter: ['title', 'class', 'hidden', 'open', 'data-disabled-reason'],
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
      win.removeEventListener?.('atlas:interface-language-changed', onLanguage);
      if (observer) observer.disconnect();
      observer = null;
      win.clearTimeout(scanTimer);
      scanTimer = 0;
      hideTip();
      if (tip) tip.remove();
      tip = null;
    }

    function explanationFor(node) {
      const owner = tipTarget(node);
      return owner && !yieldsToReason(owner) ? tipTextFor(owner) : '';
    }

    return Object.freeze({ init, dispose, refresh: scan, hide: hideTip, explanationFor });
  }

  const api = {
    HINT_SELECTOR,
    KEEP_SELECTOR,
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
