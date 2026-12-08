/* Preflight a job whose controls do not already have a live estimate. */
(function () {
  'use strict';

  function text(cost, field = 'text') {
    return globalThis.AtlasInterfaceLanguage?.say?.(cost?.i18n?.[field], cost?.[field]) ?? cost?.[field] ?? '';
  }

  function display(node, value = '') {
    if (!node) return;
    node.textContent = value;
    node.hidden = !value;
  }

  async function start(send, payload, show) {
    const review = await send({ ...payload, estimate_only: true });
    if (!review.ok || !review.body.cost) {
      show('');
      return review;
    }
    show(text(review.body.cost));
    // Give the estimate a paint before starting work. A hidden app window
    // can stop receiving animation frames while a command is in flight.
    await new Promise(resolve => {
      const timer = setTimeout(resolve, 100);
      globalThis.requestAnimationFrame?.(() => globalThis.requestAnimationFrame(() => {
        clearTimeout(timer);
        resolve();
      }));
    });
    return send(payload);
  }

  async function send(fetch, request, payload, show) {
    return (await start(async asked => {
      const response = await request(asked, (url, options) =>
        fetch(asked.estimate_only ? `${url}?estimate=1` : url, options));
      return { ok: response.ok, body: await response.clone().json(), response };
    }, payload, show)).response;
  }

  globalThis.AtlasJobCosts = Object.freeze({ display, start, send, text });
}());
