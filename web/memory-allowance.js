'use strict';
/* Settings, Performance: how much memory the atlas may use on this
   computer (world/performance.py). Automatic draws one plate at a time, sized
   to the memory free when it starts; an allowance draws plates side by side
   while they fit in it together. It belongs to the computer, so it is kept by
   the local server rather than with the other preferences in this browser. */
(function () {
  const STEPS = [8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256, 384, 512];
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // The Settings markup arrives on first open (app-settings.html) and may be
  // mounted again, so each select is bound once, whenever it appears.
  const bound = new WeakSet();
  function mount() {
    const select = document.getElementById('settings-memory-allowance');
    const note = document.getElementById('settings-memory-note');
    if (!select || !note || bound.has(select)) return;
    bound.add(select);
    let saved = null;
    const gpuSelect=document.getElementById('settings-gpu-backend');
    const gpuNote=document.getElementById('settings-gpu-note');
    const gpuPrecision = document.getElementById('settings-gpu-precision');
    let savedGpu='cpu';
    const describe = value => {
      const machine = value.installed_gb
        ? t('{installed} GB installed, {free} GB free, {processors} processors.', {
          installed: Math.round(value.installed_gb), free: Math.round(value.available_gb || 0), processors: value.processors })
        : t('Installed memory unknown.');
      const chosen = value.memory_allowance_gb
        ? ` ${t('Up to {count} plates at once while their memory fits in {size} GB together.', { count: value.plate_workers, size: value.memory_allowance_gb })}`
        : ` ${t('Automatic: one plate at a time.')}`;
      note.textContent = machine + chosen;
    };
    function fill(value) {
      saved = value.memory_allowance_gb ?? null;
      const most = value.installed_gb || Infinity;
      const steps = STEPS.filter(step => step >= value.min_gb && step <= most);
      if (saved && !steps.includes(saved)) steps.push(saved);
      select.replaceChildren(new Option(t('Automatic — one plate at a time'), ''),
        ...steps.sort((a, b) => a - b).map(step => new Option(`${step} GB`, String(step))));
      select.value = saved ? String(saved) : '';
      describe(value);
      if (gpuSelect && gpuNote && gpuPrecision) {
        const gpu = value.gpu;
        gpuSelect.hidden = gpuPrecision.hidden = !gpu.supported_platform;
        if (!gpu.supported_platform) {
          gpuNote.textContent = t('World builds use the processor on Windows and Linux. GPU acceleration for builds is an experiment on Macs.');
          return;
        }
        savedGpu=value.gpu_backend || 'cpu';
        gpuSelect.value=gpu.environment_override ? gpu.requested : savedGpu;gpuSelect.disabled=Boolean(gpu.environment_override);
        gpuSelect.querySelector('[value="metal"]').disabled=!gpu.available;
        gpuNote.textContent=gpu.environment_override ? t('Acceleration was set for this session.') : gpu.available
          ? t('{device}: experimental float32 smoothing and map shading. Each shape is checked against CPU precision and speed; slower or failed kernels use CPU. Low memory builds use CPU.', { device: gpu.device })
          : t('GPU acceleration is unavailable on this computer. CPU remains available.');
      }
    }
    async function load() {
      select.disabled = true;
      try {
        const response = await fetch('/api/performance', {cache: 'no-store'});
        const value = await response.json();
        if (!response.ok) throw Error(value.error || t('The memory setting could not be read'));
        fill(value);
      } catch (error) {note.textContent = error.message;}
      finally {select.disabled = false;}
    }
    select.addEventListener('change', async () => {
      select.disabled = true;
      // A disabled select alone reads as a broken one; the note says why.
      note.textContent = t('Saving the memory allowance…');
      try {
        const response = await fetch('/api/performance', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({memory_allowance_gb: select.value ? Number(select.value) : null})});
        const value = await response.json();
        if (!response.ok) throw Error(value.error || t('The memory setting was not saved'));
        fill(value);
        note.textContent += ` ${t('Saved; it applies from the next atlas drawn.')}`;
      } catch (error) {
        select.value = saved ? String(saved) : '';
        note.textContent = error.message;
      } finally {select.disabled = false;}
    });
    gpuSelect?.addEventListener('change',async()=>{
      gpuSelect.disabled=true;gpuNote.textContent=t('Saving acceleration…');
      try {
        const response=await fetch('/api/performance',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({gpu_backend:gpuSelect.value})});
        const value=await response.json();if(!response.ok)throw Error(value.error || t('Acceleration was not saved'));
        fill(value);gpuNote.textContent+=` ${t('Saved; new generation and rendering use this choice.')}`;
      } catch(error){gpuSelect.value=savedGpu;gpuSelect.disabled=false;gpuNote.textContent=error.message;}
    });
    window.addEventListener('cartovox:performance-changed', event => { if (event.detail) fill(event.detail); });
    load();
  }
  window.addEventListener('atlas:settings-mounted', mount);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount);
  else mount();
}());
