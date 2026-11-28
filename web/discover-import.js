const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
  ?? key.replace(/\{(\w+)\}/g, (_, name) => String(values[name] ?? ''));

async function post(path, body) {
  const response = await fetch(path, {method: 'POST', headers: {
    'Content-Type': 'application/json',
    'X-Atlas-Session': document.querySelector('meta[name="atlas-session-token"]')?.content || '',
  }, body: JSON.stringify(body)});
  const result = await response.json();
  if (!response.ok) {
    const message = globalThis.AtlasInterfaceLanguage?.say?.(result.i18n?.error, result.error);
    throw new Error(message || result.error || t('This Discover submission could not be read.'));
  }
  return result;
}

function encoded(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(',')[1]);
    reader.onerror = () => reject(new Error(t('This Discover submission could not be read.')));
    reader.readAsDataURL(file);
  });
}

export function openShared(trigger, context) {
  if (document.getElementById('discover-import')) return;
  if (!document.querySelector('link[data-discover-share-css]')) {
    const sheet = document.createElement('link');
    sheet.rel = 'stylesheet'; sheet.href = '/discover-share.css'; sheet.dataset.discoverShareCss = '';
    document.head.append(sheet);
  }
  const dialog = document.createElement('dialog');
  dialog.id = 'discover-import';
  dialog.setAttribute('aria-labelledby', 'discover-import-title');
  dialog.innerHTML = `<header><h2 id="discover-import-title"></h2><button type="button" class="btn btn-ghost" data-panel-close>×</button></header>
    <label><span></span> <input type="file" accept=".cvxshare"></label>
    <section hidden><h3></h3><p class="share-credit"></p><p class="share-pitch"></p><p class="share-special"></p><div class="share-pictures"></div></section>
    <label class="share-world" hidden><span></span> <select></select></label>
    <p role="status" aria-live="polite"></p><button type="button" class="btn btn-primary" data-open-share disabled></button>`;
  const find = selector => dialog.querySelector(selector);
  const worldLabel = find('.share-world'), world = find('select');
  worldLabel.querySelector('span').textContent = t('Choose a world');
  const file = find('input'), preview = find('section'), status = find('[role="status"]');
  const close = find('[data-panel-close]'), use = find('[data-open-share]');
  find('h2').textContent = t('Open a shared file');
  find('label span').textContent = t('Choose a .cvxshare file');
  close.setAttribute('aria-label', t('Close shared file'));
  use.textContent = t('Use this');
  let serial = 0, payload = '', item = null, opening = false, restoreFocus = true;
  file.addEventListener('change', async () => {
    const attempt = ++serial;
    preview.hidden = true; worldLabel.hidden = true; world.replaceChildren(); use.disabled = true; payload = ''; item = null; status.textContent = '';
    const selected = file.files?.[0];
    if (!selected) return;
    try {
      if (selected.size > 6 * 1024 * 1024) throw new Error(t('This Discover submission exceeds the size limit.'));
      const data = await encoded(selected);
      const info = await post('/api/discover/open-share', {action: 'preview', file: data});
      if (serial !== attempt || !dialog.open) return;
      payload = data; item = info;
      find('h3').textContent = info.title;
      find('.share-credit').textContent = info.credit
        ? t('Shared by {name}. This file is not from CartoVox.', {name: info.credit})
        : t('Shared without a name. This file is not from CartoVox.');
      find('.share-pitch').textContent = info.pitch;
      find('.share-special').textContent = info.special;
      const labels = {map:'Map', globe:'Globe', plate:'Atlas plate', card:'World card'};
      find('.share-pictures').replaceChildren(...Object.entries(info.pictures).map(([key, data]) => {
        const img = document.createElement('img');
        img.src = 'data:image/webp;base64,' + data; img.alt = t(labels[key]); return img;
      }));
      preview.hidden = false;
      const needsWorld = ['tabletop', 'style'].includes(info.kind);
      if (needsWorld) {
        const response = await fetch('/api/worlds');
        if (!response.ok) throw new Error(t('Open a saved world first.'));
        const listing = await response.json();
        if (attempt !== serial || !dialog.open) return;
        for (const saved of listing.worlds || []) {
          if (!saved.ready) continue;
          world.add(new Option(saved.name || saved.id, saved.id));
        }
        if ([...world.options].some(option => option.value === context.activeWorld())) world.value = context.activeWorld();
        worldLabel.hidden = false;
      }
      status.textContent = needsWorld && !world.value ? t('Open a saved world first.') : '';
      use.disabled = needsWorld && !world.value;
      use.textContent = t(info.kind === 'style' ? 'Preview style' : 'Open locally');
    } catch (error) { if (attempt === serial) status.textContent = error.message; }
  });
  use.addEventListener('click', async () => {
    if (!payload || !item || opening) return;
    opening = true; use.disabled = true; file.disabled = true; close.disabled = true;
    try {
      if (['world', 'flat', 'region', 'disc', 'style'].includes(item.kind)) await context.prepareWorld();
      const target = worldLabel.hidden ? context.activeWorld() : world.value;
      if (item.kind === 'style' && target !== context.activeWorld()) {
        await context.openWorld(target);
        if (context.activeWorld() !== target) throw new Error(t('Open a saved world first.'));
      }
      const result = await post('/api/discover/open-share', {action:'open', file:payload, world_id:target || ''});
      if (result.world_id) {
        const options = {kind:'generation', startText:t('Building {name}…', {name:item.title})};
        if (result.region_recipe) {
          options.reveal = true;
          options.onComplete = async job => {
            const id = job.world_id || result.world_id;
            try {
              const region = await post('/api/worlds/' + encodeURIComponent(id) + '/region-world', result.region_recipe);
              if (region.status !== 'ready') context.startJob(region.world_id || id, {kind:'region_map'});
            } catch (error) { context.notify(error.message); }
          };
        }
        context.startJob(result.world_id, options);
        restoreFocus = false;
        dialog.close();
      } else if (result.style_file) {
        restoreFocus = false;
        dialog.close();
        await globalThis.AtlasStylePacks.instance.open({trigger, file:result.style_file});
      } else {
        await context.openPage(result.url);
        restoreFocus = false;
        dialog.close();
      }
    } catch (error) { status.textContent = error.message; }
    finally { opening = false; use.disabled = false; file.disabled = false; close.disabled = false; }
  });
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('cancel', event => { if (opening) event.preventDefault(); });
  dialog.addEventListener('close', () => { serial++; dialog.remove(); if (restoreFocus) trigger.focus(); });
  document.body.append(dialog);
  dialog.showModal();
  file.focus();
}
