/* Settings › Performance. Suggestions use the same installation switches
   as the controls on the page, after an explicit review. */
(() => {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => values[name] ?? match);
  const LABELS = {
    safe_graphics: 'Safe graphics', memory_allowance_gb: 'Memory for atlas plates',
    undoDepth: 'Undo steps editors remember', build_cores: 'Cores a build may use',
    build_priority: 'Build priority', writingSave: 'Save your writing', mapDetail: 'Map detail when a map opens',
  };
  const VALUES = {
    background: 'Background', normal: 'Normal', light: 'Fewer',
    pause: 'Every 10 seconds', typing: 'As you type',
    minute: 'Every minute', auto: 'Auto', deep: 'Many more', standard: 'Standard', sharpest: 'Sharpest', original: 'The saved picture',
  };
  const REASONS = {
    'x1-x3-nvidia-wayland': 'On some Linux systems with NVIDIA and Wayland, Safe graphics keeps the window visible.',
    'x4-low-memory': 'Uses less memory on a computer with 8 GB or less.',
    'm2-quiet-builds': 'Leaves more capacity for other apps on a computer with four cores or fewer.',
    'x3-software-webgl': 'The saved picture asks less of a computer drawing 3D in software.',
  };
  const INSTALLS = { source: 'Source checkout', portable: 'Portable', appimage: 'AppImage',
    deb: 'Debian package', dmg: 'macOS app (DMG)', setup: 'Windows Setup' };
  const MACHINE_FIELDS = ['build_cores', 'build_priority', 'memory_allowance_gb'];

  function mount() {
    const block = document.getElementById('this-computer');
    if (!block || block.dataset.bound) return;
    block.dataset.bound = 'true';
    const facts = block.querySelector('dl');
    const status = document.getElementById('computer-profile-status');
    const button = document.getElementById('computer-recommend');
    const review = document.getElementById('computer-review');
    const differences = review.querySelector('ul');
    const confirm = document.getElementById('computer-apply');
    const cancel = document.getElementById('computer-cancel');
    const native = () => window.pywebview?.api;
    const store = () => window.atlasAppSettings;
    let plan = null;
    let busy = false;

    function fact(label, value) {
      if (value === '' || value == null) return;
      const name = document.createElement('dt');
      name.textContent = t(label);
      const words = document.createElement('dd');
      words.textContent = value;
      facts.append(name, words);
    }

    function drawFacts(body, graphics) {
      const drawing = document.getElementById('settings-gpu-drawing');
      if (!drawing || (!body && !graphics?.supported)) return;
      const renderer = body?.profile?.webgl?.renderer;
      const software = body?.recommendations?.some(row => row.rule === 'x3-software-webgl');
      drawing.querySelector('[data-webgl-renderer]').textContent = renderer && renderer !== 'unavailable'
        ? (software ? t('{renderer} (software rendering)', { renderer }) : renderer)
        : renderer === 'unavailable' ? t('Renderer name unavailable')
          : t('Open a 3D view to see its renderer.');
      const safe = drawing.querySelector('[data-safe-graphics-state]');
      drawing.querySelector('[data-safe-graphics-fact]').hidden = safe.hidden = !graphics?.supported;
      if (graphics?.supported) {
        safe.textContent = graphics.safe ? t('On for this launch') : t('Off for this launch');
      }
      drawing.hidden = false;
    }

    function fill(profile) {
      facts.replaceChildren();
      const systems = { linux: 'Linux', macos: 'macOS', windows: 'Windows' };
      if (profile.platform) fact('Operating system', [t(systems[profile.platform]), profile.version].filter(Boolean).join(' '));
      const session = profile.session === 'x11' ? 'X11' : profile.session === 'wayland' ? 'Wayland' : '';
      fact('Desktop session', [session && t(session), profile.desktop && t(profile.desktop)].filter(Boolean).join(' · '));
      fact('Compositor', profile.compositor && t(profile.compositor));
      fact('Graphics cards', (profile.gpus || []).map(row => [row.vendor && t(row.vendor), row.device]
        .filter(Boolean).join(' ')).join(', '));
      fact('NVIDIA driver', profile.nvidia_driver);
      fact('Logical cores', profile.processors);
      fact('Installed memory', profile.memory_gb && t('{size} GB', { size: profile.memory_gb.toLocaleString() }));
      fact('WebGL renderer', profile.webgl?.renderer);
      fact('Installation type', profile.install && t(INSTALLS[profile.install]));
    }

    async function report() {
      const api = native();
      if (!api?.system_profile) return null;
      let body = await api.system_profile();
      for (let i = 0; body?.pending && i < 12; i += 1) {
        await new Promise(resolve => setTimeout(resolve, 150));
        body = await api.system_profile();
      }
      return body?.ok && body.profile ? body : null;
    }

    async function snapshot() {
      const [body, graphics, response] = await Promise.all([
        report(), native()?.graphics_settings?.(), fetch('/api/performance', { cache: 'no-store' }),
      ]);
      if (!body || !response.ok || !store()) throw Error(t('The computer profile could not be read.'));
      const machine = await response.json();
      return { ...body, graphics, machine, workspace: store().get().workspace };
    }

    function valueOf(state, key) {
      if (key === 'safe_graphics') return state.graphics?.next;
      if (MACHINE_FIELDS.includes(key)) return state.machine[key];
      return state.workspace[key];
    }

    function available(state, key) {
      if (key === 'safe_graphics') return state.graphics?.supported && !state.graphics.forced_by;
      return key !== 'build_cores' || !state.machine.cores_override;
    }

    function valueText(key, value) {
      if (value == null) return t('Automatic');
      if (typeof value === 'boolean') return t(value ? 'On' : 'Off');
      if (key === 'memory_allowance_gb') return t('{size} GB', { size: value });
      return typeof value === 'number' ? value.toLocaleString() : t(VALUES[value] || value);
    }

    async function load() {
      if (busy || plan) return;
      if (!native()?.system_profile) {
        status.textContent = t('The computer profile is available in the desktop app.');
        return;
      }
      try {
        // A desktop that cannot say its graphics state still shows the computer.
        const graphics = Promise.resolve().then(() => native()?.graphics_settings?.()).catch(() => null);
        const [body, drawing] = await Promise.all([report(), graphics]);
        drawFacts(body, drawing);
        if (!body) throw Error();
        fill(body.profile);
        status.textContent = '';
        button.disabled = false;
      } catch (_error) {
        status.textContent = t('The computer profile could not be read.');
      }
    }

    function hideReview() {
      plan = null;
      review.hidden = true;
    }

    button.addEventListener('click', async () => {
      if (busy) return;
      hideReview();
      busy = true;
      try {
        const current = await snapshot();
        fill(current.profile);
        const rows = current.recommendations.filter(row => available(current, row.setting)
          && valueOf(current, row.setting) !== row.value);
        if (!rows.length) {
          status.textContent = t('No settings changes recommended for this computer.');
          return;
        }
        plan = { current, rows };
        differences.replaceChildren(...rows.map(row => {
          const item = document.createElement('li');
          item.textContent = t('{setting}: {from} → {to}. {reason}', {
            setting: t(LABELS[row.setting]), from: valueText(row.setting, valueOf(current, row.setting)),
            to: valueText(row.setting, row.value), reason: t(REASONS[row.rule]),
          });
          return item;
        }));
        status.textContent = '';
        review.hidden = false;
        confirm.focus();
      } catch (error) {
        status.textContent = error.message;
      } finally { busy = false; }
    });

    cancel.addEventListener('click', () => { if (!busy) { hideReview(); button.focus(); } });
    confirm.addEventListener('click', async () => {
      if (!plan || busy) return;
      busy = true;
      confirm.disabled = true;
      let skipped = false;
      try {
        const latest = await snapshot();
        const {current, rows} = plan;
        const machine = {}, expected = {}, prefs = {};
        let graphics;
        for (const {setting, value} of rows) {
          if (!available(latest, setting) || valueOf(current, setting) !== valueOf(latest, setting)) {
            skipped = true;
            continue;
          }
          if (setting === 'safe_graphics') {
            if (latest.graphics.automatic !== current.graphics.automatic
                || latest.graphics.choice !== current.graphics.choice) skipped = true;
            else graphics = value;
          } else if (MACHINE_FIELDS.includes(setting)) {
            machine[setting] = value;
            expected[setting] = current.machine[setting];
          } else prefs[setting] = value;
        }
        if (Object.keys(machine).length) {
          const response = await fetch('/api/performance', { method: 'POST',
            headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...machine, expected }) });
          const answer = await response.json();
          if (!response.ok) throw Error(globalThis.AtlasInterfaceLanguage?.say?.(answer.i18n?.error, answer.error)
            || answer.error || t('The recommended settings could not be saved.'));
          window.dispatchEvent(new CustomEvent('cartovox:performance-changed', { detail: answer }));
        }
        if (graphics !== undefined) {
          const answer = await native().set_safe_graphics(graphics, current.graphics);
          if (!answer?.ok) throw Error(t(answer?.error || 'The recommended settings could not be saved.'));
          window.dispatchEvent(new CustomEvent('cartovox:graphics-changed', { detail: answer }));
        }
        const workspace = store().get().workspace;
        for (const setting of Object.keys(prefs)) {
          if (workspace[setting] !== current.workspace[setting]) {
            delete prefs[setting];
            skipped = true;
          }
        }
        if (Object.keys(prefs).length) store().set({ workspace: prefs });
        status.textContent = skipped ? t('Your newer settings choices were kept.') : t('Recommended settings applied.');
      } catch (error) {
        status.textContent = error.message;
      } finally {
        hideReview();
        confirm.disabled = false;
        busy = false;
        button.focus();
      }
    });

    window.addEventListener('atlas:interface-language-changed', load);
    window.addEventListener('pywebviewready', load);
    window.addEventListener('cartovox:graphics-changed', load);
    window.addEventListener('atlas:settings-section-shown', event => {
      if (event.detail === 'performance') load();
    });
    load();
  }

  window.addEventListener('atlas:settings-mounted', mount);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount);
  else mount();
})();
