'use strict';
/* Settings, Creation defaults: how much memory the atlas may use on this
   computer (world/performance.py). Automatic draws one plate at a time, sized
   to the memory free when it starts; an allowance draws plates side by side
   while they fit in it together. It belongs to the computer, so it is kept by
   the local server rather than with the other preferences in this browser. */
(function () {
  const STEPS = [8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256, 384, 512];
  function mount() {
    const select = document.getElementById('settings-memory-allowance');
    const note = document.getElementById('settings-memory-note');
    if (!select || !note) return;
    let saved = null;
    const describe = value => {
      const machine = value.installed_gb
        ? `This computer has ${Math.round(value.installed_gb)} GB (${Math.round(value.available_gb || 0)} GB free now) and ${value.processors} processors.`
        : `This computer did not say how much memory it has.`;
      const chosen = value.memory_allowance_gb
        ? ` Up to ${value.plate_workers} plates at once, as long as their estimated memory fits in ${value.memory_allowance_gb} GB together; a plate that needs more than that is drawn smaller.`
        : ' Automatic: one plate at a time.';
      note.textContent = machine + chosen;
    };
    function fill(value) {
      saved = value.memory_allowance_gb ?? null;
      const most = value.installed_gb || Infinity;
      const steps = STEPS.filter(step => step >= value.min_gb && step <= most);
      if (saved && !steps.includes(saved)) steps.push(saved);
      select.replaceChildren(new Option('Automatic — one plate at a time', ''),
        ...steps.sort((a, b) => a - b).map(step => new Option(`${step} GB`, String(step))));
      select.value = saved ? String(saved) : '';
      describe(value);
    }
    async function load() {
      select.disabled = true;
      try {
        const response = await fetch('/api/performance', {cache: 'no-store'});
        const value = await response.json();
        if (!response.ok) throw Error(value.error || 'The memory setting could not be read');
        fill(value);
      } catch (error) {note.textContent = error.message;}
      finally {select.disabled = false;}
    }
    select.addEventListener('change', async () => {
      select.disabled = true;
      // A disabled select alone reads as a broken one; the note says why.
      note.textContent = 'Saving the memory allowance…';
      try {
        const response = await fetch('/api/performance', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({memory_allowance_gb: select.value ? Number(select.value) : null})});
        const value = await response.json();
        if (!response.ok) throw Error(value.error || 'The memory setting was not saved');
        fill(value);
        note.textContent += ' Saved; it applies from the next atlas drawn.';
      } catch (error) {
        select.value = saved ? String(saved) : '';
        note.textContent = error.message;
      } finally {select.disabled = false;}
    });
    load();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount);
  else mount();
}());
