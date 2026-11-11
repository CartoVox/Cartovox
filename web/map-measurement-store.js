/* Revision-safe world measurement persistence. Browser copies recover failed saves. */
(function attach(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapMeasurementStore = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  function create({ request, storage, key, clean, snapshot, apply, changed }) {
    let current = null;
    let alive = true;
    const unconfirmed = new Map();
    const durability = new Map();
    const copy = value => JSON.parse(JSON.stringify(value));
    function notify(session) { if (alive && current === session) changed(); }
    function backup(world, data) {
      unconfirmed.set(world, copy(data));
      durability.set(world, false);
      try {
        if (!storage) return false;
        storage.setItem(key(world), JSON.stringify(data));
        durability.set(world, true);
        return true;
      } catch (_) { return false; }
    }
    function recall(world) {
      if (unconfirmed.has(world)) return copy(unconfirmed.get(world));
      try {
        const raw = storage?.getItem(key(world));
        if (typeof raw !== 'string') return null;
        const value = JSON.parse(raw);
        if (!value || !Array.isArray(value.items)) return null;
        const result = clean(value);
        if (result.items.length !== value.items.length) return null;
        if (result.items.some((item, index) => !Array.isArray(value.items[index].points)
            || item.points.length !== value.items[index].points.length)) return null;
        return result;
      } catch (_) { return null; }
    }
    async function api(world, body) {
      const response = await request(`/api/worlds/${encodeURIComponent(world)}/map-measurements`, body ? {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      } : {});
      const data = await response.json();
      if (!response.ok) { const error = Error(data.error || t('World measurements could not be saved.')); error.status = response.status; throw error; }
      if (data.version !== 1 || !Number.isSafeInteger(data.revision) || data.revision < 0
          || !Array.isArray(data.items) || typeof data.exists !== 'boolean') throw Error(t('Unsupported saved measurement response.'));
      return data;
    }
    function drain(session) {
      if (!session.ready || session.writing || session.error || !session.pending) return session.writing || Promise.resolve();
      session.writing = (async () => {
        while (session.pending && !session.error) {
          const data = session.pending;
          session.pending = null;
          session.saving = true; notify(session);
          try {
            const result = await api(session.world, { version: 1, revision: session.revision, ...data });
            session.revision = result.revision;
            session.exists = true;
            if (!session.pending) {
              session.recovery = null;
              if (JSON.stringify(unconfirmed.get(session.world)) === JSON.stringify(data)) {
                unconfirmed.delete(session.world); durability.delete(session.world);
              }
              try {
                if (storage?.getItem(key(session.world)) === JSON.stringify(data)) storage.removeItem(key(session.world));
              } catch (_) { /* optional backup */ }
            }
          } catch (error) {
            session.pending = session.pending || data;
            session.error = error.message;
            session.recovery = copy(session.pending);
          }
        }
      })().finally(() => { session.saving = false; session.writing = null; notify(session); });
      return session.writing;
    }
    function open(world) {
      const session = { world, ready: false, revision: 0, error: '', saving: false,
        pending: null, writing: null, recovery: null };
      current = session;
      session.loading = (async () => {
        try {
          const saved = await api(world);
          if (!alive || current !== session) return;
          const local = recall(world);
          session.durable = durability.get(world) !== false;
          session.revision = saved.revision;
          session.exists = saved.exists;
          session.ready = true;
          if (!saved.exists && local?.items.length) {
            try {
              const original = storage?.getItem(key(world));
              if (original && !storage.getItem(`${key(world)}.legacy`)) storage.setItem(`${key(world)}.legacy`, original);
            } catch (_) { /* optional original migration copy; the active copy stays recoverable */ }
            apply(local); session.pending = copy(local); session.durable = backup(world, local);
            await drain(session);
          } else {
            apply(saved);
            if (local && JSON.stringify(local) !== JSON.stringify({ sequence: saved.sequence, items: saved.items })) {
              session.recovery = local;
            }
          }
        } catch (error) { if (current === session) session.error = error.message; }
        finally { notify(session); }
      })();
      notify(session);
      return session.loading;
    }
    function ensure(world) {
      if (!world) { current = null; return Promise.resolve(); }
      return current?.world === world ? current.loading : open(world);
    }
    function save(world) {
      if (!world || !current || current.world !== world || !current.ready) return false;
      const data = copy(snapshot());
      current.pending = data;
      current.durable = backup(world, data);
      if (current.error) current.recovery = copy(data);
      drain(current);
      return true;
    }
    async function flush() {
      const session = current;
      if (!session) return;
      await session.loading;
      while (session.writing) await session.writing;
      if (session.error) throw Error(session.error);
    }
    function retry() {
      if (!current) return Promise.resolve();
      if (!current.ready) return open(current.world);
      current.error = ''; return drain(current);
    }
    async function reload(world) {
      if (!world) return ensure(world);
      if (current?.world === world && !current.ready && !current.error) return current.loading;
      const session = current;
      if (session?.world === world && session.writing) {
        await session.writing;
        if (!alive || current !== session) return;
      }
      if (!alive) return;
      return open(world);
    }
    function recover() {
      if (!current?.ready || !current.recovery) return false;
      apply(copy(current.recovery)); current.error = ''; return save(current.world);
    }
    return { ensure, save, flush, retry, reload, recover,
      status: () => current ? { world: current.world, ready: current.ready, saving: current.saving,
        exists: Boolean(current.exists), durable: current.durable !== false,
        error: current.error, recovery: Boolean(current.recovery), pending: Boolean(current.pending) } : null,
      dispose: () => { alive = false; current = null; } };
  }
  return { create };
}));
