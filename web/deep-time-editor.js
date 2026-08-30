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

  return {
    maskFromRgba,
    analyseMask,
    enclosedOceanRegion,
    fillEnclosedRgba,
  };
}));
