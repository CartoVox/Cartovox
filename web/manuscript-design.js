/* Shared, escaped book covers and portable figure/layout hints. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptDesign = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const defaults = Object.freeze({
    page_layout: 'prose', page_theme: 'paper',
    text_align: 'left', heading_align: 'center', header_align: 'center', footer_align: 'center',
    header_text: '', footer_text: '', page_start: 1, cover_enabled: true,
    cover_title: '', cover_image: '', cover_position: 'center', cover_align: 'center', cover_fit: 'cover',
    cover_background: '#183544', cover_color: '#fff7e6', cover_shade: 40, cover_title_size: 44,
  });
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const choice = (value, allowed, fallback) => allowed.includes(value) ? value : fallback;
  const bounded = (value, low, high, fallback) => Math.min(high, Math.max(low, Number(value) || fallback));
  const color = (value, fallback) => /^#[0-9a-f]{6}$/i.test(value || '') ? value : fallback;
  function imageUrl(world, path) {
    if (!world || !/^(?:[0-9]{2}_[a-z0-9_]+\.png|(?:plates|city_plans)\/[A-Za-z0-9_.-]+\.(?:png|webp))$/.test(path || '')) return '';
    return `/api/worlds/${encodeURIComponent(world)}/file/${path.split('/').map(encodeURIComponent).join('/')}?projection=world&caption=0`;
  }
  function coverHtml(world, book, style = {}) {
    const s = { ...defaults, ...style };
    const image = imageUrl(world, s.cover_image);
    const align = choice(s.cover_align, ['left','center','right'], 'center');
    const position = choice(s.cover_position, ['top','center','bottom'], 'center');
    const fit = choice(s.cover_fit, ['cover','contain'], 'cover');
    const shade = bounded(s.cover_shade, 0, 85, 0) / 100;
    const size = bounded(s.cover_title_size, 24, 80, 44);
    return `<div class="ms-cover" data-position="${position}" data-align="${align}" style="--cover-bg:${color(s.cover_background, defaults.cover_background)};--cover-ink:${color(s.cover_color, defaults.cover_color)};--cover-title-size:${size}px;--cover-title-ratio:${size / 8.16}cqw">
      ${image ? `<img class="ms-cover-image" src="${escape(image)}" alt="" style="object-fit:${fit}"/><span class="ms-cover-shade" style="background:rgba(0,0,0,${shade})"></span>` : ''}
      <div class="ms-cover-type"><h1>${escape(s.cover_title || book.title)}</h1>${s.subtitle ? `<p class="ms-cover-subtitle">${escape(s.subtitle)}</p>` : ''}${s.author ? `<p class="ms-cover-author">${escape(s.author)}</p>` : ''}</div></div>`;
  }
  function figureOptions(alias) {
    const parts = String(alias || '').split('|');
    let width = 100, align = 'center';
    while (parts.length) {
      const last = parts[parts.length - 1];
      if (/^width=(25|50|75|100)$/.test(last)) width = Number(parts.pop().slice(6));
      else if (/^align=(left|center|right)$/.test(last)) align = parts.pop().slice(6);
      else break;
    }
    return { caption: parts.join('|'), width, align };
  }
  function figureAlias(caption, width, align) {
    // Brackets and newlines would terminate the portable wiki embed.
    const text = String(caption || '').replace(/[\[\]\r\n|]/g, ' ').trim();
    return `${text}|width=${choice(Number(width), [25,50,75,100],100)}|align=${choice(align,['left','center','right'],'center')}`;
  }
  function furniture(template, book, chapter, page = '{page}') {
    return String(template || '').replace(/\{(title|author|chapter|page)\}/g, (_, key) =>
      ({ title: book.title, author: book.style?.author || '', chapter, page })[key] || '');
  }
  return { defaults, coverHtml, imageUrl, figureOptions, figureAlias, furniture, escape };
}));
