'use strict';
/* The players' view of a scene: the saved map, rendered as the Studio's
   preview is, with the fog of war painted opaque over it (world/scene_fog.py).
   It follows the game master's reveals by asking for the fog every moment,
   and redraws the map when a new version of it is saved. */
(function () {
  const node = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const scene = params.get('scene') || '', map = params.get('document') || 'composition';
  const token = document.querySelector('meta[name="atlas-session-token"]').content;
  const paint = window.AtlasFogPaint;
  const image = node('player-map'), fog = node('player-fog'), sheet = node('player-sheet');
  const POLL_MS = 1500;
  let steps = [], fogRevision = -1, mapRevision = null, drawing = false, url = null;
  /* The status and the window's title in the reader's language
     (web/interface-language.js). That catalogue loads after this script,
     so both are said again when it arrives or the language changes. */
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  let said = ['', {}], titled = null;
  const status = (key, values = {}) => {said = [key, values]; node('player-status').textContent = key ? t(key, values) : '';};
  const title = name => {titled = name; document.title = t("Players' view · {name} · CartoVox", {name});};
  addEventListener('atlas:interface-language-changed', () => {
    status(...said);
    if (titled !== null) title(titled);
  });

  function layout() {
    if (!image.naturalWidth) return;
    const scale = Math.min(innerWidth / image.naturalWidth, innerHeight / image.naturalHeight);
    const width = Math.floor(image.naturalWidth * scale), height = Math.floor(image.naturalHeight * scale);
    sheet.style.width = width + 'px'; sheet.style.height = height + 'px';
    fog.width = width; fog.height = height;
    paint.paint(fog.getContext('2d'), width, height, steps);
  }
  async function render() {
    drawing = true;
    try {
      const saved = await fetch(`/api/scenes/${scene}/map-documents?id=${encodeURIComponent(map)}`);
      const value = await saved.json();
      if (!saved.ok) throw Error(value.error || t('The map could not be read'));
      const response = await fetch(`/api/scenes/${scene}/render-studio/preview`, {
        method: 'POST', headers: {'Content-Type': 'application/json', 'X-Atlas-Session': token},
        body: JSON.stringify(value.document.settings)});
      if (!response.ok) throw Error((await response.json().catch(() => ({}))).error || t('The map could not be drawn'));
      const next = URL.createObjectURL(await response.blob());
      await new Promise((resolve, reject) => {image.onload = resolve; image.onerror = reject; image.src = next;});
      if (url) URL.revokeObjectURL(url);
      url = next; mapRevision = value.document.revision;
      title(value.document.name);
      sheet.hidden = false; layout(); status('');
    } finally {drawing = false;}
  }
  async function poll() {
    try {
      const response = await fetch(`/api/scenes/${scene}/fog?document=${encodeURIComponent(map)}`);
      const value = await response.json();
      if (!response.ok) throw Error(value.error || t('The fog could not be read'));
      if (value.revision !== fogRevision || JSON.stringify(value.steps) !== JSON.stringify(steps)) {
        fogRevision = value.revision; steps = value.steps; layout();
      }
      if (value.map_revision !== mapRevision && !drawing) await render();
    } catch (error) {status('{error}. Trying again…', {error: error.message});}
    finally {setTimeout(poll, POLL_MS);}
  }
  if (!/^scene_[0-9a-f]{32}$/.test(scene) || !/^[a-zA-Z0-9_-]{1,80}$/.test(map)) {
    status("Open the players' view from a scene's Fog of war panel.");
    return;
  }
  // The window starts covered: nothing shows until the first fog has been read.
  paint.paint(fog.getContext('2d'), fog.width, fog.height, []);
  poll();
  addEventListener('resize', layout);
  node('player-fullscreen').addEventListener('click', () => {
    if (document.fullscreenElement) document.exitFullscreen?.();
    else document.documentElement.requestFullscreen?.();
  });
  let idle = null;
  addEventListener('pointermove', () => {
    document.body.classList.remove('player-idle');
    clearTimeout(idle); idle = setTimeout(() => document.body.classList.add('player-idle'), 2500);
  });
}());
