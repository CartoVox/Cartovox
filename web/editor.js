/**
 * Atlas Studio — Map Editor & Story-Seeding Controller
 */

class MapEditor {
  constructor() {
    this.activeTool = 'view';
    this.brushRadiusKm = 250;
    this.brushIntensityM = 1800;
    this.brushBearingDeg = 45;
    this.pendingEdits = {
      elevation_nudges: [],
      custom_pois: []
    };
    this.history = [];
    this.redoStack = [];
    this.currentWorldId = null;
    this.guidedRepair = null;
    this.isMouseDown = false;
    
    this.init();
  }

  init() {
    this.bindEvents();
  }

  bindEvents() {
    // Tool buttons
    document.querySelectorAll('.editor-tool-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        // A prepared diagnostic recipe belongs to exactly one deliberate
        // stroke. Choosing a tool manually cancels that association; the
        // recipe itself selects its tool before guidedRepair is populated.
        this.guidedRepair = null;
        document.getElementById('editor-impact-preview')?.classList.remove(
          'guided-repair');
        document.querySelectorAll('.editor-tool-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        this.activeTool = btn.dataset.tool;
        if (this.activeTool !== 'view') window.setMapMeasureEnabled?.(false);
        
        const container = document.getElementById('map-container');
        if (container) {
          container.style.cursor = this.activeTool === 'view' ? 'grab' : 'crosshair';
        }
      });
    });

    // Brush Sliders
    const radiusSlider = document.getElementById('editor-radius-slider');
    const radiusVal = document.getElementById('editor-radius-val');
    if (radiusSlider) {
      radiusSlider.addEventListener('input', (e) => {
        this.brushRadiusKm = parseInt(e.target.value);
        if (radiusVal) radiusVal.textContent = `${this.brushRadiusKm} km`;
      });
    }

    const intensitySlider = document.getElementById('editor-intensity-slider');
    const intensityVal = document.getElementById('editor-intensity-val');
    if (intensitySlider) {
      intensitySlider.addEventListener('input', (e) => {
        this.brushIntensityM = parseInt(e.target.value);
        if (intensityVal) intensityVal.textContent = `${this.brushIntensityM} m`;
      });
    }

    const bearingSlider = document.getElementById('editor-bearing-slider');
    const bearingVal = document.getElementById('editor-bearing-val');
    if (bearingSlider) {
      bearingSlider.addEventListener('input', (e) => {
        this.brushBearingDeg = parseInt(e.target.value);
        if (bearingVal) bearingVal.textContent = `${this.brushBearingDeg}°`;
      });
    }

    // Map Click Handler for Sculpting and Pin Dropping
    const img = document.getElementById('active-map-img');
    if (img) {
      img.addEventListener('click', (e) => {
        if (this.activeTool === 'view') return;

        // The same rectangle the cell inspector and the lore overlay use:
        // object-fit letterboxing inside the element, then the plate inside
        // the sheet. Reading the raw element box put every sculpted stroke
        // off the place that was clicked.
        const frame = window.atlasCurrentGeoFrame ? window.atlasCurrentGeoFrame() : null;
        const point = window.AtlasMapGeometry.pointToLatLon(
          window.AtlasMapGeometry.geoRectForImage(img, frame),
          e.clientX, e.clientY, { clamp: true });
        if (!point) return;
        const lon = parseFloat(point.lon.toFixed(2));
        const lat = parseFloat(point.lat.toFixed(2));

        if (this.activeTool === 'mountain') {
          this.addElevationNudge(lat, lon, this.brushRadiusKm, this.brushIntensityM);
        } else if (this.activeTool === 'ridge') {
          this.addTerrainOperation(lat, lon, {
            radius_km: this.brushRadiusKm,
            delta_m: this.brushIntensityM,
            aspect: 3.5,
            bearing_deg: this.brushBearingDeg,
            mode: 'delta',
            label: 'ridge'
          });
        } else if (this.activeTool === 'plateau') {
          this.addTerrainOperation(lat, lon, {
            radius_km: this.brushRadiusKm,
            delta_m: this.brushIntensityM,
            aspect: 1.8,
            bearing_deg: this.brushBearingDeg,
            mode: 'plateau',
            strength: 0.82,
            label: 'plateau'
          });
        } else if (this.activeTool === 'valley') {
          this.addElevationNudge(lat, lon, this.brushRadiusKm, -this.brushIntensityM);
        } else if (this.activeTool === 'river') {
          this.addTerrainOperation(lat, lon, {
            radius_km: Math.max(50, Math.round(this.brushRadiusKm * 0.55)),
            delta_m: -Math.max(300, Math.round(this.brushIntensityM * 0.45)),
            aspect: 5,
            bearing_deg: this.brushBearingDeg,
            mode: 'delta',
            label: 'river valley'
          });
        } else if (this.activeTool === 'basin') {
          this.addTerrainOperation(lat, lon, {
            radius_km: this.brushRadiusKm,
            delta_m: -this.brushIntensityM,
            aspect: 2.4,
            bearing_deg: this.brushBearingDeg,
            mode: 'basin',
            strength: 0.84,
            label: 'structural basin'
          });
        } else if (this.activeTool === 'land') {
          this.addElevationNudge(lat, lon, this.brushRadiusKm, 1200);
        } else if (this.activeTool === 'ocean') {
          this.addElevationNudge(lat, lon, this.brushRadiusKm, -2500);
        } else if (this.activeTool === 'coast') {
          this.addTerrainOperation(lat, lon, {
            radius_km: this.brushRadiusKm, mode: 'coast', target_m: 0,
            strength: 0.82, label: 'coast shaping'
          });
        } else if (this.activeTool === 'flatten') {
          this.addTerrainOperation(lat, lon, {
            radius_km: this.brushRadiusKm, mode: 'flatten',
            strength: 0.78, label: 'flattening'
          });
        } else if (this.activeTool === 'smooth') {
          this.addTerrainOperation(lat, lon, {
            radius_km: this.brushRadiusKm, mode: 'smooth',
            strength: 0.7, label: 'smoothing'
          });
        } else if (this.activeTool === 'roughen') {
          this.addTerrainOperation(lat, lon, {
            radius_km: this.brushRadiusKm,
            delta_m: Math.max(120, Math.round(this.brushIntensityM * 0.32)),
            mode: 'roughen', strength: 0.72,
            label: 'terrain detail'
          });
        } else if (this.activeTool === 'pin') {
          this.promptStoryPin(lat, lon);
        }
      });
    }

    // Re-simulate Button
    const btnResim = document.getElementById('btn-apply-resimulate');
    if (btnResim) {
      btnResim.addEventListener('click', () => this.applyAndResimulate());
    }

    // Clear Edits Button
    const btnClear = document.getElementById('btn-clear-edits');
    if (btnClear) {
      btnClear.addEventListener('click', () => {
        if (confirm('Clear all unsaved terrain sculpts and custom pins?')) {
          this.pendingEdits = { elevation_nudges: [], custom_pois: [] };
          this.history = [];
          this.redoStack = [];
          this.clearPersisted();
          this.updateEditsBadge();
        }
      });
    }

    document.getElementById('btn-undo-edit')?.addEventListener('click', () => this.undo());
    document.getElementById('btn-redo-edit')?.addEventListener('click', () => this.redo());
  }

  recordOperation(bucket, value) {
    this.pendingEdits[bucket].push(value);
    this.history.push({ bucket, value: structuredClone(value) });
    this.redoStack = [];
    this.updateEditsBadge();
  }

  storageKey(worldId = this.currentWorldId) {
    return worldId ? `fantasymap.pendingEdits.${worldId}` : null;
  }

  activateWorld(worldId) {
    if (this.currentWorldId === worldId) return;
    this.currentWorldId = worldId || null;
    this.pendingEdits = { elevation_nudges: [], custom_pois: [] };
    this.history = [];
    this.redoStack = [];
    this.guidedRepair = null;
    const key = this.storageKey();
    if (key) {
      try {
        const saved = JSON.parse(localStorage.getItem(key) || '{}');
        this.pendingEdits = Object.assign(this.pendingEdits, saved.pendingEdits || {});
        this.history = Array.isArray(saved.history) ? saved.history : [];
        this.redoStack = Array.isArray(saved.redoStack) ? saved.redoStack : [];
      } catch (_) {
        localStorage.removeItem(key);
      }
    }
    this.updateEditsBadge();
  }

  prepareGuidedRepair(repair, finding = {}) {
    if (!this.currentWorldId || !repair || repair.kind !== 'guided_sculpt') return false;
    const allowedTools = new Set([
      'ridge', 'roughen', 'smooth', 'coast', 'flatten', 'basin', 'river',
    ]);
    if (!allowedTools.has(repair.tool)) return false;
    const toolButton = document.querySelector(
      `.editor-tool-btn[data-tool="${repair.tool}"]`);
    if (!toolButton) return false;

    const setSlider = (id, value) => {
      const slider = document.getElementById(id);
      if (!slider || value == null || !Number.isFinite(Number(value))) return;
      const minimum = Number(slider.min || value);
      const maximum = Number(slider.max || value);
      const step = Math.max(Number(slider.step || 1), 1);
      const bounded = Math.max(minimum, Math.min(maximum, Number(value)));
      slider.value = String(Math.round(bounded / step) * step);
      slider.dispatchEvent(new Event('input', { bubbles: true }));
    };

    const toolbar = document.getElementById('editor-toolbar');
    if (toolbar) toolbar.open = true;
    toolButton.click();
    setSlider('editor-radius-slider', repair.radius_km);
    setSlider('editor-intensity-slider', repair.intensity_m);
    setSlider('editor-bearing-slider', repair.bearing_deg);
    this.guidedRepair = {
      checkId: finding.id || null,
      title: repair.title || 'Guided repair',
      tool: repair.tool,
    };

    const preview = document.getElementById('editor-impact-preview');
    if (preview) {
      preview.textContent = `${repair.title || 'Guided repair'} prepared. ` +
        `${repair.guidance || 'Click once on the inspected area, then review the pending edit.'} ` +
        'Nothing has been changed yet.';
      preview.classList.add('guided-repair');
    }
    this.flashFeedback(
      `${repair.title || 'Repair brush'} ready — click once to place it`);
    return true;
  }

  persistPending() {
    const key = this.storageKey();
    if (!key) return;
    const count = (this.pendingEdits.elevation_nudges || []).length +
      (this.pendingEdits.custom_pois || []).length;
    if (!count && !this.history.length && !this.redoStack.length) {
      localStorage.removeItem(key);
      return;
    }
    localStorage.setItem(key, JSON.stringify({
      pendingEdits: this.pendingEdits,
      history: this.history,
      redoStack: this.redoStack,
    }));
  }

  clearPersisted() {
    const key = this.storageKey();
    if (key) localStorage.removeItem(key);
  }

  undo() {
    const operation = this.history.pop();
    if (!operation) return;
    this.pendingEdits[operation.bucket].pop();
    this.redoStack.push(operation);
    this.updateEditsBadge();
    this.flashFeedback('Undid the last pending edit');
  }

  redo() {
    const operation = this.redoStack.pop();
    if (!operation) return;
    this.pendingEdits[operation.bucket].push(structuredClone(operation.value));
    this.history.push(operation);
    this.updateEditsBadge();
    this.flashFeedback('Restored the last pending edit');
  }

  addElevationNudge(lat, lon, radiusKm, deltaM) {
    this.addTerrainOperation(lat, lon, {
      mode: 'delta',
      label: deltaM > 0 ? 'peak' : 'depression',
      radius_km: radiusKm,
      delta_m: deltaM,
    });
  }

  addTerrainOperation(lat, lon, options) {
    const operation = Object.assign({
      lat: lat,
      lon: lon,
    }, options);
    if (this.guidedRepair) {
      operation.guided_repair = structuredClone(this.guidedRepair);
      this.guidedRepair = null;
    }
    const label = operation.label || operation.mode || 'terrain edit';
    delete operation.label;
    this.recordOperation('elevation_nudges', operation);
    this.flashFeedback(`Applied ${label} at ${lat}°, ${lon}°`);
  }

  async promptStoryPin(lat, lon) {
    if (typeof window.requestTextInput !== 'function') {
      this.flashFeedback('Story-pin editor is not ready yet. Try again in a moment.');
      return;
    }
    const name = await window.requestTextInput({
      title: 'Name this story pin',
      description: `Landmark at ${lat}°, ${lon}°`,
      initial: 'The Citadel of the Sun',
      confirmLabel: 'Continue',
    });
    if (!name) return;
    const kind = await window.requestTextInput({
      title: 'Choose a landmark kind',
      description: 'Examples: fortress, ancient ruins, dungeon, holy shrine.',
      initial: 'Fortress',
      confirmLabel: 'Continue',
    });
    if (kind === null) return;
    const desc = await window.requestTextInput({
      title: 'Add story-pin lore',
      description: 'Optional public or private context for this landmark.',
      initial: 'An ancient pre-Cataclysm stronghold guarded by celestial stone sentinels.',
      confirmLabel: 'Add story pin',
      multiline: true,
    });
    if (desc === null) return;

    this.recordOperation('custom_pois', {
      name: name,
      lat: lat,
      lon: lon,
      kind: kind || 'Landmark',
      description: desc
    });
    this.flashFeedback(`Added Story Pin: "${name}"`);
  }

  updateEditsBadge() {
    const badge = document.getElementById('pending-edits-count');
    const terrainCount = this.pendingEdits.elevation_nudges.length;
    const pinCount = this.pendingEdits.custom_pois.length;
    const count = terrainCount + pinCount;
    if (badge) {
      badge.textContent = count > 0 ? `${count} Pending Edits` : '';
      badge.style.display = count > 0 ? 'inline-block' : 'none';
    }
    const undo = document.getElementById('btn-undo-edit');
    const redo = document.getElementById('btn-redo-edit');
    const apply = document.getElementById('btn-apply-resimulate');
    if (undo) undo.disabled = this.history.length === 0;
    if (redo) redo.disabled = this.redoStack.length === 0;
    if (apply) apply.disabled = count === 0;
    this.persistPending();
    const preview = document.getElementById('editor-impact-preview');
    if (preview) {
      preview.classList.remove('guided-repair');
      if (!count) {
        preview.textContent = 'No pending edits. Terrain edits rebuild climate, rivers, biomes, settlements, routes, names, lore, and maps.';
        preview.classList.remove('has-edits');
      } else {
        const parts = [];
        if (terrainCount) parts.push(`${terrainCount} terrain brush${terrainCount === 1 ? '' : 'es'}`);
        if (pinCount) parts.push(`${pinCount} story pin${pinCount === 1 ? '' : 's'}`);
        preview.textContent = `${parts.join(' and ')} pending.`;
        preview.classList.add('has-edits');
      }
    }
    // What that actually costs is a question about the pipeline, so it is
    // answered by the server rather than by a sentence written here. The old
    // one said a story pin "will enter the fantasy atlas and Codex", which is
    // true and left out that applying it re-solves the whole planet first.
    this.refreshEditPlan();
  }

  async refreshEditPlan() {
    const host = document.getElementById('editor-edit-plan');
    if (!host) return;
    const edits = {
      elevation_nudges: this.pendingEdits.elevation_nudges || [],
      custom_pois: this.pendingEdits.custom_pois || [],
    };
    if (!edits.elevation_nudges.length && !edits.custom_pois.length) {
      host.innerHTML = '';
      return;
    }
    clearTimeout(this._planTimer);
    this._planTimer = setTimeout(async () => {
      try {
        const response = await fetch('/api/edit-plan', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            edits,
            quick: !!document.getElementById('header-quick')?.checked,
            atlas: !!document.getElementById('header-atlas')?.checked,
          }),
        });
        if (!response.ok) return;
        host.innerHTML = this.renderEditPlan(await response.json());
      } catch (error) {
        host.innerHTML = '';
      }
    }, 200);
  }

  renderEditPlan(plan) {
    const esc = (value) => String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const rows = (plan.edits || []).map(edit => `
      <li><strong>${esc(edit.count)} × ${esc(edit.name)}</strong>
        <span>${esc(edit.summary)}</span>
        <em>Reaches ${esc(edit.needs_name || 'nothing in the pipeline')}.</em></li>`
    ).join('');
    const untouched = (plan.needs?.untouched || []).length;
    return `
      <div class="edit-plan-card cost-${esc(plan.cost.id)}">
        <div class="edit-plan-head">
          <strong>Applying this rebuilds: ${esc(plan.cost.label)}</strong>
          <span>${esc(plan.estimate?.text || '')}</span>
        </div>
        <ul class="edit-plan-list">${rows}</ul>
        ${plan.waste ? `<p class="edit-plan-waste">${esc(plan.waste.text)}</p>` : ''}
        ${untouched ? `<p class="edit-plan-safe">${untouched} earlier stage${untouched === 1 ? '' : 's'} come out identical.</p>` : ''}
        <p class="edit-plan-checkpoint">${esc(plan.checkpoint?.text || '')}</p>
        <p class="edit-plan-browse">${esc(plan.browsing || '')}</p>
      </div>`;
  }

  flashFeedback(msg) {
    const coordsHUD = document.getElementById('map-mouse-coords');
    if (coordsHUD) {
      const original = coordsHUD.textContent;
      coordsHUD.textContent = `✨ ${msg}`;
      coordsHUD.style.borderColor = 'var(--accent-gold)';
      setTimeout(() => {
        coordsHUD.textContent = original;
        coordsHUD.style.borderColor = 'rgba(255, 255, 255, 0.1)';
      }, 2000);
    }
  }

  async applyAndResimulate() {
    if (!window.state || !window.state.activeWorldId) {
      alert('Please select or generate a full world first before applying sculpt edits!');
      return;
    }

    const worldId = window.state.activeWorldId;
    const seed = window.state.activeSeed;
    const preset = window.state.activePreset;

    const modal = document.getElementById('generation-modal');
    const progressBar = document.getElementById('generation-progress-bar');
    const stepText = document.getElementById('generation-step-text');
    const logTerminal = document.getElementById('generation-log-terminal');
    const subtitle = document.getElementById('generation-subtitle');
    const clock = document.getElementById('generation-clock');
    const nEdits = (this.pendingEdits.elevation_nudges || []).length +
                   (this.pendingEdits.custom_pois || []).length;

    if (!nEdits) {
      alert('There are no pending terrain or story-pin edits to apply.');
      return;
    }
    const terrainCount = (this.pendingEdits.elevation_nudges || []).length;
    const impact = terrainCount
      ? 'This will rebuild terrain, climate, rivers, biomes, settlements, routes, names, lore, and every map.'
      : 'This will rebuild the fantasy layer, labels, lore, and maps.';
    if (!confirm(`${impact}\n\nA new restorable revision will be recorded. Continue?`)) return;
    window.state.isGenerating = true;

    if (modal) modal.classList.remove('hidden');
    if (progressBar) {
      progressBar.style.width = '0%';
      progressBar.classList.add('working');
      progressBar.classList.remove('failed');
    }
    if (stepText) stepText.textContent = 'Cascading your edits through the whole world…';
    if (subtitle) {
      subtitle.textContent = `${worldId} · seed ${seed} · ${preset} · ` +
        `${nEdits} author edit${nEdits === 1 ? '' : 's'}`;
    }
    if (clock) clock.textContent = 'elapsed 0s';
    if (logTerminal) logTerminal.innerHTML = '';
    document.getElementById('btn-cancel-generation')?.classList.add('hidden');

    try {
      const res = await fetch(`/api/worlds/${worldId}/resimulate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          seed: seed,
          preset: preset,
          overrides: this.pendingEdits
        })
      });
      if (!res.ok) throw new Error((await res.json()).error || 're-simulation request failed');

      // One poller serves both pipelines: it reports the phase the server
      // declares, ticks a clock between phases, and streams only new log lines.
      window.pollGenerationLogs(worldId, {
        doneText: 'Re-simulation complete — every layer rebuilt from your edits.',
        onComplete: () => {
          // The server has folded this batch into the world's stored overrides,
          // so the client must drop it — otherwise the next apply would send it
          // again and the same peak would be raised twice.
          if (window.mapEditor) {
            window.mapEditor.pendingEdits = { elevation_nudges: [], custom_pois: [] };
            window.mapEditor.history = [];
            window.mapEditor.redoStack = [];
            window.mapEditor.clearPersisted();
            window.mapEditor.updateEditsBadge();
          }
        }
      });
    } catch (err) {
      console.error('Re-simulation failed:', err);
      window.state.isGenerating = false;
      if (stepText) stepText.textContent = `Could not start re-simulation: ${err.message}`;
      if (progressBar) {
        progressBar.classList.remove('working');
        progressBar.classList.add('failed');
      }
    }
  }
}

// Instantiate on load
window.mapEditor = null;
document.addEventListener('DOMContentLoaded', () => {
  window.mapEditor = new MapEditor();
});
