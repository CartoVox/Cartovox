/* Shared WebGL2 3D renderer for multi-ring systems (K10b).

   Draws all 2-5 concentric rings of a ring system around their shared star
   using pure WebGL2 (zero three.js dependency):
     - each ring at its true relative radius, width, tilted plane, gimbal
       precession and diurnal spin (web/ring-system-math.js);
     - each ring's inner face wearing its own built map texture, with optional
       tile-level LOD overlay as the camera approaches a spot (K10a pattern);
     - real-time analytical K11b eclipse shadows cast by inner rings onto
       outer rings;
     - central glowing star tinted by star_type and subtle gimbal hinge ticks;
     - on-demand rendering when paused (zero idle RAF spin) and clean GPU
       disposal;
     - automatic interactive 2D-canvas 3D projection fallback when WebGL2 is
       unavailable in the World System View (Title screen stays on its still). */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory(root.CartoVoxRingSystemMath));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.CartoVoxRingSystemGL = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (M) {
  'use strict';
  const STRIDE = 9;
  const PART = Object.freeze({ ground: 0, hull: 1, wall: 2 });
  const DEFAULT_SEGMENTS = 192;

  /* Software WebGL renderer check (matches web/title-backdrop.js & flythrough.js). */
  function detectRenderer(gl) {
    try {
      const debug = gl?.getExtension?.('WEBGL_debug_renderer_info');
      const name = String(gl?.getParameter?.(debug ? debug.UNMASKED_RENDERER_WEBGL : gl.RENDERER) || '');
      const software = /SwiftShader|llvmpipe|softpipe|software|WARP/i.test(name);
      return { name, software };
    } catch (_err) {
      return { name: '', software: false };
    }
  }

  /* Resolve a CSS expression through theme tokens into [r, g, b] in 0..1. */
  function themeColour(doc, host, expression, fallback) {
    try {
      const probe = doc.createElement('span');
      probe.style.color = expression;
      probe.style.display = 'none';
      host.appendChild(probe);
      const said = doc.defaultView.getComputedStyle(probe).color || '';
      probe.remove();
      const nums = (said.match(/-?[\d.]+/g) || []).map(Number);
      if (said.startsWith('color(srgb') && nums.length >= 3) return nums.slice(0, 3);
      if (said.startsWith('rgb') && nums.length >= 3) return nums.slice(0, 3).map(v => v / 255);
    } catch (_err) { /* fallback */ }
    return fallback;
  }

  /* Winding helper: ensure every triangle faces `normal`. */
  function orientTriangle(points, a, b, c, normalFn) {
    const at = idx => [points[idx * STRIDE], points[idx * STRIDE + 1], points[idx * STRIDE + 2]];
    const p = at(a);
    const q = at(b);
    const r = at(c);
    const u = [q[0] - p[0], q[1] - p[1], q[2] - p[2]];
    const w = [r[0] - p[0], r[1] - p[1], r[2] - p[2]];
    const cr = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]];
    const cx = (p[0] + q[0] + r[0]) / 3;
    const cz = (p[2] + q[2] + r[2]) / 3;
    const n = normalFn(cx, cz);
    return cr[0] * n[0] + cr[1] * n[1] + cr[2] * n[2] >= 0 ? [a, b, c] : [a, c, b];
  }

  /* Interleaved mesh for one concentric ring at radius R and axial width W.
     In 'outside' orbital-ring mode (outerGround=true), the outer deck wears
     the inhabited map (PART.ground) and the inner face is the dark underside. */
  function buildRingMesh(radius, width, hullRadius, wallInset, segments = DEFAULT_SEGMENTS, outerGround = false) {
    const points = [];
    const triangles = [];
    const half = width * 0.5;
    const pushLoop = (r, y, normalFn, v, part) => {
      const start = points.length / STRIDE;
      for (let i = 0; i <= segments; i += 1) {
        const angle = (i / segments) * Math.PI * 2;
        const x = Math.sin(angle);
        const z = Math.cos(angle);
        const n = normalFn(x, z);
        points.push(x * r, y, z * r, n[0], n[1], n[2], 1 - i / segments, v, part);
      }
      return start;
    };
    const join = (a, b, normalFn) => {
      for (let i = 0; i < segments; i += 1) {
        const t1 = orientTriangle(points, a + i, b + i, a + i + 1, normalFn);
        const t2 = orientTriangle(points, a + i + 1, b + i, b + i + 1, normalFn);
        triangles.push(t1[0], t1[1], t1[2], t2[0], t2[1], t2[2]);
      }
    };
    const inward = (x, z) => [-x, 0, -z];
    const outward = (x, z) => [x, 0, z];
    const up = () => [0, 1, 0];
    const down = () => [0, -1, 0];
    const innerPart = outerGround ? PART.hull : PART.ground;
    const outerPart = outerGround ? PART.ground : PART.hull;
    join(pushLoop(radius, half, inward, 0, innerPart), pushLoop(radius, -half, inward, 1, innerPart), inward);
    join(pushLoop(hullRadius, half, outward, 0, outerPart), pushLoop(hullRadius, -half, outward, 1, outerPart), outward);
    join(pushLoop(wallInset, half, up, 0, PART.wall), pushLoop(hullRadius, half, up, 0, PART.wall), up);
    join(pushLoop(wallInset, -half, down, 1, PART.wall), pushLoop(hullRadius, -half, down, 1, PART.wall), down);
    return { points: new Float32Array(points), triangles: new Uint16Array(triangles) };
  }

  /* --- Shaders ---------------------------------------------------------- */
  const RING_VERT = `#version 300 es
    in vec3 aPos;
    in vec3 aNormal;
    in vec2 aUv;
    in float aPart;
    uniform mat4 uModel;
    uniform mat4 uViewProj;
    out vec3 vWorld;
    out vec3 vNormal;
    out vec2 vUv;
    out float vPart;
    out float vLocalY;
    void main() {
      vec4 world = uModel * vec4(aPos, 1.0);
      vWorld = world.xyz;
      vNormal = mat3(uModel) * aNormal;
      vUv = aUv;
      vPart = aPart;
      vLocalY = aPos.y;
      gl_Position = uViewProj * world;
    }`;

  const RING_FRAG = `#version 300 es
    precision highp float;
    uniform sampler2D uMap;
    uniform int uHasMap;
    uniform sampler2D uTile;
    uniform vec4 uTileRect;
    uniform float uTileMix;
    uniform vec3 uEye;
    uniform vec3 uStarColour;
    uniform int uLightMode;
    uniform vec3 uStarDir;
    uniform vec3 uHull;
    uniform vec3 uRim;
    uniform vec3 uAir;
    uniform vec3 uAccent;
    uniform float uHighlight;
    uniform float uCloseBlend;
    uniform int uEclipsesEnabled;
    uniform int uCasterCount;
    uniform vec3 uCasterNormal[4];
    uniform vec4 uCasterGeom[4];
    uniform float uTargetHalfWidth;
    uniform float uExposed;

    in vec3 vWorld;
    in vec3 vNormal;
    in vec2 vUv;
    in float vPart;
    in float vLocalY;
    out vec4 colour;

    float evalEclipse() {
      if (uEclipsesEnabled == 0 || uCasterCount == 0 || uLightMode == 2) return 0.0;
      float trans = 1.0;
      if (uLightMode == 1) {
        vec3 sDir = normalize(uStarDir);
        for (int i = 0; i < 4; i++) {
          if (i >= uCasterCount) break;
          vec3 nj = uCasterNormal[i];
          float rJ = uCasterGeom[i].x;
          float hJ = uCasterGeom[i].y;
          float deltaJ = uCasterGeom[i].z;
          float pPar = dot(vWorld, nj);
          float sPar = dot(sDir, nj);
          vec3 r = vWorld - pPar * nj;
          vec3 d = sDir - sPar * nj;
          float a = dot(d, d);
          if (a < 1e-10) continue;
          float b = 2.0 * dot(r, d);
          float c = dot(r, r) - rJ * rJ;
          float disc = b * b - 4.0 * a * c;
          if (disc < 0.0) continue;
          float rt = sqrt(disc);
          float s1 = (-b - rt) / (2.0 * a);
          float s2 = (-b + rt) / (2.0 * a);
          float sHit = s1 > 0.0 ? s1 : (s2 > 0.0 ? s2 : -1.0);
          if (sHit <= 0.0) continue;
          float zJ = pPar + sHit * sPar;
          float geom = smoothstep(hJ + deltaJ, hJ - deltaJ, abs(zJ));
          float atten = clamp(0.55 * 0.78 * geom, 0.0, 0.78);
          trans *= (1.0 - atten);
        }
        return clamp(1.0 - trans, 0.0, 0.90);
      }
      vec3 dHat = normalize(vWorld);
      for (int i = 0; i < 4; i++) {
        if (i >= uCasterCount) break;
        vec3 nj = uCasterNormal[i];
        float rJ = uCasterGeom[i].x;
        float hJ = uCasterGeom[i].y;
        float deltaJ = uCasterGeom[i].z;
        float copW = uCasterGeom[i].w;
        float dPar = dot(dHat, nj);
        float dPerp = sqrt(max(1.0 - dPar * dPar, 1e-10));
        float zJ = rJ * (dPar / dPerp);
        float geom = smoothstep(hJ + deltaJ, hJ - deltaJ, abs(zJ));
        float atten = 0.78 * geom;
        if (copW > 1e-5) {
          float midSigma = max(0.32 * uTargetHalfWidth, 1e-4);
          float core = exp(-0.5 * (vLocalY / midSigma) * (vLocalY / midSigma));
          float copAtten = 0.28 * geom * (0.35 + 0.65 * core);
          atten = mix(atten, copAtten, copW);
        }
        trans *= (1.0 - clamp(atten, 0.0, 0.78));
      }
      return clamp(1.0 - trans, 0.0, 0.90);
    }

    vec3 sampleGround(vec2 uv) {
      vec3 base = uHasMap > 0 ? texture(uMap, uv).rgb : vec3(0.24, 0.42, 0.56);
      if (uTileMix > 0.001) {
        float uSpan = max(uTileRect.z - uTileRect.x, 1e-5);
        float vSpan = max(uTileRect.w - uTileRect.y, 1e-5);
        float u = uv.x;
        if (u < uTileRect.x && u + 1.0 <= uTileRect.z) u += 1.0;
        if (u >= uTileRect.x && u <= uTileRect.z && uv.y >= uTileRect.y && uv.y <= uTileRect.w) {
          vec2 tUv = vec2((u - uTileRect.x) / uSpan, (uv.y - uTileRect.y) / vSpan);
          float edge = min(min(tUv.x, 1.0 - tUv.x), min(tUv.y, 1.0 - tUv.y));
          float feather = smoothstep(0.0, 0.04, edge) * uTileMix;
          base = mix(base, texture(uTile, tUv).rgb, feather);
        }
      }
      return base;
    }

    void main() {
      vec3 n = normalize(vNormal);
      vec3 viewDir = normalize(uEye - vWorld);
      float facing = max(dot(n, viewDir), 0.0);
      float graze = pow(1.0 - facing, 2.8);
      if (vPart < 0.5) {
        vec3 texCol = sampleGround(vUv);
        float starLit = 1.0;
        if (uLightMode == 0) {
          vec3 toStar = normalize(-vWorld);
          starLit = 0.25 + 0.85 * max(dot(n, toStar), 0.0);
        } else if (uLightMode == 1) {
          starLit = 0.22 + 0.88 * max(dot(n, normalize(uStarDir)), 0.0);
        } else {
          starLit = 0.96;
        }
        vec3 starTint = mix(vec3(1.0), uStarColour, 0.28 * (1.0 - uCloseBlend * 0.7));
        float dayLift = mix(starLit, 0.96, uCloseBlend * 0.85);
        vec3 lit = texCol * starTint * mix(0.82 + 0.18 * facing, 1.0, uCloseBlend * 0.7) * dayLift;
        float eclipse = evalEclipse() * (1.0 - uCloseBlend * 0.85);
        if (eclipse > 0.002) {
          vec3 dusk = mix(lit * vec3(0.18, 0.24, 0.40), vec3(0.03, 0.05, 0.12), 0.35 * eclipse);
          lit = mix(lit, dusk, eclipse);
        }
        // A field set in from each edge (uExposed, the share of the width
        // beyond it): the strips past it hold no air to haze, and the field
        // stands as a pale blue line at its foot.
        float across = min(vUv.y, 1.0 - vUv.y);
        float aired = uExposed > 0.0 && across < uExposed ? 0.0 : 1.0;
        vec3 outCol = mix(lit, uAir * (1.0 - 0.5 * eclipse), aired * graze * 0.30 * (1.0 - uCloseBlend * 0.7));
        if (uExposed > 0.0) {
          float line = 1.0 - smoothstep(0.0, max(fwidth(across) * 1.5, 0.002), abs(across - uExposed));
          outCol = mix(outCol, vec3(0.55, 0.82, 1.0), 0.85 * line);
        }
        if (uHighlight > 0.01) {
          float rimEdge = smoothstep(0.38, 0.50, abs(vUv.y - 0.5));
          outCol = mix(outCol, uAccent, (0.14 + 0.36 * rimEdge) * uHighlight);
        }
        colour = vec4(outCol, 1.0);
      } else {
        vec3 key = uLightMode == 1 ? normalize(uStarDir) : normalize(vec3(-0.45, 0.72, 0.52));
        float lit = max(dot(n, key), 0.0);
        vec3 base = vPart < 1.5 ? uHull : uRim;
        vec3 outCol = base * (0.46 + 0.72 * lit) + uAir * graze * 0.18;
        if (uHighlight > 0.01) {
          outCol = mix(outCol, uAccent, (vPart < 1.5 ? 0.22 : 0.65) * uHighlight);
        }
        colour = vec4(outCol, 1.0);
      }
    }`;

  /* Glowing central star billboard positioned at the origin in 3D space. */
  const STAR_VERT = `#version 300 es
    in vec2 aCorner;
    uniform mat4 uViewProj;
    uniform vec3 uRight;
    uniform vec3 uUp;
    uniform float uRadius;
    out vec2 vQuad;
    void main() {
      vQuad = aCorner;
      vec3 world = uRight * (aCorner.x * uRadius) + uUp * (aCorner.y * uRadius);
      gl_Position = uViewProj * vec4(world, 1.0);
    }`;

  const STAR_FRAG = `#version 300 es
    precision highp float;
    uniform vec3 uStarColour;
    uniform float uIntensity;
    in vec2 vQuad;
    out vec4 colour;
    void main() {
      float d = length(vQuad);
      if (d > 1.0) discard;
      float core = exp(-d * d * 24.0);
      float halo = exp(-d * 4.2) * 0.68;
      float outer = pow(max(0.0, 1.0 - d), 3.0) * 0.25;
      float alpha = clamp((core + halo + outer) * uIntensity, 0.0, 1.0);
      vec3 col = mix(uStarColour, vec3(1.0, 0.99, 0.96), clamp(core * 1.15, 0.0, 1.0));
      colour = vec4(col, alpha);
    }`;

  /* UV sphere mesh for the central planet in Planet + ring systems.
     Vertex stride: pos(3) + normal(3) + uv(2) = 8 floats. */
  function buildSphereMesh(radius, lonSegs = 48, latSegs = 24) {
    const pts = [];
    const tris = [];
    for (let j = 0; j <= latSegs; j += 1) {
      const v = j / latSegs;
      const phi = (0.5 - v) * Math.PI;
      const cp = Math.cos(phi);
      const sp = Math.sin(phi);
      for (let i = 0; i <= lonSegs; i += 1) {
        const u = i / lonSegs;
        const theta = (u - 0.5) * Math.PI * 2;
        const nx = cp * Math.sin(theta);
        const ny = sp;
        const nz = cp * Math.cos(theta);
        pts.push(nx * radius, ny * radius, nz * radius, nx, ny, nz, u, v);
      }
    }
    const row = lonSegs + 1;
    for (let j = 0; j < latSegs; j += 1) {
      for (let i = 0; i < lonSegs; i += 1) {
        const a = j * row + i;
        const b = a + 1;
        const c = a + row;
        const d = c + 1;
        tris.push(a, c, b, b, c, d);
      }
    }
    return { points: new Float32Array(pts), triangles: new Uint16Array(tris) };
  }

  /* Central planet shader for Planet + ring systems. */
  const PLANET_VERT = `#version 300 es
    in vec3 aPos;
    in vec3 aNormal;
    in vec2 aUv;
    uniform mat4 uViewProj;
    uniform float uSpin;
    out vec3 vNormal;
    out vec3 vWorld;
    out vec2 vUv;
    void main() {
      float c = cos(uSpin);
      float s = sin(uSpin);
      vec3 pos = vec3(aPos.x * c + aPos.z * s, aPos.y, -aPos.x * s + aPos.z * c);
      vec3 norm = vec3(aNormal.x * c + aNormal.z * s, aNormal.y, -aNormal.x * s + aNormal.z * c);
      vWorld = pos;
      vNormal = normalize(norm);
      vUv = aUv;
      gl_Position = uViewProj * vec4(pos, 1.0);
    }`;

  const PLANET_FRAG = `#version 300 es
    precision highp float;
    uniform sampler2D uMap;
    uniform int uHasMap;
    uniform sampler2D uTile;
    uniform vec4 uTileRect;
    uniform float uTileMix;
    uniform float uCloseBlend;
    uniform vec3 uEye;
    uniform vec3 uStarDir;
    uniform vec3 uStarColour;
    uniform vec3 uAirColour;
    uniform float uHighlight;
    in vec3 vNormal;
    in vec3 vWorld;
    in vec2 vUv;
    out vec4 colour;
    vec3 samplePlanet(vec2 uv) {
      vec2 wrapped = vec2(fract(uv.x), clamp(uv.y, 0.0, 1.0));
      vec3 base = uHasMap == 1
        ? texture(uMap, wrapped).rgb
        : vec3(0.22, 0.44, 0.58);
      if (uTileMix > 0.001) {
        float uSpan = max(uTileRect.z - uTileRect.x, 1e-5);
        float vSpan = max(uTileRect.w - uTileRect.y, 1e-5);
        float u = wrapped.x;
        if (u < uTileRect.x && u + 1.0 <= uTileRect.z) u += 1.0;
        if (u >= uTileRect.x && u <= uTileRect.z && wrapped.y >= uTileRect.y && wrapped.y <= uTileRect.w) {
          vec2 tUv = vec2((u - uTileRect.x) / uSpan, (wrapped.y - uTileRect.y) / vSpan);
          float edge = min(min(tUv.x, 1.0 - tUv.x), min(tUv.y, 1.0 - tUv.y));
          float feather = smoothstep(0.0, 0.04, edge) * uTileMix;
          base = mix(base, texture(uTile, tUv).rgb, feather);
        }
      }
      return base;
    }
    void main() {
      vec3 n = normalize(vNormal);
      vec3 viewDir = normalize(uEye - vWorld);
      float facing = clamp(dot(n, viewDir), 0.0, 1.0);
      float sunLit = clamp(dot(n, normalize(uStarDir)), 0.0, 1.0);
      vec3 base = samplePlanet(vUv);
      vec3 tint = mix(vec3(1.0), uStarColour, 0.24 * (1.0 - uCloseBlend * 0.75));
      float light = mix(0.20 + 0.90 * sunLit, 0.96, uCloseBlend * 0.85);
      vec3 lit = base * tint * light;
      float limb = pow(1.0 - facing, 2.8);
      lit = mix(lit, uAirColour, limb * (0.28 + 0.34 * sunLit) * (1.0 - uCloseBlend * 0.72));
      if (uHighlight > 0.01) {
        lit = mix(lit, vec3(1.0, 0.92, 0.70), uHighlight * (0.14 + 0.24 * limb));
      }
      colour = vec4(clamp(lit, 0.0, 1.0), 1.0);
    }`;

  /* Gimbal nodal hinge points (thin luminous dots along pairwise nodal axes). */
  const GUIDE_VERT = `#version 300 es
    in vec3 aPos;
    uniform mat4 uViewProj;
    uniform float uPointSize;
    void main() {
      gl_Position = uViewProj * vec4(aPos, 1.0);
      gl_PointSize = uPointSize;
    }`;

  const GUIDE_FRAG = `#version 300 es
    precision highp float;
    uniform vec3 uColour;
    out vec4 colour;
    void main() {
      vec2 p = gl_PointCoord * 2.0 - 1.0;
      float r = length(p);
      if (r > 1.0) discard;
      float alpha = smoothstep(1.0, 0.25, r) * 0.85;
      colour = vec4(uColour, alpha);
    }`;

  function compileShader(gl, type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      const log = gl.getShaderInfoLog(shader) || 'shader compile failed';
      gl.deleteShader(shader);
      throw new Error(log);
    }
    return shader;
  }

  function linkProgram(gl, vertSrc, fragSrc) {
    const vs = compileShader(gl, gl.VERTEX_SHADER, vertSrc);
    const fs = compileShader(gl, gl.FRAGMENT_SHADER, fragSrc);
    const prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      const log = gl.getProgramInfoLog(prog) || 'program link failed';
      gl.deleteProgram(prog);
      throw new Error(log);
    }
    return prog;
  }

  function makeTexture(gl, image) {
    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    const aniso = gl.getExtension('EXT_texture_filter_anisotropic');
    if (aniso) {
      gl.texParameterf(gl.TEXTURE_2D, aniso.TEXTURE_MAX_ANISOTROPY_EXT,
        Math.min(8, gl.getParameter(aniso.MAX_TEXTURE_MAX_ANISOTROPY_EXT) || 1));
    }
    return tex;
  }

  function makePlaceholderTexture(gl) {
    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE,
      new Uint8Array([38, 74, 108, 255]));
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    return tex;
  }

  /* Create a WebGL2 multi-ring renderer bound to `canvas`, or null if refused.
     Options:
       prepared: output of CartoVoxRingSystemMath.prepareSystem(system)
       allowSoftware: true in World System View (caps pixelRatio=1, fps=30);
                      false on Title Screen (keeps still image, matching title-ring.js)
       transparent: true on Title Screen (blends over sky backdrop), false in System View
       segments: ring circumference segments (default 192)
       onFirstFrame: callback on first completed draw
       onLost: callback on webglcontextlost */
  function createWebGL(canvas, options = {}) {
    const doc = canvas?.ownerDocument;
    const win = doc?.defaultView;
    if (!canvas || !win || !M || typeof win.WebGL2RenderingContext !== 'function') return null;

    const allowSoftware = Boolean(options.allowSoftware);
    let gl = null;
    try {
      gl = canvas.getContext('webgl2', {
        alpha: true,
        antialias: true,
        premultipliedAlpha: Boolean(options.transparent),
        failIfMajorPerformanceCaveat: !allowSoftware,
      });
    } catch (_err) { gl = null; }
    if (!gl) return null;

    const info = detectRenderer(gl);
    const lose = () => gl?.getExtension?.('WEBGL_lose_context')?.loseContext?.();
    if (!allowSoftware && (info.software || options.software?.(gl))) {
      lose();
      return null;
    }

    let ringProg;
    let starProg;
    let guideProg;
    let planetProg = null;
    try {
      ringProg = linkProgram(gl, RING_VERT, RING_FRAG);
      starProg = linkProgram(gl, STAR_VERT, STAR_FRAG);
      guideProg = linkProgram(gl, GUIDE_VERT, GUIDE_FRAG);
      if (options.prepared?.planet) {
        planetProg = linkProgram(gl, PLANET_VERT, PLANET_FRAG);
      }
    } catch (_err) {
      lose();
      return null;
    }

    const prepared = options.prepared;
    const segments = Math.max(48, Math.min(256, Number(options.segments) || DEFAULT_SEGMENTS));
    const placeholderTex = makePlaceholderTexture(gl);
    const outerGround = Boolean(prepared.planet && prepared.habitat_mode === 'outside');
    const ringGpu = prepared.rings.map(ring => {
      const mesh = buildRingMesh(ring.unitRadius, ring.unitWidth, ring.hullRadius, ring.wallInset, segments, outerGround);
      const vao = gl.createVertexArray();
      const vbo = gl.createBuffer();
      const ibo = gl.createBuffer();
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
      gl.bufferData(gl.ARRAY_BUFFER, mesh.points, gl.STATIC_DRAW);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, mesh.triangles, gl.STATIC_DRAW);
      [['aPos', 3, 0], ['aNormal', 3, 3], ['aUv', 2, 6], ['aPart', 1, 8]].forEach(([name, size, off]) => {
        const loc = gl.getAttribLocation(ringProg, name);
        if (loc < 0) return;
        gl.enableVertexAttribArray(loc);
        gl.vertexAttribPointer(loc, size, gl.FLOAT, false, STRIDE * 4, off * 4);
      });
      return {
        id: ring.id,
        vao,
        vbo,
        ibo,
        indexCount: mesh.triangles.length,
        texture: null,
        tileTexture: null,
        tileRect: [0, 0, 1, 1],
        tileMix: 0,
      };
    });

    // Star quad VAO
    const starVao = gl.createVertexArray();
    const starVbo = gl.createBuffer();
    gl.bindVertexArray(starVao);
    gl.bindBuffer(gl.ARRAY_BUFFER, starVbo);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const starLoc = gl.getAttribLocation(starProg, 'aCorner');
    if (starLoc >= 0) {
      gl.enableVertexAttribArray(starLoc);
      gl.vertexAttribPointer(starLoc, 2, gl.FLOAT, false, 0, 0);
    }

    // Nodal hinge point VAO (up to 10 points = 2 per inner ring)
    const guideVao = gl.createVertexArray();
    const guideVbo = gl.createBuffer();
    gl.bindVertexArray(guideVao);
    gl.bindBuffer(gl.ARRAY_BUFFER, guideVbo);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(30), gl.DYNAMIC_DRAW);
    const guideLoc = gl.getAttribLocation(guideProg, 'aPos');
    if (guideLoc >= 0) {
      gl.enableVertexAttribArray(guideLoc);
      gl.vertexAttribPointer(guideLoc, 3, gl.FLOAT, false, 0, 0);
    }
    // Central planet sphere VAO when prepared.planet is present (Planet + ring).
    let planetGpu = null;
    if (prepared.planet && planetProg) {
      const sp = buildSphereMesh(prepared.planet.unitRadius, 64, 32);
      const pVao = gl.createVertexArray();
      const pVbo = gl.createBuffer();
      const pIbo = gl.createBuffer();
      gl.bindVertexArray(pVao);
      gl.bindBuffer(gl.ARRAY_BUFFER, pVbo);
      gl.bufferData(gl.ARRAY_BUFFER, sp.points, gl.STATIC_DRAW);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, pIbo);
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, sp.triangles, gl.STATIC_DRAW);
      [['aPos', 3, 0], ['aNormal', 3, 3], ['aUv', 2, 6]].forEach(([name, size, off]) => {
        const loc = gl.getAttribLocation(planetProg, name);
        if (loc < 0) return;
        gl.enableVertexAttribArray(loc);
        gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 8 * 4, off * 4);
      });
      const pLoc = name => gl.getUniformLocation(planetProg, name);
      planetGpu = {
        vao: pVao,
        vbo: pVbo,
        ibo: pIbo,
        indexCount: sp.triangles.length,
        texture: null,
        tileTexture: null,
        tileRect: [0, 0, 1, 1],
        tileMix: 0,
        u: {
          uViewProj: pLoc('uViewProj'),
          uSpin: pLoc('uSpin'),
          uMap: pLoc('uMap'),
          uHasMap: pLoc('uHasMap'),
          uTile: pLoc('uTile'),
          uTileRect: pLoc('uTileRect'),
          uTileMix: pLoc('uTileMix'),
          uCloseBlend: pLoc('uCloseBlend'),
          uEye: pLoc('uEye'),
          uStarDir: pLoc('uStarDir'),
          uStarColour: pLoc('uStarColour'),
          uAirColour: pLoc('uAirColour'),
          uHighlight: pLoc('uHighlight'),
        },
      };
    }
    gl.bindVertexArray(null);

    const rLoc = name => gl.getUniformLocation(ringProg, name);
    const sLoc = name => gl.getUniformLocation(starProg, name);
    const gLoc = name => gl.getUniformLocation(guideProg, name);

    const ru = {
      uModel: rLoc('uModel'),
      uViewProj: rLoc('uViewProj'),
      uMap: rLoc('uMap'),
      uHasMap: rLoc('uHasMap'),
      uTile: rLoc('uTile'),
      uTileRect: rLoc('uTileRect'),
      uTileMix: rLoc('uTileMix'),
      uEye: rLoc('uEye'),
      uStarColour: rLoc('uStarColour'),
      uLightMode: rLoc('uLightMode'),
      uStarDir: rLoc('uStarDir'),
      uHull: rLoc('uHull'),
      uRim: rLoc('uRim'),
      uAir: rLoc('uAir'),
      uAccent: rLoc('uAccent'),
      uHighlight: rLoc('uHighlight'),
      uCloseBlend: rLoc('uCloseBlend'),
      uEclipsesEnabled: rLoc('uEclipsesEnabled'),
      uCasterCount: rLoc('uCasterCount'),
      uCasterNormal: rLoc('uCasterNormal'),
      uCasterGeom: rLoc('uCasterGeom'),
      uTargetHalfWidth: rLoc('uTargetHalfWidth'),
      uExposed: rLoc('uExposed'),
    };
    const su = {
      uViewProj: sLoc('uViewProj'),
      uRight: sLoc('uRight'),
      uUp: sLoc('uUp'),
      uRadius: sLoc('uRadius'),
      uStarColour: sLoc('uStarColour'),
      uIntensity: sLoc('uIntensity'),
    };
    const gu = {
      uViewProj: gLoc('uViewProj'),
      uPointSize: gLoc('uPointSize'),
      uColour: gLoc('uColour'),
    };

    let theme = {
      clear: [0, 0, 0, 0],
      hull: [0.14, 0.16, 0.21],
      rim: [0.36, 0.31, 0.22],
      air: [0.42, 0.62, 0.92],
      accent: [0.92, 0.72, 0.34],
      light: false,
    };

    function refreshTheme() {
      const host = canvas.parentElement || doc.body;
      const isLight = String(doc.documentElement?.style?.colorScheme || '').includes('light')
        || ['atlas-light', 'parchment-light', 'sage-observatory'].includes(doc.documentElement?.getAttribute?.('data-app-theme'));
      theme = {
        clear: options.transparent
          ? [0, 0, 0, 0]
          : (isLight
            ? [...themeColour(doc, host, 'color-mix(in srgb, var(--bg-sunken) 88%, var(--ink))', [0.85, 0.83, 0.79]), 1]
            : [0.035, 0.048, 0.078, 1]),
        hull: themeColour(doc, host, 'color-mix(in srgb, var(--map-scrim) 84%, var(--ink))', [0.14, 0.16, 0.21]),
        rim: themeColour(doc, host, 'color-mix(in srgb, var(--map-scrim) 68%, var(--accent))', [0.36, 0.31, 0.22]),
        air: themeColour(doc, host, 'var(--info)', [0.42, 0.62, 0.92]),
        accent: themeColour(doc, host, 'var(--accent)', [0.92, 0.72, 0.34]),
        light: isLight,
      };
    }
    refreshTheme();

    let disposed = false;
    let drawCount = 0;
    const createdAt = win.performance?.now?.() ?? Date.now();
    let firstFrameMs = null;
    let lastFrameMs = 0;
    const samples = [];
    const casterNormalsBuf = new Float32Array(12);
    const casterGeomsBuf = new Float32Array(16);
    const guideBuf = new Float32Array(30);

    const onLost = event => {
      event.preventDefault?.();
      if (!disposed) {
        api.dispose();
        options.onLost?.();
      }
    };
    canvas.addEventListener('webglcontextlost', onLost);

    function resize() {
      const maxRatio = info.software ? 1 : Math.min(win.devicePixelRatio || 1, 2);
      const w = Math.max(1, Math.round((canvas.clientWidth || canvas.width || 640) * maxRatio));
      const h = Math.max(1, Math.round((canvas.clientHeight || canvas.height || 360) * maxRatio));
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      gl.viewport(0, 0, w, h);
      return { width: w, height: h, aspect: w / h, dpr: maxRatio };
    }

    function render(params) {
      if (disposed) return false;
      const tStart = win.performance?.now?.() ?? Date.now();
      const { width, height, aspect, dpr } = resize();
      const {
        states,
        eye,
        target = [0, 0, 0],
        up = [0, 1, 0],
        fov = 0.62,
        day = 0,
        hoveredIndex = -1,
        selectedIndex = -1,
        eclipsesEnabled = prepared.clock.eclipses_enabled,
        showGuides = false,
      } = params;

      const view = M.mat4LookAt(eye, target, up);
      const effFov = aspect >= 1 ? fov : 2 * Math.atan(Math.tan(fov * 0.5) / Math.max(aspect, 0.25));
      const near = Number(params.near) > 0
        ? Math.max(0.001, Number(params.near))
        : Math.max(0.004, Math.min(0.15, M.length(M.sub(eye, target)) * 0.02));
      const far = Math.max(24, M.length(M.sub(eye, target)) * 12);
      const proj = M.mat4Perspective(effFov, aspect, near, far);
      const viewProj = M.mat4Multiply(proj, view);

      gl.clearColor(theme.clear[0], theme.clear[1], theme.clear[2], theme.clear[3]);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.enable(gl.DEPTH_TEST);
      gl.depthMask(true);
      gl.enable(gl.CULL_FACE);
      gl.disable(gl.BLEND);

      // 1. Draw all rings with real-time gimbal transforms + K11b eclipse shadows.
      gl.useProgram(ringProg);
      gl.uniformMatrix4fv(ru.uViewProj, false, viewProj);
      gl.uniform3fv(ru.uEye, eye);
      gl.uniform3fv(ru.uStarColour, prepared.star.colour);
      const lightMode = prepared.star.light_source === 'orbital' ? 1
        : (prepared.star.light_source === 'distributed' ? 2 : 0);
      gl.uniform1i(ru.uLightMode, lightMode);
      const starDir = M.orbitalStarDirection(day, prepared.clock.syzygy_days);
      gl.uniform3fv(ru.uStarDir, starDir);
      gl.uniform3fv(ru.uHull, theme.hull);
      gl.uniform3fv(ru.uRim, theme.rim);
      gl.uniform3fv(ru.uAir, theme.air);
      gl.uniform3fv(ru.uAccent, theme.accent);
      gl.uniform1i(ru.uEclipsesEnabled, eclipsesEnabled ? 1 : 0);
      gl.uniform1f(ru.uCloseBlend, M.clamp(Number(params.ringCloseBlend) || 0, 0, 1));
      gl.uniform1i(ru.uMap, 0);
      gl.uniform1i(ru.uTile, 1);

      for (let i = 0; i < ringGpu.length; i += 1) {
        const gpu = ringGpu[i];
        const st = states[i];
        if (!st) continue;
        gl.uniformMatrix4fv(ru.uModel, false, st.modelMat4);
        gl.uniform1f(ru.uTargetHalfWidth, st.ring.unitWidth * 0.5);
        gl.uniform1f(ru.uExposed, Number(st.ring.exposed) || 0);
        const hi = i === hoveredIndex ? 1.0 : (i === selectedIndex ? 0.45 : 0.0);
        gl.uniform1f(ru.uHighlight, hi);

        const casters = eclipsesEnabled ? M.computeEclipseCasters(prepared, states, i) : [];
        const cCount = Math.min(4, casters.length);
        gl.uniform1i(ru.uCasterCount, cCount);
        if (cCount > 0) {
          casterNormalsBuf.fill(0);
          casterGeomsBuf.fill(0);
          for (let k = 0; k < cCount; k += 1) {
            const c = casters[k];
            casterNormalsBuf[k * 3] = c.normal[0];
            casterNormalsBuf[k * 3 + 1] = c.normal[1];
            casterNormalsBuf[k * 3 + 2] = c.normal[2];
            casterGeomsBuf[k * 4] = c.unitRadius;
            casterGeomsBuf[k * 4 + 1] = c.halfWidth;
            casterGeomsBuf[k * 4 + 2] = c.penumbra;
            casterGeomsBuf[k * 4 + 3] = c.coplanarWeight;
          }
          gl.uniform3fv(ru.uCasterNormal, casterNormalsBuf);
          gl.uniform4fv(ru.uCasterGeom, casterGeomsBuf);
        }

        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, gpu.texture || placeholderTex);
        gl.uniform1i(ru.uHasMap, gpu.texture ? 1 : 0);

        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, gpu.tileTexture || placeholderTex);
        gl.uniform4fv(ru.uTileRect, gpu.tileRect);
        gl.uniform1f(ru.uTileMix, gpu.tileTexture ? gpu.tileMix : 0);

        gl.bindVertexArray(gpu.vao);
        gl.drawElements(gl.TRIANGLES, gpu.indexCount, gl.UNSIGNED_SHORT, 0);
      }

      // 2. Draw central planet sphere (Planet + ring) OR glowing central star.
      if (planetGpu && planetProg) {
        const pu = planetGpu.u;
        const pDay = Number(prepared.planet?.day_length_hours) || 24;
        const pSpin = (day * 24 / Math.max(pDay, 0.5)) * (Math.PI * 2) * 0.08;
        gl.useProgram(planetProg);
        gl.uniformMatrix4fv(pu.uViewProj, false, viewProj);
        gl.uniform1f(pu.uSpin, pSpin);
        gl.uniform3fv(pu.uEye, eye);
        gl.uniform3fv(pu.uStarDir, starDir);
        gl.uniform3fv(pu.uStarColour, prepared.star.colour);
        gl.uniform3fv(pu.uAirColour, [0.42, 0.64, 0.95]);
        gl.uniform1f(pu.uHighlight, params.planetHovered ? 1.0 : 0.0);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, planetGpu.texture || placeholderTex);
        gl.uniform1i(pu.uMap, 0);
        gl.uniform1i(pu.uHasMap, planetGpu.texture ? 1 : 0);
        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, planetGpu.tileTexture || placeholderTex);
        gl.uniform1i(pu.uTile, 1);
        gl.uniform4fv(pu.uTileRect, planetGpu.tileRect);
        gl.uniform1f(pu.uTileMix, planetGpu.tileTexture ? planetGpu.tileMix : 0);
        gl.uniform1f(pu.uCloseBlend, M.clamp(Number(params.planetCloseBlend) || 0, 0, 1));
        gl.depthMask(true);
        gl.disable(gl.BLEND);
        gl.enable(gl.CULL_FACE);
        gl.cullFace(gl.BACK);
        gl.bindVertexArray(planetGpu.vao);
        gl.drawElements(gl.TRIANGLES, planetGpu.indexCount, gl.UNSIGNED_SHORT, 0);
        gl.disable(gl.CULL_FACE);
      } else if (lightMode === 0) {
        const innerR = prepared.rings[0]?.unitRadius || 0.3;
        const starRadius = Math.max(0.09, Math.min(0.24, innerR * 0.56));
        // Camera right and up extracted from rows 0 and 1 of view matrix.
        const camRight = [view[0], view[4], view[8]];
        const camUp = [view[1], view[5], view[9]];
        gl.useProgram(starProg);
        gl.uniformMatrix4fv(su.uViewProj, false, viewProj);
        gl.uniform3fv(su.uRight, camRight);
        gl.uniform3fv(su.uUp, camUp);
        gl.uniform1f(su.uRadius, starRadius);
        gl.uniform3fv(su.uStarColour, prepared.star.colour);
        gl.uniform1f(su.uIntensity, theme.light ? 0.85 : 1.0);
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.SRC_ALPHA, theme.light ? gl.ONE_MINUS_SRC_ALPHA : gl.ONE);
        gl.depthMask(false);
        gl.disable(gl.CULL_FACE);
        gl.bindVertexArray(starVao);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      }

      // 3. Subtle gimbal nodal hinge markers when precession is active & guides requested.
      if (showGuides && prepared.clock.precession_enabled && states.length >= 2) {
        let count = 0;
        for (let i = 0; i < states.length - 1 && count < 10; i += 1) {
          const st = states[i];
          const midR = 0.5 * (st.ring.unitRadius + states[i + 1].ring.unitRadius);
          const ax = st.worldNodalAxis;
          guideBuf[count * 3] = ax[0] * midR;
          guideBuf[count * 3 + 1] = ax[1] * midR;
          guideBuf[count * 3 + 2] = ax[2] * midR;
          count += 1;
          guideBuf[count * 3] = -ax[0] * midR;
          guideBuf[count * 3 + 1] = -ax[1] * midR;
          guideBuf[count * 3 + 2] = -ax[2] * midR;
          count += 1;
        }
        if (count > 0) {
          gl.useProgram(guideProg);
          gl.uniformMatrix4fv(gu.uViewProj, false, viewProj);
          gl.uniform1f(gu.uPointSize, Math.max(5, 6 * dpr));
          gl.uniform3fv(gu.uColour, theme.accent);
          gl.enable(gl.BLEND);
          gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
          gl.depthMask(false);
          gl.bindVertexArray(guideVao);
          gl.bindBuffer(gl.ARRAY_BUFFER, guideVbo);
          gl.bufferSubData(gl.ARRAY_BUFFER, 0, guideBuf.subarray(0, count * 3));
          gl.drawArrays(gl.POINTS, 0, count);
        }
      }

      gl.depthMask(true);
      gl.disable(gl.BLEND);
      gl.bindVertexArray(null);

      drawCount += 1;
      const elapsed = (win.performance?.now?.() ?? Date.now()) - tStart;
      lastFrameMs = elapsed;
      samples.push(elapsed);
      if (samples.length > 120) samples.shift();
      canvas.dataset.drawCount = String(drawCount);
      canvas.dataset.backend = 'webgl2';
      if (firstFrameMs === null) {
        firstFrameMs = (win.performance?.now?.() ?? Date.now()) - createdAt;
        options.onFirstFrame?.();
      }
      return true;
    }

    const api = {
      backend: 'webgl2',
      software: info.software,
      rendererName: info.name,
      maxFps: info.software ? 30 : 60,
      setRingTexture(ringIndex, image) {
        if (disposed || !image || !ringGpu[ringIndex]) return;
        const entry = ringGpu[ringIndex];
        if (entry.texture) gl.deleteTexture(entry.texture);
        entry.texture = makeTexture(gl, image);
      },
      setPlanetTexture(image) {
        if (disposed || !image || !planetGpu) return;
        if (planetGpu.texture) gl.deleteTexture(planetGpu.texture);
        planetGpu.texture = makeTexture(gl, image);
      },
      setPlanetTile(image, rect, mix = 1) {
        if (disposed || !planetGpu) return;
        if (!image) {
          if (planetGpu.tileTexture) { gl.deleteTexture(planetGpu.tileTexture); planetGpu.tileTexture = null; }
          planetGpu.tileMix = 0;
          return;
        }
        if (planetGpu.tileTexture) gl.deleteTexture(planetGpu.tileTexture);
        planetGpu.tileTexture = makeTexture(gl, image);
        planetGpu.tileRect = [rect.u0, rect.v0, rect.u1, rect.v1];
        planetGpu.tileMix = M.clamp(mix, 0, 1);
      },
      setRingTile(ringIndex, image, rect, mix = 1) {
        if (disposed || !ringGpu[ringIndex]) return;
        const entry = ringGpu[ringIndex];
        if (!image) {
          if (entry.tileTexture) { gl.deleteTexture(entry.tileTexture); entry.tileTexture = null; }
          entry.tileMix = 0;
          return;
        }
        if (entry.tileTexture) gl.deleteTexture(entry.tileTexture);
        entry.tileTexture = makeTexture(gl, image);
        entry.tileRect = [rect.u0, rect.v0, rect.u1, rect.v1];
        entry.tileMix = M.clamp(mix, 0, 1);
      },
      refreshTheme,
      render,
      stats() {
        const sorted = [...samples].sort((a, b) => a - b);
        const median = sorted.length ? sorted[Math.floor(sorted.length / 2)] : 0;
        const p95 = sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95))] : 0;
        return {
          backend: 'webgl2',
          renderer: info.name,
          software: info.software,
          drawCount,
          firstFrameMs,
          lastFrameMs,
          medianFrameMs: median,
          p95FrameMs: p95,
          ringCount: ringGpu.length,
          width: canvas.width,
          height: canvas.height,
        };
      },
      dispose() {
        if (disposed) return;
        disposed = true;
        canvas.removeEventListener('webglcontextlost', onLost);
        for (const entry of ringGpu) {
          if (entry.texture) gl.deleteTexture(entry.texture);
          if (entry.tileTexture) gl.deleteTexture(entry.tileTexture);
          gl.deleteBuffer(entry.vbo);
          gl.deleteBuffer(entry.ibo);
          gl.deleteVertexArray(entry.vao);
        }
        if (planetGpu) {
          if (planetGpu.texture) gl.deleteTexture(planetGpu.texture);
          if (planetGpu.tileTexture) gl.deleteTexture(planetGpu.tileTexture);
          gl.deleteBuffer(planetGpu.vbo);
          gl.deleteBuffer(planetGpu.ibo);
          gl.deleteVertexArray(planetGpu.vao);
        }
        gl.deleteTexture(placeholderTex);
        gl.deleteBuffer(starVbo);
        gl.deleteVertexArray(starVao);
        gl.deleteBuffer(guideVbo);
        gl.deleteVertexArray(guideVao);
        gl.deleteProgram(ringProg);
        gl.deleteProgram(starProg);
        gl.deleteProgram(guideProg);
        if (planetProg) gl.deleteProgram(planetProg);
        lose();
      },
    };
    return api;
  }

  /* Interactive 2D-canvas 3D-projected fallback for Safe graphics / no WebGL2. */
  function createCanvas2D(canvas, options = {}) {
    const doc = canvas?.ownerDocument;
    const win = doc?.defaultView;
    const ctx = canvas?.getContext?.('2d');
    if (!ctx || !M) return null;
    const prepared = options.prepared;
    let disposed = false;
    let drawCount = 0;
    const createdAt = win?.performance?.now?.() ?? Date.now();
    let firstFrameMs = null;
    let lastFrameMs = 0;
    const samples = [];
    const ringColours = ['#5fa8d3', '#6db684', '#d8a657', '#c57b57', '#9b87c2'];

    function project(pt, viewProj, w, h) {
      const x = viewProj[0] * pt[0] + viewProj[4] * pt[1] + viewProj[8] * pt[2] + viewProj[12];
      const y = viewProj[1] * pt[0] + viewProj[5] * pt[1] + viewProj[9] * pt[2] + viewProj[13];
      const z = viewProj[2] * pt[0] + viewProj[6] * pt[1] + viewProj[10] * pt[2] + viewProj[14];
      const cw = viewProj[3] * pt[0] + viewProj[7] * pt[1] + viewProj[11] * pt[2] + viewProj[15];
      if (cw <= 1e-4) return null;
      return [(x / cw * 0.5 + 0.5) * w, (0.5 - y / cw * 0.5) * h, z / cw];
    }

    function render(params) {
      if (disposed) return false;
      const tStart = win?.performance?.now?.() ?? Date.now();
      const w = Math.max(1, Math.round(canvas.clientWidth || canvas.width || 640));
      const h = Math.max(1, Math.round(canvas.clientHeight || canvas.height || 360));
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      const { states, eye, target = [0, 0, 0], up = [0, 1, 0], fov = 0.62, hoveredIndex = -1, selectedIndex = -1 } = params;
      const aspect = w / h;
      const effFov = aspect >= 1 ? fov : 2 * Math.atan(Math.tan(fov * 0.5) / Math.max(aspect, 0.25));
      const viewProj = M.mat4Multiply(M.mat4Perspective(effFov, aspect, 0.05, 40), M.mat4LookAt(eye, target, up));

      const isLight = String(doc?.documentElement?.style?.colorScheme || '').includes('light');
      ctx.fillStyle = isLight ? '#ddd6c7' : '#090d16';
      ctx.fillRect(0, 0, w, h);

      // Build painter-sorted strips for all rings + central star.
      const items = [];
      const starP = project([0, 0, 0], viewProj, w, h);
      if (starP && prepared.planet) {
        const edgeP = project([prepared.planet.unitRadius, 0, 0], viewProj, w, h);
        const rad = edgeP ? Math.max(12, Math.hypot(edgeP[0] - starP[0], edgeP[1] - starP[1])) : Math.min(w, h) * 0.14;
        items.push({ z: starP[2], kind: 'planet', x: starP[0], y: starP[1], r: rad, hi: Boolean(params.planetHovered) });
      } else if (starP && prepared.star.light_source === 'central') {
        items.push({ z: starP[2], kind: 'star', x: starP[0], y: starP[1] });
      }
      const steps = 48;
      for (let i = 0; i < states.length; i += 1) {
        const st = states[i];
        const hi = i === hoveredIndex || i === selectedIndex;
        for (let s = 0; s < steps; s += 1) {
          const f0 = s / steps;
          const f1 = (s + 1) / steps;
          const a = project(M.ringSurfacePoint(st, f0, 0).position, viewProj, w, h);
          const b = project(M.ringSurfacePoint(st, f1, 0).position, viewProj, w, h);
          const c = project(M.ringSurfacePoint(st, f1, 1).position, viewProj, w, h);
          const d = project(M.ringSurfacePoint(st, f0, 1).position, viewProj, w, h);
          if (!a || !b || !c || !d) continue;
          const midPos = M.ringSurfacePoint(st, (f0 + f1) * 0.5, 0.5);
          const facing = M.dot(midPos.inwardNormal, M.normalize(M.sub(eye, midPos.position))) > 0;
          items.push({
            z: (a[2] + b[2] + c[2] + d[2]) * 0.25,
            kind: 'quad',
            pts: [a, b, c, d],
            colour: facing ? ringColours[i % ringColours.length] : '#2b3240',
            hi,
          });
        }
      }
      items.sort((a, b) => b.z - a.z);
      for (const item of items) {
        if (item.kind === 'planet') {
          const grad = ctx.createRadialGradient(
            item.x - item.r * 0.3, item.y - item.r * 0.3, item.r * 0.1,
            item.x, item.y, item.r,
          );
          grad.addColorStop(0, '#72aec4');
          grad.addColorStop(0.55, '#3b7088');
          grad.addColorStop(1, '#182f3e');
          ctx.fillStyle = grad;
          ctx.beginPath();
          ctx.arc(item.x, item.y, item.r, 0, Math.PI * 2);
          ctx.fill();
          ctx.strokeStyle = item.hi ? '#eab64d' : 'rgba(155, 194, 207, 0.65)';
          ctx.lineWidth = item.hi ? 2 : 1.2;
          ctx.stroke();
        } else if (item.kind === 'star') {
          const r = Math.min(w, h) * 0.065;
          const grad = ctx.createRadialGradient(item.x, item.y, r * 0.1, item.x, item.y, r);
          const [sr, sg, sb] = prepared.star.colour.map(v => Math.round(v * 255));
          grad.addColorStop(0, '#fffef7');
          grad.addColorStop(0.35, `rgba(${sr},${sg},${sb},0.92)`);
          grad.addColorStop(1, `rgba(${sr},${sg},${sb},0)`);
          ctx.fillStyle = grad;
          ctx.beginPath();
          ctx.arc(item.x, item.y, r, 0, Math.PI * 2);
          ctx.fill();
        } else {
          ctx.fillStyle = item.colour;
          ctx.beginPath();
          ctx.moveTo(item.pts[0][0], item.pts[0][1]);
          ctx.lineTo(item.pts[1][0], item.pts[1][1]);
          ctx.lineTo(item.pts[2][0], item.pts[2][1]);
          ctx.lineTo(item.pts[3][0], item.pts[3][1]);
          ctx.closePath();
          ctx.fill();
          if (item.hi) {
            ctx.strokeStyle = '#eab64d';
            ctx.lineWidth = 1.5;
            ctx.stroke();
          }
        }
      }
      drawCount += 1;
      lastFrameMs = (win?.performance?.now?.() ?? Date.now()) - tStart;
      samples.push(lastFrameMs);
      if (samples.length > 120) samples.shift();
      canvas.dataset.drawCount = String(drawCount);
      canvas.dataset.backend = 'canvas2d';
      if (firstFrameMs === null) {
        firstFrameMs = (win?.performance?.now?.() ?? Date.now()) - createdAt;
        options.onFirstFrame?.();
      }
      return true;
    }

    return {
      backend: 'canvas2d',
      software: true,
      rendererName: 'Canvas2D',
      maxFps: 30,
      setRingTexture() {},
      setPlanetTexture() {},
      setPlanetTile() {},
      setRingTile() {},
      refreshTheme() {},
      render,
      stats() {
        const sorted = [...samples].sort((a, b) => a - b);
        return {
          backend: 'canvas2d',
          renderer: 'Canvas2D',
          software: true,
          drawCount,
          firstFrameMs,
          lastFrameMs,
          medianFrameMs: sorted.length ? sorted[Math.floor(sorted.length / 2)] : 0,
          p95FrameMs: sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95))] : 0,
          ringCount: prepared.rings.length,
          width: canvas.width,
          height: canvas.height,
        };
      },
      dispose() { disposed = true; },
    };
  }

  return {
    STRIDE, PART, DEFAULT_SEGMENTS,
    detectRenderer, buildRingMesh, createWebGL, createCanvas2D,
  };
}));
