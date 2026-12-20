(() => {
  'use strict';

  const STORAGE_KEY = 'cartovox:ui-layout-edits';
  const IGNORE_IDS = new Set([
    'ui-layout-editor-hud',
    'ui-layout-editor-box',
    'ui-layout-editor-tag',
    'continent-canvas',
    'continent-over',
    'continent-names',
    'continent-canopy',
    'continent-border-frame',
    'active-map-img',
  ]);

  let active = false;
  let hoveredEl = null;
  let childHistory = [];
  let dragging = null;
  let undoStack = [];
  let moves = new Map(); // selector -> move record
  let hud = null;
  let box = null;
  let tag = null;
  let ribbonBtn = null;
  let statusTimeout = 0;

  function loadMoves() {
    try {
      const raw = window.localStorage?.getItem(STORAGE_KEY);
      if (raw) {
        const arr = JSON.parse(raw);
        if (Array.isArray(arr)) {
          moves.clear();
          for (const item of arr) {
            if (item && typeof item.selector === 'string') moves.set(item.selector, item);
          }
        }
      }
    } catch (_e) { /* storage disabled */ }
  }

  function persistMoves() {
    try {
      const arr = [...moves.values()];
      if (arr.length) window.localStorage?.setItem(STORAGE_KEY, JSON.stringify(arr));
      else window.localStorage?.removeItem(STORAGE_KEY);
    } catch (_e) {}
  }

  function applySavedMoves() {
    for (const [sel, rec] of moves) {
      try {
        const el = document.querySelector(sel);
        if (el && (rec.dx !== 0 || rec.dy !== 0)) {
          el.style.translate = `${rec.dx}px ${rec.dy}px`;
        }
      } catch (_e) {}
    }
  }

  function cssEscapeId(id) {
    if (window.CSS && typeof window.CSS.escape === 'function') return window.CSS.escape(id);
    return id.replace(/([^\w-])/g, '\\$1');
  }

  function buildSelector(el) {
    if (!el || el === document.body || el === document.documentElement) return 'body';
    if (el.id) return `#${cssEscapeId(el.id)}`;
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && cur !== document.body && cur !== document.documentElement) {
      if (cur.id) {
        parts.unshift(`#${cssEscapeId(cur.id)}`);
        break;
      }
      let seg = cur.tagName.toLowerCase();
      const cls = [...cur.classList]
        .filter(c => !c.startsWith('is-') && !c.startsWith('has-'))
        .slice(0, 2);
      if (cls.length) seg += `.${cls.map(cssEscapeId).join('.')}`;
      const parent = cur.parentElement;
      if (parent) {
        const siblings = [...parent.children].filter(s => s.tagName === cur.tagName);
        if (siblings.length > 1) {
          seg += `:nth-of-type(${siblings.indexOf(cur) + 1})`;
        }
      }
      parts.unshift(seg);
      const cand = parts.join(' > ');
      try {
        if (document.querySelectorAll(cand).length === 1) return cand;
      } catch (_e) {}
      cur = parent;
    }
    return parts.join(' > ');
  }

  function describeEl(el) {
    if (!el) return '';
    const aria = el.getAttribute?.('aria-label') || el.getAttribute?.('title');
    if (aria) return aria.trim().slice(0, 48);
    const txt = (el.textContent || '').replace(/\s+/g, ' ').trim();
    return txt.slice(0, 48);
  }

  function roundRect(r) {
    return {
      left: Math.round(r.left),
      top: Math.round(r.top),
      width: Math.round(r.width),
      height: Math.round(r.height),
    };
  }

  function computeEdges(r) {
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    return {
      fromLeft: Math.round(r.left),
      fromTop: Math.round(r.top),
      fromRight: Math.round(vw - r.right),
      fromBottom: Math.round(vh - r.bottom),
    };
  }

  function isIgnoredTarget(el) {
    if (!el || el === document.documentElement || el === document.body) return true;
    if (el.closest?.('#ui-layout-editor-hud, #ui-layout-editor-box, #ui-layout-editor-tag, #continent-border-frame')) {
      return true;
    }
    if (IGNORE_IDS.has(el.id)) return true;
    if (el.tagName === 'CANVAS' && el.id !== 'minimap-canvas') return true;
    return false;
  }

  function pickElementAt(x, y) {
    const els = document.elementsFromPoint ? document.elementsFromPoint(x, y) : [document.elementFromPoint(x, y)];
    for (const el of els) {
      if (!el || isIgnoredTarget(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.width >= window.innerWidth * 0.96 && r.height >= window.innerHeight * 0.96) continue;
      return el;
    }
    return null;
  }

  function ensureOverlay() {
    if (hud) return;
    const style = document.createElement('style');
    style.id = 'ui-layout-editor-styles';
    style.textContent = `
      #ui-layout-editor-box {
        position: fixed; pointer-events: none; z-index: 99997;
        border: 1.5px dashed #d6ad57; background: rgba(214, 173, 87, 0.11);
        border-radius: 0; box-sizing: border-box;
      }
      #ui-layout-editor-tag {
        position: fixed; pointer-events: none; z-index: 99998;
        background: #090c12; color: #ecc878;
        border: 1px solid rgba(214, 173, 87, 0.65); border-radius: 0;
        font: 11px/1.3 "DM Mono", ui-monospace, monospace; padding: 3px 7px;
        white-space: nowrap; max-width: 440px; overflow: hidden; text-overflow: ellipsis;
        box-shadow: 0 6px 18px rgba(0, 0, 0, 0.5);
      }
      #ui-layout-editor-hud {
        position: fixed; bottom: 44px; left: 50%; transform: translateX(-50%);
        z-index: 99999; display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
        background: rgba(18, 20, 24, 0.98); color: #e9ecf1;
        border: 1px solid rgba(214, 222, 235, 0.22); border-top: 2px solid #d6ad57; border-radius: 0;
        padding: 6px 10px; font: 12px/1.2 "Archivo", system-ui, sans-serif;
        box-shadow: 0 12px 32px -8px rgba(0, 0, 0, 0.65); max-width: calc(100vw - 24px);
      }
      #ui-layout-editor-hud .ule-badge {
        font: 11px/1.2 "DM Mono", ui-monospace, monospace; color: #ecc878;
        background: rgba(214, 173, 87, 0.13); padding: 3px 7px; border-radius: 0;
        max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
      }
      #ui-layout-editor-hud .ule-count {
        font: 500 11px/1 "DM Mono", monospace; color: #ecc878;
      }
      #ui-layout-editor-hud button {
        appearance: none; background: #12161e; color: #e9ecf1;
        border: 1px solid rgba(214, 222, 235, 0.20); border-radius: 0;
        padding: 4px 9px; font: 500 11.5px/1 "Archivo", sans-serif; cursor: pointer; white-space: nowrap;
      }
      #ui-layout-editor-hud button:hover { background: #1e2431; }
      #ui-layout-editor-hud button.ule-primary {
        background: #d6ad57; border-color: #d6ad57; color: #14171d; font-weight: 600;
      }
      #ui-layout-editor-hud .ule-hint {
        font-size: 11px; color: #8d95a3; white-space: nowrap;
      }
      #btn-ribbon-layout-edit {
        appearance: none; align-self: center; background: transparent;
        border: 1px solid transparent; border-radius: 0;
        color: var(--dock-ink-3, #8d95a3);
        font: 500 11px/1 var(--sans, "Archivo", sans-serif);
        height: 22px; padding: 0 8px; margin-left: 6px;
        cursor: pointer; white-space: nowrap;
      }
      #btn-ribbon-layout-edit:hover {
        background: var(--dock-bg-hover, #1e2431);
        border-color: var(--dock-line-strong, rgba(214, 222, 235, 0.18));
        color: var(--dock-ink, #e9ecf1);
      }
      #btn-ribbon-layout-edit[aria-pressed="true"] {
        background: var(--dock-accent-dim, rgba(214, 173, 87, 0.13));
        border-color: var(--dock-accent-line, rgba(214, 173, 87, 0.48));
        color: var(--dock-accent-hi, #ecc878);
      }
    `;
    document.head.appendChild(style);

    box = document.createElement('div');
    box.id = 'ui-layout-editor-box';
    box.hidden = true;

    tag = document.createElement('div');
    tag.id = 'ui-layout-editor-tag';
    tag.hidden = true;

    hud = document.createElement('div');
    hud.id = 'ui-layout-editor-hud';
    hud.hidden = true;
    hud.innerHTML = `
      <strong style="color:#7ee8fc;">Layout Edit</strong>
      <span class="ule-badge" id="ule-target">Hover any UI element</span>
      <span class="ule-count" id="ule-count">0 moved</span>
      <span class="ule-hint">[ / ] parent·child · Alt+Wheel</span>
      <button type="button" class="ule-primary" id="ule-save">Save layout</button>
      <button type="button" id="ule-copy">Copy JSON</button>
      <button type="button" id="ule-undo">Undo</button>
      <button type="button" id="ule-reset">Reset all</button>
      <button type="button" id="ule-done">Done (Esc)</button>
      <span id="ule-status" style="font-size:11px;color:#9df0a0;"></span>
    `;

    document.body.append(box, tag, hud);

    hud.querySelector('#ule-save').addEventListener('click', saveForAgent);
    hud.querySelector('#ule-copy').addEventListener('click', copyJson);
    hud.querySelector('#ule-undo').addEventListener('click', undoLast);
    hud.querySelector('#ule-reset').addEventListener('click', resetAll);
    hud.querySelector('#ule-done').addEventListener('click', () => setActive(false));
  }

  function setStatus(msg, isErr = false) {
    const node = document.getElementById('ule-status');
    if (!node) return;
    node.style.color = isErr ? '#ff9d9d' : '#9df0a0';
    node.textContent = msg;
    window.clearTimeout(statusTimeout);
    if (msg) statusTimeout = window.setTimeout(() => { node.textContent = ''; }, 3500);
  }

  function updateHudCount() {
    const c = document.getElementById('ule-count');
    if (c) c.textContent = `${moves.size} moved`;
  }

  function updateHighlight(el) {
    ensureOverlay();
    if (!active || !el) {
      box.hidden = true;
      tag.hidden = true;
      const t = document.getElementById('ule-target');
      if (t) t.textContent = 'Hover any UI element';
      return;
    }
    const r = el.getBoundingClientRect();
    box.style.left = `${r.left}px`;
    box.style.top = `${r.top}px`;
    box.style.width = `${r.width}px`;
    box.style.height = `${r.height}px`;
    box.hidden = false;

    const sel = buildSelector(el);
    const label = `${sel} · ${Math.round(r.width)}×${Math.round(r.height)}`;
    tag.textContent = label;
    tag.style.left = `${Math.max(6, Math.min(window.innerWidth - 260, r.left))}px`;
    tag.style.top = `${r.top > 28 ? r.top - 24 : r.bottom + 4}px`;
    tag.hidden = false;
    const t = document.getElementById('ule-target');
    if (t) t.textContent = sel;
  }

  function buildReport() {
    const borderFrame = document.getElementById('continent-border-frame');
    return {
      savedAt: new Date().toISOString(),
      viewport: { width: window.innerWidth, height: window.innerHeight },
      submapOpen: document.body.classList.contains('continent-map-open'),
      borderStyle: borderFrame && !borderFrame.hidden ? (borderFrame.dataset.borderStyle || 'none') : 'none',
      moves: [...moves.values()],
    };
  }

  async function saveForAgent() {
    const payload = buildReport();
    const token = document.querySelector('meta[name="atlas-session-token"]')?.content || '';
    try {
      const res = await fetch('/api/ui-layout-notes', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Atlas-Session': token,
        },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) throw new Error(data.error || `HTTP ${res.status}`);
      setStatus(`Saved ${payload.moves.length} move(s) to .ui-layout-edits.json`);
    } catch (err) {
      setStatus(`Save failed: ${err.message}`, true);
    }
  }

  async function copyJson() {
    const text = JSON.stringify(buildReport(), null, 2);
    try {
      await navigator.clipboard.writeText(text);
      setStatus('Copied JSON to clipboard');
    } catch (_e) {
      setStatus('Clipboard unavailable (use Save layout)', true);
    }
  }

  function undoLast() {
    const prev = undoStack.pop();
    if (!prev) {
      setStatus('Nothing to undo');
      return;
    }
    const { selector, oldRecord } = prev;
    const el = (() => { try { return document.querySelector(selector); } catch (_e) { return null; } })();
    if (oldRecord) {
      moves.set(selector, oldRecord);
      if (el) el.style.translate = `${oldRecord.dx}px ${oldRecord.dy}px`;
    } else {
      moves.delete(selector);
      if (el) el.style.translate = '';
    }
    persistMoves();
    updateHudCount();
    if (hoveredEl) updateHighlight(hoveredEl);
    setStatus('Undid last move');
  }

  function resetAll() {
    for (const sel of moves.keys()) {
      try {
        const el = document.querySelector(sel);
        if (el) el.style.translate = '';
      } catch (_e) {}
    }
    moves.clear();
    undoStack = [];
    persistMoves();
    updateHudCount();
    if (hoveredEl) updateHighlight(hoveredEl);
    setStatus('Reset all layout moves');
  }

  function setActive(on) {
    ensureOverlay();
    active = Boolean(on);
    hud.hidden = !active;
    if (!active) {
      hoveredEl = null;
      childHistory = [];
      dragging = null;
      updateHighlight(null);
    } else {
      updateHudCount();
    }
    document.body.classList.toggle('ui-layout-edit-mode', active);
    if (ribbonBtn) ribbonBtn.setAttribute('aria-pressed', String(active));
  }

  function stepParent() {
    if (!hoveredEl || !hoveredEl.parentElement) return;
    const next = hoveredEl.parentElement;
    if (next === document.body || next === document.documentElement) return;
    const r = next.getBoundingClientRect();
    if (r.width >= window.innerWidth * 0.96 && r.height >= window.innerHeight * 0.96) return;
    childHistory.push(hoveredEl);
    hoveredEl = next;
    updateHighlight(hoveredEl);
  }

  function stepChild() {
    if (childHistory.length) {
      hoveredEl = childHistory.pop();
      updateHighlight(hoveredEl);
    }
  }

  function onPointerMove(e) {
    if (!active) return;
    if (dragging) {
      const dx = Math.round(dragging.startDx + (e.clientX - dragging.startX));
      const dy = Math.round(dragging.startDy + (e.clientY - dragging.startY));
      dragging.curDx = dx;
      dragging.curDy = dy;
      dragging.el.style.translate = `${dx}px ${dy}px`;
      updateHighlight(dragging.el);
      e.preventDefault();
      e.stopImmediatePropagation();
      return;
    }
    const target = pickElementAt(e.clientX, e.clientY);
    if (target !== hoveredEl) {
      hoveredEl = target;
      childHistory = [];
      updateHighlight(hoveredEl);
    }
  }

  function onPointerDown(e) {
    if (!active || e.button !== 0) return;
    if (e.target.closest?.('#ui-layout-editor-hud, #btn-ribbon-layout-edit')) return;
    const target = hoveredEl || pickElementAt(e.clientX, e.clientY);
    if (!target) return;
    e.preventDefault();
    e.stopImmediatePropagation();

    const sel = buildSelector(target);
    const existing = moves.get(sel) || null;
    const curDx = existing ? existing.dx : 0;
    const curDy = existing ? existing.dy : 0;
    const curRect = target.getBoundingClientRect();
    const origRect = existing ? existing.origRect : roundRect({
      left: curRect.left - curDx,
      top: curRect.top - curDy,
      width: curRect.width,
      height: curRect.height,
    });

    dragging = {
      el: target,
      selector: sel,
      label: describeEl(target),
      existing: existing ? { ...existing } : null,
      origRect,
      startX: e.clientX,
      startY: e.clientY,
      startDx: curDx,
      startDy: curDy,
      curDx,
      curDy,
    };
  }

  function onPointerUp(e) {
    if (!active || !dragging) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    const d = dragging;
    dragging = null;
    if (d.curDx === d.startDx && d.curDy === d.startDy) return;

    undoStack.push({ selector: d.selector, oldRecord: d.existing });
    const rectNow = d.el.getBoundingClientRect();
    const rec = {
      selector: d.selector,
      label: d.label,
      dx: d.curDx,
      dy: d.curDy,
      origRect: d.origRect,
      newRect: roundRect(rectNow),
      edges: computeEdges(rectNow),
    };
    moves.set(d.selector, rec);
    persistMoves();
    updateHudCount();
    updateHighlight(d.el);
  }

  function onKeyDown(e) {
    if (e.key === 'F9' && !e.ctrlKey && !e.altKey && !e.metaKey && !e.shiftKey) {
      const target = e.target;
      const tagName = target?.tagName?.toUpperCase?.() || '';
      if (tagName === 'INPUT' || tagName === 'TEXTAREA' || tagName === 'SELECT' || target?.isContentEditable) {
        return;
      }
      e.preventDefault();
      e.stopImmediatePropagation();
      if (!active) {
        loadMoves();
        applySavedMoves();
      }
      setActive(!active);
      return;
    }
    if (!active) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopImmediatePropagation();
      setActive(false);
    } else if (e.key === '[' && !dragging) {
      e.preventDefault();
      stepParent();
    } else if (e.key === ']' && !dragging) {
      e.preventDefault();
      stepChild();
    }
  }

  function onWheel(e) {
    if (!active || !e.altKey || dragging) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    if (e.deltaY < 0) stepParent();
    else if (e.deltaY > 0) stepChild();
  }

  function init() {
    // Dormant & invisible until toggled via F9 (no ribbon button, no startup transforms).
    document.addEventListener('pointermove', onPointerMove, true);
    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('pointerup', onPointerUp, true);
    document.addEventListener('keydown', onKeyDown, true);
    document.addEventListener('wheel', onWheel, { capture: true, passive: false });
    document.addEventListener('click', e => {
      if (!active) return;
      if (e.target.closest?.('#ui-layout-editor-hud')) return;
      e.preventDefault();
      e.stopImmediatePropagation();
    }, true);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
