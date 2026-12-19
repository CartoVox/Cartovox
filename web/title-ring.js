/* The title screen's ringworld: a band turning slowly in the planet's box,
   its inner face wearing the world's own map (title-backdrop.js mounts it
   when the last world is a ring).

   Its own small WebGL2 drawing, used only here: the World map's planet
   (globe.js) stays a planet. One band of 2 x (SEGMENTS + 1) points, its
   dark outer hull and the two rim walls, in one buffer and one draw. The
   inner face is lit by the star at the centre of the ring, so it is in day
   all round; the air thickens where the eye grazes it.

   It never decides alone whether to run: title-backdrop.js keeps today's
   flat sheet under reduced motion, without WebGL2, under Safe graphics and
   on a software renderer (create() also refuses a context the browser says
   would be slow). It draws only while asked to and while the window is
   shown, and stops its loop when told the title screen has gone. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.CartoVoxTitleRing = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  /* Points round the band: smooth at the box's largest. */
  const SEGMENTS = 256;
  /* The band's radius is 1; the hull stands just outside it and the rim
     walls rise this far in from the ground. */
  const HULL = 1.014;
  const WALL = 0.972;
  /* The band's height over its radius is 2 pi x width / circumference.
     Kept between these, so a thread-thin belt still reads as a band and a
     very wide one as a ring rather than a tube; the map stretches with it. */
  const HEIGHT = Object.freeze([0.1, 0.4]);
  /* One turn in this many seconds, gathered over the first few, as the
     title's planet gathers its own. */
  const TURN_S = 240;
  const EASE_MS = 3200;
  /* Seen from above the ring's plane at this angle, leaning a little, from
     this far: the far side's inner face over the near side's hull. */
  const PITCH = 0.6;
  const ROLL = -0.2;
  const DISTANCE = 4.3;
  const FOV = 0.56;
  const SYSTEM_DISTANCE = 3.85;
  const SYSTEM_PITCH = 0.56;
  /* Per point: position (3), normal (3), uv (2), part (1). */
  const STRIDE = 9;
  const PART = Object.freeze({ ground: 0, hull: 1, wall: 2 });

  /* The band's height for a belt `aspect` (width / circumference) wide. */
  function bandHeight(aspect) {
    const value = 2 * Math.PI * (Number(aspect) || 0);
    if (!(value > 0)) return 0.42;
    return Math.min(HEIGHT[1], Math.max(HEIGHT[0], value));
  }

  /* The mesh: the inner ground, the hull and the two rim walls, as one
     interleaved array and its triangles. Every triangle winds
     anticlockwise seen from the side its normal faces, so back faces are
     culled. The map runs east to the right on the far side, as it reads
     from the centre, north rim at the top. */
  function bandMesh(height, segments = SEGMENTS) {
    const points = [];
    const triangles = [];
    const half = height / 2;
    const ring = (radius, y, normal, v, part) => {
      const start = points.length / STRIDE;
      for (let i = 0; i <= segments; i += 1) {
        const angle = i / segments * Math.PI * 2;
        const x = Math.sin(angle);
        const z = Math.cos(angle);
        const n = normal(x, z);
        points.push(x * radius, y, z * radius, n[0], n[1], n[2], 1 - i / segments, v, part);
      }
      return start;
    };
    const join = (a, b, normal) => {
      for (let i = 0; i < segments; i += 1) {
        const quad = [[a + i, b + i, a + i + 1], [a + i + 1, b + i, b + i + 1]];
        quad.forEach(triangle => triangles.push(...facing(points, triangle, normal)));
      }
    };
    const inward = (x, z) => [-x, 0, -z];
    const outward = (x, z) => [x, 0, z];
    const up = () => [0, 1, 0];
    const down = () => [0, -1, 0];
    join(ring(1, half, inward, 0, PART.ground), ring(1, -half, inward, 1, PART.ground), inward);
    join(ring(HULL, half, outward, 0, PART.hull), ring(HULL, -half, outward, 1, PART.hull), outward);
    join(ring(WALL, half, up, 0, PART.wall), ring(HULL, half, up, 0, PART.wall), up);
    join(ring(WALL, -half, down, 1, PART.wall), ring(HULL, -half, down, 1, PART.wall), down);
    return { points: new Float32Array(points), triangles: new Uint16Array(triangles) };
  }

  // A torus sheet wraps around both the hole (u) and the tube (v).
  function torusMesh(ratio, around = 128, across = 48) {
    const tube = Math.min(0.94, Math.max(0.05, ratio));
    const points = [], triangles = [];
    for (let i = 0; i <= around; i++) {
      const a = 2 * Math.PI * i / around;
      for (let j = 0; j <= across; j++) {
        const b = Math.PI - 2 * Math.PI * j / across;
        const radial = (1 + tube * Math.cos(b)) / (1 + tube);
        points.push(radial * Math.sin(a), tube * Math.sin(b) / (1 + tube), radial * Math.cos(a),
          Math.cos(b) * Math.sin(a), Math.sin(b), Math.cos(b) * Math.cos(a), i / around, j / across, PART.ground);
        if (i < around && j < across) {
          const p = i * (across + 1) + j, q = p + across + 1;
          triangles.push(p, p + 1, q, q, p + 1, q + 1);
        }
      }
    }
    return { points: new Float32Array(points), triangles: new Uint16Array(triangles) };
  }

  /* A triangle's corners in the order that faces `normal`. */
  function facing(points, [a, b, c], normal) {
    const at = index => points.slice(index * STRIDE, index * STRIDE + 3);
    const [p, q, r] = [at(a), at(b), at(c)];
    const u = [q[0] - p[0], q[1] - p[1], q[2] - p[2]];
    const w = [r[0] - p[0], r[1] - p[1], r[2] - p[2]];
    const cross = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]];
    const centre = [(p[0] + q[0] + r[0]) / 3, (p[2] + q[2] + r[2]) / 3];
    const n = normal(centre[0], centre[1]);
    return cross[0] * n[0] + cross[1] * n[1] + cross[2] * n[2] >= 0 ? [a, b, c] : [a, c, b];
  }

  /* --- 4 x 4 matrices, column-major, as WebGL reads them ---------------- */
  function multiply(a, b) {
    const out = new Float32Array(16);
    for (let column = 0; column < 4; column += 1) {
      for (let row = 0; row < 4; row += 1) {
        let sum = 0;
        for (let k = 0; k < 4; k += 1) sum += a[k * 4 + row] * b[column * 4 + k];
        out[column * 4 + row] = sum;
      }
    }
    return out;
  }
  function perspective(fov, aspect, near, far) {
    const f = 1 / Math.tan(fov / 2);
    const range = 1 / (near - far);
    return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (near + far) * range, -1,
      0, 0, 2 * near * far * range, 0]);
  }
  function rotation(axis, angle) {
    const c = Math.cos(angle);
    const s = Math.sin(angle);
    if (axis === 'x') return new Float32Array([1, 0, 0, 0, 0, c, s, 0, 0, -s, c, 0, 0, 0, 0, 1]);
    if (axis === 'y') return new Float32Array([c, 0, -s, 0, 0, 1, 0, 0, s, 0, c, 0, 0, 0, 0, 1]);
    return new Float32Array([c, s, 0, 0, -s, c, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
  }
  function translation(x, y, z) {
    return new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1]);
  }

  /* Where the camera stands, for the shader's view of the air. */
  function eye() {
    return [0, DISTANCE * Math.sin(PITCH), DISTANCE * Math.cos(PITCH)];
  }

  const VERTEX = `#version 300 es
    in vec3 position;
    in vec3 normal;
    in vec2 uv;
    in float part;
    uniform mat4 model;
    uniform mat4 viewProjection;
    out vec3 vNormal;
    out vec3 vWorld;
    out vec2 vUv;
    out float vPart;
    void main() {
      vec4 world = model * vec4(position, 1.0);
      vWorld = world.xyz;
      vNormal = mat3(model) * normal;
      vUv = uv;
      vPart = part;
      gl_Position = viewProjection * world;
    }`;
  const FRAGMENT = `#version 300 es
    precision highp float;
    uniform sampler2D map;
    uniform vec3 eye;
    uniform vec3 hull;
    uniform vec3 rim;
    uniform vec3 air;
    in vec3 vNormal;
    in vec3 vWorld;
    in vec2 vUv;
    in float vPart;
    out vec4 colour;
    void main() {
      vec3 n = normalize(vNormal);
      float facing = max(dot(n, normalize(eye - vWorld)), 0.0);
      float graze = pow(1.0 - facing, 3.0);
      if (vPart < 0.5) {
        // Day all round under the star at the centre; the air thickens
        // where the eye grazes the ground.
        vec3 ground = texture(map, vUv).rgb * (0.84 + 0.16 * facing);
        colour = vec4(mix(ground, air, graze * 0.38), 1.0);
      } else {
        // The hull and walls: lit from the upper left, as the planet is.
        float lit = max(dot(n, normalize(vec3(-0.55, 0.7, 0.45))), 0.0);
        vec3 base = vPart < 1.5 ? hull : rim;
        colour = vec4(base * (0.5 + 0.75 * lit) + air * graze * 0.18, 1.0);
      }
    }`;

  function compile(gl, type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader) || 'GL_COMPILE_STATUS');
    return shader;
  }

  /* A colour the theme names (`expression` is any CSS colour), as three
     0..1 channels, or `fallback`: the hull is the night's dark and its
     rim catches the accent, as the tilted sheet's rim does. */
  function themeColour(doc, host, expression, fallback) {
    try {
      const probe = doc.createElement('span');
      probe.style.color = expression;
      probe.style.display = 'none';
      host.appendChild(probe);
      const said = doc.defaultView.getComputedStyle(probe).color || '';
      probe.remove();
      const numbers = (said.match(/-?[\d.]+/g) || []).map(Number);
      if (said.startsWith('color(srgb') && numbers.length >= 3) return numbers.slice(0, 3);
      if (said.startsWith('rgb') && numbers.length >= 3) return numbers.slice(0, 3).map(value => value / 255);
    } catch (_error) { /* the fallback */ }
    return fallback;
  }

  /* The loop both drawings share. At most `fps` frames a second: between
     frames a timer waits out the gap, so a 120 Hz display is not asked for
     120 frames only to skip most of them. It rests while the window is
     hidden or in the background (another window in front: blur), and starts
     again when the window is shown or focused. `shouldRun()` false stops it
     until resume(); `draw(now)` draws one frame. */
  function pacer(win, doc, fps, shouldRun, draw, onResume) {
    const interval = 1000 / Math.max(1, Number(fps) || 30);
    let frame = 0;
    let timer = 0;
    let drawnAt = -Infinity;
    let blurred = false;
    let disposed = false;
    // The display's refresh, the shortest gap seen between two frames: the
    // timer wakes a little over half of one early, so the next display
    // frame is the one the draw is due on (60 Hz and 120 Hz alike).
    let refresh = 1000 / 60;
    let lastTick = 0;
    const awake = () => !disposed && !blurred && !doc.hidden && shouldRun();
    function wait(ms) {
      if (disposed) return;
      const lead = Math.min(12, refresh * 0.6);
      if (ms <= lead) { frame = win.requestAnimationFrame(tick); return; }
      timer = win.setTimeout(() => {
        timer = 0;
        if (!disposed && !frame) frame = win.requestAnimationFrame(tick);
      }, ms - lead);
    }
    function tick(now) {
      frame = 0;
      const gap = now - lastTick;
      if (lastTick && gap >= 4 && gap < refresh) refresh = gap;
      lastTick = now;
      if (!awake()) return;
      if (now >= drawnAt + interval - 2) {
        drawnAt = now;
        draw(now);
      }
      wait(drawnAt + interval - 2 - now);
    }
    function resume() {
      if (disposed || frame || timer || blurred || doc.hidden) return;
      onResume?.();
      frame = win.requestAnimationFrame(tick);
    }
    const onVisibility = () => { if (!doc.hidden) resume(); };
    const onBlur = () => { blurred = true; };
    const onFocus = () => { blurred = false; resume(); };
    doc.addEventListener('visibilitychange', onVisibility);
    win.addEventListener?.('blur', onBlur);
    win.addEventListener?.('focus', onFocus);
    return {
      resume,
      redraw() { drawnAt = -Infinity; },
      running: () => Boolean(frame || timer),
      dispose() {
        if (disposed) return;
        disposed = true;
        if (frame) win.cancelAnimationFrame(frame);
        if (timer) win.clearTimeout(timer);
        frame = timer = 0;
        doc.removeEventListener('visibilitychange', onVisibility);
        win.removeEventListener?.('blur', onBlur);
        win.removeEventListener?.('focus', onFocus);
      },
    };
  }

  /* The ring on `canvas`, or null where it should not be drawn: no WebGL2,
     a context the browser marks as slow, or `options.software(gl)` true.
     Options: aspect (belt width / circumference), fps, visible() (whether
     to keep drawing), onFirstFrame(), onLost(), software(gl). */
  function create(canvas, options = {}) {
    const doc = canvas?.ownerDocument;
    const win = doc?.defaultView;
    if (!canvas || !win || typeof win.WebGL2RenderingContext !== 'function') return null;
    let gl = null;
    try {
      gl = canvas.getContext('webgl2', { alpha: true, antialias: true, premultipliedAlpha: true,
        failIfMajorPerformanceCaveat: true });
    } catch (_error) { gl = null; }
    const lose = () => gl?.getExtension?.('WEBGL_lose_context')?.loseContext?.();
    if (!gl || options.software?.(gl)) { lose(); return null; }
    let program;
    try {
      program = gl.createProgram();
      gl.attachShader(program, compile(gl, gl.VERTEX_SHADER, VERTEX));
      gl.attachShader(program, compile(gl, gl.FRAGMENT_SHADER, FRAGMENT));
      gl.linkProgram(program);
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program) || 'GL_LINK_STATUS');
    } catch (_error) { lose(); return null; }
    gl.useProgram(program);
    const mesh = options.torus ? torusMesh(options.torus) : bandMesh(bandHeight(options.aspect));
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, mesh.points, gl.STATIC_DRAW);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, mesh.triangles, gl.STATIC_DRAW);
    [['position', 3, 0], ['normal', 3, 3], ['uv', 2, 6], ['part', 1, 8]].forEach(([name, size, offset]) => {
      const at = gl.getAttribLocation(program, name);
      if (at < 0) return;
      gl.enableVertexAttribArray(at);
      gl.vertexAttribPointer(at, size, gl.FLOAT, false, STRIDE * 4, offset * 4);
    });
    const uniform = name => gl.getUniformLocation(program, name);
    const host = canvas.parentElement || doc.body;
    gl.uniform3fv(uniform('eye'), eye());
    gl.uniform3fv(uniform('hull'), themeColour(doc, host,
      'color-mix(in srgb, var(--map-scrim) 84%, var(--ink))', [0.12, 0.14, 0.18]));
    gl.uniform3fv(uniform('rim'), themeColour(doc, host,
      'color-mix(in srgb, var(--map-scrim) 70%, var(--accent))', [0.3, 0.26, 0.18]));
    gl.uniform3fv(uniform('air'), themeColour(doc, host, 'var(--info)', [0.42, 0.62, 0.92]));
    gl.uniform1i(uniform('map'), 0);
    gl.enable(gl.DEPTH_TEST);
    gl.enable(gl.CULL_FACE);
    gl.clearColor(0, 0, 0, 0);

    const texture = gl.createTexture();
    let textured = false;
    let disposed = false;
    let startedAt = 0;
    let turned = 0;
    let lastTime = 0;
    let firstFrame = false;
    const fps = Math.max(1, Number(options.fps) || 30);
    const visible = () => !doc.hidden && Boolean(canvas.offsetParent) && (options.visible ? options.visible() : true);

    function size() {
      const ratio = Math.min(win.devicePixelRatio || 1, 2);
      const width = Math.max(1, Math.round(canvas.clientWidth * ratio));
      const height = Math.max(1, Math.round(canvas.clientHeight * ratio));
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
      }
      gl.viewport(0, 0, width, height);
      return width / height;
    }

    function draw(now) {
      const aspect = size();
      // The turn gathers over EASE_MS, then holds one turn per TURN_S.
      const since = now - startedAt;
      const along = Math.min(1, since / EASE_MS);
      const step = Math.min(100, Math.max(0, now - (lastTime || now)));
      lastTime = now;
      turned += step / 1000 * (Math.PI * 2 / TURN_S) * along * along * (3 - 2 * along);
      const model = multiply(rotation('z', ROLL), rotation('y', turned + (options.handAngle?.() || 0)));
      const [ex, ey, ez] = eye();
      const view = multiply(rotation('x', Math.atan2(ey, ez)), translation(-ex, -ey, -ez));
      // A wide box shows the ring at the same width; a tall one, the same height.
      const fov = aspect >= 1 ? FOV : 2 * Math.atan(Math.tan(FOV / 2) / aspect);
      gl.uniformMatrix4fv(uniform('model'), false, model);
      gl.uniformMatrix4fv(uniform('viewProjection'), false, multiply(perspective(fov, aspect, 0.5, 20), view));
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.drawElements(gl.TRIANGLES, mesh.triangles.length, gl.UNSIGNED_SHORT, 0);
      if (!firstFrame) {
        firstFrame = true;
        options.onFirstFrame?.();
      }
    }

    // Hidden, in the background, or the title screen gone: the loop stops
    // (resume() and the window being shown or focused again start it).
    const loop = pacer(win, doc, fps, () => textured && visible(), draw, () => { lastTime = 0; });
    const resume = () => { if (!disposed && textured) loop.resume(); };
    const onLost = event => {
      event.preventDefault?.();
      api.dispose();
      options.onLost?.();
    };
    canvas.addEventListener('webglcontextlost', onLost);

    const api = {
      /* The map: a loaded <img> of the unrolled belt, circumference across. */
      setTexture(image) {
        if (disposed || !image) return;
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
        gl.generateMipmap(gl.TEXTURE_2D);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
        // The far side is seen at a slant: the sharpest filtering there is.
        const anisotropic = gl.getExtension('EXT_texture_filter_anisotropic');
        if (anisotropic) {
          gl.texParameterf(gl.TEXTURE_2D, anisotropic.TEXTURE_MAX_ANISOTROPY_EXT,
            Math.min(8, gl.getParameter(anisotropic.MAX_TEXTURE_MAX_ANISOTROPY_EXT) || 1));
        }
        if (!textured) startedAt = win.performance.now();
        textured = true;
        loop.redraw();
        resume();
      },
      resume,
      angle: () => turned + (options.handAngle?.() || 0),
      /* Whether the loop is waiting on the next frame. */
      running: () => loop.running(),
      dispose() {
        if (disposed) return;
        disposed = true;
        loop.dispose();
        canvas.removeEventListener('webglcontextlost', onLost);
        lose();
      },
    };
    return api;
  }

  /* Multi-ring system turning on the title screen (K10b): all 2-5 rings
     nested round their star via CartoVoxRingSystemMath + CartoVoxRingSystemGL.
     Respects the exact same reduced-motion / Safe-graphics / software-GL /
     visibility-pause rules as create(). Returns null when refused. */
  function createSystem(canvas, options = {}) {
    const doc = canvas?.ownerDocument;
    const win = doc?.defaultView;
    const M = win?.CartoVoxRingSystemMath || globalThis.CartoVoxRingSystemMath;
    const GL = win?.CartoVoxRingSystemGL || globalThis.CartoVoxRingSystemGL;
    if (!canvas || !win || !M || !GL || !options.ringSystem?.rings?.length) return null;
    const prepared = M.prepareSystem(options.ringSystem);
    if (!prepared.rings.length) return null;
    let firstFrame = false;
    const glView = GL.createWebGL(canvas, {
      prepared,
      allowSoftware: false,
      transparent: true,
      software: options.software,
      onFirstFrame: () => {
        if (!firstFrame) {
          firstFrame = true;
          options.onFirstFrame?.();
        }
      },
      onLost: () => {
        api.dispose();
        options.onLost?.();
      },
    });
    if (!glView) return null;

    let disposed = false;
    let startedAt = null;
    let lastTime = 0;
    let turned = 0;
    let day = 0;
    const textured = new Set();
    let planetReady = !prepared.planet;
    const ready = () => planetReady && textured.size === prepared.rings.length;
    let highlight = { planetHovered: false, hoveredIndex: -1, selectedIndex: -1 };
    const fps = Math.max(1, Number(options.fps) || 30);
    const syz = prepared.clock.syzygy_days || 360;
    // Gentle orbital precession speed on the title screen (~0.45 day/s -> majestic).
    const TITLE_DAYS_PER_SEC = 0.45;
    const visible = () => !doc.hidden && Boolean(canvas.offsetParent) && (options.visible ? options.visible() : true);

    function draw(now) {
      const since = now - startedAt;
      const along = Math.min(1, since / EASE_MS);
      const ease = along * along * (3 - 2 * along);
      const step = Math.min(100, Math.max(0, now - (lastTime || now)));
      lastTime = now;
      turned += (step / 1000) * (Math.PI * 2 / TURN_S) * ease;
      day = (day + (step / 1000) * TITLE_DAYS_PER_SEC * ease) % syz;
      const states = M.evaluateSystem(prepared, day, { includeSpin: true });
      const yaw = turned + (options.handAngle?.() || 0);
      const dist = SYSTEM_DISTANCE;
      const pitch = SYSTEM_PITCH;
      const eyePos = [
        dist * Math.cos(pitch) * Math.sin(yaw),
        dist * Math.sin(pitch),
        dist * Math.cos(pitch) * Math.cos(yaw),
      ];
      glView.render({
        states,
        eye: eyePos,
        target: [0, 0, 0],
        up: [0, 1, 0],
        fov: FOV,
        day,
        planetHovered: highlight.planetHovered,
        hoveredIndex: highlight.hoveredIndex,
        selectedIndex: highlight.selectedIndex,
        eclipsesEnabled: Boolean(prepared.clock.eclipses_enabled),
        showGuides: false,
      });
    }

    const loop = pacer(win, doc, fps, () => ready() && visible(), draw, () => {
      if (startedAt === null) startedAt = win.performance.now();
      lastTime = 0;
    });
    const resume = () => { if (!disposed && ready()) loop.resume(); };

    const api = {
      ringIds: prepared.rings.map(r => r.id),
      ringCount: prepared.rings.length,
      setRingTexture(ringIdOrIndex, image) {
        if (disposed || !image) return;
        const idx = typeof ringIdOrIndex === 'number'
          ? ringIdOrIndex
          : prepared.rings.findIndex(r => r.id === ringIdOrIndex);
        if (idx < 0 || idx >= prepared.rings.length) return;
        glView.setRingTexture(idx, image);
        textured.add(idx);
        loop.redraw();
        resume();
      },
      setPlanetTexture(image) {
        if (disposed || !image || typeof glView.setPlanetTexture !== 'function') return;
        glView.setPlanetTexture(image);
        planetReady = true;
        loop.redraw();
        resume();
      },
      setTexture(image) {
        api.setRingTexture(0, image);
      },
      setHighlight(next = {}) {
        highlight = {
          planetHovered: Boolean(next.planetHovered),
          hoveredIndex: Number.isInteger(next.hoveredIndex) ? next.hoveredIndex : -1,
          selectedIndex: Number.isInteger(next.selectedIndex) ? next.selectedIndex : -1,
        };
      },
      resume,
      angle: () => turned + (options.handAngle?.() || 0),
      day: () => day,
      running: () => loop.running(),
      stats: () => glView.stats(),
      dispose() {
        if (disposed) return;
        disposed = true;
        loop.dispose();
        glView.dispose();
      },
    };
    return api;
  }

  return { create, createSystem, torusMesh, bandMesh, bandHeight, HEIGHT, SEGMENTS, STRIDE, PART, PITCH, ROLL, DISTANCE, FOV, SYSTEM_DISTANCE, SYSTEM_PITCH };
}));
