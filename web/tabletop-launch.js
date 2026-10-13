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
  window.CartoVoxTabletop = {async open({scene = '', document = 'composition', players = false, world = '', channel = '', floor = null, beforeOpen = null} = {}) {
    const query = new URLSearchParams({scene, document, players: players ? '1' : '0', world_id: world, channel});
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
  }};
  document.addEventListener('click', event => {
    const button = event.target.closest('[data-open-tabletop]');
    if (!button) return;
    event.preventDefault();
    const world = button.dataset.tabletopWorld || (button.hasAttribute('data-tabletop-current-world') && typeof state !== 'undefined' ? state.activeWorldId || '' : '');
    window.CartoVoxTabletop.open({scene: button.dataset.openTabletop || '', world}).catch(error => {
      const status = document.getElementById('scene-status') || (button.hasAttribute('data-tabletop-current-world')
        ? document.getElementById('campaign-status') : button.dataset.tabletopWorld ? document.getElementById('region-project-status') : null);
      if (status) status.textContent = error.message;
      else window.alert(error.message);
    });
  });
}());
