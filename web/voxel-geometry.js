/* Deterministic surface meshing, shared by the worker and geometry tests. */
(function (root, factory) {
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasVoxelGeometry = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const clamp = (value, lo, hi) => Math.max(lo, Math.min(hi, value));
  const mix = (a, b, t) => a.map((v, i) => v + (b[i] - v) * clamp(t, 0, 1));
  function color(data, index, mode) {
    const f = data.fields, e = f.elevation[index];
    if (mode === 'biomes') return data.biomes[f.biome_id[index]].color;
    if (mode === 'temperature') {
      const t = f.temp_annual[index];
      return t < 10 ? mix([66, 112, 189], [230, 237, 209], (t + 30) / 40)
        : mix([230, 237, 209], [193, 68, 44], (t - 10) / 30);
    }
    if (mode === 'rainfall') return mix([213, 185, 127], [38, 112, 154], f.precip_annual[index] / 3000);
    if (mode === 'realms' && e > 0 && f.realm[index] >= 0) {
      const hue = f.realm[index] * 2.399963229728653;
      return [0, 2.094, 4.189].map(phase => 145 + 65 * Math.cos(hue + phase));
    }
    if (e <= 0) return mix([28, 48, 70], [101, 143, 150], (e + 6500) / 6500);
    if (e < 1200) return mix([100, 150, 79], [174, 161, 105], e / 1200);
    if (e < 3500) return mix([174, 161, 105], [143, 125, 108], (e - 1200) / 2300);
    return mix([143, 125, 108], [242, 242, 230], (e - 3500) / 3000);
  }
  function validate(data) {
    if (data?.schema_version !== 1 || !Number.isInteger(data.width)
        || !Number.isInteger(data.height) || data.width < 1 || data.height < 1
        || data.width > 256 || data.height > 256) throw new Error('Invalid voxel grid.');
    const count = data.width * data.height;
    for (const key of ['elevation', 'biome_id', 'lake', 'is_river', 'realm', 'temp_annual', 'precip_annual']) {
      if (data.fields?.[key]?.length !== count || !data.fields[key].every(Number.isFinite)) {
        throw new Error(`Invalid voxel field: ${key}`);
      }
    }
    if (!Array.isArray(data.biomes) || data.fields.biome_id.some(id => !data.biomes[id]
        || data.biomes[id].color?.length !== 3)) throw new Error('Invalid voxel palette.');
  }
  function build(data, options = {}) {
    validate(data);
    const w = data.width, h = data.height, count = w * h, f = data.fields;
    const step = [100, 250, 500, 1000].includes(Number(options.step)) ? Number(options.step) : 250;
    const relief = clamp(Number(options.relief) || 1, .25, 4);
    const scale = .002 * relief, quantum = step * scale, cell = 160 / Math.max(w, h);
    const levels = new Float32Array(count);
    let min = 0, max = 0;
    for (let i = 0; i < count; i++) {
      const e = options.seafloor === false && f.elevation[i] <= 0 ? -step * 2 : f.elevation[i];
      // Preserve every sampled coast crossing, including land below one step.
      const level = e > 0 ? Math.ceil(e / step) : Math.floor(e / step);
      levels[i] = level * quantum;
      if (!Number.isFinite(levels[i])) throw new Error('Elevation exceeds the 3D display range.');
      min = Math.min(min, levels[i]); max = Math.max(max, levels[i]);
    }
    const base = min - 2 * quantum;
    const neighbor = (x, z) => x < 0 || z < 0 || x >= w || z >= h ? base : levels[z * w + x];
    let faces = count, waterCount = 0;
    const wet = i => f.elevation[i] <= 0 || (options.inland !== false && (f.lake[i] || f.is_river[i]));
    for (let z = 0; z < h; z++) for (let x = 0; x < w; x++) {
      const i = z * w + x, y = levels[i];
      for (const [dx, dz] of [[-1, 0], [1, 0], [0, -1], [0, 1]]) if (y > neighbor(x + dx, z + dz)) faces++;
      if (wet(i)) waterCount++;
    }
    function buffers(n) { return {position: new Float32Array(n * 18), normal: new Float32Array(n * 18), color: new Float32Array(n * 18)}; }
    const terrain = buffers(faces), water = buffers(waterCount);
    let tOffset = 0, wOffset = 0;
    function quad(buffer, offset, corners, normal, rgb) {
      for (const k of [0, 1, 2, 0, 2, 3]) {
        buffer.position.set(corners[k], offset);
        buffer.normal.set(normal, offset);
        buffer.color.set(rgb.map(v => v / 255), offset);
        offset += 3;
      }
      return offset;
    }
    for (let z = 0; z < h; z++) for (let x = 0; x < w; x++) {
      const i = z * w + x, y = levels[i], rgb = color(data, i, options.mode || 'biomes');
      const x0 = (x - w / 2) * cell, x1 = x0 + cell;
      const z0 = (z - h / 2) * cell, z1 = z0 + cell;
      const top = yy => [[x0, yy, z0], [x0, yy, z1], [x1, yy, z1], [x1, yy, z0]];
      tOffset = quad(terrain, tOffset, top(y), [0, 1, 0], rgb);
      let low = neighbor(x - 1, z);
      const side = rgb.map(v => v * .77);
      if (y > low) tOffset = quad(terrain, tOffset, [[x0, low, z0], [x0, low, z1], [x0, y, z1], [x0, y, z0]], [-1, 0, 0], side);
      low = neighbor(x + 1, z);
      if (y > low) tOffset = quad(terrain, tOffset, [[x1, low, z1], [x1, low, z0], [x1, y, z0], [x1, y, z1]], [1, 0, 0], side);
      low = neighbor(x, z - 1);
      if (y > low) tOffset = quad(terrain, tOffset, [[x1, low, z0], [x0, low, z0], [x0, y, z0], [x1, y, z0]], [0, 0, -1], side);
      low = neighbor(x, z + 1);
      if (y > low) tOffset = quad(terrain, tOffset, [[x0, low, z1], [x1, low, z1], [x1, y, z1], [x0, y, z1]], [0, 0, 1], side);
      if (wet(i)) wOffset = quad(water, wOffset, top(f.elevation[i] <= 0 ? .04 : y + .06), [0, 1, 0],
        f.elevation[i] <= 0 ? [57, 144, 177] : [90, 185, 204]);
    }
    return {terrain, water, levels, cell, quantum, base, max, width: w * cell, depth: h * cell,
      faces, columns: count, waterCount};
  }
  function cellAt(data, cell, point) {
    const x = Math.floor(point.x / cell + data.width / 2);
    const z = Math.floor(point.z / cell + data.height / 2);
    if (x < 0 || z < 0 || x >= data.width || z >= data.height) return null;
    const index = z * data.width + x;
    return {index, x, z,
      lat: 90 - (data.source_rows[z] + .5) / data.source_height * 180,
      lon: -180 + (data.source_columns[x] + .5) / data.source_width * 360};
  }
  return {build, cellAt, color, validate};
}));
