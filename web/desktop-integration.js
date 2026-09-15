/* CartoVox installed-app support, update, and diagnostics controller. */
(function attachAtlasDesktopIntegration(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasDesktopIntegration = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function desktopIntegrationModule() {
    'use strict';

    const DESKTOP_WELCOME_KEY = 'cartovox.desktopWelcomeVersion';
    const DESKTOP_UPDATE_DISMISS_KEY =
      'cartovox.dismissedUpdateVersion';

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const storage = context.storage;
      /* The welcome is the illustrated tour now; the manual is still
         one click away inside it, as reference rather than a greeting. */
      const offerTour = context.offerTour || (() => false);
      const appSettings = context.appSettings || (() => win.atlasAppSettings);
      const CustomEventClass = context.CustomEvent || win.CustomEvent;
      const logError = context.logError || (() => {});
      const ownedListeners = [];
      let initialized = false;
      let initPromise = null;

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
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
            `${info.name || 'CartoVox'} ${info.version || ''} · ${info.platform || 'desktop'} ${info.architecture || ''} · ${mode}`;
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
        const betaId = info.beta_access?.license_id;
        if (elements.desktopBetaRow && elements.desktopBetaId && betaId) {
          elements.desktopBetaId.textContent = betaId;
          elements.desktopBetaId.title =
            'Include this ID in invited-beta bug reports.';
          elements.desktopBetaRow.classList.remove('hidden');
        }
      }

      function setDesktopUpdateSummary(message, isError = false) {
        if (!elements.desktopUpdateSummary) return;
        elements.desktopUpdateSummary.textContent = message || '';
        elements.desktopUpdateSummary.classList.toggle('is-error', !!isError);
      }

      function setDesktopUpdateBusy(busy) {
        state.desktopUpdateBusy = !!busy;
        if (elements.btnDesktopCheckUpdate) {
          elements.btnDesktopCheckUpdate.disabled = !!busy;
        }
        doc.querySelectorAll?.(
          '[data-update-action], [data-update-release]').forEach(control => {
          control.disabled = !!busy;
        });
      }

      function syncDesktopUpdateActions() {
        const update = state.desktopUpdate;
        const canDownload = !!update?.download_ready;
        doc.querySelectorAll?.('[data-update-action]').forEach(control => {
          control.classList.toggle('hidden', !canDownload);
          control.textContent = state.desktopUpdateDownloaded
            ? 'Open installer' : 'Download & verify';
          control.disabled = state.desktopUpdateBusy;
        });
        doc.querySelectorAll?.('[data-update-release]').forEach(control => {
          control.classList.toggle('hidden', !update?.update_available);
          control.disabled = state.desktopUpdateBusy;
        });
      }

      function renderDesktopUpdate(result, { automatic = false } = {}) {
        if (!result?.ok) {
          setDesktopUpdateSummary(
            automatic
              ? 'Update check unavailable. Use Check now to try again.'
              : (result?.error || 'Could not check for updates.'),
            !automatic,
          );
          return;
        }
        state.desktopUpdate = result;
        state.desktopUpdateDownloaded = false;
        if (!result.supported) {
          setDesktopUpdateSummary(result.message
            || 'Installer updates are unavailable on this platform.');
          elements.desktopUpdateNotice?.classList.add('hidden');
          syncDesktopUpdateActions();
          return;
        }
        if (!result.update_available) {
          setDesktopUpdateSummary(
            `You are up to date — CartoVox ${result.current_version}.`);
          elements.desktopUpdateNotice?.classList.add('hidden');
          syncDesktopUpdateActions();
          return;
        }

        const version = result.latest_version || 'new version';
        const staleNote = result.stale
          ? ' The result is cached because GitHub could not be refreshed.' : '';
        const readyText = result.download_ready
          ? `CartoVox ${version} is available. Its installer will be SHA-256 verified before CartoVox allows it to open.`
          : `CartoVox ${version} is available, but this release has no verified installer for your platform.`;
        setDesktopUpdateSummary(readyText + staleNote);
        if (elements.desktopUpdateNoticeTitle) {
          elements.desktopUpdateNoticeTitle.textContent =
            `CartoVox ${version} is available`;
        }
        if (elements.desktopUpdateNoticeText) {
          elements.desktopUpdateNoticeText.textContent = result.download_ready
            ? 'Download it here without exposing your worlds or leaving the app.'
            : 'The release page has more information.';
        }
        const dismissed = storage.getItem(DESKTOP_UPDATE_DISMISS_KEY)
          === version;
        elements.desktopUpdateNotice?.classList.toggle('hidden', dismissed);
        syncDesktopUpdateActions();
      }

      async function checkDesktopUpdate(force = false, automatic = false) {
        setDesktopUpdateBusy(true);
        if (force) {
          setDesktopUpdateSummary('Checking published GitHub Releases…');
        }
        const result = await callDesktop('check_for_updates', !!force);
        renderDesktopUpdate(result, { automatic });
        setDesktopUpdateBusy(false);
        syncDesktopUpdateActions();
        return result;
      }

      async function runDesktopUpdateAction() {
        setDesktopUpdateBusy(true);
        if (state.desktopUpdateDownloaded) {
          setDesktopUpdateSummary(
            'Re-verifying the installer before opening it…');
          const result = await callDesktop('open_downloaded_update');
          setDesktopUpdateSummary(
            result?.ok ? result.message
              : (result?.error || 'Could not open the installer.'),
            !result?.ok,
          );
          if (result?.ok && elements.desktopUpdateNoticeText) {
            elements.desktopUpdateNoticeText.textContent = result.message;
          }
        } else {
          setDesktopUpdateSummary('Downloading the installer from GitHub…');
          if (elements.desktopUpdateNoticeText) {
            elements.desktopUpdateNoticeText.textContent =
              'Downloading and calculating SHA-256…';
          }
          const result = await callDesktop('download_update');
          state.desktopUpdateDownloaded = !!(result?.ok && result?.verified);
          setDesktopUpdateSummary(
            result?.ok
              ? `${result.message} Choose Open installer when you are ready to update.`
              : (result?.error
                || 'The installer could not be downloaded or verified.'),
            !result?.ok,
          );
          if (elements.desktopUpdateNoticeTitle && result?.ok) {
            elements.desktopUpdateNoticeTitle.textContent =
              `CartoVox ${result.version} is verified and ready`;
          }
          if (elements.desktopUpdateNoticeText) {
            elements.desktopUpdateNoticeText.textContent = result?.ok
              ? 'Save any active work before opening the installer.'
              : 'Nothing was installed. Try again, or view the release on GitHub.';
          }
        }
        setDesktopUpdateBusy(false);
        syncDesktopUpdateActions();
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
          if (storage.getItem(DESKTOP_WELCOME_KEY) !== info.version) {
            storage.setItem(DESKTOP_WELCOME_KEY, info.version);
            offerTour(info.version);
          }
          // Native caching prevents routine launches from repeatedly contacting
          // GitHub. This preference gates startup only, never Check now.
          const automaticChecks =
            appSettings()?.get().updates.automaticChecks;
          if (automaticChecks !== false) checkDesktopUpdate(false, true);
        })();
        return initPromise;
      }

      function setupDesktopIntegration() {
        listen(win, 'pywebviewready', initializeDesktopIntegration, {
          once: true,
        });
        if (desktopBridge()) initializeDesktopIntegration();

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

        listen(elements.btnDesktopCheckUpdate, 'click', () => {
          checkDesktopUpdate(true, false);
        });
        doc.querySelectorAll?.('[data-update-action]').forEach(control => {
          listen(control, 'click', runDesktopUpdateAction);
        });
        doc.querySelectorAll?.('[data-update-release]').forEach(control => {
          listen(control, 'click', async () => {
            const result = await callDesktop('open_update_release_page');
            if (!result?.ok) {
              setDesktopUpdateSummary(
                result?.error || 'Could not open the release page.', true);
            }
          });
        });
        doc.querySelectorAll?.('[data-update-dismiss]').forEach(control => {
          listen(control, 'click', () => {
            const version = state.desktopUpdate?.latest_version;
            if (version) {
              storage.setItem(DESKTOP_UPDATE_DISMISS_KEY, version);
            }
            elements.desktopUpdateNotice?.classList.add('hidden');
          });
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
        setUpdateBusy: setDesktopUpdateBusy,
        syncUpdateActions: syncDesktopUpdateActions,
        renderUpdate: renderDesktopUpdate,
        checkUpdate: checkDesktopUpdate,
        runUpdateAction: runDesktopUpdateAction,
        initialize: initializeDesktopIntegration,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
