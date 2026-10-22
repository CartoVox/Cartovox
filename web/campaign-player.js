/* The live player handout is isolated from this joined-session shell. */
(function () {
  'use strict';
  const node = id => document.getElementById(id);
  let version = '', timer = null, ended = false, messages = {}, readVersion = 0, stream = null;
  const t = key => messages[key] || key;
  function screen(name) {
    for (const id of ['campaign-join', 'campaign-ended', 'campaign-live']) node(id).hidden = id !== name;
  }
  function blank() { node('campaign-live').src = 'about:blank'; version = ''; }
  function close() { ended = true; clearTimeout(timer); stream?.close(); stream = null; blank(); screen('campaign-ended'); }
  async function read() {
    const mine = ++readVersion;
    clearTimeout(timer);
    try {
      const response = await fetch('state');
      if (ended || mine !== readVersion) return;
      if ([404, 410].includes(response.status)) return close();
      if (response.status === 401) { blank(); screen('campaign-join'); return; }
      const data = await response.json();
      if (ended || mine !== readVersion) return;
      if (!response.ok) throw Error(data.error || t('The game master’s computer did not answer.'));
      if (version !== data.version) {
        version = data.version;
        node('campaign-live').src = 'handout?v=' + encodeURIComponent(version);
      }
      screen('campaign-live'); node('campaign-status').textContent = '';
      if (!stream) {
        stream = new EventSource('events');
        stream.addEventListener('closed', close);
      }
    } catch (error) {
      if (ended || mine !== readVersion) return;
      blank(); screen('campaign-live'); node('campaign-status').textContent = error.message;
    }
    if (!ended) timer = setTimeout(read, 3000);
  }
  node('campaign-join-form').addEventListener('submit', async event => {
    event.preventDefault();
    const button = event.submitter; if (button) button.disabled = true;
    try {
      const response = await fetch('join', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({name: node('campaign-name').value, color: node('campaign-color').value})});
      const data = await response.json();
      if (!response.ok) throw Error(data.error || t('The game master’s computer did not answer.'));
      await read();
    } catch (error) { node('campaign-status').textContent = error.message; }
    finally { if (button) button.disabled = false; }
  });
  window.addEventListener('pagehide', () => { ended = true; clearTimeout(timer); stream?.close(); });
  fetch('locale.json').then(response => response.json()).then(data => {
    messages = data.messages || {};
    document.querySelectorAll('[data-i18n]').forEach(el => { el.textContent = t(el.dataset.i18n); });
    node('campaign-live').title = t('Player atlas');
  }).catch(() => {});
  read();
}());
