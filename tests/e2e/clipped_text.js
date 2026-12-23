({ candidates, userText }) => {
  const rows = [];
  const W = window.innerWidth;
  const H = window.innerHeight;
  const visible = el => el.checkVisibility
    ? el.checkVisibility({ opacityProperty: true, visibilityProperty: true })
    : !!(el.offsetWidth || el.offsetHeight);
  const path = el => {
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && parts.length < 4) {
      if (node.id) { parts.unshift('#' + node.id); break; }
      let part = node.tagName.toLowerCase();
      const cls = [...node.classList]
        .filter(c => !/^(is-|has-|active$|hidden$|btn-sm$|btn-ghost$)/.test(c)).slice(0, 2);
      if (cls.length) part += '.' + cls.join('.');
      const attr = ['data-tab', 'data-workspace', 'data-world-task',
        'data-settings-section', 'data-create-step', 'data-create-segment']
        .find(name => node.hasAttribute(name));
      if (attr) part += `[${attr}="${node.getAttribute(attr)}"]`;
      parts.unshift(part);
      node = node.parentElement;
    }
    return parts.join(' > ');
  };
  const styles = new Map();
  const style = el => {
    if (!styles.has(el)) styles.set(el, getComputedStyle(el));
    return styles.get(el);
  };
  // Text rectangles of every visible text node under `root`, each with the
  // element holding it. Subtrees that float free of the control (absolutely
  // positioned badges, tips, assistive-only text) are not its label.
  const textRects = root => {
    const out = [];
    const walk = node => {
      for (const child of node.childNodes) {
        if (child.nodeType === 3) {
          if (!child.textContent.trim()) continue;
          const range = document.createRange();
          range.selectNodeContents(child);
          for (const r of range.getClientRects()) {
            if (r.width > 0.5 && r.height > 0.5) out.push({ r, holder: node });
          }
        } else if (child.nodeType === 1) {
          const tag = child.tagName;
          if (['SELECT', 'TEXTAREA', 'INPUT', 'svg', 'CANVAS', 'TEMPLATE'].includes(tag)) continue;
          if (!visible(child)) continue;
          if (child.getAttribute('role') === 'tooltip') continue;
          const cs = style(child);
          if (cs.position === 'absolute' || cs.position === 'fixed') continue;
          walk(child);
        }
      }
    };
    walk(root);
    return out;
  };
  // The ancestors (from `node` up) that cut what spills out of them.
  const clipperCache = new Map();
  const clippers = node => {
    if (clipperCache.has(node)) return clipperCache.get(node);
    const list = [];
    let at = node;
    while (at && at !== document.documentElement) {
      const cs = style(at);
      const x = cs.overflowX;
      const y = cs.overflowY;
      const scrolls = /auto|scroll/.test(x) || /auto|scroll/.test(y);
      const cuts = /hidden|clip/.test(x) || /hidden|clip/.test(y) || scrolls;
      if (cuts) {
        const b = at.getBoundingClientRect();
        list.push({
          node: at, scrolls,
          left: b.left + parseFloat(cs.borderLeftWidth),
          right: b.right - parseFloat(cs.borderRightWidth),
          top: b.top + parseFloat(cs.borderTopWidth),
          bottom: b.bottom - parseFloat(cs.borderBottomWidth),
          checkX: x !== 'visible', checkY: y !== 'visible',
        });
      }
      if (cs.position === 'fixed') break;
      at = at.parentElement;
    }
    clipperCache.set(node, list);
    return list;
  };
  const label = el => {
    if (el.tagName === 'SELECT') return el.selectedOptions[0]?.textContent.replace(/\s+/g, ' ').trim() || '';
    if (el.tagName === 'INPUT') return el.value || '';
    return (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
  };
  const userRule = el => userText.find(sel => el.matches(sel)) || '';
  const canvas = document.createElement('canvas').getContext('2d');
  const seen = new Set();
  // Any other element that shortens its words on purpose -- an ellipsis or
  // a line clamp -- is cut text too, whatever it is (a stat's name, a card's
  // line), so it joins the controls.
  const pool = new Set(document.querySelectorAll(candidates));
  for (const el of document.body.querySelectorAll('*')) {
    if (pool.has(el) || !el.firstChild) continue;
    const cs = style(el);
    const clamp = cs.webkitLineClamp && cs.webkitLineClamp !== 'none';
    if (cs.textOverflow !== 'ellipsis' && !clamp) continue;
    if (el.scrollWidth > el.clientWidth + 1 || (clamp && el.scrollHeight > el.clientHeight + 1)) pool.add(el);
  }
  for (const el of pool) {
    if (!visible(el)) continue;
    const box = el.getBoundingClientRect();
    if (box.width < 3 || box.height < 3) continue;
    if (box.right <= 0 || box.left >= W || box.bottom <= 0 || box.top >= H) continue;
    if (el.closest('[contenteditable="true"], .ProseMirror')) continue;
    const text = label(el);
    if (!text) continue;
    const problems = [];
    if (el.tagName === 'SELECT' || el.tagName === 'INPUT') {
      const cs = style(el);
      canvas.font = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
      const width = canvas.measureText(text).width;
      const arrow = el.tagName === 'SELECT' && cs.appearance !== 'none' ? 18 : 0;
      const room = el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) - arrow;
      // A wrapping select shows a long chosen option on more than one line,
      // so its words are whole when nothing spills out of the box.
      const wraps = el.tagName === 'SELECT' && !/^(nowrap|pre)$/.test(cs.whiteSpace);
      if (wraps) {
        if (el.scrollWidth > el.clientWidth + 1)
          problems.push(`shows ${Math.round(el.clientWidth)}px of ${Math.round(el.scrollWidth)}px`);
        else if ((/hidden|clip|auto|scroll/.test(cs.overflowY) || /hidden|clip/.test(cs.overflow))
            && el.scrollHeight > el.clientHeight + 1)
          problems.push(`lines hidden by ${path(el)}`);
      } else if (width > room + 1) problems.push(`shows ${Math.round(room)}px of ${Math.round(width)}px`);
      // A select wider than the bar it sits in is cut at the bar's edge,
      // however whole its own words are.
      if (!problems.length) {
        const cutter = clippers(el.parentElement || el).find(c => !c.scrolls && c.checkX
          && (box.right > c.right + 1 || box.left < c.left - 1));
        if (cutter) problems.push(`cut by ${path(cutter.node)}`);
      }
    } else {
      const rects = textRects(el);
      if (!rects.length) continue;
      let shown = 0;
      let cut = '';
      let hiddenLines = '';
      for (const { r, holder } of rects) {
        let fate = 'shown';
        for (const c of clippers(holder)) {
          const outside = (c.checkX && (r.left >= c.right - 1 || r.right <= c.left + 1))
            || (c.checkY && (r.top >= c.bottom - 1 || r.bottom <= c.top + 1));
          const partialX = c.checkX && (r.right > c.right + 1 || r.left < c.left - 1);
          const partialY = c.checkY && (r.bottom > c.bottom + 1 || r.top < c.top - 1);
          if (outside) {
            fate = c.scrolls ? 'away' : 'hidden';
            if (!c.scrolls && !hiddenLines) hiddenLines = path(c.node);
            break;
          }
          // Half a row at the foot of a list that scrolls is scrolled, not
          // cut. A word cut at the side of a strip is cut: a strip that
          // scrolls sideways shows no sign that it does.
          if (partialX || partialY) {
            const scrolled = c.scrolls && !partialX;
            fate = scrolled ? 'away' : 'cut';
            if (!scrolled && !cut) cut = path(c.node);
            break;
          }
        }
        if (fate === 'shown' || fate === 'cut') shown += 1;
      }
      if (!shown) continue;                 // folded, scrolled away or hidden on purpose
      const ellipsis = [el, ...rects.map(x => x.holder)].find(n => style(n).textOverflow === 'ellipsis'
        && n.scrollWidth > n.clientWidth + 1);
      const clamp = [el, ...rects.map(x => x.holder)].find(n => {
        const v = style(n).webkitLineClamp;
        return v && v !== 'none' && n.scrollHeight > n.clientHeight + 1;
      });
      if (ellipsis) problems.push('ellipsis');
      else if (clamp) problems.push('line clamp');
      else if (cut) problems.push(`cut by ${cut}`);
      else if (hiddenLines) problems.push(`lines hidden by ${hiddenLines}`);
      const own = style(el);
      if (!problems.length && own.overflowX === 'visible' && own.overflowY === 'visible'
          && !['inline', 'contents'].includes(own.display)) {
        const spill = rects.some(({ r }) => r.right > box.right + 2 || r.left < box.left - 2
          || r.bottom > box.bottom + 2 || r.top < box.top - 2);
        if (spill) problems.push('spills out of its box');
      }
      if (rects.some(({ r }) => (r.right > W + 1 && r.left < W) || (r.left < -1 && r.right > 0))) {
        problems.push('past the window edge');
      }
    }
    // A label ending in an ellipsis reads as cut off; live progress may.
    const labelLike = el.matches('button, summary, a, select, input, [role=button], [role=menuitem], [role=tab], [role=option], [role=link]');
    const live = el.matches('[aria-busy="true"], :disabled, [aria-disabled="true"]')
      || el.closest('[aria-live], [role=status], [role=progressbar], [aria-busy="true"]');
    if (labelLike && !live) {
      const parts = el.tagName === 'SELECT' || el.tagName === 'INPUT' ? [text]
        : textRects(el).map(({ holder }) => holder.innerText || holder.textContent || '');
      if (parts.some(part => /(…|\.\.\.)$/.test(part.replace(/\s+/g, ' ').trim()))) {
        problems.push('label ends in an ellipsis');
      }
    }
    if (!problems.length) continue;
    const selector = path(el);
    const key = `${selector}|${text}`;
    if (seen.has(key)) continue;
    seen.add(key);
    rows.push({
      selector, text: text.slice(0, 120), problems, userText: userRule(el),
      width: Math.round(box.width), height: Math.round(box.height),
    });
  }
  return rows;
}
