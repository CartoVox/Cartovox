/* Pure mask analysis and fill operations for the Deep Time crust editor. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasDeepTimeEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  function dimensions(width, height) {
    const w = Math.max(1, Math.floor(Number(width) || 0));
    const h = Math.max(1, Math.floor(Number(height) || 0));
    return { width: w, height: h, size: w * h };
  }

  function maskFromRgba(rgba, width, height) {
    const shape = dimensions(width, height);
    if (!rgba || rgba.length < shape.size * 4) {
      throw new Error('RGBA mask data is smaller than its declared dimensions');
    }
    const mask = new Uint8Array(shape.size);
    for (let index = 0; index < shape.size; index += 1) {
      const offset = index * 4;
      const luminance = rgba[offset] * 0.2126
        + rgba[offset + 1] * 0.7152
        + rgba[offset + 2] * 0.0722;
      mask[index] = rgba[offset + 3] > 24 && luminance >= 127.5 ? 1 : 0;
    }
    return mask;
  }

  function analyseMask(mask, width, height) {
    const shape = dimensions(width, height);
    if (!mask || mask.length < shape.size) {
      throw new Error('Mask data is smaller than its declared dimensions');
    }
    const visited = new Uint8Array(shape.size);
    const queue = new Int32Array(shape.size);
    let componentCount = 0;
    let largestComponentPixels = 0;
    let landPixels = 0;
    let landWeight = 0;
    let totalWeight = 0;

    for (let y = 0; y < shape.height; y += 1) {
      const latitude = 90 - (y + 0.5) / shape.height * 180;
      const rowWeight = Math.max(0, Math.cos(latitude * Math.PI / 180));
      totalWeight += rowWeight * shape.width;
      for (let x = 0; x < shape.width; x += 1) {
        const index = y * shape.width + x;
        if (mask[index]) {
          landPixels += 1;
          landWeight += rowWeight;
        }
      }
    }

    for (let start = 0; start < shape.size; start += 1) {
      if (!mask[start] || visited[start]) continue;
      componentCount += 1;
      let head = 0;
      let tail = 0;
      let count = 0;
      visited[start] = 1;
      queue[tail++] = start;
      while (head < tail) {
        const index = queue[head++];
        count += 1;
        const x = index % shape.width;
        const y = Math.floor(index / shape.width);
        const left = (x + shape.width - 1) % shape.width;
        const right = (x + 1) % shape.width;
        const neighbours = [
          y * shape.width + left,
          y * shape.width + right,
        ];
        if (y > 0) neighbours.push(
          index - shape.width,
          (y - 1) * shape.width + left,
          (y - 1) * shape.width + right,
        );
        if (y + 1 < shape.height) neighbours.push(
          index + shape.width,
          (y + 1) * shape.width + left,
          (y + 1) * shape.width + right,
        );
        for (const neighbour of neighbours) {
          if (mask[neighbour] && !visited[neighbour]) {
            visited[neighbour] = 1;
            queue[tail++] = neighbour;
          }
        }
      }
      largestComponentPixels = Math.max(largestComponentPixels, count);
    }

    return {
      landFraction: totalWeight > 0 ? landWeight / totalWeight : 0,
      landPixelFraction: landPixels / shape.size,
      componentCount,
      largestComponentShare: landPixels > 0
        ? largestComponentPixels / landPixels : 0,
    };
  }

  function enclosedOceanRegion(mask, width, height, startX, startY) {
    const shape = dimensions(width, height);
    const x0 = Math.max(0, Math.min(shape.width - 1, Math.floor(Number(startX) || 0)));
    const y0 = Math.max(0, Math.min(shape.height - 1, Math.floor(Number(startY) || 0)));
    const start = y0 * shape.width + x0;
    if (mask[start]) return [];

    const visited = new Uint8Array(shape.size);
    const queue = new Int32Array(shape.size);
    let head = 0;
    let tail = 0;
    let touchesPolarEdge = false;
    visited[start] = 1;
    queue[tail++] = start;
    while (head < tail) {
      const index = queue[head++];
      const x = index % shape.width;
      const y = Math.floor(index / shape.width);
      if (y === 0 || y === shape.height - 1) touchesPolarEdge = true;
      const neighbours = [
        y * shape.width + ((x + shape.width - 1) % shape.width),
        y * shape.width + ((x + 1) % shape.width),
      ];
      if (y > 0) neighbours.push(index - shape.width);
      if (y + 1 < shape.height) neighbours.push(index + shape.width);
      for (const neighbour of neighbours) {
        if (!mask[neighbour] && !visited[neighbour]) {
          visited[neighbour] = 1;
          queue[tail++] = neighbour;
        }
      }
    }
    if (touchesPolarEdge) return null;
    return Array.from(queue.subarray(0, tail));
  }

  function fillEnclosedRgba(rgba, width, height, startX, startY) {
    const mask = maskFromRgba(rgba, width, height);
    const region = enclosedOceanRegion(mask, width, height, startX, startY);
    if (region === null) return { filled: false, reason: 'open', changedPixels: 0 };
    if (!region.length) return { filled: false, reason: 'land', changedPixels: 0 };
    for (const index of region) {
      const offset = index * 4;
      rgba[offset] = 255;
      rgba[offset + 1] = 255;
      rgba[offset + 2] = 255;
      rgba[offset + 3] = 255;
    }
    return { filled: true, reason: 'filled', changedPixels: region.length };
  }

  /* --- painted plates ----------------------------------------------------
     Plate ids live in a Uint8Array at the plate layer's own resolution: 0 is
     unpainted, 1 upwards the plate's number as the author sees it. */

  function wrapX(x, width) {
    return ((x % width) + width) % width;
  }

  /* Paint a capsule from `from` to `to` (pixel coordinates), wrapping across
     the left and right edges. Returns the pixels that changed. */
  function stampPlateStroke(ids, width, height, from, to, radius, plate) {
    const shape = dimensions(width, height);
    const r = Math.max(0.5, Number(radius) || 0);
    const minY = Math.max(0, Math.floor(Math.min(from.y, to.y) - r));
    const maxY = Math.min(shape.height - 1, Math.ceil(Math.max(from.y, to.y) + r));
    const minX = Math.floor(Math.min(from.x, to.x) - r);
    const maxX = Math.ceil(Math.max(from.x, to.x) + r);
    const dx = to.x - from.x;
    const dy = to.y - from.y;
    const length2 = dx * dx + dy * dy;
    let changed = 0;
    for (let y = minY; y <= maxY; y += 1) {
      const py = y + 0.5;
      for (let x = minX; x <= maxX; x += 1) {
        const px = x + 0.5;
        let t = length2 > 0 ? ((px - from.x) * dx + (py - from.y) * dy) / length2 : 0;
        t = Math.max(0, Math.min(1, t));
        const cx = from.x + t * dx;
        const cy = from.y + t * dy;
        if ((px - cx) * (px - cx) + (py - cy) * (py - cy) > r * r) continue;
        const index = y * shape.width + wrapX(x, shape.width);
        if (ids[index] !== plate) {
          ids[index] = plate;
          changed += 1;
        }
      }
    }
    return changed;
  }

  /* Bucket fill: the connected run of whatever id lies under the point
     (four-connected, wrapping in longitude) becomes `plate`. */
  function fillPlateRegion(ids, width, height, startX, startY, plate) {
    const shape = dimensions(width, height);
    const x0 = Math.max(0, Math.min(shape.width - 1, Math.floor(Number(startX) || 0)));
    const y0 = Math.max(0, Math.min(shape.height - 1, Math.floor(Number(startY) || 0)));
    const start = y0 * shape.width + x0;
    const target = ids[start];
    if (target === plate) return 0;
    const queue = new Int32Array(shape.size);
    let head = 0;
    let tail = 0;
    ids[start] = plate;
    queue[tail++] = start;
    while (head < tail) {
      const index = queue[head++];
      const x = index % shape.width;
      const y = Math.floor(index / shape.width);
      const neighbours = [
        y * shape.width + wrapX(x - 1, shape.width),
        y * shape.width + wrapX(x + 1, shape.width),
      ];
      if (y > 0) neighbours.push(index - shape.width);
      if (y + 1 < shape.height) neighbours.push(index + shape.width);
      for (const neighbour of neighbours) {
        if (ids[neighbour] === target) {
          ids[neighbour] = plate;
          queue[tail++] = neighbour;
        }
      }
    }
    return tail;
  }

  /* Sample a plate map onto another grid the way the server does (nearest
     neighbour, the source pixel under each target pixel's centre), so the
     check below sees exactly the map a run would start from. */
  function samplePlates(ids, width, height, targetWidth, targetHeight) {
    const source = dimensions(width, height);
    const target = dimensions(targetWidth, targetHeight);
    const out = new Uint8Array(target.size);
    for (let y = 0; y < target.height; y += 1) {
      const sy = Math.min(source.height - 1,
        Math.floor((y + 0.5) * source.height / target.height));
      for (let x = 0; x < target.width; x += 1) {
        const sx = Math.min(source.width - 1,
          Math.floor((x + 0.5) * source.width / target.width));
        out[y * target.width + x] = ids[sy * source.width + sx];
      }
    }
    return out;
  }

  /* Every painted plate, with how many separate pieces it is in
     (four-connected, wrapping in longitude, like the server's check) and
     its share of the sphere. A plate in two pieces is two plates. */
  function analysePlates(ids, width, height) {
    const shape = dimensions(width, height);
    if (!ids || ids.length < shape.size) {
      throw new Error('Plate data is smaller than its declared dimensions');
    }
    const visited = new Uint8Array(shape.size);
    const queue = new Int32Array(shape.size);
    const pieces = {};
    const weights = {};
    let totalWeight = 0;
    for (let y = 0; y < shape.height; y += 1) {
      const latitude = 90 - (y + 0.5) / shape.height * 180;
      const rowWeight = Math.max(0, Math.cos(latitude * Math.PI / 180));
      totalWeight += rowWeight * shape.width;
      for (let x = 0; x < shape.width; x += 1) {
        const plate = ids[y * shape.width + x];
        if (plate) weights[plate] = (weights[plate] || 0) + rowWeight;
      }
    }
    for (let start = 0; start < shape.size; start += 1) {
      const plate = ids[start];
      if (!plate || visited[start]) continue;
      pieces[plate] = (pieces[plate] || 0) + 1;
      let head = 0;
      let tail = 0;
      visited[start] = 1;
      queue[tail++] = start;
      while (head < tail) {
        const index = queue[head++];
        const x = index % shape.width;
        const y = Math.floor(index / shape.width);
        const neighbours = [
          y * shape.width + wrapX(x - 1, shape.width),
          y * shape.width + wrapX(x + 1, shape.width),
        ];
        if (y > 0) neighbours.push(index - shape.width);
        if (y + 1 < shape.height) neighbours.push(index + shape.width);
        for (const neighbour of neighbours) {
          if (ids[neighbour] === plate && !visited[neighbour]) {
            visited[neighbour] = 1;
            queue[tail++] = neighbour;
          }
        }
      }
    }
    const plates = Object.keys(pieces).map(Number).sort((a, b) => a - b);
    return {
      plates,
      pieces,
      shares: Object.fromEntries(plates.map(plate =>
        [plate, totalWeight > 0 ? weights[plate] / totalWeight : 0])),
      split: plates.filter(plate => pieces[plate] > 1),
    };
  }

  return {
    maskFromRgba,
    analyseMask,
    enclosedOceanRegion,
    fillEnclosedRgba,
    stampPlateStroke,
    fillPlateRegion,
    samplePlates,
    analysePlates,
  };
}));
