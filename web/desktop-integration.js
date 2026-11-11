/* CartoVox installed-app support and diagnostics controller. */
(function attachAtlasDesktopIntegration(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasDesktopIntegration = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function desktopIntegrationModule() {
    'use strict';

    const DESKTOP_WELCOME_KEY = 'cartovox.desktopWelcomeVersion';

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const storage = context.storage;
      /* The welcome is the illustrated tour now; the manual is still
         one click away inside it, as reference rather than a greeting. */
      const offerTour = context.offerTour || (() => false);
      const CustomEventClass = context.CustomEvent || win.CustomEvent;
      const logError = context.logError || (() => {});
      const ownedListeners = [];
      let initialized = false;
      let initPromise = null;

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        if (ownedListeners.some(listener => listener.target === target && listener.type === type)) return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      function desktopBridge() {
        return win.pywebview && win.pywebview.api ? win.pywebview.api : null;
      }

      function setDesktopSupportStatus(message, isError = false) {
        if (!elements.desktopSupportStatus) return;
        elements.desktopSupportStatus.textContent = message || '';
        elements.desktopSupportStatus.classList.toggle('is-error', !!isError);
      }

      async function callDesktop(method, ...args) {
        const api = desktopBridge();
        if (!api || typeof api[method] !== 'function') {
          return {
            ok: false,
            error: 'This action is available in the installed desktop app.',
          };
        }
        try {
          return await api[method](...args);
        } catch (error) {
          logError(`Desktop action ${method} failed:`, error);
          return { ok: false, error: `Desktop action failed: ${error}` };
        }
      }

      function renderDesktopInfo(info) {
        state.desktopInfo = info;
        // The lazy host retains a snapshot for consumers mounted after bridge ready.
        const settingsHost = doc.getElementById?.('app-settings-host');
        if (settingsHost) settingsHost.settingsDesktopInfo = Object.assign({}, info);
        // App settings consumes the same event without either domain gaining a
        // mutable global reference to the other.
        if (typeof win.dispatchEvent === 'function'
            && typeof CustomEventClass === 'function') {
          win.dispatchEvent(new CustomEventClass(
            'atlas:desktop-info', { detail: info }));
        }
        elements.desktopSupport?.classList.remove('hidden');
        const mode = info.packaged ? 'installed build' : 'source launcher';
        if (elements.desktopBuildSummary) {
          elements.desktopBuildSummary.textContent =
            `${info.name || 'CartoVox'} ${info.release || info.version || ''} · ${info.platform || 'desktop'} ${info.architecture || ''} · ${mode}`;
        }
        if (elements.desktopWorldCount) {
          const count = Number(info.world_count || 0);
          elements.desktopWorldCount.textContent =
            `${count} ${count === 1 ? 'world' : 'worlds'}`;
        }
        if (elements.desktopWorldsPath) {
          elements.desktopWorldsPath.textContent =
            info.worlds_path || 'Local CartoVox data';
          elements.desktopWorldsPath.title = info.worlds_path || '';
        }
        elements.desktopDataLocationActions?.classList.toggle(
          'hidden', !info.packaged);
        const slot = info.delta_access?.slot;
        if (elements.desktopBetaRow && elements.desktopBetaId && slot) {
          elements.desktopBetaId.textContent = slot;
          elements.desktopBetaId.title =
            'Your Delta tester slot. Include it in bug reports.';
          elements.desktopBetaRow.classList.remove('hidden');
        }
      }

      function setDesktopUpdateSummary(message, isError = false) {
        if (!elements.desktopUpdateSummary) return;
        elements.desktopUpdateSummary.textContent = message || '';
        elements.desktopUpdateSummary.classList.toggle('is-error', !!isError);
      }

      async function initializeDesktopIntegration() {
        if (initPromise) return initPromise;
        initPromise = (async () => {
          const info = await callDesktop('get_app_info');
          if (!info?.ok) {
            initPromise = null;
            return;
          }
          renderDesktopInfo(info);
          // Menu bar, opened files, drops (desktop-shell.js)
          if (typeof workspaceAssets !== 'undefined') {
            workspaceAssets.ensure('desktop').then(() => win.CartoVoxDesktopShell
              ?.start({ document: doc, window: win, call: callDesktop }), logError);
          }
          if (storage.getItem(DESKTOP_WELCOME_KEY) !== info.version) {
            storage.setItem(DESKTOP_WELCOME_KEY, info.version);
            offerTour(info.version);
          }
        })();
        return initPromise;
      }

      function setupDesktopIntegration() {
        listen(win, 'pywebviewready', initializeDesktopIntegration, {
          once: true,
        });
        if (desktopBridge()) initializeDesktopIntegration();

        refreshSettingsElements();
        bindSettingsControls();
        listen(win, 'atlas:settings-mounted', () => {
          refreshSettingsElements();
          bindSettingsControls();
          if (state.desktopInfo) renderDesktopInfo(state.desktopInfo);
        });
      }

      function refreshSettingsElements() {
        const ids = {
          desktopSupport: 'desktop-support', desktopBuildSummary: 'desktop-build-summary',
          desktopWorldCount: 'desktop-world-count', desktopWorldsPath: 'desktop-worlds-path',
          desktopDataLocationActions: 'settings-data-location-actions',
          desktopDataLocationStatus: 'settings-data-location-status',
          btnDesktopChangeDataFolder: 'btn-desktop-change-data-folder',
          desktopBetaRow: 'desktop-beta-row', desktopBetaId: 'desktop-beta-id',
          desktopSupportStatus: 'desktop-support-status',
          btnDesktopDiagnostics: 'btn-desktop-diagnostics', btnDesktopFeedback: 'btn-desktop-feedback',
          desktopUpdateSummary: 'desktop-update-summary',
          btnDesktopUpdatesDiscord: 'btn-desktop-updates-discord',
        };
        Object.entries(ids).forEach(([key, id]) => {
          const node = doc.getElementById?.(id);
          if (node) elements[key] = node;
        });
      }

      function bindSettingsControls() {
        doc.querySelectorAll?.('[data-desktop-open]').forEach(control => {
          listen(control, 'click', async () => {
            setDesktopSupportStatus('Opening folder…');
            const result = await callDesktop(
              'open_folder', control.dataset.desktopOpen);
            setDesktopSupportStatus(
              result?.ok ? 'Folder opened.'
                : (result?.error || 'Could not open folder.'),
              !result?.ok,
            );
          });
        });

        listen(elements.btnDesktopDiagnostics, 'click', async () => {
          const button = elements.btnDesktopDiagnostics;
          button.disabled = true;
          setDesktopSupportStatus(
            'Creating a privacy-conscious diagnostics archive…');
          const result = await callDesktop('create_diagnostics_bundle');
          setDesktopSupportStatus(
            result?.ok ? result.message
              : (result?.error || 'Could not create diagnostics.'),
            !result?.ok,
          );
          button.disabled = false;
        });

        listen(elements.btnDesktopChangeDataFolder, 'click', async () => {
          const button = elements.btnDesktopChangeDataFolder;
          button.disabled = true;
          if (elements.desktopDataLocationStatus) {
            elements.desktopDataLocationStatus.textContent =
              'Choose a folder. Existing worlds will be copied safely…';
          }
          const result = await callDesktop('change_data_folder');
          if (result?.ok && result.app_info) renderDesktopInfo(result.app_info);
          if (elements.desktopDataLocationStatus) {
            elements.desktopDataLocationStatus.textContent = result?.cancelled
              ? 'Save folder unchanged.'
              : (result?.message || result?.error || 'Could not change the save folder.');
            elements.desktopDataLocationStatus.classList.toggle(
              'is-error', !result?.ok && !result?.cancelled);
          }
          button.disabled = false;
        });

        listen(elements.btnDesktopFeedback, 'click', async () => {
          const result = await callDesktop('open_feedback_page');
          setDesktopSupportStatus(
            result?.ok ? 'The CartoVox Discord opened in your browser.'
              : (result?.error || 'Could not open the Discord invite.'),
            !result?.ok,
          );
        });

        // Updates are announced on Discord rather than polled for, so the
        // Updates row opens the same one fixed invite the bug button uses.
        listen(elements.btnDesktopUpdatesDiscord, 'click', async () => {
          const result = await callDesktop('open_feedback_page');
          setDesktopUpdateSummary(
            result?.ok
              ? 'The CartoVox Discord opened in your browser.'
              : (result?.error || 'Could not open the Discord invite.'),
            !result?.ok,
          );
        });
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        setupDesktopIntegration();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
        initialized = false;
      }

      const controller = Object.freeze({
        init,
        render: renderDesktopInfo,
        dispose,
        bridge: desktopBridge,
        setSupportStatus: setDesktopSupportStatus,
        call: callDesktop,
        setUpdateSummary: setDesktopUpdateSummary,
        initialize: initializeDesktopIntegration,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
