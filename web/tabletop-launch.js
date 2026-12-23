/* The GM desk is an app workspace; only the player display opens a window. */
(function () {
  'use strict';
  const t = key => window.__atlasInterfaceLanguage?.t(key) || key;
  function bridge() {
    for (const candidate of [window, window.parent]) {
      try { if (candidate.pywebview?.api?.open_tabletop) return candidate.pywebview.api; } catch (_) { /* another origin */ }
    }
    return null;
  }
  window.CartoVoxTabletop = {async open({scene = '', document = 'composition', players = false, world = '', channel = '', floor = null, campaign = '', beforeOpen = null} = {}) {
    const query = new URLSearchParams({scene, document, players: players ? '1' : '0'});
    // A scene with no world (or no player channel yet) leaves the field out
    // rather than opening the desk on an empty world_id=.
    if (world) query.set('world_id', world);
    if (channel) query.set('channel', channel);
    // The campaign whose desk opened it (campaign.js): a table with none takes it.
    if (campaign) query.set('campaign', campaign);
    if (floor !== null) query.set('floor', floor);
    const address = '/tabletop.html?' + query;
    if (!players) {
      if (beforeOpen && !await beforeOpen()) throw Error(t('Save the open scene before opening the tabletop.'));
      if (window.CartoVoxHost) {
        if (!await window.CartoVoxHost.navigate(address)) throw Error(t('Save or cancel the open tabletop edits before switching tables.'));
      } else if (window.CartoVoxPage) {
        if (!await window.CartoVoxPage.go(address)) throw Error(t('Save or cancel the open tabletop edits before switching tables.'));
      } else window.location.assign(address);
      return;
    }
    const api = bridge();
    // Reserve the browser window within the click gesture, before saving.
    const popup = api ? null : window.open('about:blank', '_blank');
    if (!api && !popup) throw Error(t('Allow a new window for CartoVox, then try again.'));
    try {
      if (beforeOpen && !await beforeOpen()) throw Error(t('Save the open scene before opening the tabletop.'));
      if (api) {
        const result = await api.open_tabletop(scene, document, players, world, channel, floor);
        if (!result.ok) throw Error(result.error || t('The tabletop did not open.'));
      } else {
        popup.location.replace(address);
      }
    } catch (error) { popup?.close(); throw error; }
  },
  // An invitation link's QR code (rows of '1' dark modules, from the
  // server) as an SVG with its quiet zone: the tabletop and Campaign
  // invitations both show it, dark on light in every theme so cameras read it.
  inviteCode(rows) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), size = rows.length + 8;
    svg.setAttribute('viewBox', `0 0 ${size} ${size}`); svg.setAttribute('shape-rendering', 'crispEdges');
    const paper = document.createElementNS(svg.namespaceURI, 'rect'); paper.setAttribute('width', size); paper.setAttribute('height', size); paper.setAttribute('class', 'invite-qr-paper');
    const ink = document.createElementNS(svg.namespaceURI, 'path'); ink.setAttribute('class', 'invite-qr-ink');
    ink.setAttribute('d', rows.flatMap((row, y) => [...row].map((bit, x) => bit === '1' ? `M${x + 4} ${y + 4}h1v1h-1z` : '')).join(''));
    svg.append(paper, ink);
    return svg;
  }};
  document.addEventListener('click', event => {
    const button = event.target.closest('[data-open-tabletop]');
    if (!button) return;
    event.preventDefault();
    const world = button.dataset.tabletopWorld || (button.hasAttribute('data-tabletop-current-world') && typeof state !== 'undefined' ? state.activeWorldId || '' : '');
    window.CartoVoxTabletop.open({scene: button.dataset.openTabletop || '', world, campaign: button.dataset.tabletopCampaign || ''}).catch(error => {
      const status = document.getElementById('scene-status') || (button.hasAttribute('data-tabletop-current-world')
        ? document.getElementById('campaign-status') : button.dataset.tabletopWorld ? document.getElementById('region-project-status') : null);
      if (status) status.textContent = error.message;
      else {
        let fallback = document.getElementById('tabletop-launch-status');
        if (!fallback) {
          fallback = document.createElement('p');
          fallback.id = 'tabletop-launch-status';
          fallback.setAttribute('role', 'status');
          document.body.append(fallback);
        }
        fallback.textContent = error.message;
      }
    });
  });
}());
