import {zipStored} from './cartovox-city-art-png.js';

const t = key => globalThis.AtlasInterfaceLanguage?.t?.(key) || globalThis.__atlasInterfaceLanguage?.t?.(key) || key;

async function request(body) {
  const reply = await fetch('/api/discover/share', {method: 'POST', headers: {
    'Content-Type': 'application/json', 'X-Atlas-Session': document.querySelector('meta[name="atlas-session-token"]')?.content || '',
  }, body: JSON.stringify(body)});
  const data = await reply.json();
  if (!reply.ok) throw new Error(data.error || t('Discover could not be read.'));
  return data;
}

export async function share(source, trigger) {
  if (document.getElementById('discover-share')) return;
  if (!document.querySelector('link[data-discover-share-css]')) {
    const css = document.createElement('link');
    css.rel = 'stylesheet'; css.href = '/discover-share.css'; css.dataset.discoverShareCss = '';
    document.head.append(css);
  }
  const dialog = document.createElement('dialog');
  dialog.id = 'discover-share';
  dialog.setAttribute('aria-labelledby', 'discover-share-title');
  function add(parent, tag, words) {
    const element = document.createElement(tag);
    if (words) element.textContent = t(words);
    parent.append(element);
    return element;
  }
  const header = add(dialog, 'header');
  add(header, 'h2', 'Share to Discover').id = 'discover-share-title';
  const close = add(header, 'button');
  close.type = 'button'; close.textContent = '×'; close.className = 'btn btn-ghost';
  close.dataset.panelClose = ''; close.setAttribute('aria-label', t('Close Share to Discover'));
  close.onclick = () => dialog.close();
  dialog.addEventListener('close', () => { dialog.remove();
    const target = trigger?.getClientRects().length ? trigger : trigger?.closest('.world-card')?.querySelector('[data-card-more]');
    target?.focus(); }, {once: true});
  const help = add(dialog, 'p', 'Save a file and post it in the CartoVox Discord for the owner to review.');
  help.append(' ');
  const discord = add(help, 'a', 'Discord');
  discord.href = 'https://discord.gg/Y5aRPkk8g2'; discord.target = '_blank'; discord.rel = 'noopener noreferrer';
  const status = add(dialog, 'p', 'Loading…'); status.setAttribute('role', 'status');
  document.body.append(dialog); dialog.showModal();

  function editor(data) {
    status.textContent = '';
    const form = add(dialog, 'form');
    function field(key, tag, max, value = '') {
      const label = add(form, 'label', key);
      const input = add(label, tag);
      input.maxLength = max; input.required = key !== 'Credit name (optional)'; input.value = value;
      return input;
    }
    const title = field('Title', 'input', 80, data.title);
    const pitch = field('Pitch', 'textarea', 240);
    pitch.placeholder = t('A sea without a horizon.');
    const special = field('What makes it special?', 'textarea', 500);
    special.placeholder = t('Describe what another author can explore or change.');
    const credit = field('Credit name (optional)', 'input', 80);
    const contents = add(form, 'details');
    add(contents, 'summary', 'Preview file contents');
    const pre = add(contents, 'pre');
    const figures = add(contents, 'div'); figures.className = 'share-pictures';
    const files = Object.entries(data.pictures).map(([key, value]) => {
      const figure = add(figures, 'figure');
      const image = add(figure, 'img'); image.alt = ''; image.src = 'data:image/webp;base64,' + value;
      const name = key + '.webp'; add(figure, 'figcaption').textContent = name;
      return {name, bytes: Uint8Array.from(atob(value), c => c.charCodeAt(0))};
    });
    const rights = add(form, 'label'); rights.className = 'share-consent';
    const consent = add(rights, 'input'); consent.type = 'checkbox'; consent.required = true;
    rights.append(t('I agree to inclusion in CartoVox and to display of the credit I entered.'));
    const save = add(form, 'button', 'Save .cvxshare file'); save.className = 'btn btn-primary';
    const manifest = () => ({format:'cvxshare', version:1, kind:data.kind, title:title.value.trim(),
      pitch:pitch.value.trim(), special:special.value.trim(), credit:credit.value.trim(),
      consent:consent.checked, recipe:data.recipe});
    function update() {
      pre.textContent = 'submission.json\n' + JSON.stringify(manifest(), null, 2);
      save.disabled = !consent.checked || !title.value.trim() || !pitch.value.trim() || !special.value.trim();
    }
    form.addEventListener('input', update); update();
    form.addEventListener('submit', async event => {
      event.preventDefault(); save.disabled = true;
      try {
        const record = await request({action:'manifest', manifest:manifest()});
        const bytes = new TextEncoder().encode(JSON.stringify(record));
        const blob = new Blob(zipStored([{name:'submission.json', bytes}, ...files]), {type:'application/zip'});
        const link = document.createElement('a');
        link.download = (record.title.replace(/[^\p{L}\p{N}._-]+/gu,'-').replace(/^[-.]+|[-.]+$/g,'') || 'Discover') + '.cvxshare';
        link.href = URL.createObjectURL(blob); dialog.append(link); link.click(); link.remove();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
        status.textContent = t('Submission file saved.');
      } catch (error) { status.textContent = error.message; }
      finally { update(); }
    });
    title.focus();
  }

  try {
    const body = typeof source === 'function' ? await source() : source;
    const data = await request(body);
    if (!dialog.open) return;
    if (data.scenes) {
      if (!data.scenes.length) { status.textContent = t('Choose a saved scene for this submission.'); return; }
      const label = add(dialog, 'label', 'Scene');
      const choose = add(label, 'select');
      choose.append(new Option(t('Choose a scene'), ''));
      for (const scene of data.scenes) choose.append(new Option(scene.name, scene.id));
      status.textContent = '';
      choose.onchange = async () => {
        if (!choose.value) return;
        choose.disabled = true;
        try { const result = await request({...body, scene_id:choose.value}); label.remove(); editor(result); }
        catch (error) { status.textContent = error.message; choose.disabled = false; }
      };
    } else editor(data);
  } catch (error) { status.textContent = error.message; }
}
