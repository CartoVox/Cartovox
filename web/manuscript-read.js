/* Manuscript read view: the whole book as pages, and printing it.

   Read flows every chapter through the book style with running headers
   previewed in place; the browser handles page breaks, running headers and
   page numbers when the author prints. Read, chapter changes and print all
   wait for pending writes so a page never shows text the disk lacks. */
(function attachAtlasManuscriptRead(root, factory) {
  const text = typeof module === 'object' && module.exports ? require('./manuscript-text.js') : root.AtlasManuscriptText;
  const design = typeof module === 'object' && module.exports ? require('./manuscript-design.js') : root.AtlasManuscriptDesign;
  const suggest = typeof module === 'object' && module.exports ? require('./manuscript-suggest.js') : root.AtlasManuscriptSuggest;
  const api = factory(text, design, suggest);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptRead = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptReadModule(Text, Design, Suggest) {
  'use strict';

  // prose-analysis.js loads with the Write workspace, after this module.
  const prose = () => globalThis.AtlasProseAnalysis
    || (typeof module === 'object' && module.exports ? require('./prose-analysis.js') : null);

  const { wordCount, formatWords, figureSrc, figureEmbeds, styleToCss, printStyles,
          chapterHeading, withoutTitleHeading, runningText, frontPageNames, PAGE_SIZES, SCENE_BREAK_MARKS, MATTER_PAGES,
          bookLanguage, bookParts, partLine, matterText: matterPageText } = Text;

  // The reader's language where a catalogue is loaded (web/interface-language.js):
  // the Read view's own words, and the headings of the pages it adds.
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function create(ctx) {
    const { view, editor, ids, hub, deps, el, listen } = ctx;
    const { document, announceInteraction, renderMarkdown, printPage, window, storage } = deps;

    const api = (...args) => hub.api(...args);
    const manuscriptUrl = (...args) => hub.manuscriptUrl(...args);
    const currentBook = (...args) => hub.currentBook(...args);
    const currentStyle = (...args) => hub.currentStyle(...args);
    const flush = (...args) => hub.flush(...args);

    let readSequence = 0;
    // The book's own words (Contents, chapter labels, the back pages'
    // headings) in the book's language, loaded when the book is read.
    let bookSay;
    let printRoot = null;
    let printing = false;

    async function setReading(flag) {
      if (flag && !await flush()) return false;
      if (flag && view.insightsOpen) { view.insightsOpen = false; hub.renderInsightsState?.(); }
      if (flag && view.outlineOpen) { view.outlineOpen = false; hub.renderOutlineState?.(); }
      if (flag && view.diffOpen) { view.diffOpen = false; hub.renderDiffState?.(); }
      view.reading = Boolean(flag);
      if (!view.reading) { readSequence += 1; stopAloud(); }
      renderReadState();
      // The voices that speak this book's language come first.
      if (view.reading) renderVoices();
      if (view.reading) {
        const ready = await buildReadView();
        if (ready && el(ids.readPages)) el(ids.readPages).scrollTop = 0;
        return ready;
      }
      return true;
    }

    function renderReadState() {
      const body = el(ids.body);
      const read = el(ids.read);
      const toggle = el(ids.readToggle);
      const format = el(ids.format);
      const surface = editor.surface;
      if (body) body.classList?.toggle?.('hidden', view.reading || Boolean(view.insightsOpen) || Boolean(view.outlineOpen) || Boolean(view.diffOpen));
      el(ids.main)?.classList?.toggle?.('ms-reading', view.reading);
      el('manuscript-layout')?.classList?.toggle?.('ms-reading', view.reading);
      if (read) read.classList?.toggle?.('hidden', !view.reading);
      if (format && surface) format.classList?.toggle?.('hidden', view.reading || Boolean(view.insightsOpen) || Boolean(view.outlineOpen) || Boolean(view.diffOpen) || surface.kind !== 'prosemirror');
      if (toggle) {
        toggle.setAttribute?.('aria-pressed', view.reading ? 'true' : 'false');
        toggle.classList?.toggle?.('active', view.reading);
        toggle.textContent = view.reading ? t('Write') : t('Read');
      }
    }

    async function chapterTexts(book, worldId) {
      const texts = [];
      for (const row of book.chapters) {
        if (view.worldId === worldId && view.bookId === book.id && view.chapter?.chapter === row.file) {
          texts.push(view.text);
          continue;
        }
        const result = await api(manuscriptUrl(worldId, '/chapter', { book: book.id, chapter: row.file }));
        if (!result.ok) throw new Error(result.body?.error || t('“{title}” could not be loaded.', { title: row.title }));
        texts.push(result.body.markdown || '');
      }
      return texts;
    }

    function blockElements(container, markdown, figures) {
      const blocks = [];
      const children = Array.from(container.childNodes || []);
      let layout = null;
      for (const node of children) {
        if (node.nodeType === 3) {
          if (!String(node.textContent || '').trim()) continue;
          const wrapper = document.createElement('p');
          wrapper.textContent = node.textContent;
          blocks.push(wrapper);
          continue;
        }
        const raw = String(node.textContent || '').trim();
        const hint = /^%%ATLASLAY:(left|center|right|justify|inherit):([0-4]):([a-z]*)%%$/.exec(raw);
        if (hint) { layout = { align: hint[1], indent: Number(hint[2]), style: hint[3] }; continue; }
        if (raw === '%%ATLASPAGEBREAK%%') {
          const divider = document.createElement('div'); divider.className = 'manuscript-page-break';
          divider.textContent = t('Page break'); blocks.push(divider); continue;
        }
        if (raw === '%%ATLASSCENE%%') {
          // A marker at the very top starts the chapter; no ornament above it.
          if (!blocks.length) continue;
          const ornament = document.createElement('div'); ornament.className = 'manuscript-scene-ornament';
          const mark = SCENE_BREAK_MARKS[currentStyle().scene_break] ?? SCENE_BREAK_MARKS.stars;
          ornament.textContent = mark || '\u00a0';
          if (!mark) ornament.classList.add('ms-scene-space');
          blocks.push(ornament); continue;
        }
        if (layout && node.style) {
          node.style.textAlign = layout.align; node.style.marginLeft = `${layout.indent * 2}em`;
          if (layout.style && layout.style !== 'plain') node.classList?.add?.(`ms-style-${layout.style}`);
          layout = null;
        }
        const match = /^%%ATLASFIG(\d+)%%$/.exec(String(node.textContent || '').trim());
        if (match && figures[Number(match[1])]) {
          const figure = figures[Number(match[1])];
          const element = document.createElement('figure');
          element.className = 'manuscript-page-figure';
          element.style.width = figure.width + '%';
          element.dataset.align = figure.align;
          const image = document.createElement('img');
          image.src = figureSrc(view.worldId, figure.path);
          image.alt = figure.caption || figure.path;
          image.loading = 'eager';
          element.appendChild(image);
          if (figure.caption) {
            const caption = document.createElement('figcaption');
            caption.textContent = figure.caption;
            element.appendChild(caption);
          }
          blocks.push(element);
          continue;
        }
        blocks.push(node);
      }
      // The chapter's first plain paragraph carries the book's opening: a
      // drop cap, small capitals, or both (the article's data-opening).
      const opening = blocks.find(node => node.tagName === 'P'
        && !Array.from(node.classList || []).some(name => name.startsWith('ms-style-')));
      opening?.classList?.add?.('ms-opening');
      return blocks;
    }

    /* Speech in each paragraph wrapped as span.ms-said (prose-analysis.js
       dialogueSpans finds it, a quote left open carrying to the next
       paragraph), and each paragraph marked for whether it has any: the
       Read view's Dialogue only and Narration only lenses fade the rest. */
    function markDialogue(body, markdown) {
      const Prose = prose();
      if (!Prose?.dialogueSpans || typeof document.createTreeWalker !== 'function') return;
      const style = Prose.detectDialogueStyle(markdown);
      let carry = false;
      for (const paragraph of body.querySelectorAll('p')) {
        const { spans, carry: next } = Prose.dialogueSpans(paragraph.textContent || '', carry, style);
        carry = next;
        paragraph.classList.add(spans.length ? 'ms-has-said' : 'ms-no-said');
        if (spans.length) wrapSpans(paragraph, spans);
      }
    }

    function wrapSpans(paragraph, spans) {
      const walker = document.createTreeWalker(paragraph, 4);
      const nodes = [];
      for (let node = walker.nextNode(), at = 0; node; node = walker.nextNode()) {
        nodes.push({ node, from: at, to: at + node.data.length });
        at += node.data.length;
      }
      for (const { node, from, to } of nodes) {
        const cuts = spans.filter(span => span.from < to && span.to > from);
        if (!cuts.length) continue;
        const pieces = document.createDocumentFragment();
        let at = from;
        for (const span of cuts) {
          const start = Math.max(span.from, from);
          const end = Math.min(span.to, to);
          if (start > at) pieces.appendChild(document.createTextNode(node.data.slice(at - from, start - from)));
          const said = document.createElement('span');
          said.className = 'ms-said';
          said.textContent = node.data.slice(start - from, end - from);
          pieces.appendChild(said);
          at = end;
        }
        if (at < to) pieces.appendChild(document.createTextNode(node.data.slice(at - from)));
        node.parentNode.replaceChild(pieces, node);
      }
    }

    function setReadLens(lens) {
      view.readLens = ['dialogue', 'narration'].includes(lens) ? lens : '';
      const pagesHost = el(ids.readPages);
      if (pagesHost?.dataset) {
        if (view.readLens) pagesHost.dataset.lens = view.readLens;
        else delete pagesHost.dataset.lens;
      }
      const select = el(ids.readLens);
      if (select && select.value !== view.readLens) select.value = view.readLens;
      return view.readLens;
    }

    /* Pending suggestions (manuscript-suggest.js) read as accepted, or,
       with Show suggestions, marked as they are in the editor: the marks
       travel through the Markdown renderer as private characters and are
       wrapped once it has drawn the page. */
    const INS_OPEN = '\uE000', INS_CLOSE = '\uE001', DEL_OPEN = '\uE002', DEL_CLOSE = '\uE003';
    function suggestionText(markdown) {
      if (!Suggest || !String(markdown).includes('<!-- atlas:')) return markdown;
      if (!view.readSuggestions) return Suggest.accepted(markdown);
      return String(markdown)
        .replace(/<!-- atlas:ins id=[A-Za-z0-9_-]+[^>\n]* -->/g, INS_OPEN).replace(/<!-- \/atlas:ins -->/g, INS_CLOSE)
        .replace(/<!-- atlas:del id=[A-Za-z0-9_-]+[^>\n]* -->/g, DEL_OPEN).replace(/<!-- \/atlas:del -->/g, DEL_CLOSE);
    }
    function wrapSuggestions(container) {
      if (typeof document.createTreeWalker !== 'function' || !/[\uE000-\uE003]/.test(container.textContent || '')) return;
      const walker = document.createTreeWalker(container, 4);
      const nodes = [];
      for (let node = walker.nextNode(); node; node = walker.nextNode()) nodes.push(node);
      let mark = '';
      for (const node of nodes) {
        if (!/[\uE000-\uE003]/.test(node.data) && !mark) continue;
        const pieces = document.createDocumentFragment();
        for (const part of node.data.split(/([\uE000-\uE003])/)) {
          if (part === INS_OPEN) mark = 'ins';
          else if (part === DEL_OPEN) mark = 'del';
          else if (part === INS_CLOSE || part === DEL_CLOSE) mark = '';
          else if (part && mark) {
            const wrapper = document.createElement(mark);
            wrapper.className = `ms-suggest ms-suggest-${mark}`;
            wrapper.textContent = part;
            pieces.appendChild(wrapper);
          } else if (part) pieces.appendChild(document.createTextNode(part));
        }
        node.parentNode.replaceChild(pieces, node);
      }
    }

    function renderChapterBody(markdown) {
      const { text: embedded, figures } = figureEmbeds(suggestionText(markdown));
      const text = embedded.replace(/<!-- \/?atlas:note(?: id=[A-Za-z0-9_-]+)? -->/g, '')
        .replace(/^<!-- atlas:layout align=(left|center|right|justify|inherit) indent=([0-4])(?: style=([a-z]+))? -->$/gm,
        (_, align, indent, style) => `\n\n%%ATLASLAY:${align}:${indent}:${style || ''}%%\n\n`)
        .replace(/^<!-- atlas:pagebreak -->$/gm, '\n\n%%ATLASPAGEBREAK%%\n\n')
        .replace(/^[ \t]*<!-- atlas:scene id=[A-Za-z0-9_-]+ -->[ \t]*$/gm, '\n\n%%ATLASSCENE%%\n\n');
      const container = document.createElement('div');
      if (typeof renderMarkdown === 'function') {
        try { renderMarkdown(container, text); } catch (error) { container.textContent = text; }
      } else {
        for (const paragraph of text.split(/\n\s*\n/)) {
          if (!paragraph.trim()) continue;
          const p = document.createElement('p');
          p.textContent = paragraph;
          container.appendChild(p);
        }
      }
      wrapSuggestions(container);
      const body = document.createElement('div');
      body.className = 'manuscript-page-body';
      const blocks = blockElements(container, text, figures);
      if (currentStyle().page_layout === 'rulebook') {
        let section = document.createElement('div');
        section.className = 'ms-rulebook-columns';
        body.appendChild(section);
        for (const node of blocks) {
          if (node.classList?.contains('manuscript-page-break')) {
            body.appendChild(node);
            section = document.createElement('div');
            section.className = 'ms-rulebook-columns';
            body.appendChild(section);
          } else section.appendChild(node);
        }
      } else for (const node of blocks) body.appendChild(node);
      return body;
    }

    /* A front or back matter page: its heading (none for the copyright and
       dedication pages) and its paragraphs with their line breaks kept. */
    function matterPage(key, heading, text, say, values = {}) {
      const article = document.createElement('article');
      article.className = `manuscript-page manuscript-matter manuscript-matter-${key.replace('_', '-')}`;
      article.style.page = 'atlas-ms-matter';
      if (heading) {
        const title = document.createElement('h2');
        title.className = 'manuscript-page-chapter';
        // An English book has no translator: its heading is filled in here.
        title.textContent = say ? say(heading, values)
          : heading.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
        article.appendChild(title);
      }
      for (const block of String(text).split(/\n\s*\n/)) {
        if (!block.trim()) continue;
        const paragraph = document.createElement('p');
        // A line in bold (a name on the Dramatis personae page) stays bold.
        block.split('\n').forEach((line, index) => {
          if (index) paragraph.appendChild(document.createElement('br'));
          const bold = /^\*\*(.+)\*\*$/.exec(line.trim());
          const part = bold ? document.createElement('strong') : document.createTextNode(line);
          if (bold) part.textContent = bold[1];
          paragraph.appendChild(part);
        });
        article.appendChild(paragraph);
      }
      return article;
    }

    function contentsPage(book, style, say) {
      const article = document.createElement('article');
      article.className = 'manuscript-page manuscript-matter manuscript-matter-contents';
      article.style.page = 'atlas-ms-matter';
      const title = document.createElement('h2');
      title.className = 'manuscript-page-chapter';
      title.textContent = say ? say('Contents') : 'Contents';
      const list = document.createElement('ol');
      const parts = bookParts(book.chapters, say);
      book.chapters.forEach((row, index) => {
        if (parts[index]) {
          const part = document.createElement('li');
          part.className = 'ms-contents-part';
          part.textContent = partLine(parts[index]);
          list.appendChild(part);
        }
        const item = document.createElement('li');
        const link = document.createElement('button');
        link.type = 'button';
        link.className = 'ms-contents-link';
        link.dataset.readJump = row.file;
        link.textContent = chapterHeading(row, index, style, say, book.chapters);
        item.appendChild(link);
        list.appendChild(item);
      });
      article.append(title, list);
      return article;
    }

    /* A Part's title page: its label and title alone, before the chapter
       that opens it, as every export prints it. */
    /* A chapter's or a Part's heading picture (world/manuscript/storage.py
       clean_heading_image): a world figure, or a picture on the shelf. */
    function headingArtSrc(value) {
      const text = String(value || '').trim();
      if (!text) return null;
      if (text.startsWith('research/')) {
        const row = (currentBook()?.research || []).find(item => `research/${item.file}` === text && item.kind === 'image');
        return row ? `/api/worlds/${encodeURIComponent(view.worldId)}/file/${row.path.split('/').map(encodeURIComponent).join('/')}` : null;
      }
      return figureSrc(view.worldId, text);
    }

    function headingArt(value) {
      const src = headingArtSrc(value);
      if (!src) return null;
      const figure = document.createElement('figure');
      figure.className = 'manuscript-heading-art';
      const image = document.createElement('img');
      image.src = src;
      image.alt = '';
      image.loading = 'eager';
      figure.appendChild(image);
      return figure;
    }

    function partPage(part, image = '') {
      const article = document.createElement('article');
      article.className = 'manuscript-page manuscript-part-page';
      article.style.page = 'atlas-ms-part';
      const art = headingArt(image);
      if (art) article.appendChild(art);
      const label = document.createElement('h2');
      label.className = 'manuscript-part-label';
      label.textContent = part.label;
      article.appendChild(label);
      if (part.title) {
        const title = document.createElement('p');
        title.className = 'manuscript-part-title';
        title.textContent = part.title;
        article.appendChild(title);
      }
      return article;
    }

    /* The header preview of a chapter page. A paperback's heads differ on
       facing pages, so both are shown: the left-hand page's (the author)
       and the right-hand page's. */
    function runningLine(where, running, style) {
      const line = document.createElement('div');
      line.className = `ms-running-preview ms-running-${where}`;
      line.style.textAlign = style[where + '_align'];
      const shown = value => String(value || '').replaceAll('{page}', t('Page number'));
      if (where !== 'header' || !running.verso) {
        line.textContent = shown(running[where]);
        return line;
      }
      line.classList.add('ms-running-facing');
      for (const [side, value, name] of [['verso', running.verso, 'Left-hand pages'], ['recto', running.header, 'Right-hand pages']]) {
        const half = document.createElement('span');
        half.className = `ms-running-${side}`;
        half.title = t(name);
        half.textContent = shown(value);
        line.appendChild(half);
      }
      return line;
    }

    function matterText(style, where, say) {
      return MATTER_PAGES.filter(([key, , place]) => place === where && matterPageText(style, key, say));
    }

    /* The Glossary page's text, from the world pages the chapters link
       (world/manuscript/glossary.py), when the book prints one. */
    async function bookGlossary(book, worldId, style) {
      if (!style.glossary) return '';
      const result = await api(manuscriptUrl(worldId, '/glossary', { book: book.id, lang: bookLanguage(style, globalThis.__atlasInterfaceLanguage?.language?.()) }));
      return result.ok ? String(result.body?.text || '') : '';
    }

    /* The translator for the book's language; English needs none. */
    async function bookTranslator(style) {
      const live = globalThis.__atlasInterfaceLanguage;
      const code = bookLanguage(style, live?.language?.());
      if (code === 'en' || typeof live?.translator !== 'function') return undefined;
      return live.translator(code);
    }

    /* Read aloud, for proofing: the system's own voice reads the book from
       the first paragraph on screen, one paragraph at a time, the one it
       reads marked and kept in view, so the ear catches the dropped word
       and the doubled "the" the eye skims over. A click on a paragraph
       while it reads starts it there. The voice speaks the book's own
       language; nothing leaves the computer. */
    let aloud = null;
    const speech = () => (window?.speechSynthesis && window?.SpeechSynthesisUtterance ? window.speechSynthesis : null);
    /* The voice and the speed it reads at, chosen in the Read bar and kept
       for the next time: a voice by its system name, '' for the one that
       speaks the book's language; a speed from RATES. */
    const ALOUD_KEY = 'cartovox.manuscriptReadAloud.v1';
    const RATES = [0.75, 1, 1.25, 1.5, 2];
    function aloudChoice() {
      try {
        const saved = JSON.parse(storage?.getItem?.(ALOUD_KEY) || '{}');
        return { voice: typeof saved.voice === 'string' ? saved.voice : '',
                 rate: RATES.includes(saved.rate) ? saved.rate : 1 };
      } catch (error) {
        return { voice: '', rate: 1 };
      }
    }
    function keepAloudChoice(choice) {
      try { storage?.setItem?.(ALOUD_KEY, JSON.stringify(choice)); } catch (error) { /* ignore */ }
    }
    const voices = () => Array.from(speech()?.getVoices?.() || []);
    /* The system's voices, those that speak the book's language first. */
    function renderVoices() {
      const select = el(ids.readVoice);
      if (!select || typeof select.replaceChildren !== 'function' || typeof document.createElement !== 'function') return;
      const lang = String(bookLanguage(currentStyle(), globalThis.__atlasInterfaceLanguage?.language?.()) || '').split('-')[0].toLowerCase();
      const speaks = voice => String(voice.lang || '').toLowerCase().startsWith(lang);
      const rows = voices().sort((a, b) => Number(speaks(b)) - Number(speaks(a)) || String(a.name).localeCompare(String(b.name)));
      const chosen = aloudChoice().voice;
      const first = document.createElement('option');
      first.value = '';
      first.textContent = t('Book language');
      const options = [first, ...rows.map(voice => {
        const option = document.createElement('option');
        option.value = voice.voiceURI || voice.name;
        option.textContent = voice.lang ? `${voice.name} (${voice.lang})` : voice.name;
        return option;
      })];
      select.replaceChildren(...options);
      select.value = options.some(option => option.value === chosen) ? chosen : '';
      const rate = el(ids.readRate);
      if (rate) rate.value = String(aloudChoice().rate);
    }
    function chooseAloud(change) {
      keepAloudChoice({ ...aloudChoice(), ...change });
      // Reading now: carry on from the paragraph it is on, in the new voice.
      if (aloud?.block) startAloud(aloud.block);
    }
    const SPOKEN = '.manuscript-read-chapter .manuscript-page-chapter, .manuscript-read-chapter .manuscript-page-body :is(p, li, h1, h2, h3, h4, h5, h6)';

    function spokenBlocks() {
      const pagesHost = el(ids.readPages);
      // A loose list item holds its own paragraphs: those are read, not it.
      // What the Show lens folds away is not read either.
      return Array.from(pagesHost?.querySelectorAll?.(SPOKEN) || [])
        .filter(node => (node.tagName !== 'LI' || !node.querySelector('p')) && node.getClientRects().length);
    }

    /* A paragraph's words as they would read accepted: struck text is not
       read, even while Read shows it. */
    function spokenText(block) {
      if (!block.querySelector?.('del.ms-suggest-del')) return String(block.textContent || '');
      const copy = block.cloneNode(true);
      for (const struck of copy.querySelectorAll('del.ms-suggest-del')) struck.remove();
      return String(copy.textContent || '');
    }

    function renderAloud() {
      const button = el(ids.readAloud);
      if (!button) return;
      button.setAttribute?.('aria-pressed', aloud ? 'true' : 'false');
      const label = aloud ? 'Stop reading' : 'Read aloud';
      if (button.dataset) button.dataset.i18n = label;
      button.textContent = t(label);
    }

    function stopAloud() {
      const run = aloud;
      aloud = null;
      run?.block?.classList?.remove('ms-speaking');
      if (run) speech()?.cancel();
      renderAloud();
    }

    function sayBlock(run) {
      if (aloud !== run) return;
      run.block?.classList?.remove('ms-speaking');
      let words = '';
      while (run.index < run.blocks.length && !words) {
        words = spokenText(run.blocks[run.index]).replace(/\s+/g, ' ').trim();
        if (!words) run.index += 1;
      }
      if (!words) { stopAloud(); return; }
      run.block = run.blocks[run.index];
      run.block.classList.add('ms-speaking');
      run.block.scrollIntoView?.({ block: 'center', behavior: 'smooth' });
      const utterance = new window.SpeechSynthesisUtterance(words);
      utterance.lang = run.lang;
      utterance.rate = run.rate;
      if (run.voice) { utterance.voice = run.voice; utterance.lang = run.voice.lang || run.lang; }
      utterance.onend = () => {
        if (aloud !== run) return;
        run.index += 1;
        sayBlock(run);
      };
      // Stopped, or sent on to another paragraph: that is not a failure.
      utterance.onerror = event => {
        if (aloud !== run || ['interrupted', 'canceled'].includes(event?.error)) return;
        stopAloud();
        announceInteraction('failed', 'The book could not be read aloud', String(event?.error || ''));
      };
      speech().speak(utterance);
    }

    function startAloud(from) {
      const synth = speech();
      if (!synth) return false;
      const blocks = spokenBlocks();
      let index = from ? blocks.indexOf(from) : -1;
      if (index < 0) {
        // The first paragraph whose foot is below the top of the pages.
        const top = el(ids.readPages)?.getBoundingClientRect?.().top ?? 0;
        index = Math.max(0, blocks.findIndex(block => block.getBoundingClientRect().bottom > top + 4));
      }
      const previous = aloud;
      aloud = null;
      previous?.block?.classList?.remove('ms-speaking');
      synth.cancel();
      const choice = aloudChoice();
      aloud = { blocks, index, block: null, lang: bookLanguage(currentStyle(), globalThis.__atlasInterfaceLanguage?.language?.()),
                rate: choice.rate, voice: voices().find(voice => (voice.voiceURI || voice.name) === choice.voice) || null };
      renderAloud();
      sayBlock(aloud);
      return true;
    }

    async function buildReadView() {
      stopAloud();
      const book = currentBook();
      const worldId = view.worldId;
      const pagesHost = el(ids.readPages);
      const info = el(ids.readInfo);
      const printButton = el(ids.readPrint);
      if (!book || !pagesHost || typeof document.createElement !== 'function') return false;
      const sequence = ++readSequence;
      if (printButton) printButton.disabled = true;
      if (info) info.textContent = t('Loading the book…');
      const style = currentStyle();
      const size = PAGE_SIZES[style.page_size] || PAGE_SIZES.a4;
      const css = styleToCss(style);
      let texts;
      let say;
      let glossary;
      try {
        [texts, say, glossary] = await Promise.all([chapterTexts(book, worldId), bookTranslator(style), bookGlossary(book, worldId, style)]);
      } catch (error) {
        if (sequence !== readSequence) return false;
        pagesHost.replaceChildren();
        if (info) info.textContent = t('Book not ready · {error} Reopen Read to retry.', { error: error.message });
        return false;
      }
      if (sequence !== readSequence || view.worldId !== worldId || currentBook()?.id !== book.id) return false;
      pagesHost.replaceChildren();
      bookSay = say;
      setReadDevice(view.readDevice);
      setReadLens(view.readLens);
      pagesHost.style.setProperty('--ms-page-width', `${size.width}px`);
      pagesHost.style.setProperty('--ms-page-height', `${size.height}px`);
      pagesHost.style.setProperty('--ms-page-ratio', String(size.width / size.height));
      pagesHost.style.setProperty('--ms-page-margin', `${css.pageMargin}px`);
      // A printer's bleed: Read outlines it beyond each page and draws the
      // safe line inside, so a picture or a word near the edge can be judged.
      const bleed = Text.printBleed(style);
      if (bleed.bleed) {
        pagesHost.dataset.bleed = style.print_bleed;
        pagesHost.style.setProperty('--ms-bleed', `${bleed.bleed}px`);
        pagesHost.style.setProperty('--ms-safe', `${bleed.safe}px`);
      } else {
        delete pagesHost.dataset.bleed;
      }
      if (style.cover_enabled) {
        const titlePage = document.createElement('article');
        titlePage.className = 'manuscript-page manuscript-page-title';
        titlePage.style.page = 'atlas-ms-title';
        titlePage.style.aspectRatio = `${size.width} / ${size.height}`;
        titlePage.innerHTML = Design.coverHtml(worldId, book, style);
        pagesHost.appendChild(titlePage);
      }
      const front = [];
      for (const [key, heading] of matterText(style, 'front', say)) front.push(matterPage(key, heading, matterPageText(style, key, say), say));
      if (style.contents_page && book.chapters.length) front.push(contentsPage(book, style, say));
      const names = frontPageNames(book, style);
      front.forEach((page, index) => { page.style.page = names[index] || 'atlas-ms-matter'; pagesHost.appendChild(page); });
      const parts = bookParts(book.chapters, say);
      book.chapters.forEach((row, index) => {
        if (parts[index]) pagesHost.appendChild(partPage(parts[index], row.part_image));
        const article = document.createElement('article');
        article.className = 'manuscript-page manuscript-read-chapter';
        article.dataset.chapter = row.file;
        article.dataset.pageLayout = style.page_layout || 'prose';
        article.dataset.pageTheme = style.page_theme || 'paper';
        article.dataset.opening = style.opening || 'plain';
        article.style.page = `atlas-ms-${index}`;
        const heading = document.createElement('h2');
        heading.className = 'manuscript-page-chapter';
        heading.textContent = chapterHeading(row, index, style, say, book.chapters);
        const running = runningText(book, style, heading.textContent);
        for (const where of ['header', 'footer']) {
          if (running[where] || (where === 'header' && running.verso)) article.appendChild(runningLine(where, running, style));
        }
        const art = headingArt(row.heading_image);
        if (art) article.appendChild(art);
        article.appendChild(heading);
        const body = renderChapterBody(
          withoutTitleHeading(texts[index], [row.title, heading.textContent]));
        markDialogue(body, texts[index]);
        article.appendChild(body);
        article.appendChild(article.querySelector('.ms-running-footer') || document.createTextNode(''));
        pagesHost.appendChild(article);
      });
      // The cast as the book ends (manuscript-planning.js), then the back pages.
      const cast = style.dramatis_personae ? hub.dramatisText?.() : '';
      if (cast) pagesHost.appendChild(matterPage('dramatis', 'Dramatis personae', cast, say));
      if (glossary) pagesHost.appendChild(matterPage('glossary', 'Glossary', glossary, say));
      for (const [key, heading] of matterText(style, 'back', say)) {
        // The Also by page names the book's author when it has one.
        const author = key === 'also_by' ? String(style.author || '').trim() : '';
        pagesHost.appendChild(matterPage(key, author ? Text.ALSO_BY_HEADING : heading,
          matterPageText(style, key, say), say, { author }));
      }
      if (printButton) printButton.disabled = false;
      const reading = Suggest ? texts.map(Suggest.accepted) : texts;
      const pending = Suggest ? texts.reduce((sum, text) => sum + Suggest.count(text), 0) : 0;
      const toggle = el(ids.readSuggestions)?.closest?.('label');
      if (toggle) toggle.hidden = !pending;
      const chapters = book.chapters.length === 1 ? t('1 chapter') : t('{count} chapters', { count: book.chapters.length });
      if (info) info.textContent = `${chapters} · ${formatWords(reading.reduce((sum, text) => sum + wordCount(text), 0))} · ${t('Print: {size}', { size: size.label })}`;
      return true;
    }

    /* Read previews the printed pages, or the same book reflowed the way an
       e-reader or a phone shows its EPUB: one narrow column, no page
       furniture, the reader's own margins. Only the screen changes; Print
       and every export keep the book's page. */
    function setReadDevice(device) {
      view.readDevice = ['ereader', 'phone'].includes(device) ? device : 'print';
      const pagesHost = el(ids.readPages);
      if (pagesHost?.dataset) {
        if (view.readDevice === 'print') delete pagesHost.dataset.device;
        else pagesHost.dataset.device = view.readDevice;
      }
      const select = el(ids.readDevice);
      if (select && select.value !== view.readDevice) select.value = view.readDevice;
      return view.readDevice;
    }

    function scrollReadToChapter(file) {
      const pagesHost = el(ids.readPages);
      const chapter = Array.from(pagesHost?.querySelectorAll?.('[data-chapter]') || [])
        .find(row => row.dataset.chapter === file);
      chapter?.scrollIntoView?.({ block: 'start', behavior: 'smooth' });
    }

    function finishPrint() {
      document.body?.classList?.remove?.('manuscript-printing');
      printRoot?.remove?.();
      printRoot = null;
      printing = false;
    }

    async function printBook() {
      if (printing) return false;
      printing = true;
      try {
        const styleCheck = currentStyle();
        const embedCheck = globalThis.AtlasAuthorFonts?.checkPdfEmbeddable?.([styleCheck.font, styleCheck.heading_font]);
        if (embedCheck && !embedCheck.allowed) {
          finishPrint();
          announceInteraction('failed', t('Book could not be printed'), embedCheck.message);
          return false;
        }
        if (!await flush() || !await buildReadView()) { finishPrint(); return false; }
        const book = currentBook();
        const style = currentStyle();
        const css = styleToCss(style);
        printRoot = document.createElement('div');
        printRoot.id = 'manuscript-print-root';
        printRoot.classList.toggle('ms-indent', css.indent);
        printRoot.classList.toggle('ms-gap', css.gap);
        for (const [key, value] of Object.entries({
          font: css.font, 'heading-font': css.headingFont, size: css.size, line: css.lineHeight, align: style.text_align, 'heading-align': style.heading_align,
        })) printRoot.style.setProperty(`--ms-${key}`, value);
        const content = el(ids.readPages).cloneNode(true);
        content.id = 'manuscript-print-content';
        delete content.dataset.device;
        delete content.dataset.lens;
        delete content.dataset.bleed;
        printRoot.appendChild(content);
        const rules = document.createElement('style');
        rules.textContent = printStyles(book, style, bookSay);
        printRoot.appendChild(rules);
        document.body.appendChild(printRoot);
        await document.fonts?.ready;
        await Promise.all(Array.from(content.querySelectorAll('img')).map(img => img.decode()));
        document.body.classList.add('manuscript-printing');
        printPage();
        return true;
      } catch (error) {
        finishPrint();
        announceInteraction('failed', t('Book could not be printed'), error.message);
        return false;
      } finally {
        // window.print blocks until its dialog closes. afterprint also
        // handles hosts that expose a non-blocking native print dialog.
        if (!window) finishPrint();
        else if (!document.body?.classList?.contains?.('manuscript-printing')) finishPrint();
      }
    }

    /* Print / PDF with an export preset's style laid over the book's (the
       Paperback preset): Read shows the book so set while it prints, and
       the book's own style returns after. The printed copy is a clone, so
       a print dialog still open keeps the preset's pages. */
    async function printWithStyle(style) {
      view.styleOverride = { ...(style || {}) };
      try {
        if (!view.reading && !await setReading(true)) return false;
        return await printBook();
      } finally {
        view.styleOverride = null;
        if (view.reading) await buildReadView();
      }
    }

    function bind() {
      listen(el(ids.readToggle), 'click', () => { setReading(!view.reading); });
      listen(el(ids.readClose), 'click', () => { setReading(false); });
      listen(el(ids.readPrint), 'click', () => { printBook(); });
      listen(el(ids.readDevice), 'change', event => { setReadDevice(event?.target?.value); });
      listen(el(ids.readLens), 'change', event => { setReadLens(event?.target?.value); });
      listen(el(ids.readSuggestions), 'change', event => {
        view.readSuggestions = Boolean(event?.target?.checked);
        if (view.reading) buildReadView();
      });
      // A computer without a voice has no Read aloud, nor a voice to choose.
      if (el(ids.readAloud) && !speech()) el(ids.readAloud).hidden = true;
      for (const id of [ids.readVoice, ids.readRate]) {
        const label = el(id)?.closest?.('label');
        if (label && !speech()) label.hidden = true;
      }
      renderVoices();
      // The system lists its voices late, and again when one is installed.
      if (speech()?.addEventListener) listen(speech(), 'voiceschanged', renderVoices);
      listen(el(ids.readVoice), 'change', event => chooseAloud({ voice: String(event?.target?.value || '') }));
      listen(el(ids.readRate), 'change', event => {
        const rate = Number(event?.target?.value);
        if (RATES.includes(rate)) chooseAloud({ rate });
      });
      listen(el(ids.readAloud), 'click', () => { if (aloud) stopAloud(); else startAloud(); });
      listen(el(ids.readPages), 'click', event => {
        const jump = event?.target?.closest?.('[data-read-jump]');
        if (jump) scrollReadToChapter(jump.dataset.readJump);
        // While it reads, a click on a paragraph reads on from there.
        const block = aloud && event?.target?.closest?.(SPOKEN);
        if (block) startAloud(block);
      });
      listen(window, 'afterprint', finishPrint);
    }

    const read = {
      renderChapterBody, setReading, renderReadState, buildReadView, scrollReadToChapter, printBook, finishPrint, setReadDevice,
      setReadLens, startAloud, stopAloud,
      printWithStyle,
      bindRead: bind, disposeRead: () => { stopAloud(); finishPrint(); },
    };
    Object.assign(hub, read);
    return read;
  }

  return Object.freeze({ create });
}));
