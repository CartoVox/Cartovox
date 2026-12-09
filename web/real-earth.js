/* Both Earth cards hand their build to the ordinary generation window. */
let starting = false;

function payload(card, button) {
  const earth_mode = card.querySelector('[data-earth-mode]:checked').value;
  return {tier: button.dataset.earthTier, earth_mode,
    physical_names: earth_mode === 'observed' || card.querySelector('[data-earth-names]').checked,
    name: window.AtlasInterfaceLanguage.t('Earth'),
    memory_profile: document.getElementById('header-memory-profile')?.value || 'standard'};
}

async function send(body) {
  const url = '/api/real-earth/build' + (body.estimate_only ? '?estimate=1' : '');
  const response = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body)});
  return {ok: response.ok, body: await response.json()};
}

export async function preview(card, button) {
  const body = payload(card, button);
  const tier = body.earth_mode + '/' + body.tier;
  card.dataset.previewTier = tier;
  const result = await send({...body, estimate_only: true});
  if (!starting && card.dataset.previewTier === tier) {
    const message = result.body.cost ? window.AtlasJobCosts.text(result.body.cost, result.ok ? 'text' : 'error')
      : window.AtlasInterfaceLanguage.say(result.body.i18n?.error, result.body.error);
    window.AtlasJobCosts.display(card.querySelector('[data-earth-status]'), message);
  }
}

export async function build(card, button, {prepareWorld, startJob}) {
  if (starting) return;
  starting = true;
  const buttons = document.querySelectorAll('[data-earth-tier]');
  buttons.forEach(item => { item.disabled = true; });
  const status = card.querySelector('[data-earth-status]');
  const t = window.AtlasInterfaceLanguage.t;
  const show = value => window.AtlasJobCosts.display(status, value);
  const tier = button.dataset.earthTier;
  try {
    delete card.dataset.previewTier;
    const result = await window.AtlasJobCosts.start(send, payload(card, button), show);
    if (!result.ok || !result.body.world_id) {
      show(window.AtlasInterfaceLanguage.say(result.body.i18n?.error, result.body.error) || t('This world could not be started just now.'));
      return;
    }
    prepareWorld()?.catch?.(() => {});
    startJob(result.body.world_id, {kind: 'generation', startText: t('Setting the world in motion…'),
      subtitle: t(tier === 'quick' ? 'Quick Earth' : 'Full Earth')});
    show('');
  } catch (error) {
    show(t('This world could not be started just now.'));
  } finally {
    starting = false;
    buttons.forEach(item => { item.disabled = false; });
  }
}
