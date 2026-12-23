/* Deterministic surface meshing, shared by the worker and geometry tests. */
(function (root, factory) {
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasVoxelGeometry = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const clamp = (value, lo, hi) => Math.max(lo, Math.min(hi, value));
  const mix = (a, b, t) => a.map((v, i) => v + (b[i] - v) * clamp(t, 0, 1));
  const wrap = (v, size) => ((v % size) + size) % size;
  function fullWorld(data) {
    const b = data.bounds;
    return b && Math.abs(b.east - b.west - 360) < .001 && b.north === 90 && b.south === -90;
  }
  // The mesh's long edge is 160 scene units. A ring's saved wall and floor
  // use the same scale at 1×, including when the author zooms into a window.
  function landscapeScale(data) {
    const span = data.horizontal_span_km;
    return data.edge === 'ring' && Number.isFinite(span) && span > 0 ? 160 / (span * 1000) : .0012;
  }
  // A disc's round map (world/disc_terrain.py): its cells past the rim are
  // sampled only so that the ground ends on the rim, and are never drawn.
  const pastRim = data => (data.shape === 'disc' && data.fields.outside) || null;
  function sampling(data, smoothness = 0) {
    const w = data.width, h = data.height, wrapX = fullWorld(data), f = data.fields;
    const at = (array, x, z) => array[clamp(z, 0, h - 1) * w + (wrapX ? wrap(x, w) : clamp(x, 0, w - 1))];
    const heights = new Float64Array(w * h);
    const blend = clamp(Number(smoothness) || 0, 0, 1) * .65;
    for (let z = 0; z < h; z++) for (let x = 0; x < w; x++) {
      const i = z * w + x, e = f.elevation[i];
      let sum = e * 4, weight = 4;
      for (const [dx,dz] of [[-1,0],[1,0],[0,-1],[0,1]]) {
        const next = at(f.elevation,x+dx,z+dz);
        // Preserve the sampled land/water domain while softening local relief.
        if ((next > 0) === (e > 0)) { sum += next; weight++; }
      }
      heights[i] = e * (1 - blend) + sum / weight * blend;
    }
    function bilinear(array, x, z) {
      const x0 = Math.floor(x), z0 = Math.floor(z), fx = x-x0, fz = z-z0;
      return at(array,x0,z0)*(1-fx)*(1-fz) + at(array,x0+1,z0)*fx*(1-fz)
        + at(array,x0,z0+1)*(1-fx)*fz + at(array,x0+1,z0+1)*fx*fz;
    }
    return {heights, bilinear};
  }
  const NATURAL_PALETTE = [[20,48,62],[51,107,117],[77,146,147],[61,121,137],
        [196,186,156],[223,232,229],[168,174,153],[128,140,105],[143,139,121],
        [60,90,64],[140,145,99],[175,159,122],[80,113,66],[48,91,66],
        [123,147,86],[133,143,89],[204,182,130],[166,157,99],[144,149,78],
        [77,119,64],[42,97,59],[81,121,103],[53,102,88]];
  const LIMITS = Object.freeze({detail: 2048, samples: 2097152});
  function color(data, index, mode) {
    const f = data.fields, e = f.elevation[index];
    if (mode === 'natural') {
      if (e <= 0) return mix([18,43,58], [96,153,151], Math.exp(e / 950));
      // The Satellite look's own ground (world/voxels.py COLOUR_FIELDS):
      // canopy, rock, desert and snow are already in it.
      if (f.natural_r) return [f.natural_r[index], f.natural_g[index], f.natural_b[index]];
      let rgb = NATURAL_PALETTE[f.biome_id[index]] || [132,145,102];
      const snow = clamp((e - 2900) / 3300, 0, 1) * clamp((8 - f.temp_annual[index]) / 18, 0, 1);
      rgb = mix(rgb, [157,148,126], clamp((e - 1200) / 3300, 0, .68));
      return mix(rgb, [231,236,229], snow);
    }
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
        || data.width > LIMITS.detail || data.height > LIMITS.detail
        || data.width * data.height > LIMITS.samples) throw new Error(t('Invalid voxel grid.'));
    const count = data.width * data.height;
    for (const key of ['elevation', 'biome_id', 'lake', 'is_river', 'realm', 'temp_annual', 'precip_annual']) {
      if (data.fields?.[key]?.length !== count || !data.fields[key].every(Number.isFinite)) {
        throw new Error(t('Invalid voxel field: {field}', { field: key }));
      }
    }
    if (data.shape === 'disc' && (data.fields.outside?.length !== count || !(data.cell_km > 0) || !(data.rim_km > 0)
        || ![data.x0_km, data.y0_km].every(Number.isFinite))) throw new Error(t('Invalid voxel grid.'));
    if (!Array.isArray(data.biomes) || data.fields.biome_id.some(id => !data.biomes[id]
        || data.biomes[id].color?.length !== 3)) throw new Error(t('Invalid voxel palette.'));
  }
  function compactFields(data) {
    // Plain arrays (fixtures, tests) become typed arrays; decoded samples
    // already are and are kept as they arrived.
    const fields = {};
    for (const [key, values] of Object.entries(data.fields)) {
      if (ArrayBuffer.isView(values)) { fields[key] = values; continue; }
      const Type = ['biome_id', 'realm'].includes(key) ? Int32Array
        : ['lake', 'is_river'].includes(key) ? Uint8Array : Float64Array;
      fields[key] = new Type(values);
    }
    return {...data, fields};
  }
  const MAGIC = 'ATLASVOX';
  const TYPES = {float32: Float32Array, int32: Int32Array, uint8: Uint8Array};
  function decode(buffer) {
    // The wire format is a JSON header followed by 4-byte-aligned typed
    // arrays (world/voxels.py encode). A JSON body is still understood so a
    // plain error or fixture object reaches validate() with a useful message.
    const bytes = new Uint8Array(buffer);
    const text = new TextDecoder();
    if (bytes.length < 12 || text.decode(bytes.subarray(0, 8)) !== MAGIC) {
      try { return JSON.parse(text.decode(bytes)); }
      catch (_) { throw new Error(t('Invalid voxel sample.')); }
    }
    const length = new DataView(buffer).getUint32(8, true);
    if (12 + length > bytes.length) throw new Error(t('Invalid voxel sample.'));
    const header = JSON.parse(text.decode(bytes.subarray(12, 12 + length)));
    const encoding = header.encoding;
    if (encoding?.format !== 'cartovox-voxel-sample' || encoding.version !== 1 || !Array.isArray(encoding.layout)) {
      throw new Error(t('Unsupported voxel sample encoding.'));
    }
    const fields = {};
    for (const entry of encoding.layout) {
      const Type = TYPES[entry.dtype];
      const offset = 12 + length + entry.offset;
      if (!Type || !Number.isInteger(entry.count) || entry.count < 0 || offset % 4
          || offset + entry.count * Type.BYTES_PER_ELEMENT > bytes.length) throw new Error(t('Invalid voxel sample.'));
      fields[entry.name] = new Type(buffer, offset, entry.count);
    }
    delete header.encoding;
    return {...header, fields};
  }
  function build(data, options = {}) {
    validate(data);
    const w = data.width, h = data.height, count = w * h, f = data.fields;
    const step = [100, 250, 500, 1000].includes(Number(options.step)) ? Number(options.step) : 250;
    const relief = clamp(Number(options.relief) || 1, .25, 4);
    const metersToScene = landscapeScale(data);
    const film = Math.min(1, metersToScene / .0012);
    const scale = metersToScene * relief, quantum = step * scale, cell = 160 / Math.max(w, h);
    const heights = options.smoothness ? sampling(data, options.smoothness).heights : f.elevation;
    const levels = new Float32Array(count), past = pastRim(data);
    let min = 0, max = 0, columns = 0;
    for (let i = 0; i < count; i++) {
      if (past?.[i]) continue;
      columns++;
      const e = options.seafloor === false && f.elevation[i] <= 0 ? -step * 2 : heights[i];
      // Preserve every sampled coast crossing, including land below one step.
      const level = e > 0 ? Math.ceil(e / step) : Math.floor(e / step);
      levels[i] = level * quantum;
      if (!Number.isFinite(levels[i])) throw new Error(t('Elevation exceeds the 3D display range.'));
      min = Math.min(min, levels[i]); max = Math.max(max, levels[i]);
    }
    const base = min - 2 * quantum;
    const neighbor = (x, z) => x < 0 || z < 0 || x >= w || z >= h || past?.[z * w + x] ? base : levels[z * w + x];
    let faces = columns, waterCount = 0;
    const wet = i => f.elevation[i] <= 0 || (options.inland !== false && (f.lake[i] || f.is_river[i]));
    for (let z = 0; z < h; z++) for (let x = 0; x < w; x++) {
      const i = z * w + x, y = levels[i];
      if (past?.[i]) continue;
      for (const [dx, dz] of [[-1, 0], [1, 0], [0, -1], [0, 1]]) if (y > neighbor(x + dx, z + dz)) faces++;
      if (wet(i)) waterCount++;
    }
    function buffers(n) {
      const vertices = n * 4;
      // Share each quad's corners, preserving hard edges between adjacent faces.
      // Axis normals are exact in signed bytes; 16-bit linear colors retain
      // smooth dark-water gradients while halving the old float-only allocation.
      const result = {position: new Float32Array(vertices * 3), normal: new Int8Array(vertices * 3), color: new Uint16Array(vertices * 3)};
      result.index = vertices < 65536 ? new Uint16Array(n * 6) : new Uint32Array(n * 6);
      return result;
    }
    const terrain = buffers(faces), water = buffers(waterCount);
    let tOffset = 0, wOffset = 0;
    function quad(buffer, offset, corners, normal, rgb) {
      const vertex = offset / 3;
      buffer.index.set([vertex, vertex + 1, vertex + 2, vertex, vertex + 2, vertex + 3], offset / 2);
      const linearRgb = rgb.map(v => Math.round(clamp(linear(v / 255), 0, 1) * 65535));
      const packedNormal = normal.map(v => v * 127);
      for (let k = 0; k < 4; k++) {
        buffer.position.set(corners[k], offset);
        buffer.normal.set(packedNormal, offset);
        buffer.color.set(linearRgb, offset);
        offset += 3;
      }
      return offset;
    }
    for (let z = 0; z < h; z++) for (let x = 0; x < w; x++) {
      if (past?.[z * w + x]) continue;
      const i = z * w + x, y = levels[i], rgb = color(data, i, options.mode || 'biomes');
      const x0 = (x - w / 2) * cell, x1 = x0 + cell;
      const z0 = (z - h / 2) * cell, z1 = z0 + cell;
      const top = yy => [[x0, yy, z0], [x0, yy, z1], [x1, yy, z1], [x1, yy, z0]];
      tOffset = quad(terrain, tOffset, top(y), [0, 1, 0], rgb);
      let low = neighbor(x - 1, z);
      const side = rgb.map(v => v * .9);
      if (y > low) tOffset = quad(terrain, tOffset, [[x0, low, z0], [x0, low, z1], [x0, y, z1], [x0, y, z0]], [-1, 0, 0], side);
      low = neighbor(x + 1, z);
      if (y > low) tOffset = quad(terrain, tOffset, [[x1, low, z1], [x1, low, z0], [x1, y, z0], [x1, y, z1]], [1, 0, 0], side);
      low = neighbor(x, z - 1);
      if (y > low) tOffset = quad(terrain, tOffset, [[x1, low, z0], [x0, low, z0], [x0, y, z0], [x1, y, z0]], [0, 0, -1], side);
      low = neighbor(x, z + 1);
      if (y > low) tOffset = quad(terrain, tOffset, [[x0, low, z1], [x1, low, z1], [x1, y, z1], [x0, y, z1]], [0, 0, 1], side);
      if (wet(i)) wOffset = quad(water, wOffset, top(f.elevation[i] <= 0 ? .04 * film : y + .06 * film), [0, 1, 0],
        f.elevation[i] <= 0 ? mix([14,53,78], [73,157,166], Math.exp(f.elevation[i] / 700)) : [62,123,135]);
    }
    return {surface: 'voxel', terrain, water, levels, cell, quantum, base, max, width: w * cell, depth: h * cell,
      faces, columns, waterCount, stand: !past};
  }
  function cellAt(data, cell, point) {
    const x = Math.floor(point.x / cell + data.width / 2);
    const z = Math.floor(point.z / cell + data.height / 2);
    if (x < 0 || z < 0 || x >= data.width || z >= data.height) return null;
    const index = z * data.width + x;
    // A disc's place is read on its plane, in km from the hub.
    if (data.shape === 'disc') return data.fields.outside[index] ? null : {index, x, z,
      x_km: data.x0_km + (x + .5) * data.cell_km, y_km: data.y0_km - (z + .5) * data.cell_km};
    return {index, x, z,
      lat: 90 - (data.source_rows[z] + .5) / data.source_height * 180,
      lon: -180 + (data.source_columns[x] + .5) / data.source_width * 360};
  }
  function linear(v) { return v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }
  return {build, cellAt, color, validate, linear, fullWorld, landscapeScale, sampling, pastRim, LIMITS, compactFields, decode};
}));
