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
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const storage = context.storage;
      // The welcome is the illustrated tour; the manual is one click inside it.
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
        // A snapshot for settings mounted after the bridge answered.
        const settingsHost = doc.getElementById?.('app-settings-host');
        if (settingsHost) settingsHost.settingsDesktopInfo = Object.assign({}, info);
        // App settings reads this event; neither domain holds the other.
        if (typeof win.dispatchEvent === 'function'
            && typeof CustomEventClass === 'function') {
          win.dispatchEvent(new CustomEventClass(
            'atlas:desktop-info', { detail: info }));
        }
        elements.desktopSupport?.classList.remove('hidden');
        const mode = info.packaged ? t('installed build') : t('source launcher');
        if (elements.desktopBuildSummary) {
          // The release name carries the product's own from 1.0 ("CartoVox 1.0").
          const name = info.name || 'CartoVox';
          const release = String(info.release || info.version || '');
          const title = release.startsWith(name) ? release : `${name} ${release}`;
          const version = info.version && !title.endsWith(info.version) ? ` (${info.version})` : '';
          elements.desktopBuildSummary.textContent =
            `${title}${version} · ${info.platform || t('desktop')} ${info.architecture || ''} · ${mode}`;
        }
        if (elements.desktopWorldCount) {
          const count = Number(info.world_count || 0);
          elements.desktopWorldCount.textContent =
            count === 1 ? t('1 world') : t('{count} worlds', { count });
        }
        if (elements.desktopWorldsPath) {
          elements.desktopWorldsPath.textContent =
            info.worlds_path || t('Local CartoVox data');
          elements.desktopWorldsPath.title = info.worlds_path || '';
        }
        elements.desktopDataLocationActions?.classList.toggle(
          'hidden', !info.packaged);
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
          // The desktop shell's page side
          if (typeof workspaceAssets == 'object') workspaceAssets.ensure('desktop').then(() =>
            win.CartoVoxDesktopShell.start({ document: doc, window: win, call: callDesktop }), logError);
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
            setDesktopSupportStatus(t('Opening folder…'));
            const result = await callDesktop(
              'open_folder', control.dataset.desktopOpen);
            setDesktopSupportStatus(
              result?.ok ? t('Folder opened.')
                : (result?.error || t('Could not open folder.')),
              !result?.ok,
            );
          });
        });

        listen(elements.btnDesktopDiagnostics, 'click', async () => {
          const button = elements.btnDesktopDiagnostics;
          button.disabled = true;
          setDesktopSupportStatus(
            t('Creating a privacy-conscious diagnostics archive…'));
          const workspace = win.atlasAppSettings?.get?.()?.workspace;
          const choices = workspace?.customise || {};
          const profile = workspace ? {
            surface: workspace.surface, focus: workspace.focus,
            visibility_overrides: Object.keys(choices.visibility || {}).length,
            pins: (choices.pins || []).length,
            first_views: Object.keys(choices.firstViews || {}).length,
          } : null;
          const result = await callDesktop('create_diagnostics_bundle', profile);
          setDesktopSupportStatus(
            result?.ok ? result.message
              : (result?.error || t('Could not create diagnostics.')),
            !result?.ok,
          );
          button.disabled = false;
        });

        listen(elements.btnDesktopChangeDataFolder, 'click', async () => {
          const button = elements.btnDesktopChangeDataFolder;
          button.disabled = true;
          if (elements.desktopDataLocationStatus) {
            elements.desktopDataLocationStatus.textContent =
              t('Choose a folder. Existing worlds will be copied safely…');
          }
          const result = await callDesktop('change_data_folder');
          if (result?.ok && result.app_info) renderDesktopInfo(result.app_info);
          if (elements.desktopDataLocationStatus) {
            elements.desktopDataLocationStatus.textContent = result?.cancelled
              ? t('Save folder unchanged.')
              : (result?.message || result?.error || t('Could not change the save folder.'));
            elements.desktopDataLocationStatus.classList.toggle(
              'is-error', !result?.ok && !result?.cancelled);
          }
          button.disabled = false;
        });

        const openDiscord = say => async () => {
          const result = await callDesktop('open_feedback_page');
          say(result?.ok ? t('The CartoVox Discord opened in your browser.')
            : (result?.error || t('Could not open the Discord invite.')), !result?.ok);
        };
        listen(elements.btnDesktopFeedback, 'click', openDiscord(setDesktopSupportStatus));
        // Source launchers still link to the release announcements on Discord.
        listen(elements.btnDesktopUpdatesDiscord, 'click', openDiscord(setDesktopUpdateSummary));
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
