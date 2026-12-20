/*
 * CartoVox storage manager.
 *
 * Shows where CartoVox-owned bytes live (simulation, author content, plates,
 * rebuildable display cache, exports, revisions, backups, trash) and lets the
 * author reclaim only the rebuildable display cache after a preview. Uses the
 * repository's dual-loading contract: a classic browser script publishes one
 * frozen CartoVox* global; CommonJS receives the same factory for DOM-free tests.
 *
 * Nothing here can touch simulated fields or author content: the server
 * refuses those categories, and the client only ever sends the categories the
 * preview offered.
 */
(function (root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasStorageManager = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function formatBytes(value, formatting) {
    if (formatting && typeof formatting.bytes === 'function') {
      return formatting.bytes(Number(value) || 0);
    }
    const bytes = Number(value) || 0;
    if (bytes < 1000) return `${bytes} B`;
    if (bytes < 1e6) return `${Math.round(bytes / 1e3)} KB`;
    if (bytes < 1e9) return `${decimalText((bytes / 1e6).toFixed(1))} MB`;
    return `${decimalText((bytes / 1e9).toFixed(1))} GB`;
  }

  // Pure: derive the rows the breakdown table shows from a server report.
  function summaryRows(report) {
    if (!report || !report.totals) return [];
    const order = report.category_order || Object.keys(report.totals);
    const rows = order.map(key => ({
      key,
      label: (report.category_labels && report.category_labels[key]) || key,
      bytes: Number(report.totals[key]?.bytes || 0),
      files: Number(report.totals[key]?.files || 0),
      evictable: (report.evictable_categories || []).includes(key),
    }));
    const owned = report.owned || {};
    [['world_collection', 'World collection cards and archives'],
     ['trash', 'Trash (recoverable deletions)'],
     ['geologic_histories', 'Deep Time histories'],
     ['update_downloads', 'Downloaded updates'],
     ['logs', 'Logs'],
     ['support_bundles', 'Support bundles']].forEach(([key, label]) => {
      if (owned[key] && owned[key].path_exists) {
        rows.push({ key, label, bytes: Number(owned[key].bytes || 0),
                    files: Number(owned[key].files || 0), evictable: false });
      }
    });
    return rows;
  }

  function create(context) {
    const doc = context.document;
    const request = context.request;
    const formatting = context.formatting || null;
    const logError = context.logError || (() => {});
    // Removing cache files is a deletion, previewed or not. Without a
    // dialog to ask, the answer is "no".
    const requestConfirmation = context.requestConfirmation || (async () => false);
    let disposed = false;
    let plan = null;
    let listeners = [];
    // The controls live in the Settings markup, which mounts on first open
    // and may mount again; `init()` runs each time and binds each node once.
    let bound = new WeakMap();

    // DOM-free tests have no window; the task simply runs there.
    const trackWork = (task, options) => Helpers.trackWork(task, options, doc);

    function element(id) { return doc.getElementById(id); }

    function listen(target, event, handler) {
      if (!target) return;
      const events = bound.get(target) || new Set();
      if (events.has(event)) return;
      bound.set(target, events.add(event));
      target.addEventListener(event, handler);
      listeners.push(() => target.removeEventListener(event, handler));
    }

    function say(message, isError = false) {
      const status = element('storage-status');
      if (!status) return;
      status.textContent = message;
      status.classList.toggle('is-error', Boolean(isError));
    }

    function renderTable(report) {
      const host = element('storage-breakdown');
      if (!host) return;
      host.replaceChildren();
      summaryRows(report).forEach(row => {
        const line = doc.createElement('div');
        line.className = 'settings-path-row storage-row';
        line.dataset.storageCategory = row.key;
        const name = doc.createElement('span');
        name.textContent = t(row.label);
        const size = doc.createElement('code');
        size.textContent = `${formatBytes(row.bytes, formatting)} · ${row.files === 1 ? t('1 file') : t('{count} files', { count: row.files })}`;
        line.append(name, size);
        host.appendChild(line);
      });
      const disk = report.disk || {};
      const measured = element('storage-measured');
      if (measured) measured.textContent = t('Measured {time}', {
        time: new Date().toLocaleString(doc.documentElement?.lang || undefined) });
      const total = element('storage-library-total');
      if (total) {
        total.textContent = t('Library: {size}', { size: formatBytes(report.library_bytes, formatting) })
          + (disk.available ? ` · ${t('{free} free of {total}', { free: formatBytes(disk.free_bytes, formatting), total: formatBytes(disk.total_bytes, formatting) })}` : '');
      }
      const cache = report.cache || {};
      const cacheNote = element('storage-cache-note');
      if (cacheNote) {
        cacheNote.textContent = cache.over_budget_bytes > 0
          ? t('{size} of rebuildable display cache — {over} over your retention limit', {
            size: formatBytes(cache.bytes, formatting), over: formatBytes(cache.over_budget_bytes, formatting) })
          : t('{size} of rebuildable display cache — within your retention limit', {
            size: formatBytes(cache.bytes, formatting) });
      }
      const policy = report.policy || {};
      const size = element('storage-cache-max-mb');
      if (size && policy.cache_max_bytes) {
        size.value = String(Math.round(policy.cache_max_bytes / (1024 * 1024)));
      }
      const age = element('storage-cache-max-age');
      if (age && policy.cache_max_age_days) age.value = String(policy.cache_max_age_days);
      const auto = element('storage-auto-evict');
      if (auto) auto.checked = policy.auto_evict !== false;
      const backups = element('storage-backups-include-cache');
      if (backups) backups.checked = Boolean(policy.backups_include_cache);
    }

    async function load() {
      if (disposed) return null;
      say(t('Measuring local storage…'));
      try {
        const response = await request('/api/storage');
        const report = await response.json();
        if (!response.ok) throw new Error(report.error || t('Could not read storage'));
        renderTable(report);
        say('');
        return report;
      } catch (error) {
        logError('Storage report failed:', error);
        say(t('Could not measure storage: {reason}', { reason: error.message }), true);
        return null;
      }
    }

    async function savePolicy() {
      const size = Number(element('storage-cache-max-mb')?.value);
      const age = Number(element('storage-cache-max-age')?.value);
      const body = {
        auto_evict: Boolean(element('storage-auto-evict')?.checked),
        backups_include_cache: Boolean(
          element('storage-backups-include-cache')?.checked),
      };
      if (Number.isFinite(size) && size > 0) body.cache_max_bytes = Math.round(size * 1024 * 1024);
      if (Number.isFinite(age) && age > 0) body.cache_max_age_days = Math.round(age);
      try {
        // The other storage actions narrate themselves on the status line;
        // this one said nothing until the answer came back.
        const result = await trackWork(async () => {
          const response = await request('/api/storage/policy', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
          });
          const answer = await response.json();
          if (!response.ok) throw new Error(answer.error || t('Could not save'));
          return answer;
        }, { control: element('btn-storage-save-policy'), working: 'Saving…', notice: false });
        say(t('Retention preference saved. Cache beyond the limit is trimmed automatically.'));
        return result.policy;
      } catch (error) {
        say(t('Could not save the retention preference: {reason}', { reason: error.message }), true);
        return null;
      }
    }

    function renderPreview(candidate) {
      const host = element('storage-preview');
      const confirm = element('btn-storage-cleanup');
      if (!host) return;
      host.replaceChildren();
      plan = candidate;
      if (!candidate || !candidate.entry_count) {
        const empty = doc.createElement('p');
        empty.className = 'settings-hint';
        empty.textContent = t('No rebuildable display cache to remove.');
        host.appendChild(empty);
        if (confirm) confirm.disabled = true;
        return;
      }
      const summary = doc.createElement('p');
      summary.className = 'settings-hint';
      const worlds = candidate.world_ids.length;
      const values = { count: candidate.entry_count, size: formatBytes(candidate.total_bytes, formatting), worlds };
      summary.textContent = `${candidate.entry_count === 1
        ? (worlds === 1 ? t('1 file, {size} across 1 world.', values) : t('1 file, {size} across {worlds} worlds.', values))
        : (worlds === 1 ? t('{count} files, {size} across 1 world.', values) : t('{count} files, {size} across {worlds} worlds.', values))} `
        + Object.values(candidate.recoverability || {}).map(text => t('Recovery: {text}.', { text })).join(' ');
      host.appendChild(summary);
      const list = doc.createElement('ul');
      list.className = 'storage-preview-list';
      candidate.entries.slice(0, 60).forEach(entry => {
        const item = doc.createElement('li');
        item.textContent = `${entry.world_id}/${entry.path} · ${formatBytes(entry.bytes, formatting)}`;
        list.appendChild(item);
      });
      if (candidate.entries.length > 60 || candidate.truncated) {
        const more = doc.createElement('li');
        more.textContent = t('… and {count} more', { count: candidate.entry_count - Math.min(60, candidate.entries.length) });
        list.appendChild(more);
      }
      host.appendChild(list);
      if (confirm) confirm.disabled = false;
    }

    async function preview() {
      say(t('Listing rebuildable cache files…'));
      try {
        const response = await request('/api/storage/cleanup/preview', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ categories: ['derived_cache'] }),
        });
        const candidate = await response.json();
        if (!response.ok) throw new Error(candidate.error || t('Could not preview'));
        renderPreview(candidate);
        say(candidate.entry_count
          ? t('Review the list, then choose Remove display cache.')
          : t('Nothing to remove.'));
        return candidate;
      } catch (error) {
        say(t('Could not preview the cleanup: {reason}', { reason: error.message }), true);
        return null;
      }
    }

    async function cleanup() {
      if (!plan || !plan.plan_token) {
        say(t('Preview the cleanup first.'), true);
        return null;
      }
      const count = Number(plan.entry_count) || 0;
      const confirmed = await requestConfirmation({
        eyebrow: 'Storage',
        title: count === 1 ? t('Remove 1 cached display file?') : t('Remove {count} cached display files?', { count }),
        description: t('{size} of rebuildable display cache is deleted. Simulation data, maps, lore and manuscripts are untouched; views rebuild their cache the next time they open.', { size: formatBytes(plan.total_bytes, formatting) }),
        confirmLabel: 'Remove display cache',
      });
      if (!confirmed) {
        say(t('Nothing removed.'));
        return null;
      }
      say(t('Removing the previewed display cache…'));
      try {
        const response = await request('/api/storage/cleanup', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            plan_token: plan.plan_token, categories: plan.categories,
            world_ids: plan.world_ids, older_than_days: plan.older_than_days,
          }),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || t('Could not remove'));
        renderPreview(null);
        await load();
        say(result.removed_files === 1
          ? t('Removed 1 file ({size}). Views rebuild their cache the next time they open.', { size: formatBytes(result.removed_bytes, formatting) })
          : t('Removed {count} files ({size}). Views rebuild their cache the next time they open.', { count: result.removed_files, size: formatBytes(result.removed_bytes, formatting) }));
        return result;
      } catch (error) {
        say(`${error.message}`, true);
        return null;
      }
    }

    function init() {
      const disclosure = element('storage-disclosure');
      listen(disclosure, 'toggle', () => {
        if (disclosure.open) load();
      });
      listen(element('btn-storage-refresh'), 'click', () => load());
      listen(element('btn-storage-preview'), 'click', () => preview());
      listen(element('btn-storage-cleanup'), 'click', () => cleanup());
      listen(element('btn-storage-save-policy'), 'click', () => savePolicy());
      return controller;
    }

    function dispose() {
      disposed = true;
      listeners.forEach(remove => remove());
      listeners = [];
      bound = new WeakMap();
    }

    const controller = { init, load, preview, cleanup, savePolicy, dispose,
                         currentPlan: () => plan };
    return controller;
  }

  return { create, summaryRows, formatBytes };
}));
