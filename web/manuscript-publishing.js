/* Beta-reader DOCX round trip + full-wrap print cover builder (KDP / IngramSpark / Lulu).
 * Loaded with the Manuscript workspace (zero Library eager startup bytes).
 */
(function attachAtlasManuscriptPublishing(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptPublishing = api;
  if (root?.document && typeof module === 'undefined') {
    const start = () => api.init(root.document);
    if (root.document.readyState === 'loading') root.document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptPublishingModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;',
    }[ch]));
  }

  function activeWorldId() {
    const held = typeof state !== 'undefined' ? state : globalThis.state; // eslint-disable-line no-undef
    return held?.activeWorldId || '';
  }

  function readFileAsBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new globalThis.FileReader();
      reader.onload = () => {
        const res = String(reader.result || '');
        resolve(res.includes(',') ? res.split(',', 2)[1] : res);
      };
      reader.onerror = () => reject(new Error(t('Could not read the selected file.')));
      reader.readAsDataURL(file);
    });
  }

  /* A downloaded file is named for what it holds, "Aeledor's Watch — beta
     review.docx", not one generic name for every chapter; characters a
     file name cannot hold are left out. */
  function triggerDownload(blob, isPdf, name = '') {
    const url = globalThis.URL.createObjectURL(blob);
    const a = globalThis.document.createElement('a');
    a.href = url;
    const base = String(name || '').replace(/[\\/:*?"<>|\u0000-\u001f]+/g, '').trim();
    if (isPdf) a.download = base ? `${base} — ${t('full-wrap cover')}.pdf` : 'full-wrap-cover.pdf';
    else a.download = base ? `${base} — ${t('beta review')}.docx` : 'chapter-beta-review.docx';
    globalThis.document.body.append(a);
    a.click();
    a.remove();
    globalThis.setTimeout(() => globalThis.URL.revokeObjectURL(url), 1000);
  }

  function init(doc) {
    if (!doc || doc.__atlasManuscriptPublishing) return;
    const betaTrigger = doc.getElementById('btn-beta-docx-roundtrip');
    const betaDialog = doc.getElementById('beta-docx-dialog');
    const coverTrigger = doc.getElementById('btn-open-cover-builder');
    const coverDialog = doc.getElementById('cover-builder-dialog');
    if (!betaTrigger || !betaDialog || !coverTrigger || !coverDialog) return;
    doc.__atlasManuscriptPublishing = true;

    // ------------------------------------------------------------------
    // Part A: Beta-reader DOCX round trip
    // ------------------------------------------------------------------
    const betaClose = doc.getElementById('beta-docx-close');
    const betaBookSel = doc.getElementById('beta-docx-book');
    const betaChapterSel = doc.getElementById('beta-docx-chapter');
    const betaExportBtn = doc.getElementById('beta-docx-export');
    const betaFileInput = doc.getElementById('beta-docx-file');
    const betaAuthorInput = doc.getElementById('beta-docx-author');
    const betaImportBtn = doc.getElementById('beta-docx-import');
    const betaStatus = doc.getElementById('beta-docx-status');

    let booksCache = [];

    const betaPreview = doc.getElementById('beta-docx-preview');
    let previewRequest = 0;
    async function previewChapter() {
      const request = ++previewRequest;
      if (!betaPreview?.open) return;
      const body = betaPreview.querySelector('div');
      const book = betaBookSel.value, chapter = betaChapterSel.value;
      body.textContent = chapter ? t('Loading…') : t('Create or select a chapter first.');
      if (!chapter) return;
      try {
        const qs = new globalThis.URLSearchParams({ book, chapter, preview: '1' });
        const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(activeWorldId())}/export/beta-docx?${qs}`);
        const result = await res.json();
        if (!res.ok) throw new Error(result.error || t('Could not export Word document.'));
        if (request !== previewRequest) return;
        body.replaceChildren();
        const heading = doc.createElement('strong');
        heading.textContent = result.title;
        body.append(heading);
        for (const line of result.paragraphs) {
          const paragraph = doc.createElement('p');
          paragraph.textContent = line;
          body.append(paragraph);
        }
      } catch (err) {
        if (request === previewRequest) body.textContent = err.message || t('Could not export Word document.');
      }
    }
    betaPreview?.addEventListener('toggle', previewChapter);
    betaChapterSel?.addEventListener('change', previewChapter);
    betaDialog.addEventListener('close', () => {
      ++previewRequest;
      if (betaPreview) betaPreview.open = false;
    });

    function populateBetaChapters() {
      if (!betaChapterSel) return;
      const bid = betaBookSel?.value || '';
      const book = booksCache.find(b => b.id === bid) || booksCache[0];
      betaChapterSel.replaceChildren();
      for (const ch of (book?.chapters || [])) {
        const opt = doc.createElement('option');
        opt.value = ch.file;
        opt.textContent = ch.title || ch.file;
        betaChapterSel.append(opt);
      }
      // The chapter open in the editor is the one being sent out.
      const open = doc.querySelector('.manuscript-chapter.active')?.dataset?.chapter || '';
      const match = [...betaChapterSel.options].find(opt => opt.value === open
        || opt.value.replace(/\.md$/i, '') === open);
      if (match && bid === (doc.getElementById('manuscript-book-select')?.value || bid)) betaChapterSel.value = match.value;
      previewChapter();
    }

    // Importing waits for a returned file, and says so.
    function syncBetaImport() {
      if (!betaImportBtn) return;
      const ready = Boolean(betaFileInput?.files?.length);
      globalThis.AtlasInteractionState.setDisabled(betaImportBtn, !ready, 'Choose a returned .docx file first.');
    }
    betaFileInput?.addEventListener('change', syncBetaImport);

    async function loadBooksForDialogs() {
      const worldId = activeWorldId();
      if (!worldId) return;
      const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/manuscript`);
      const body = await res.json();
      if (!res.ok) throw new Error(body.error || t('Could not load manuscript books.'));
      booksCache = body.books || [];
      const activeBookSel = doc.getElementById('manuscript-book-select');
      const preferredBook = activeBookSel?.value || booksCache[0]?.id || '';
      if (betaBookSel) {
        betaBookSel.replaceChildren();
        for (const b of booksCache) {
          const opt = doc.createElement('option');
          opt.value = b.id;
          opt.textContent = b.title || b.id;
          betaBookSel.append(opt);
        }
        if (preferredBook && booksCache.some(b => b.id === preferredBook)) betaBookSel.value = preferredBook;
      }
      populateBetaChapters();
    }

    betaBookSel?.addEventListener('change', populateBetaChapters);

    betaTrigger.addEventListener('click', async () => {
      if (!activeWorldId()) return;
      if (!betaDialog.open) betaDialog.showModal();
      if (betaStatus) betaStatus.textContent = '';
      syncBetaImport();
      try {
        await loadBooksForDialogs();
      } catch (err) {
        if (betaStatus) betaStatus.textContent = err.message || t('Could not load manuscript books.');
      }
    });
    betaClose?.addEventListener('click', () => betaDialog.close());

    betaExportBtn?.addEventListener('click', async () => {
      const worldId = activeWorldId();
      const book = betaBookSel?.value || '';
      const chapter = betaChapterSel?.value || '';
      if (!worldId || !book || !chapter) {
        if (betaStatus) betaStatus.textContent = t('Create or select a chapter first.');
        return;
      }
      if (betaStatus) betaStatus.textContent = t('Preparing beta-reader Word document…');
      try {
        const qs = new globalThis.URLSearchParams({ book, chapter });
        const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/export/beta-docx?${qs}`);
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.error || t('Could not export Word document.'));
        }
        const blob = await res.blob();
        triggerDownload(blob, false, betaChapterSel?.selectedOptions?.[0]?.textContent || '');
        if (betaStatus) betaStatus.textContent = t('Exported chapter as Word (.docx) for beta review.');
      } catch (err) {
        if (betaStatus) betaStatus.textContent = err.message || t('Could not export Word document.');
      }
    });

    betaImportBtn?.addEventListener('click', async () => {
      const worldId = activeWorldId();
      const book = betaBookSel?.value || '';
      const chapter = betaChapterSel?.value || '';
      const file = betaFileInput?.files?.[0];
      if (!worldId || !book || !chapter) {
        if (betaStatus) betaStatus.textContent = t('Create or select a chapter first.');
        return;
      }
      if (!file) {
        if (betaStatus) betaStatus.textContent = t('Choose a returned .docx file first.');
        return;
      }
      if (betaStatus) betaStatus.textContent = t('Importing tracked changes and comments…');
      try {
        const data_b64 = await readFileAsBase64(file);
        const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/manuscript/beta-docx`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            book,
            chapter,
            author: (betaAuthorInput?.value || '').trim() || 'Beta reader',
            data_b64,
          }),
        });
        const body = await res.json();
        if (!res.ok) throw new Error(body.error || t('Could not import Word document.'));
        if (betaStatus) {
          betaStatus.textContent = t('Imported {ins} insertions, {del} deletions, and {comments} comments into Suggest review.', {
            ins: body.insertions || 0,
            del: body.deletions || 0,
            comments: body.comments || 0,
          });
        }
        // Refresh the open Manuscript chapter so suggestions show immediately.
        try {
          if (globalThis.AtlasManuscript?.reload) await globalThis.AtlasManuscript.reload();
        } catch (_err) { /* ignore */ }
      } catch (err) {
        if (betaStatus) betaStatus.textContent = err.message || t('Could not import Word document.');
      }
    });

    // ------------------------------------------------------------------
    // Part B: Full-wrap cover builder (KDP / IngramSpark / Lulu)
    // ------------------------------------------------------------------
    const coverClose = doc.getElementById('cover-builder-close');
    const printerSel = doc.getElementById('cover-printer');
    const trimSel = doc.getElementById('cover-trim');
    const stockSel = doc.getElementById('cover-stock');
    const pagesInput = doc.getElementById('cover-pages');
    const titleInput = doc.getElementById('cover-title');
    const subtitleInput = doc.getElementById('cover-subtitle');
    const authorInput = doc.getElementById('cover-author');
    const isbnInput = doc.getElementById('cover-isbn');
    const blurbInput = doc.getElementById('cover-blurb');
    const fontSel = doc.getElementById('cover-font');
    const mapSel = doc.getElementById('cover-map');
    const bgInput = doc.getElementById('cover-bg-color');
    const textInput = doc.getElementById('cover-text-color');
    const shadeInput = doc.getElementById('cover-shade');
    const cropMarksCb = doc.getElementById('cover-crop-marks');
    const metricsEl = doc.getElementById('cover-metrics');
    const cmykEl = doc.getElementById('cover-cmyk-notice');
    const previewSvg = doc.getElementById('cover-wrap-preview');
    const downloadBtn = doc.getElementById('cover-export-pdf');
    const coverStatus = doc.getElementById('cover-builder-status');

    let specCache = null;
    // Your fonts can change while the builder is open (its Manage your fonts).
    let fontsStale = false;
    doc.defaultView?.addEventListener?.('atlas:fonts-changed', () => {
      fontsStale = true;
      if (coverDialog.open) refreshCoverSpec();
    });

    function populateStocks(printers, printerId) {
      if (!stockSel) return;
      const prev = stockSel.value;
      const printer = (printers || []).find(p => p.id === printerId) || printers?.[0];
      stockSel.replaceChildren();
      for (const st of (printer?.stocks || [])) {
        const opt = doc.createElement('option');
        opt.value = st.id;
        opt.textContent = st.label;
        stockSel.append(opt);
      }
      if ([...stockSel.options].some(o => o.value === prev)) stockSel.value = prev;
    }

    function renderWrapPreview(geom) {
      if (!previewSvg || !geom) return;
      const scale = 44; // px per inch in SVG preview
      const W = Math.round(geom.full_width_in * scale);
      const H = Math.round(geom.full_height_in * scale);
      previewSvg.setAttribute('viewBox', `0 0 ${W} ${H}`);
      const [bx, by, bw, bh] = geom.back_rect_in.map(v => v * scale);
      const [sx, sy, sw, sh] = geom.spine_rect_in.map(v => v * scale);
      const [fx, fy, fw, fh] = geom.front_rect_in.map(v => v * scale);
      const [bcx, bcy, bcw, bch] = geom.barcode_rect_in.map(v => v * scale);
      const bg = bgInput?.value || '#181e2a';
      const ink = textInput?.value || '#f5eedc';
      const title = (titleInput?.value || t('Untitled book')).slice(0, 42);
      const author = (authorInput?.value || '').slice(0, 32);
      const isbn = (isbnInput?.value || 'ISBN / BARCODE').slice(0, 24);
      previewSvg.innerHTML = [
        `<rect x="0" y="0" width="${W}" height="${H}" fill="${esc(bg)}"/>`,
        `<rect x="${bx}" y="${by}" width="${bw}" height="${bh}" fill="none" stroke="${esc(ink)}" stroke-opacity="0.35" stroke-dasharray="4 3"/>`,
        `<rect x="${sx}" y="${sy}" width="${sw}" height="${sh}" fill="${esc(ink)}" fill-opacity="0.08" stroke="${esc(ink)}" stroke-opacity="0.45"/>`,
        `<rect x="${fx}" y="${fy}" width="${fw}" height="${fh}" fill="none" stroke="${esc(ink)}" stroke-opacity="0.35" stroke-dasharray="4 3"/>`,
        `<text x="${bx + bw / 2}" y="${by + 28}" fill="${esc(ink)}" font-size="11" text-anchor="middle" opacity="0.8">${esc(t('Back cover'))}</text>`,
        `<rect x="${bcx}" y="${bcy}" width="${bcw}" height="${bch}" fill="#ffffff" stroke="#333333"/>`,
        `<text x="${bcx + bcw / 2}" y="${bcy + bch / 2 + 3}" fill="#222222" font-size="8" text-anchor="middle">${esc(isbn)}</text>`,
        geom.spine_text_allowed
          ? `<text x="${sx + sw / 2}" y="${sy + sh / 2}" fill="${esc(ink)}" font-size="10" text-anchor="middle" transform="rotate(90 ${sx + sw / 2} ${sy + sh / 2})">${esc(title)}</text>`
          : '',
        `<text x="${fx + fw / 2}" y="${fy + fh * 0.28}" fill="${esc(ink)}" font-size="15" font-weight="700" text-anchor="middle">${esc(title)}</text>`,
        author ? `<text x="${fx + fw / 2}" y="${fy + fh * 0.84}" fill="${esc(ink)}" font-size="11" text-anchor="middle">${esc(author)}</text>` : '',
      ].join('');
    }

    async function refreshCoverSpec(initial = false) {
      const worldId = activeWorldId();
      if (!worldId) return;
      const activeBookSel = doc.getElementById('manuscript-book-select');
      const qs = new globalThis.URLSearchParams({
        printer: printerSel?.value || 'kdp',
        trim: trimSel?.value || '6x9',
        stock: stockSel?.value || 'cream',
        pages: String(Math.max(24, Math.min(1200, Number(pagesInput?.value) || 300))),
        book: activeBookSel?.value || '',
      });
      try {
        const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/manuscript/cover-spec?${qs}`);
        const body = await res.json();
        if (!res.ok) throw new Error(body.error || t('Could not compute cover dimensions.'));
        specCache = body;
        if (fontSel && (initial || fontsStale)) {
          // Read again after Your fonts changes, keeping the font chosen.
          const chosen = fontSel.value;
          fontsStale = false;
          fontSel.replaceChildren();
          for (const f of body.fonts || []) {
            const opt = doc.createElement('option');
            opt.value = f.id;
            opt.textContent = f.pdf_embeddable ? f.label : `${f.label} (${t('restricted licence')})`;
            fontSel.append(opt);
          }
          if (chosen && (body.fonts || []).some(f => f.id === chosen)) fontSel.value = chosen;
        }
        if (initial) {
          populateStocks(body.printers, printerSel?.value || 'kdp');
          if (mapSel) {
            mapSel.replaceChildren();
            const none = doc.createElement('option');
            none.value = '';
            none.textContent = t('Solid background (no map)');
            mapSel.append(none);
            for (const m of body.maps || []) {
              const opt = doc.createElement('option');
              opt.value = m.id;
              opt.textContent = m.label;
              mapSel.append(opt);
            }
          }
          const defs = body.book_defaults || {};
          if (titleInput && !titleInput.value && defs.title) titleInput.value = defs.title;
          if (subtitleInput && !subtitleInput.value && defs.subtitle) subtitleInput.value = defs.subtitle;
          if (authorInput && !authorInput.value && defs.author) authorInput.value = defs.author;
          if (blurbInput && !blurbInput.value && defs.blurb) blurbInput.value = defs.blurb;
          if (isbnInput && !isbnInput.value && defs.isbn) isbnInput.value = defs.isbn;
        }
        const g = body.geometry;
        if (metricsEl && g) {
          metricsEl.textContent = t('Spine: {spine} in ({spineMm} mm) · Full wrap with {bleed} in bleed: {w} × {h} in ({wMm} × {hMm} mm) · 300 DPI', {
            spine: g.spine_width_in.toFixed(3),
            spineMm: g.spine_width_mm.toFixed(1),
            bleed: g.bleed_in.toFixed(3),
            w: g.full_width_in.toFixed(3),
            h: g.full_height_in.toFixed(3),
            wMm: g.full_width_mm.toFixed(1),
            hMm: g.full_height_mm.toFixed(1),
          });
        }
        if (cmykEl) cmykEl.textContent = body.cmyk_notice || '';
        renderWrapPreview(g);
      } catch (err) {
        if (coverStatus) coverStatus.textContent = err.message || t('Could not compute cover dimensions.');
      }
    }

    coverTrigger.addEventListener('click', () => {
      if (!activeWorldId()) return;
      if (!coverDialog.open) coverDialog.showModal();
      if (coverStatus) coverStatus.textContent = '';
      refreshCoverSpec(true);
    });
    coverClose?.addEventListener('click', () => coverDialog.close());

    printerSel?.addEventListener('change', () => {
      if (specCache?.printers) populateStocks(specCache.printers, printerSel.value);
      refreshCoverSpec(false);
    });
    for (const el of [trimSel, stockSel, pagesInput]) {
      el?.addEventListener('change', () => refreshCoverSpec(false));
    }
    for (const el of [titleInput, authorInput, isbnInput, bgInput, textInput]) {
      el?.addEventListener('input', () => renderWrapPreview(specCache?.geometry));
    }

    downloadBtn?.addEventListener('click', async () => {
      const worldId = activeWorldId();
      if (!worldId) return;
      await globalThis.AtlasHelpers?.warnUndrawableScripts?.(worldId, {
        title: titleInput?.value || '',
        subtitle: subtitleInput?.value || '',
        author: authorInput?.value || '',
        blurb: blurbInput?.value || '',
      }, globalThis.fetch, doc);
      if (coverStatus) coverStatus.textContent = t('Rendering 300 DPI full-wrap cover PDF…');
      try {
        const qs = new globalThis.URLSearchParams({
          printer: printerSel?.value || 'kdp',
          trim: trimSel?.value || '6x9',
          stock: stockSel?.value || 'cream',
          pages: String(Math.max(24, Math.min(1200, Number(pagesInput?.value) || 300))),
          title: titleInput?.value || '',
          subtitle: subtitleInput?.value || '',
          author: authorInput?.value || '',
          blurb: blurbInput?.value || '',
          isbn: isbnInput?.value || '',
          font: fontSel?.value || 'cinzel',
          map_image: mapSel?.value || '',
          bg_color: bgInput?.value || '#181e2a',
          text_color: textInput?.value || '#f5eedc',
          shade: String(shadeInput?.value || '42'),
          crop_marks: cropMarksCb?.checked ? '1' : '0',
        });
        const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/export/full-wrap-cover?${qs}`);
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.error || t('Could not render cover PDF.'));
        }
        const blob = await res.blob();
        triggerDownload(blob, true, doc.getElementById('manuscript-book-select')?.selectedOptions?.[0]?.textContent || '');
        if (coverStatus) coverStatus.textContent = t('Downloaded print-ready 300 DPI full-wrap cover PDF.');
      } catch (err) {
        if (coverStatus) coverStatus.textContent = err.message || t('Could not render cover PDF.');
      }
    });
  }

  return { init };
}));
