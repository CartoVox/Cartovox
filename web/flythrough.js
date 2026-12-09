/* Explore in 3D: a continent, a region or a built city as ground to fly
   over (web/flythrough-core.js holds the parts that need no graphics card).

   * The ground is the map's own heights (GET …/continent-terrain3d,
     …/region-terrain3d, world/flythrough.py; a city's from its 3D model)
     in chunks drawn finer near the camera, wearing the map's own picture
     (any of its views, its tiles stitched into one texture), raised by the
     Height slider.
   * The sea, lakes and rivers are water that moves and catches the sky;
     the sun stands where the map's latitude, the season and the hour of
     the day put it, and the sky, light and haze follow it.
   * The camera flies (W A S D or the arrows, Q and E down and up, drag to
     look, the wheel for speed, a gamepad's sticks) or orbits a point; it
     is quicker the higher it is. The map's places, peaks and named
     features float over it as pins that fade with distance; a pin opens
     its card.
   * Kept views are a flight's stops: Play flies through them in order on
     a smooth curve, and Export video films the same flight at 720p, 1080p
     or 4K, frame by frame, each sent to the export job as it is drawn
     (POST /api/animations kind flythrough, world/animation_exports.py),
     as Export › Spinning globe sends the globe's (web/globe-turntable.js).
   * Below 60 frames a second it draws coarser chunks, then fewer pixels,
     and finer again when there is room. A lost graphics context says so
     plainly and draws again when the browser gives it back.

   Opened by the continent and region viewer's Export menu
   (continent-maps.js) and by the city builder's More menu
   (city-flythrough.js). Loads with the World workspace, not at Library
   start. */
(function attachAtlasFlythrough(root, factory) {
  'use strict';
  const api = Object.freeze(factory(root));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasFlythrough = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function flythroughModule(root) {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? globalThis.__atlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // A server message in the reader's language when it carries its key.
  const say = (i18n, english) => globalThis.AtlasInterfaceLanguage?.say?.(i18n, english) ?? english;

  /* world/animation_exports.py FLYTHROUGH_SIZES, FLYTHROUGH_FPS, FLYTHROUGH_FORMATS. */
  const SIZES = Object.freeze([
    { value: '720p', label: '720p · 1280 × 720', width: 1280, height: 720 },
    { value: '1080p', label: '1080p · 1920 × 1080', width: 1920, height: 1080 },
    { value: '4k', label: '4K · 3840 × 2160', width: 3840, height: 2160 },
  ]);
  const FORMATS = Object.freeze([{ value: 'mp4', label: 'MP4 video' }, { value: 'webm', label: 'WebM video' }]);
  const RATES = Object.freeze([24, 30, 60]);
  const SECONDS = Object.freeze([2, 180]);
  /* world/flythrough.py NODE_CHOICES: the ground's detail. */
  const DETAILS = Object.freeze([
    { value: 513, label: 'Light' }, { value: 1025, label: 'Standard' }, { value: 2049, label: 'Fine' },
  ]);
  const PICTURES = Object.freeze([{ value: 2048, label: 'Standard' }, { value: 4096, label: 'Sharp' }]);
  const SEASONS = Object.freeze([
    { value: 'midwinter', label: 'Midwinter' }, { value: 'spring', label: 'Spring' },
    { value: 'midsummer', label: 'Midsummer' }, { value: 'autumn', label: 'Autumn' },
  ]);
  const MAX_VIEWS = 24;
  const MAX_PINS = 90;
  /* The farthest a ring's sea texture holds the distance from its coast,
     in nodes (16 levels a node in a byte). */
  const SHORE_REACH = 7.9;
  const STATUS_POLL_MS = 600;
  /* Chunk meshes built in one frame while flying: the rest wait a frame. */
  const BUILDS_PER_FRAME = 6;
  /* The narrowest a river is drawn, in the page's pixels: a line, not a
     thread, however far off. */
  const RIVER_PIXELS = 3;
  /* How far a pin of each kind is seen, as a share of the map's width. */
  const PIN_REACH = Object.freeze({ capital: 1.4, city: 0.9, town: 0.5, village: 0.28, hamlet: 0.18, district: 2 });

  function webglReadout(gl) {
    const read = key => gl?.getParameter?.(key) || 'unavailable';
    const debug = gl?.getExtension?.('WEBGL_debug_renderer_info');
    const renderer = debug ? read(debug.UNMASKED_RENDERER_WEBGL) : 'unavailable';
    return {
      renderer,
      vendor: debug ? read(debug.UNMASKED_VENDOR_WEBGL) : 'unavailable',
      version: read(gl?.VERSION),
      software: /SwiftShader|llvmpipe|softpipe|software|WARP/i.test(
        renderer === 'unavailable' ? read(gl?.RENDERER) : renderer),
    };
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, character => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[character]);
  }

  function blobBase64(blob) {
    return new Promise((resolve, reject) => {
      const reader = new root.FileReader();
      reader.onload = () => resolve(String(reader.result).split(',', 2)[1] || '');
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(blob);
    });
  }

  /* A map's tiles at the level nearest `maxSide` pixels across its longer
     side, stitched into one canvas: the picture its ground wears.
     `pyramid` is the map's {tile_size, base_pixels_per_cell, max_level,
     width, height}; `tileUrl(level, x, y)` addresses one tile. */
  async function stitchTiles({ pyramid, tileUrl, maxSide = 2048, signal = null, onProgress = null, fetch = root.fetch.bind(root) }) {
    const size = pyramid.tile_size || 512;
    const level = Math.max(0, Math.min(pyramid.max_level, Math.ceil(Math.log2(Math.max(1, maxSide / size)))));
    const scale = pyramid.base_pixels_per_cell * 2 ** level;
    const width = Math.max(1, Math.round(pyramid.width * scale));
    const height = Math.max(1, Math.round(pyramid.height * scale));
    const canvas = root.document.createElement('canvas');
    canvas.width = width; canvas.height = height;
    const context = canvas.getContext('2d');
    const jobs = [];
    for (let y = 0; y * size < height; y++) for (let x = 0; x * size < width; x++) jobs.push([x, y]);
    let done = 0;
    const worker = async () => {
      while (jobs.length) {
        const [x, y] = jobs.shift();
        const response = await fetch(tileUrl(level, x, y), { signal });
        if (!response.ok) throw new Error(t('The map’s picture could not be read.'));
        const picture = await root.createImageBitmap(await response.blob());
        context.drawImage(picture, x * size, y * size);
        picture.close?.();
        done += 1;
        onProgress?.(done / (done + jobs.length));
      }
    };
    await Promise.all(Array.from({ length: 4 }, worker));
    return canvas;
  }

  /* A picture of the ground from its own heights, until (or instead of)
     the map's: lowland green to upland brown and pale summits, blue water. */
  function heightPicture(ground) {
    const h = ground.header;
    const canvas = root.document.createElement('canvas');
    canvas.width = h.width; canvas.height = h.height;
    const context = canvas.getContext('2d');
    const image = context.createImageData(h.width, h.height);
    const top = Math.max(1, h.max_m);
    const ramp = [[0, [92, 128, 74]], [0.25, [140, 150, 92]], [0.55, [150, 120, 88]], [0.8, [170, 160, 150]], [1, [238, 238, 240]]];
    for (let k = 0; k < h.width * h.height; k++) {
      const value = ground.heights[k];
      let colour;
      if (ground.water[k] === 1 || value <= 0) {
        const depth = Math.min(1, -value / 3000);
        colour = [46 - 26 * depth, 92 - 50 * depth, 130 - 50 * depth];
      } else if (ground.water[k] === 2) colour = [60, 110, 150];
      else {
        const share = Math.min(1, value / top);
        let i = 1;
        while (i < ramp.length - 1 && share > ramp[i][0]) i++;
        const [a, ca] = ramp[i - 1], [b, cb] = ramp[i];
        const u = (share - a) / (b - a);
        colour = ca.map((c, n) => c + (cb[n] - c) * u);
      }
      image.data[4 * k] = colour[0]; image.data[4 * k + 1] = colour[1];
      image.data[4 * k + 2] = colour[2]; image.data[4 * k + 3] = 255;
    }
    context.putImageData(image, 0, 0);
    // The rivers as lines (world/flythrough.py river_lines), round a ring
    // drawn again a turn either way where they cross the seam.
    if (ground.rivers) {
      const { starts, points } = ground.rivers;
      context.strokeStyle = 'rgb(60, 110, 150)';
      context.lineWidth = 1;
      context.lineJoin = 'round';
      // A doughnut's cross its seam round the tube too.
      const lifts = h.torus ? [0, -(h.height - 1), h.height - 1] : [0];
      for (const shift of h.ring || h.torus ? [0, -(h.width - 1), h.width - 1] : [0]) for (const rise of lifts) {
        context.beginPath();
        for (let line = 0; line + 1 < starts.length; line++) {
          for (let k = starts[line]; k < starts[line + 1]; k++) {
            const x = points[4 * k] + shift + 0.5, y = points[4 * k + 1] + rise + 0.5;
            if (k === starts[line]) context.moveTo(x, y); else context.lineTo(x, y);
          }
        }
        context.stroke();
      }
    }
    return canvas;
  }

  /* How lit a point of a ring's scene is under the screens' night
     (web/flythrough-ring.js ``lightAt``): uRingNight the clock, the
     screens' rate round the ring, the daylight share. The screens' soft
     edge is a few km wide, under a pixel across the Arch, so it is widened
     to a pixel and a half wherever it is finer: the terminator is one
     smooth line over land and sea at any distance, not a stair of facets. */
  const RING_LIT = `
    float ringLit(vec3 p, vec4 night, float radius, float soft) {
      vec2 fromAxis = vec2(p.x, radius - p.y);
      float phase = fract(night.x + night.y * atan(fromAxis.x, fromAxis.y) / 6.283185307);
      float pixel = length(fwidth(p.xy)) / max(length(fromAxis), 1.0) / 6.283185307 * abs(night.y);
      float edge = max(soft, pixel * 1.5);
      return 1.0 - smoothstep(-edge, edge, abs(phase - 0.5) - night.z * 0.5);
    }`;
  /* The ground's distance from its coast (.x) and from its lakes' and
     rivers' shores (.y) at a point of its node grid, in nodes, positive in
     the water (uSeaMap a texel a node, 128 the shore and 16 a node;
     uSeaGrid.xy its texels across and down, .zw the ground's extent: a
     ring's circumference and width, its seam's column once), Catmull-Rom between the sixteen nodes round it: the shore it
     draws passes every node's own distance and bends smoothly between
     them, where a bilinear read ran straight from node to node.
     shoreNode finds the node under a point of the scene (a doughnut's
     when uTorus is set, its major and minor radii, web/flythrough-torus.js:
     uSeaGrid.xy then its texels round the hole and round the tube, each
     seam once; a ring's when radius is above 0, else a flat sheet's). */
  /* A doughnut's tube section (web/flythrough-torus.js tubeOf, after
     uTorus): uTubePolar its polar radius about the tube's centre in units
     of r, sum c[n] cos(n theta); uTubeArc the angle round the tube by arc
     length, v = theta + sum b[n-1] sin(n theta); uTubeRound 1 on a round
     tube (both then unread); uTubeLip the bound tubeField scales its gap
     by so tracing never oversteps. The cosines and sines run by the angle
     sum, two products a term. uTubeCentre: the spin axis's reach from the
     scene's origin, R + r x(0). */
  const TUBE_AT = `
    uniform float uTubePolar[25];
    uniform float uTubeArc[25];
    uniform float uTubeRound;
    uniform float uTubeLip;
    uniform float uTubeCentre;
    /* The section's polar radius and its slope at theta, units of r. */
    vec2 tubeRadius(float theta) {
      if (uTubeRound > 0.5) return vec2(1.0, 0.0);
      float c1 = cos(theta), s1 = sin(theta), cn = 1.0, sn = 0.0;
      vec2 sum = vec2(0.0);
      for (int n = 0; n < 25; n++) {
        sum += vec2(uTubePolar[n] * cn, -float(n) * uTubePolar[n] * sn);
        float next = cn * c1 - sn * s1;
        sn = sn * c1 + cn * s1;
        cn = next;
      }
      return sum;
    }
    float tubeV(float theta) {
      if (uTubeRound > 0.5) return theta;
      float c1 = cos(theta), s1 = sin(theta), cn = c1, sn = s1, v = theta;
      for (int n = 0; n < 25; n++) {
        v += uTubeArc[n] * sn;
        float next = cn * c1 - sn * s1;
        sn = sn * c1 + cn * s1;
        cn = next;
      }
      return v;
    }
    vec3 tubeCentred(vec3 p) {
      float centre = uTubeRound > 0.5 ? uTorus.x + uTorus.y : uTubeCentre;
      return vec3(p.x, p.y + centre, p.z);
    }
    /* The sea-level surface's distance at a centred point (a bound off a
       round tube), negative inside. */
    float tubeField(vec3 q) {
      vec2 m = vec2(length(q.xy) - uTorus.x, q.z);
      if (uTubeRound > 0.5) return length(m) - uTorus.y;
      return (length(m) - uTorus.y * tubeRadius(atan(m.y, m.x)).x) * uTubeLip;
    }
    /* The ground's up at a centred point: the section's normal there. */
    vec3 tubeUp(vec3 q) {
      float reach = length(q.xy);
      if (uTubeRound > 0.5) return normalize(vec3(q.xy / max(reach, 1.0) * (reach - uTorus.x), q.z));
      float theta = atan(q.z, reach - uTorus.x);
      vec2 s = tubeRadius(theta);
      float c = cos(theta), sn = sin(theta);
      vec2 n = normalize(vec2(s.y * sn + s.x * c, -(s.y * c - s.x * sn)));
      return normalize(vec3(q.xy / max(reach, 1.0) * n.x, n.y));
    }`;
  const SHORE_AT = `
    uniform sampler2D uSeaMap;
    uniform vec4 uSeaGrid;
    uniform vec2 uTorus;
    ${TUBE_AT}
    vec3 torusCentred(vec3 p) { return tubeCentred(p); }
    /* The angles round the hole and round the tube (by arc length) of a
       scene point. */
    vec2 torusAngles(vec3 p) {
      vec3 q = torusCentred(p);
      return vec2(atan(q.x, q.y), tubeV(atan(q.z, length(q.xy) - uTorus.x)));
    }
    /* The ground's up on a doughnut: its section's normal, away from the
       tube's centre on a round tube. */
    vec3 torusUp(vec3 p) { return tubeUp(torusCentred(p)); }
    vec4 catmullRom(float t) {
      float t2 = t * t, t3 = t2 * t;
      return vec4(-0.5 * t3 + t2 - 0.5 * t, 1.5 * t3 - 2.5 * t2 + 1.0,
                  -1.5 * t3 + 2.0 * t2 + 0.5 * t, 0.5 * t3 - 0.5 * t2);
    }
    vec2 shoreAt(vec2 node) {
      vec2 base = floor(node);
      vec4 wx = catmullRom(node.x - base.x), wy = catmullRom(node.y - base.y);
      vec2 sum = vec2(0.0);
      for (int j = 0; j < 4; j++) {
        for (int i = 0; i < 4; i++) {
          vec2 at = (base + vec2(float(i) - 1.0, float(j) - 1.0) + 0.5) / uSeaGrid.xy;
          sum += wx[i] * wy[j] * texture2D(uSeaMap, at).rg;
        }
      }
      return (sum * 255.0 - 128.0) / 16.0;
    }
    vec2 shoreNode(vec3 p, float radius) {
      if (uTorus.y > 0.0) return (torusAngles(p) / 6.283185307 + 0.5) * uSeaGrid.xy;
      float down = (p.z / uSeaGrid.w + 0.5) * (uSeaGrid.y - 1.0);
      if (radius <= 0.0) return vec2((p.x / uSeaGrid.z + 0.5) * (uSeaGrid.x - 1.0), down);
      float share = atan(p.x, radius - p.y) / 6.283185307 + 0.5;
      return vec2(share * uSeaGrid.x, down);
    }`;
  /* On a doughnut, how much of the sun reaches a point: none where the
     far side of the ring stands between them (world/torus_world.py
     ``sun_hours``'s shadow hours, web/flythrough-torus.js ``sunBlocked``),
     with a soft edge. Only the inner half of the tube can be hidden so;
     a point facing away from the sun is dark by its own light already.
     Sphere traced on the doughnut at sea level; needs SHORE_AT. */
  const TORUS_SUN = `
    float torusField(vec3 q) { return tubeField(q); }
    float torusSunlit(vec3 p, vec3 sun) {
      if (uTorus.y <= 0.0) return 1.0;
      vec3 q = torusCentred(p);
      if (length(q.xy) >= uTorus.x || dot(torusUp(p), sun) <= 0.0) return 1.0;
      float t = max(0.0, -torusField(q)) + 0.05 * uTorus.y;
      float lit = 1.0;
      for (int k = 0; k < 48; k++) {
        float d = torusField(q + sun * t);
        lit = min(lit, 40.0 * d / t);
        if (lit <= 0.0) return 0.0;
        t += max(d, 0.002 * uTorus.y);
        if (t > 4.0 * (uTorus.x + uTorus.y)) break;
      }
      return clamp(lit, 0.0, 1.0);
    }
    /* Day on the doughnut at a point: its sun above its horizon, and not
       behind the ring. */
    float torusDay(vec3 p, vec3 sun) {
      if (uTorus.y <= 0.0) return 1.0;
      return smoothstep(-0.08, 0.06, dot(torusUp(p), sun)) * torusSunlit(p, sun);
    }`;
  const WATER_VERTEX = `
    #include <common>
    #include <logdepthbuf_pars_vertex>
    attribute float aWet;
    uniform float uRingRadius;
    varying vec3 vWorld;
    varying float vWet;
    void main() {
      vec4 world = modelMatrix * vec4(position, 1.0);
      // (A doughnut's does not: its ground curves away, and sunk water
      // dropped below its horizon, leaving the sky between.)
      if (uRingRadius > 0.0) {
        // A ring's far water sinks a little, more the farther it is, so the
        // depth buffer never mistakes low land for sea across the Arch.
        world.xy += normalize(vec2(world.x, world.y - uRingRadius)) * length(cameraPosition - world.xyz) * 4e-5;
      }
      vWorld = world.xyz;
      vWet = aWet;
      gl_Position = projectionMatrix * viewMatrix * world;
      #include <logdepthbuf_vertex>
    }`;
  /* A river (core.buildRivers): its line laid on the ground, pushed
     across itself here by half its width, and never by less than half
     uMinPixels at its distance, so a river far off is still a line and
     not a broken one. It is the lakes' water (WATER_FRAGMENT), as clear
     and as lit, darkening with them under a ring's night: drawn fainter
     where widened, it was a grey thread beside the lakes. It lies on the
     finest ground, so a line crossing between
     chunks drawn at different steps is one line; it is drawn nearer the
     eye (its ray is the same, so it stays where the map has it) by what
     its chunk's coarser facets stand over it (aLack, as far along the
     ray as that rises), by as much as it is drawn wider than it is (its
     widened banks lie over the valley's sides) and a little more. */
  const RIVER_VERTEX = `
    #include <common>
    #include <logdepthbuf_pars_vertex>
    attribute vec3 aAside;
    attribute float aSide;
    attribute float aHalf;
    attribute float aTaper;
    attribute float aLack;
    uniform float uRingRadius;
    uniform vec2 uTorus;
    ${TUBE_AT}
    uniform float uMinPixels;
    /* Whether the doughnut (at sea level, a little shrunk) stands between
       two scene points: sphere traced from the first. */
    bool torusHides(vec3 from, vec3 to) {
      vec3 way = to - from;
      float span = length(way);
      way /= max(span, 1.0);
      float t = 0.0;
      for (int k = 0; k < 32; k++) {
        vec3 p = from + way * t;
        float d = tubeField(tubeCentred(p));
        if (d < -0.01 * uTorus.y) return true;
        t += max(abs(d), 0.01 * uTorus.y);
        if (t >= span - 0.02 * uTorus.y) return false;
      }
      return false;
    }
    uniform vec2 uViewSize;
    varying vec3 vWorld;
    varying float vWet;
    varying float vAcross;
    void main() {
      vec4 world = modelMatrix * vec4(position, 1.0);
      vec4 placed = projectionMatrix * viewMatrix * world;
      // Metres a pixel at its distance, and across the line as it lies
      // (seen aslant, a level line is narrower on the screen than it is
      // wide; at most six times, where the eye looks along it).
      vec3 across = mat3(modelMatrix) * aAside;
      float pixel = 2.0 * abs(placed.w) / (projectionMatrix[1][1] * uViewSize.y);
      vec4 beside = projectionMatrix * viewMatrix * vec4(world.xyz + normalize(across) * pixel, 1.0);
      float seen = length((beside.xy / beside.w - placed.xy / placed.w) * 0.5 * uViewSize);
      float least = 0.5 * uMinPixels * pixel / clamp(seen, 1.0 / 6.0, 1.0);
      float wide = max(aHalf, least) * aTaper;
      world.xyz += across * aSide * wide;
      vWorld = world.xyz;
      vWet = 1.0;
      vAcross = aSide;
      vec3 toEye = cameraPosition - world.xyz;
      float far = length(toEye);
      vec3 up = uRingRadius > 0.0 ? vec3(normalize(vec2(-world.x, uRingRadius - world.y)), 0.0) : vec3(0.0, 1.0, 0.0);
      if (uTorus.y > 0.0) {
        up = tubeUp(tubeCentred(world.xyz));
        // Drawn nearer the eye (below), a river behind the doughnut's own
        // curve came through the water in front of it: one the doughnut
        // hides from the eye is not drawn (its sides past the banks).
        if (torusHides(cameraPosition, world.xyz)) vAcross = 4.0;
      }
      float rise = max(abs(dot(toEye, up)) / max(far, 1e-6), 0.03);
      world.xyz += toEye / max(far, 1e-6) * min(far * 0.002 + max(wide - aHalf * aTaper, 0.0) + aLack / rise, far * 0.5);
      gl_Position = projectionMatrix * viewMatrix * world;
      #include <logdepthbuf_vertex>
    }`;
  /* Moving water: two sets of travelling ripples bend the normal; the sky
     is mirrored by Fresnel's law and the sun leaves a glint; haze as the
     ground's. Cheap: no textures, a handful of sines a pixel. */
  const WATER_FRAGMENT = `
    #include <common>
    #include <logdepthbuf_pars_fragment>
    uniform float uTime;
    uniform float uScale;
    uniform vec3 uSun;
    uniform vec3 uSunColour;
    uniform vec3 uSky;
    uniform vec3 uHorizon;
    uniform vec3 uDeep;
    uniform vec3 uFog;
    uniform float uFogNear;
    uniform float uFogFar;
    uniform float uRingRadius;
    uniform vec4 uRingNight;
    uniform float uRingSoft;
    uniform float uRingLampOn;
    uniform vec2 uTorusEye;
    varying vec3 vWorld;
    varying float vWet;
    #ifdef RIVER
    varying float vAcross;
    #endif
    float footprint;
    float rough;
    ${RING_LIT}
    ${SHORE_AT}
    ${TORUS_SUN}
    /* One travelling ripple's slope (amp its height), faded out from about
       sixty pixels a wave to twenty: kept whole down to a dozen pixels, a
       few regular waves tilted the sharp glint to and fro and drew it as
       stripes (a habitat's lamp overhead, a ring's far sea). What is
       faded out is not lost: its share of the slopes' spread (rough)
       widens the glint as a rougher sea would (Toksvig), so the far water
       shines as one soft sheen. */
    vec2 ripple(vec2 p, vec2 dir, float k, float speed, float t, float amp) {
      float phase = dot(p, dir) * k + t * speed;
      float fade = 1.0 - smoothstep(0.1, 0.3, footprint * k);
      rough += 0.5 * (1.0 - fade * fade) * (k * amp * 0.035) * (k * amp * 0.035);
      return dir * cos(phase) * k * fade * amp;
    }
    void main() {
      #include <logdepthbuf_fragment>
      // On a ring the water's up is toward the axis and its ripples run
      // along the floor (web/flythrough-ring.js); elsewhere up is y.
      vec3 up = vec3(0.0, 1.0, 0.0);
      vec3 along = vec3(1.0, 0.0, 0.0);
      vec3 across = vec3(0.0, 0.0, 1.0);
      vec2 p = vWorld.xz / uScale;
      if (uTorus.y > 0.0) {
        // On a doughnut up is away from the tube's centre, and the ripples
        // run round the hole and round the tube, measured from the camera
        // so their seam is on the far side of the doughnut.
        up = torusUp(vWorld);
        vec3 q = torusCentred(vWorld);
        along = normalize(vec3(q.y, -q.x, 0.0));
        across = cross(along, up);
        vec2 angles = torusAngles(vWorld) - uTorusEye;
        angles = mod(angles + 3.141592654, 6.283185307) - 3.141592654;
        p = angles * uTorus / uScale;
      } else if (uRingRadius > 0.0) {
        up = vec3(normalize(vec2(-vWorld.x, uRingRadius - vWorld.y)), 0.0);
        along = vec3(up.y, -up.x, 0.0);
        p = vec2(atan(vWorld.x, uRingRadius - vWorld.y) * uRingRadius, vWorld.z) / uScale;
      }
      footprint = max(length(dFdx(p)), length(dFdy(p)));
      rough = 0.0;
      vec2 slope = ripple(p, vec2(0.80, 0.60), 0.21, 0.35, uTime, 2.2)
        + ripple(p, vec2(-0.47, 0.88), 0.53, 0.62, uTime, 1.1)
        + ripple(p, vec2(0.96, -0.28), 1.00, 1.10, uTime, 1.0)
        + ripple(p, vec2(-0.71, -0.70), 1.73, 1.45, uTime, 0.55)
        + ripple(p, vec2(0.17, -0.99), 2.91, 2.05, uTime, 0.35)
        + ripple(p, vec2(-0.93, 0.36), 4.67, 2.70, uTime, 0.22)
        + ripple(p, vec2(0.58, 0.81), 7.39, 3.40, uTime, 0.12);
      vec3 local = vec3(-slope.x * 0.035, 1.0, -slope.y * 0.035);
      vec3 normal = normalize(along * local.x + up * local.y + across * local.z);
      vec3 eye = normalize(cameraPosition - vWorld);
      float facing = clamp(dot(normal, eye), 0.0, 1.0);
      float fresnel = 0.02 + 0.98 * pow(1.0 - facing, 5.0);
      vec3 reflected = reflect(-eye, normal);
      vec3 sky = mix(uHorizon, uSky, clamp(dot(reflected, up) * 1.6, 0.0, 1.0));
      vec3 colour = mix(uDeep, sky, fresnel);
      // A ring's lamp stands at its axis: each wave sees it its own way.
      vec3 sun = uRingLampOn > 0.0 ? vec3(-vWorld.x, uRingRadius - vWorld.y, -vWorld.z) : uSun;
      // The glint's sharpness, eased by the faded ripples' spread (rough)
      // so it keeps its light as it widens.
      float sharp = 220.0 / (1.0 + 4.0 * 220.0 * rough);
      float glint = pow(max(dot(reflected, normalize(sun)), 0.0), sharp) * (sharp / 220.0) * step(0.0, dot(sun, up));
      if (uTorus.y > 0.0) {
        // A doughnut's water is lit where its own sun is up and the ring
        // does not hide it, wherever the camera is.
        float day = torusDay(vWorld, normalize(sun));
        colour = colour * mix(0.08, 1.0, day) + uSunColour * glint * 2.5 * day;
      } else colour += uSunColour * glint * 2.5;
      if (uRingNight.w > 0.0) {
        // A ring's sea is dark under the screens' night, as dark as its
        // floor (ringNightShader): lighter, the land's facets that rise
        // through the far water stood out of it as black squares.
        colour *= mix(0.08, 1.0, ringLit(vWorld, uRingNight, uRingRadius, uRingSoft));
      }
      float distance = length(cameraPosition - vWorld);
      float haze = smoothstep(uFogNear, uFogFar, distance);
      // vWet: the sea (a ring's shell, a flat sheet's plane) 2, lakes and
      // rivers 3 to 4 (3 plus each node's wetness), any other water 1.
      // Without the shores' map (no web/flythrough-ring.js loaded) the sea
      // meets the ground where it meets it and a lake's or river's edge
      // fades into the ground between nodes.
      bool lake = vWet > 2.5, shell = vWet > 1.5 && !lake;
      bool mapped = uRingRadius > 0.0 || uTorus.y > 0.0 || uSeaGrid.x > 1.5;
      float edge = shell ? 1.0 : smoothstep(0.35, 0.75, lake ? vWet - 3.0 : vWet);
      if (mapped && (shell || lake)) {
        // The sea's coast is the ground's own (shoreAt .x), so the shore
        // is the map's and not where a far, coarse facet of ground dips
        // under it; off a flat sheet's edges the sea runs on. A lake's or
        // river's shore is the ground's lakes' (.y), wherever the water
        // lies. The distance is cut at 0 over a pixel (or a tenth of a
        // node up close): a smooth line at any distance, by day and by
        // night.
        vec2 node = shoreNode(vWorld, uRingRadius);
        vec2 shores = shoreAt(node);
        float shore = shell ? shores.x : shores.y;
        bool off = uRingRadius <= 0.0 && uTorus.y <= 0.0 && (any(lessThan(node, vec2(0.0))) || any(greaterThan(node, uSeaGrid.xy - 1.0)));
        if (shell && off) shore = 8.0;
        float blur = max(fwidth(shore), 0.1);
        edge = clamp(shore / blur + 0.5, 0.0, 1.0);
      }
      #ifdef RIVER
      // A river's banks: its ribbon's edges, smooth over a pixel.
      edge = clamp((1.0 - abs(vAcross)) / max(fwidth(vAcross), 1e-4), 0.0, 1.0);
      #endif
      if (edge <= 0.0) discard;
      // The mapped sea hides the ground under it (RING_SHORE_CUT cuts it
      // away), so it is opaque: through it would show a ring's rim walls'
      // feet and the sky beyond the ground.
      float clear = shell && mapped ? 1.0 : mix(0.88, 1.0, fresnel);
      gl_FragColor = vec4(mix(colour, uFog, haze), clear * edge);
      #include <colorspace_fragment>
    }`;
  const SKY_VERTEX = `
    varying vec3 vDirection;
    void main() {
      vDirection = normalize(position);
      vec4 placed = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      gl_Position = placed.xyww;
    }`;
  /* The sky: zenith to horizon by height above the camera's own horizon
     (on a ring, up is toward the axis), the sun's disc and its glow. */
  const SKY_FRAGMENT = `
    uniform vec3 uZenith;
    uniform vec3 uHorizon;
    uniform vec3 uSun;
    uniform vec3 uSunColour;
    uniform vec3 uUp;
    varying vec3 vDirection;
    void main() {
      vec3 d = normalize(vDirection);
      float up = clamp(dot(d, uUp), -0.2, 1.0);
      vec3 colour = mix(uHorizon, uZenith, pow(clamp(up, 0.0, 1.0), 0.55));
      float toward = max(dot(d, normalize(uSun)), 0.0);
      colour += uSunColour * (pow(toward, 900.0) * 6.0 + pow(toward, 12.0) * 0.25);
      gl_FragColor = vec4(colour, 1.0);
      #include <colorspace_fragment>
    }`;

  /* The rim walls' tops as lines a few pixels wide at any distance
     (web/flythrough-ring.js ``ribbon``): each point pushed aside on the
     screen, across the line toward its next point. */
  const RIM_VERTEX = `
    #include <common>
    #include <logdepthbuf_pars_vertex>
    attribute vec3 aNext;
    attribute float aSide;
    uniform vec2 uViewport;
    uniform float uWidth;
    void main() {
      vec4 here = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      vec4 next = projectionMatrix * modelViewMatrix * vec4(aNext, 1.0);
      vec2 a = here.xy / max(abs(here.w), 1e-6) * uViewport;
      vec2 b = next.xy / max(abs(next.w), 1e-6) * uViewport;
      vec2 along = length(b - a) > 1e-6 ? normalize(b - a) : vec2(1.0, 0.0);
      vec2 aside = vec2(-along.y, along.x) * aSide * uWidth;
      here.xy += aside / uViewport * here.w;
      gl_Position = here;
      #include <logdepthbuf_vertex>
    }`;
  const RIM_FRAGMENT = `
    #include <common>
    #include <logdepthbuf_pars_fragment>
    uniform vec3 uColour;
    void main() {
      #include <logdepthbuf_fragment>
      gl_FragColor = vec4(uColour, 0.9);
      #include <colorspace_fragment>
    }`;

  /* Where the map has sea, the ground is the sea's: it is not drawn, and
     the sea (a ring's shell a little under sea level, a flat sheet's
     plane at it) shows in its place. The ground's facets (larger the farther they are) cross the shell wherever
     their corners put them, and far off the depth buffer cannot part
     floor and shell a few hundred metres apart, so ground stood out of the
     sea in straight edges a facet long past the map's own coast; on a
     flat sheet the coast was wherever the facets crossed the plane, a
     straight line across each. The cut
     stops half a pixel short of the coast, where the sea's edge fades
     in over the ground (WATER_FRAGMENT). uSeaCut is 0 while the water is
     hidden, so the floor is never cut with no sea to show. The four nodes
     round the point are read first, so land well inland reads four
     texels, not sixteen. */
  const RING_SHORE_CUT = `
      if (uSeaCut > 0.0) {
        vec2 node = shoreNode(vRingWorld, uRingRadius);
        float pixel = min(max(length(dFdx(node)), length(dFdy(node))), 4.0);
        vec2 cell = (floor(node) + 0.5) / uSeaGrid.xy, texel = 1.0 / uSeaGrid.xy;
        float nearest = max(max(texture2D(uSeaMap, cell).r, texture2D(uSeaMap, cell + vec2(texel.x, 0.0)).r),
          max(texture2D(uSeaMap, cell + vec2(0.0, texel.y)).r, texture2D(uSeaMap, cell + texel).r));
        if (nearest * 255.0 > 128.0 - 32.0 && shoreAt(node).x > 0.5 * max(pixel, 0.1)) discard;
      }`;
  /* A ring's floor in the lamp's day and the screens' night. A central
     lamp (or the floor's own lamps) stands at the axis and lights each
     point from there (uRingLamp, its colour and strength; the bundled
     renderer has no point light); its light, and most of the sky's, fade
     where world/ringworld.py ``lit_at`` puts the night (web/flythrough-ring.js
     ``lightAt``), with the screens' soft edge. uRingNight: the clock (a
     share of the cycle), the screens' rate round the ring (direction times
     screens), the daylight share, and 1 to apply it. */
  /* A flat sheet's ground, cut where the map has sea (RING_SHORE_CUT;
     uRingRadius 0 reads the sheet's nodes). */
  function shoreCutShader(shader, uniforms) {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\n      varying vec3 vRingWorld;')
      .replace('#include <project_vertex>', '#include <project_vertex>\n      vRingWorld = (modelMatrix * vec4(transformed, 1.0)).xyz;');
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
      varying vec3 vRingWorld;
      uniform float uRingRadius;
      uniform float uSeaCut;
      ${SHORE_AT}`)
      .replace('#include <clipping_planes_fragment>', `#include <clipping_planes_fragment>
      ${RING_SHORE_CUT}`);
  }
  /* The ground is lit by its own normals on both faces. Two-sided (its
     chunks' skirts hang both ways), a face seen from behind turned its
     normal away and went dark; where a chunk meets one drawn at another
     step, the far chunk's skirt hangs over the near one's edge at the
     same depth and won a pixel here and there, a dotted dark line along
     every chunk edge. Lit as the ground beside it (the same normal, the
     same picture), a skirt that wins a pixel is not seen. */
  function litFromAbove(shader) {
    shader.fragmentShader = shader.fragmentShader.replace('#include <normal_fragment_begin>', `#include <normal_fragment_begin>
      #if defined( DOUBLE_SIDED ) && !defined( FLAT_SHADED )
        normal = normalize( vNormal );
        nonPerturbedNormal = normal;
      #endif`);
  }
  function ringNightShader(shader, uniforms, { shore = false } = {}) {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\n      varying vec3 vRingWorld;')
      .replace('#include <project_vertex>', '#include <project_vertex>\n      vRingWorld = (modelMatrix * vec4(transformed, 1.0)).xyz;');
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
      varying vec3 vRingWorld;
      uniform vec4 uRingNight;
      uniform float uRingRadius;
      uniform float uRingSoft;
      uniform float uRingNightSky;
      uniform vec3 uRingLamp;
      ${RING_LIT}
      ${shore ? `uniform float uSeaCut;${SHORE_AT}` : ''}`)
      .replace('#include <clipping_planes_fragment>', `#include <clipping_planes_fragment>
      ${shore ? RING_SHORE_CUT : ''}`)
      .replace('#include <lights_fragment_end>', `#include <lights_fragment_end>
      if (uRingNight.w > 0.0) {
        float lit = ringLit(vRingWorld, uRingNight, uRingRadius, uRingSoft);
        vec3 toLamp = normalize((viewMatrix * vec4(-vRingWorld.x, uRingRadius - vRingWorld.y, -vRingWorld.z, 0.0)).xyz);
        reflectedLight.directDiffuse += uRingLamp * max(dot(normal, toLamp), 0.0) * BRDF_Lambert(diffuseColor.rgb);
        reflectedLight.directDiffuse *= lit;
        reflectedLight.directSpecular *= lit;
        reflectedLight.indirectDiffuse *= mix(uRingNightSky, 1.0, lit);
      }`);
  }

  /* A doughnut's ground (web/flythrough-torus.js): cut where the map has
     sea (RING_SHORE_CUT reads the doughnut's nodes), its sunlight gone
     where the far side of the ring hides the sun (TORUS_SUN), and most of
     the sky's light gone where its own sun is down, so night falls on the
     doughnut's dark side wherever the camera is. uTorusSun: the sun's
     direction in the scene. */
  function torusShader(shader, uniforms) {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\n      varying vec3 vRingWorld;')
      .replace('#include <project_vertex>', '#include <project_vertex>\n      vRingWorld = (modelMatrix * vec4(transformed, 1.0)).xyz;');
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
      varying vec3 vRingWorld;
      uniform float uRingRadius;
      uniform float uSeaCut;
      uniform vec3 uTorusSun;
      ${SHORE_AT}
      ${TORUS_SUN}`)
      .replace('#include <clipping_planes_fragment>', `#include <clipping_planes_fragment>
      ${RING_SHORE_CUT}`)
      .replace('#include <lights_fragment_end>', `#include <lights_fragment_end>
      float sunlit = torusSunlit(vRingWorld, uTorusSun);
      reflectedLight.directDiffuse *= sunlit;
      reflectedLight.directSpecular *= sunlit;
      reflectedLight.indirectDiffuse *= mix(0.22, 1.0, smoothstep(-0.12, 0.06, dot(torusUp(vRingWorld), uTorusSun)) * sunlit);`);
  }

  function markup(subject) {
    const options = (rows, chosen, label = row => t(row.label)) => rows.map(row =>
      `<option value="${escapeHtml(row.value)}"${String(row.value) === String(chosen) ? ' selected' : ''}>${escapeHtml(label(row))}</option>`).join('');
    const views = subject.views || [];
    return `<div class="flythrough-shell">
      <div class="flythrough-stage" data-fly="stage">
        <canvas class="flythrough-canvas" data-fly="canvas" tabindex="0"
                aria-label="${escapeHtml(t('3D view: W A S D move, Q and E go down and up, drag to look'))}"></canvas>
        <div class="flythrough-pins" data-fly="pins"></div>
        <div class="flythrough-message" data-fly="message" hidden>
          <p data-fly="message-text" role="status"></p>
          <button type="button" class="btn btn-ghost btn-sm" data-fly="safe-graphics" hidden>${escapeHtml(t('Turn on Safe graphics'))}</button>
        </div>
        <p class="flythrough-help">${escapeHtml(t('W A S D or arrows move · Q E down and up · drag to look · scroll moves ahead and back · Shift+scroll sets speed'))}</p>
        <aside class="flythrough-card" data-fly="card" hidden></aside>
      </div>
      <aside class="flythrough-panel" aria-labelledby="flythrough-title">
        <header class="flythrough-head">
          <div class="flythrough-title">
            <span class="flythrough-kind">${escapeHtml(t('Explore in 3D'))}</span>
            <h2 id="flythrough-title">${escapeHtml(subject.title || t('This map'))}</h2>
          </div>
          <button type="button" class="flythrough-close" data-panel-close data-fly="close"
                  aria-label="${escapeHtml(t('Close Explore in 3D'))}">×</button>
        </header>
        <div class="flythrough-body">
          <p class="flythrough-status" data-fly="status" role="status" aria-live="polite"></p>
          <p class="flythrough-note" data-fly="software-graphics" role="status" hidden>${escapeHtml(t('This 3D view is drawn without a graphics card and may be slow.'))}</p>
          <progress data-fly="loading" max="1" value="0"></progress>
          <section class="flythrough-section">
            <label class="flythrough-field"><span>${escapeHtml(t('Camera'))}</span>
              <select data-tip="Choose how the camera moves around the terrain." data-fly="mode">
                <option value="free">${escapeHtml(t('Fly freely'))}</option>
                <option value="orbit">${escapeHtml(t('Orbit a point'))}</option>
                ${subject.kind === 'ring' ? `<option value="arch">${escapeHtml(t('View the Arch'))}</option>` : ''}
              </select></label>
            <label class="flythrough-field"><span>${escapeHtml(t('Field of view'))} <output data-fly="fov-value"></output></span>
              <input type="range" data-tip="Widen the angle to fit more of the landscape in the frame." data-fly="fov" min="30" max="120" step="1" value="${subject.mode === 'arch' ? 100 : 55}"></label>
            <label class="flythrough-field"><span>${escapeHtml(t('Height'))} <output data-fly="exaggeration-value"></output></span>
              <input type="range" data-tip="Stretch the relief vertically to make differences in height easier to see." data-fly="exaggeration" min="1" max="10" step="0.5" value="${subject.kind === 'city' ? 1 : 2}"></label>
            ${views.length ? `<label class="flythrough-field"><span>${escapeHtml(t('Ground shows'))}</span>
              <select data-tip="Choose which map to draw over the 3D terrain." data-fly="view">${options(views, subject.view, row => t(row.label))}</select></label>` : ''}
            ${subject.kind === 'city' ? '' : `<label class="flythrough-field"><span>${escapeHtml(t('Ground detail'))}</span>
              <select data-tip="Choose how many terrain samples to draw in the 3D view." data-fly="detail">${options(DETAILS, 1025)}</select></label>
            <label class="flythrough-field"><span>${escapeHtml(t('Picture'))}</span>
              <select data-tip="Choose the resolution of the map picture draped over the ground." data-fly="picture">${options(PICTURES, 2048)}</select></label>`}
            <label class="flythrough-field"><span>${escapeHtml(t('Time of day'))} <output data-fly="hour-value"></output></span>
              <input type="range" data-tip="Move the light and shadows to another time of day." data-fly="hour" min="0" max="24" step="0.25" value="10.5"></label>
            <label class="flythrough-field"${subject.kind === 'ring' ? ' hidden' : ''}><span>${escapeHtml(t('Season'))}</span>
              <select data-tip="Preview how the seasonal light falls on this landscape." data-fly="season">${options(SEASONS, subject.season || 'midsummer')}</select></label>
            <label class="flythrough-check"><input type="checkbox" data-tip="Show or hide the markers that open place cards." data-fly="pins-on" checked> ${escapeHtml(t('Place pins'))}</label>
            <label class="flythrough-check"><input type="checkbox" data-tip="Show or hide the water surface in the 3D view." data-fly="water-on" checked> ${escapeHtml(t('Water'))}</label>
            <p class="flythrough-note" data-fly="quality"></p>
          </section>
          <section class="flythrough-section">
            <h3>${escapeHtml(t('Kept views'))}</h3>
            <div class="flythrough-actions">
              <button type="button" class="btn btn-secondary btn-sm" data-tip="Add this camera position to the flight path." data-fly="keep">${escapeHtml(t('Keep this view'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-tip="Remove all camera positions from the flight path." data-fly="clear">${escapeHtml(t('Clear'))}</button>
            </div>
            <ol class="flythrough-views" data-fly="views"></ol>
            <label class="flythrough-field"><span>${escapeHtml(t('Flight length in seconds'))}</span>
              <input type="number" data-tip="Set how long it takes the camera to travel through the saved viewpoints." data-fly="seconds" min="${SECONDS[0]}" max="${SECONDS[1]}" step="1" value="8"></label>
            <div class="flythrough-actions">
              <button type="button" class="btn btn-secondary btn-sm" data-tip="Fly through the camera positions you kept, in order." data-fly="play" aria-pressed="false">${escapeHtml(t('Play flight'))}</button>
            </div>
            <p class="flythrough-note" data-fly="views-note"></p>
          </section>
          <section class="flythrough-section" data-field-tip="Set {field} for the exported flight video.">
            <h3>${escapeHtml(t('Video'))}</h3>
            <label class="flythrough-field"><span>${escapeHtml(t('Size'))}</span>
              <select data-fly="size">${options(SIZES, '1080p')}</select></label>
            <label class="flythrough-field"><span>${escapeHtml(t('Format'))}</span>
              <select data-fly="format">${options(FORMATS, 'mp4')}</select></label>
            <label class="flythrough-field"><span>${escapeHtml(t('Frame rate'))}</span>
              <select data-fly="fps">${RATES.map(rate => `<option value="${rate}"${rate === 30 ? ' selected' : ''}>${escapeHtml(t('{rate} frames a second', { rate }))}</option>`).join('')}</select></label>
            <div class="flythrough-actions">
              <button type="button" class="btn btn-primary btn-sm" data-tip="Render the flight to a video using the size and format you chose." data-fly="export">${escapeHtml(t('Export video'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-tip="Stop recording the flight." data-fly="stop" hidden>${escapeHtml(t('Stop'))}</button>
            </div>
            <div class="flythrough-actions">
              <button type="button" class="btn btn-secondary btn-sm" data-tip="Save a PNG of the scene from the current camera position." data-fly="still">${escapeHtml(t('Save this view as PNG'))}</button>
            </div>
            <progress data-fly="export-progress" max="1" value="0" hidden></progress>
            <p class="flythrough-note" data-fly="export-status" role="status" aria-live="polite"></p>
            <a class="flythrough-download" data-fly="download" href="#" hidden></a>
          </section>
        </div>
      </aside>
    </div>`;
  }

  /* `subject`: what is explored.
     {kind: 'continent'|'region'|'city', title, worldId,
      loadGround({nodes, signal}) → an ArrayBuffer of world/flythrough.py's
        packing, or a ground (AtlasFlythroughCore.makeGround);
      views [{value, label}], view, season;
      loadPicture({view, season, maxSide, signal, onProgress}) → a canvas;
      paintsRivers(view) → whether that picture paints the ground's river,
        lake and sea cells (a flat world's: they are given back to the
        land while the water shows, withoutWater);
      pins() → [{id, name, kind, fx, fy}] (fx, fy: shares of the frame);
      card(id) → the card's HTML, or null;
      models() → [{name, positions, index, colour}] standing on the ground.} */
  function createViewer(subject, { document: doc = root.document, window: win = root, request = null, titleReady, titleError } = {}) {
    const T = win.THREE;
    const core = win.AtlasFlythroughCore;
    const rings = win.AtlasFlythroughRing;
    const tori = win.AtlasFlythroughTorus;
    const fetcher = request || win.fetch.bind(win);
    const dialog = doc.createElement('dialog');
    dialog.className = 'flythrough';
    dialog.id = 'flythrough-dialog';
    dialog.dataset.ready = 'false';
    dialog.dataset.subject = subject.kind;
    dialog.setAttribute('aria-labelledby', 'flythrough-title');
    dialog.innerHTML = markup(subject);
    if (titleReady) {
      dialog.classList.add('title-ground-preview');
      dialog.inert = true;
    }
    doc.body.appendChild(dialog);
    const $ = name => dialog.querySelector(`[data-fly="${name}"]`);
    let canvas = $('canvas');
    const stage = $('stage');

    let ground = null, picture = null, renderer = null, scene = null, camera = null;
    // The map's picture as loaded, and without its water (withoutWater).
    let pictures = null;
    let terrainMaterial = null, waterMaterial = null, seaMaterial = null, riverMaterial = null, skyMaterial = null, texture = null;
    // The ground's rivers filed by chunk (core.riverIndex), null without.
    let riverIndex = null;
    let terrain = null, sea = null, sky = null, sun = null, ambient = null, models = null;
    let chunks = [], pins = [], extent = 1;
    // A ringworld's floor is bent into its cylinder (web/flythrough-ring.js).
    let ring = null, ringParts = null, ringUniforms = null, rimMaterial = null, screens = [];
    // Its camera's distances, scaled from its radius (web/flythrough-ring.js limits).
    let ringLimits = null, seaMap = null;
    // A doughnut planet's sheet is wrapped onto its torus (web/flythrough-torus.js).
    let torus = null, torusLimits = null;
    // Its sea's heights, every node a little under sea level (torusSeaPatch).
    let torusSeaLevel = null;
    let raf = 0, last = 0, clock = 0, idleSince = 0, frameIndex = 0;
    let disposed = false, contextLost = false, exporting = null, flight = null;
    let loadController = null, pictureController = null;
    const keys = new Set();
    const views = [];
    let arrival = null;
    let departure = null;
    const cam = { x: 0, y: 1000, z: 0, yaw: 0, pitch: -0.5 };
    const orbit = { x: 0, y: 0, z: 0, distance: 1000 };
    let drag = null, speedFactor = 1;
    const quality = core.createQuality({ target: 60 });
    const drawn = new T.Vector2();
    const listeners = [];

    function listen(element, name, handler, options) {
      element.addEventListener(name, handler, options);
      listeners.push(() => element.removeEventListener(name, handler, options));
    }
    function status(text) { $('status').textContent = text || ''; }
    function message(text) {
      $('message-text').textContent = text || '';
      $('message').hidden = !text;
    }
    const exaggeration = () => Number($('exaggeration').value) || 1;
    const mode = () => $('mode').value;
    const hour = () => Number($('hour').value);
    const season = () => $('season').value;

    // -- the scene ----------------------------------------------------------

    async function graphicsBridge(method, ...args) {
      try {
        return await win.pywebview?.api?.[method]?.(...args);
      } catch (_error) {
        return null;
      }
    }

    function reportContext(event, gl) {
      const info = webglReadout(gl);
      if (event === 'opened') $('software-graphics').hidden = !info.software;
      graphicsBridge('record_webgl', event, subject.kind, info);
    }

    function initRenderer() {
      if (!T?.WebGLRenderer) throw new Error(t('The bundled 3D renderer is unavailable. Restart CartoVox.'));
      try {
        renderer = new T.WebGLRenderer({ canvas, antialias: true, logarithmicDepthBuffer: true, powerPreference: 'high-performance' });
      } catch (_error) {
        reportContext('opened');
        throw new Error(t('This graphics device cannot draw the 3D view: it needs WebGL 2.'));
      }
      reportContext('opened', renderer.getContext());
      renderer.outputColorSpace = T.SRGBColorSpace;
      renderer.toneMapping = T.ACESFilmicToneMapping;
      renderer.toneMappingExposure = 1;
      applyPixelRatio();
      scene = new T.Scene();
      camera = new T.PerspectiveCamera(55, 1, 1, 1e7);
      sun = new T.DirectionalLight(0xffffff, 3);
      ambient = new T.HemisphereLight(0xbfd6ee, 0x5a5348, 1);
      scene.add(sun, ambient, sun.target);
      // A ring's lamp at the axis lights its floor in the floor's shader:
      // its colour and strength (uRingLamp), not fading with distance (the
      // floor is all one distance from it).
      ringUniforms = { uRingNight: { value: [0, 1, 0.5, 0] }, uRingRadius: { value: 0 },
        uRingSoft: { value: rings?.PENUMBRA ?? 0.004 }, uRingNightSky: { value: 0.3 },
        uRingLamp: { value: new T.Color(0, 0, 0) },
        uSeaMap: { value: null }, uSeaGrid: { value: [1, 1, 1, 1] }, uSeaCut: { value: 0 },
        uTorus: { value: new T.Vector2(0, 0) }, uTorusEye: { value: new T.Vector2(0, 0) },
        uTorusSun: { value: new T.Vector3(0, 1, 0) },
        uTubePolar: { value: new Array(25).fill(0) }, uTubeArc: { value: new Array(25).fill(0) },
        uTubeRound: { value: 1 }, uTubeLip: { value: 1 }, uTubeCentre: { value: 0 } };
      skyMaterial = new T.ShaderMaterial({
        vertexShader: SKY_VERTEX, fragmentShader: SKY_FRAGMENT, side: T.BackSide,
        depthWrite: false, depthTest: false,
        uniforms: { uZenith: { value: new T.Color() }, uHorizon: { value: new T.Color() },
          uSun: { value: new T.Vector3(0, 1, 0) }, uSunColour: { value: new T.Color() },
          uUp: { value: new T.Vector3(0, 1, 0) } },
      });
      sky = new T.Mesh(new T.SphereGeometry(1, 32, 16), skyMaterial);
      sky.renderOrder = -10; sky.frustumCulled = false;
      scene.add(sky);
      waterMaterial = new T.ShaderMaterial({
        vertexShader: WATER_VERTEX, fragmentShader: WATER_FRAGMENT, transparent: true,
        side: T.DoubleSide, depthWrite: false,
        uniforms: {
          uTime: { value: 0 }, uScale: { value: 40 }, uSun: { value: new T.Vector3(0, 1, 0) },
          uSunColour: { value: new T.Color() }, uSky: { value: new T.Color() }, uHorizon: { value: new T.Color() },
          uDeep: { value: new T.Color(0.02, 0.08, 0.13) }, uFog: { value: new T.Color() },
          uFogNear: { value: 1e5 }, uFogFar: { value: 1e6 }, uRingRadius: { value: 0 },
          uRingNight: ringUniforms.uRingNight, uRingSoft: ringUniforms.uRingSoft, uRingLampOn: { value: 0 },
          uSeaMap: ringUniforms.uSeaMap, uSeaGrid: ringUniforms.uSeaGrid,
          uTorus: ringUniforms.uTorus, uTorusEye: ringUniforms.uTorusEye,
          uTubePolar: ringUniforms.uTubePolar, uTubeArc: ringUniforms.uTubeArc,
          uTubeRound: ringUniforms.uTubeRound, uTubeLip: ringUniforms.uTubeLip,
          uTubeCentre: ringUniforms.uTubeCentre,
        },
      });
      // A doughnut's sea, the same water writing its depth: its pieces'
      // skirts hang under it into the tube, and the floor under the sea is
      // cut away (RING_SHORE_CUT), so without it they showed through as
      // fins and bands. It is opaque but at its coast (WATER_FRAGMENT).
      seaMaterial = new T.ShaderMaterial({
        vertexShader: WATER_VERTEX, fragmentShader: WATER_FRAGMENT, transparent: true,
        side: T.DoubleSide, depthWrite: true, uniforms: waterMaterial.uniforms,
      });
      // The rivers are the same water, laid as ribbons (RIVER_VERTEX).
      riverMaterial = new T.ShaderMaterial({
        vertexShader: RIVER_VERTEX, fragmentShader: WATER_FRAGMENT, defines: { RIVER: '' }, transparent: true,
        side: T.DoubleSide, depthWrite: false,
        uniforms: { ...waterMaterial.uniforms, uMinPixels: { value: 2.5 }, uViewSize: { value: new T.Vector2(1, 1) } },
      });
      scene.fog = new T.Fog(0xffffff, 1e5, 1e6);
      resize();
    }

    function applyPixelRatio() {
      if (!renderer) return;
      renderer.setPixelRatio(Math.min(win.devicePixelRatio || 1, 2) * quality.state.scale);
    }

    function resize() {
      if (!renderer || exporting) return;
      const width = Math.max(1, stage.clientWidth), height = Math.max(1, stage.clientHeight);
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      rimViewport();
    }

    /* The rim lines' widths are in the drawing buffer's pixels. */
    function rimViewport() {
      if (!rimMaterial || !renderer) return;
      const size = renderer.getDrawingBufferSize(new T.Vector2());
      rimMaterial.uniforms.uViewport.value.set(size.x / 2, size.y / 2);
      rimMaterial.uniforms.uWidth.value = Math.max(1.2, size.y / 700);
    }

    function disposeObject(object) {
      object?.traverse?.(child => {
        child.geometry?.dispose?.();
      });
      object?.parent?.remove(object);
    }

    /* The ground's chunks, each built at a step when first needed. */
    function installGround() {
      disposeObject(terrain);
      terrain = new T.Group();
      terrain.name = 'flythrough-terrain';
      scene.add(terrain);
      const h = ground.header;
      extent = Math.max(h.extent_m[0], h.extent_m[1]);
      terrainMaterial?.dispose();
      terrainMaterial = new T.MeshStandardMaterial({ map: texture, roughness: 0.92, metalness: 0, side: T.DoubleSide });
      terrainMaterial.onBeforeCompile = shader => {
        if (ring) ringNightShader(shader, ringUniforms, { shore: true });
        else if (torus) torusShader(shader, ringUniforms);
        else if (rings) shoreCutShader(shader, ringUniforms);
        litFromAbove(shader);
      };
      const kind = ring ? 'ring' : torus ? 'torus' : rings ? 'sheet' : 'plain';
      terrainMaterial.customProgramCacheKey = () => `flythrough-terrain-${kind}`;
      chunks = ring
        ? rings.chunkLayout(h.width, h.height).chunks.map(chunk => ({
          chunk, sphere: rings.chunkSphere(ring, ground, chunk, exaggeration()), step: 0, mesh: null, water: null, built: new Map(),
        }))
        : torus ? tori.chunkLayout(h.width, h.height).chunks.map(chunk => ({
          chunk, sphere: tori.chunkSphere(torus, ground, chunk, exaggeration()), step: 0, mesh: null, water: null, built: new Map(),
        }))
        : core.chunkLayout(h.width, h.height).map(chunk => ({
          chunk, bounds: core.chunkBounds(ground, chunk, exaggeration()), step: 0, mesh: null, water: null, built: new Map(),
        }));
      disposeObject(sea);
      if (ring) installRing();
      else if (torus) installTorusSea();
      else {
        // The sea: one sheet at sea level well past the map's edges, its
        // coast the map's (wet 2, as a ring's shell).
        sea = new T.Mesh(wholeWater(new T.PlaneGeometry(extent * 6, extent * 6), 2), waterMaterial);
        sea.rotation.x = -Math.PI / 2;
        sea.name = 'flythrough-sea';
        sea.visible = $('water-on').checked && h.min_m < 0;
        scene.add(sea);
        // Its coast's and its lakes' and rivers' shores (web/flythrough-ring.js
        // shoreDistance: flat worlds and cities load it).
        seaMap?.dispose();
        seaMap = rings ? seaTexture(false) : null;
        waterMaterial.uniforms.uSeaMap.value = seaMap;
        waterMaterial.uniforms.uSeaGrid.value.splice(0, 4, seaMap ? h.width : 1, h.height, h.extent_m[0], h.extent_m[1]);
        cutUnderSea();
      }
      riverIndex = core.riverIndex(ground, { wrap: ring || torus ? h.width - 1 : 0, wrapRows: torus ? h.height - 1 : 0 });
      waterMaterial.uniforms.uScale.value = 8;
      waterMaterial.uniforms.uRingRadius.value = ring ? ring.radius : 0;
      ringUniforms.uRingRadius.value = ring ? ring.radius : 0;
      ringUniforms.uTorus.value.set(torus ? torus.major : 0, torus ? torus.minor : 0);
      // Its tube's section (web/flythrough-torus.js tubeOf).
      const section = (torus?.tube || tori?.ROUND)?.uniforms;
      if (section) {
        ringUniforms.uTubePolar.value.splice(0, 25, ...section.polar);
        ringUniforms.uTubeArc.value.splice(0, 25, ...section.arc);
        ringUniforms.uTubeRound.value = section.round;
        ringUniforms.uTubeLip.value = section.lipschitz;
        ringUniforms.uTubeCentre.value = torus ? tori.axisOffset(torus) : 0;
      }
    }

    /* A doughnut's sea: each piece of the ground carries its own, on the
       same nodes as its ground at the same step (chunkMeshes), so the
       water and the land between nodes bow alike round the hole and round
       the tube; this marks it shown, and reads its coast and its lakes'
       and rivers' shores round both seams. */
    function installTorusSea() {
      const h = ground.header;
      sea = new T.Group();
      sea.name = 'flythrough-sea';
      sea.visible = $('water-on').checked && h.min_m < 0;
      scene.add(sea);
      seaMap?.dispose();
      seaMap = seaTexture(true, true);
      const ex = exaggeration();
      torusSeaLevel = new Float32Array(ground.heights.length).fill(-Math.max(2, ex) / ex);
      waterMaterial.uniforms.uSeaMap.value = seaMap;
      waterMaterial.uniforms.uSeaGrid.value.splice(0, 4, h.width - 1, h.height - 1, torus.circumference, torus.width);
      cutUnderSea();
    }

    /* A ring's furniture: its sea, a cylinder at the floor's sea level;
       the rim walls, standing from below the deepest floor to above the
       rim so no sea or mountain meets them with a gap, and a line along
       each wall's top that the Arch is traced by; the hull outside; and,
       under a central lamp, the lamp at the axis and the shadow screens
       circling between it and the floor. */
    function installRing() {
      disposeRing();
      const h = ground.header, R = ring.radius, W = ring.width;
      const group = ringParts = new T.Group();
      group.name = 'flythrough-ring';
      // The sea's facets lie on the floor's own columns of nodes, a little
      // under sea level, so low land between them is never under water.
      sea = new T.Mesh(wholeWater(cylinderGeometry(rings.cylinder(ring, R + Math.max(2, exaggeration()), -W / 2, W / 2,
        h.width - 1)), 2), waterMaterial);
      seaMap?.dispose();
      seaMap = seaTexture();
      waterMaterial.uniforms.uSeaMap.value = seaMap;
      waterMaterial.uniforms.uSeaGrid.value.splice(0, 4, h.width - 1, h.height, ring.circumference, W);
      sea.renderOrder = 1;
      sea.frustumCulled = false;
      sea.name = 'flythrough-sea';
      sea.visible = $('water-on').checked && h.min_m < 0;
      cutUnderSea();
      scene.add(sea);
      const wallMaterial = new T.MeshStandardMaterial({ color: 0x9a9b94, roughness: 0.85, metalness: 0.15, side: T.DoubleSide });
      wallMaterial.onBeforeCompile = shader => ringNightShader(shader, ringUniforms);
      rimMaterial = new T.ShaderMaterial({ vertexShader: RIM_VERTEX, fragmentShader: RIM_FRAGMENT, transparent: true,
        depthWrite: false, uniforms: { uViewport: { value: new T.Vector2(1, 1) }, uWidth: { value: 1.4 },
          uColour: { value: new T.Color(0.96, 0.94, 0.88) } } });
      const step = Math.max(1, Math.round((h.width - 1) / 1024));
      let bottom = 0, thick = 0;
      for (const side of [-1, 1]) {
        const wall = rings.wallStrip(ring, ground, side, { exaggeration: exaggeration(), step });
        const shape = new T.BufferGeometry();
        shape.setAttribute('position', new T.BufferAttribute(wall.positions, 3));
        shape.setIndex(new T.BufferAttribute(wall.index, 1));
        shape.computeVertexNormals();
        const mesh = new T.Mesh(shape, wallMaterial);
        mesh.name = `flythrough-${wall.open ? 'edge' : 'rim'}-${side < 0 ? 'north' : 'south'}`;
        group.add(mesh);
        bottom = Math.min(bottom, wall.bottom);
        thick = Math.abs(wall.zOut - wall.z);
        if (wall.open) continue;
        const band = rings.ribbon(wall.positions.slice(wall.crestStart, wall.crestStart + wall.crestLength));
        const line = new T.BufferGeometry();
        line.setAttribute('position', new T.BufferAttribute(band.positions, 3));
        line.setAttribute('aNext', new T.BufferAttribute(band.next, 3));
        line.setAttribute('aSide', new T.BufferAttribute(band.side, 1));
        line.setIndex(new T.BufferAttribute(band.index, 1));
        const rim = new T.Mesh(line, rimMaterial);
        rim.frustumCulled = false;
        rim.renderOrder = 3;
        group.add(rim);
      }
      const hull = new T.Mesh(cylinderGeometry(rings.cylinder(ring, R - bottom, -W / 2 - thick, W / 2 + thick, 512)),
        new T.MeshStandardMaterial({ color: 0x40454c, roughness: 0.6, metalness: 0.4, side: T.DoubleSide }));
      if (ring.airHolder === 'dome') {
        const roof = new T.Group();
        roof.name = 'flythrough-dome';
        const glass = new T.MeshBasicMaterial({color: 0xb7e6ef, transparent: true, opacity: 0.14,
          side: T.DoubleSide, depthWrite: false});
        const crest = ring.rimHeight * exaggeration();
        const rise = Math.min(W * .05, Math.max(0, rings.limits(ring).ceiling - crest));
        const reach = u => R - crest - rise * (1 - u * u);
        for (let i = 0; i < 16; i++) {
          const u = i / 8 - 1, next = (i + 1) / 8 - 1;
          const panel = rings.cylinder(ring, reach(u), u * W / 2, next * W / 2, 256, {endReach: reach(next)});
          roof.add(new T.Mesh(cylinderGeometry(panel), glass));
        }
        group.add(roof);
      }
      hull.name = 'flythrough-hull';
      group.add(hull);
      screens = [];
      if (ring.light === 'central') {
        const sunDisc = new T.Mesh(new T.SphereGeometry(R * 0.006, 32, 16),
          new T.MeshBasicMaterial({ color: 0xfff4dc, fog: false, toneMapped: false }));
        const halo = new T.Mesh(new T.SphereGeometry(R * 0.011, 32, 16), new T.MeshBasicMaterial({
          color: 0xffe2a8, transparent: true, opacity: 0.16, blending: T.AdditiveBlending, depthWrite: false, fog: false }));
        sunDisc.position.set(0, R, 0);
        halo.position.set(0, R, 0);
        sunDisc.name = 'flythrough-lamp';
        group.add(sunDisc, halo);
        // A screen at a share of the radius casts its own angle on the
        // floor; its width along the axis is the belt's at that share.
        // Seen from the floor it hangs between the eye and the Arch: drawn
        // solid, its unlit face blacked out whole stretches of the far
        // floor in hard rectangles that read as missing ground. It is a
        // smoked pane with a dark frame, so the Arch and the night its
        // shadow lays on the floor (ringNightShader) show through it.
        const screenMaterial = new T.MeshBasicMaterial({ color: 0x1b1f27, side: T.DoubleSide,
          transparent: true, opacity: 0.38, depthWrite: false, fog: false });
        const frameMaterial = new T.ShaderMaterial({ vertexShader: RIM_VERTEX, fragmentShader: RIM_FRAGMENT,
          transparent: true, depthWrite: false, uniforms: { uViewport: rimMaterial.uniforms.uViewport,
            uWidth: rimMaterial.uniforms.uWidth, uColour: { value: new T.Color(0.1, 0.11, 0.14) } } });
        const reach = R * rings.SCREEN_RADIUS;
        for (const band of rings.nightBands(ring, hour())) {
          const half = W * rings.SCREEN_RADIUS * 0.52;
          const pane = rings.cylinder(ring, reach, -half, half, 24, { from: -band.half, to: band.half, onAxis: true });
          const mesh = new T.Mesh(cylinderGeometry(pane), screenMaterial);
          mesh.position.set(0, R, 0);
          mesh.renderOrder = 2;
          mesh.name = 'flythrough-screen';
          const edge = rings.ribbon(rings.outline(pane));
          const line = new T.BufferGeometry();
          line.setAttribute('position', new T.BufferAttribute(edge.positions, 3));
          line.setAttribute('aNext', new T.BufferAttribute(edge.next, 3));
          line.setAttribute('aSide', new T.BufferAttribute(edge.side, 1));
          line.setIndex(new T.BufferAttribute(edge.index, 1));
          const frame = new T.Mesh(line, frameMaterial);
          frame.frustumCulled = false;
          frame.renderOrder = 3;
          frame.name = 'flythrough-screen-frame';
          mesh.add(frame);
          screens.push(mesh);
          group.add(mesh);
        }
      }
      scene.add(group);
      rimViewport();
    }

    function cylinderGeometry(shape) {
      const geometry = new T.BufferGeometry();
      geometry.setAttribute('position', new T.BufferAttribute(shape.positions, 3));
      geometry.setAttribute('normal', new T.BufferAttribute(shape.normals, 3));
      geometry.setAttribute('uv', new T.BufferAttribute(shape.uvs, 2));
      geometry.setIndex(new T.BufferAttribute(shape.index, 1));
      geometry.computeBoundingSphere();
      return geometry;
    }

    function disposeRing() {
      if (!ringParts) return;
      ringParts.traverse(child => { child.geometry?.dispose?.(); child.material?.dispose?.(); });
      ringParts.parent?.remove(ringParts);
      ringParts = null;
      rimMaterial = null;
      screens = [];
    }

    // The ground gives way to the sea only while the sea shows and the
    // map's coast is known (RING_SHORE_CUT).
    function cutUnderSea() {
      if (ringUniforms) ringUniforms.uSeaCut.value = seaMap && sea?.visible ? 1 : 0;
    }

    /* Water that is water all over: every vertex wet (2: a ring's sea
       shell, wet where the ground's sea is). */
    function wholeWater(geometry, wet = 1) {
      const count = geometry.getAttribute('position').count;
      geometry.setAttribute('aWet', new T.BufferAttribute(new Float32Array(count).fill(wet), 1));
      return geometry;
    }

    /* The ground's distance from its coast and from its lakes' and rivers'
       shores (web/flythrough-ring.js shoreDistance), a texel a node: 128
       the shore, 16 a node. Round a ring (`wrap`) the seam's column is
       there once and the texture repeats, so the shaders read across the
       seam as anywhere else; a flat sheet's stops at its edges. */
    function seaTexture(wrap = true, wrapRows = false) {
      const h = ground.header, count = h.width * h.height, along = wrap ? h.width - 1 : h.width;
      const down = wrapRows ? h.height - 1 : h.height;
      // The lakes' and rivers' (kind 2) joined corner to corner and kept a
      // fifth of a node in, so a river reads as a line, not a row of dots.
      const shores = [1, 2].map(kind => {
        const wet = new Uint8Array(count);
        for (let k = 0; k < count; k++) wet[k] = ground.water[k] === kind ? 1 : 0;
        return rings.shoreDistance(wet, h.width, h.height, SHORE_REACH,
          kind === 2 ? { wrap, wrapRows, keep: 0.2, bridge: true } : { wrap, wrapRows });
      });
      // RGBA: the bundled renderer (web/vendor/three.min.js) carries no
      // one-channel format.
      const sea = new Uint8Array(along * down * 4);
      for (let j = 0; j < down; j++) {
        for (let i = 0; i < along; i++) {
          // Red the open sea's, green the lakes' and rivers'.
          for (const [channel, distance] of shores.entries()) {
            sea[4 * (j * along + i) + channel] = Math.round(Math.max(0, Math.min(255, 128 + distance[j * h.width + i] * 16)));
          }
        }
      }
      const map = new T.DataTexture(sea, along, down, T.RGBAFormat);
      // The shader blends the nodes itself (shoreAt).
      map.minFilter = T.NearestFilter;
      map.magFilter = T.NearestFilter;
      map.wrapS = wrap ? T.RepeatWrapping : T.ClampToEdgeWrapping;
      map.wrapT = wrapRows ? T.RepeatWrapping : T.ClampToEdgeWrapping;
      map.needsUpdate = true;
      return map;
    }

    function chunkMeshes(entry, step) {
      let built = entry.built.get(step);
      if (built) return built;
      const data = core.buildChunk(ground, entry.chunk, step, { exaggeration: exaggeration() });
      if (ring) rings.bendMesh(ring, data);
      else if (torus) tori.bendMesh(torus, data);
      const geometry = new T.BufferGeometry();
      geometry.setAttribute('position', new T.BufferAttribute(data.positions, 3));
      geometry.setAttribute('normal', new T.BufferAttribute(data.normals, 3));
      geometry.setAttribute('uv', new T.BufferAttribute(data.uvs, 2));
      geometry.setIndex(new T.BufferAttribute(data.index, 1));
      geometry.computeBoundingSphere();
      const mesh = new T.Mesh(geometry, terrainMaterial);
      let water = null;
      // Lakes and rivers are water at every node at every distance, their
      // shores the map's (WATER_FRAGMENT). Built only near the camera, they
      // ended in a straight line where the chunks went coarser; and lying
      // flat at the water's height, the ground's facets (coarser, and on a
      // ring standing off the curve, the farther they are) rose through
      // them in straight edges. Each corner lies a little over the ground
      // as this chunk draws it, so only the shore bounds the water.
      const ex = exaggeration(), spacing = ground.header.spacing_m[0];
      const margin = Math.max(1, ex) + 0.002 * step * spacing;
      const laid = (i, j) => {
        const at = core.drawnAt(ground, entry.chunk, step, i, j, ex);
        // A ring's facet is a chord, standing off the curve toward the axis.
        let chord = ring ? at.u * (1 - at.u) * (at.span * spacing) ** 2 / (2 * ring.radius) : 0;
        // A doughnut's is one over the hollow inner half of its tube.
        if (torus) chord = tori.chordLift(torus, core.nodeZ(ground.header, j), at.u, at.span * spacing);
        return at.height + chord + margin;
      };
      const inland = core.buildInlandWater(ground, entry.chunk, 1, ex, { floor: laid });
      if (inland) for (let k = 0; k < inland.wet.length; k++) inland.wet[k] += 3;
      if (inland && ring) rings.bendMesh(ring, inland);
      else if (inland && torus) tori.bendMesh(torus, inland);
      if (inland) {
        const shape = new T.BufferGeometry();
        shape.setAttribute('position', new T.BufferAttribute(inland.positions, 3));
        shape.setAttribute('aWet', new T.BufferAttribute(inland.wet, 1));
        shape.setIndex(new T.BufferAttribute(inland.index, 1));
        shape.computeBoundingSphere();
        water = new T.Group();
        const lakes = new T.Mesh(shape, waterMaterial);
        lakes.renderOrder = 2;
        water.add(lakes);
      }
      // The rivers as the map draws them, lines from source to mouth
      // (world/flythrough.py river_lines): read from the river nodes they
      // were rows of dots. Laid on this chunk's ground as drawn, never
      // under the sea's level (they run on into it at their mouths); far
      // off only the larger ones (core.riverFloor).
      const flow = core.buildRivers(riverIndex, entry.chunk, step, { exaggeration: ex,
        least: riverIndex ? core.riverFloor(riverIndex, step) : 0, height: (i, j) => Math.max(laid(i, j), margin) });
      if (flow) {
        if (ring) rings.bendMesh(ring, flow);
        else if (torus) tori.bendMesh(torus, flow);
        const shape = new T.BufferGeometry();
        shape.setAttribute('position', new T.BufferAttribute(flow.positions, 3));
        shape.setAttribute('aAside', new T.BufferAttribute(flow.normals, 3));
        shape.setAttribute('aSide', new T.BufferAttribute(flow.side, 1));
        shape.setAttribute('aHalf', new T.BufferAttribute(flow.half, 1));
        shape.setAttribute('aTaper', new T.BufferAttribute(flow.taper, 1));
        shape.setAttribute('aLack', new T.BufferAttribute(flow.lack, 1));
        shape.setIndex(new T.BufferAttribute(flow.index, 1));
        shape.computeBoundingSphere();
        // The shader widens it: a little room round its line.
        shape.boundingSphere.radius += 4 * step * spacing;
        const rivers = new T.Mesh(shape, riverMaterial);
        rivers.renderOrder = 2;
        rivers.name = 'flythrough-river';
        water ??= new T.Group();
        water.add(rivers);
      }
      const shore = torus ? torusSeaPatch(entry.chunk, step) : null;
      if (shore) {
        water ??= new T.Group();
        water.add(shore);
      }
      built = { mesh, water };
      entry.built.set(step, built);
      return built;
    }

    /* A doughnut's sea over one piece of the ground at `step`: a sheet a
       little under sea level on the same nodes as the piece's ground, so
       both bow alike between them (installTorusSea), wrapped onto the
       doughnut; its coast is the map's (WATER_FRAGMENT reads the shores
       round both seams). Null where the piece holds no sea. */
    function torusSeaPatch(chunk, step) {
      const h = ground.header, w = h.width;
      let wet = false;
      for (let j = chunk.y0; j <= chunk.y1 && !wet; j++) {
        for (let i = chunk.x0; i <= chunk.x1; i++) {
          if (ground.water[j * w + i] === 1 || ground.heights[j * w + i] < 0) { wet = true; break; }
        }
      }
      if (!wet) return null;
      const data = core.buildChunk({ header: h, heights: torusSeaLevel }, chunk, step, { exaggeration: exaggeration() });
      tori.bendMesh(torus, data);
      const shape = new T.BufferGeometry();
      shape.setAttribute('position', new T.BufferAttribute(data.positions, 3));
      shape.setAttribute('normal', new T.BufferAttribute(data.normals, 3));
      shape.setIndex(new T.BufferAttribute(data.index, 1));
      shape.computeBoundingSphere();
      const patch = new T.Mesh(wholeWater(shape, 2), seaMaterial);
      patch.renderOrder = 1;
      patch.name = 'flythrough-sea-patch';
      return patch;
    }

    function dropWater(object) {
      object?.traverse?.(child => child.geometry?.dispose?.());
    }

    /* Each chunk at the step its distance asks for: a few built a frame
       while flying, every one when a frame is filmed. */
    function updateDetail(force = false) {
      if (!chunks.length) return;
      const eye = [camera.position.x, camera.position.y, camera.position.z];
      let builds = 0;
      for (const entry of chunks) {
        const step = ring || torus
          ? core.stepFor(rings.sphereDistance(entry.sphere, eye), entry.sphere.size, quality.state.bias)
          : core.stepFor(core.boxDistance(entry.bounds, eye), entry.bounds.size, quality.state.bias);
        if (step === entry.step) continue;
        if (!entry.built.has(step)) {
          if (!force && builds >= BUILDS_PER_FRAME && entry.mesh) continue;
          builds += 1;
        }
        const next = chunkMeshes(entry, step);
        if (entry.mesh) terrain.remove(entry.mesh);
        if (entry.water) terrain.remove(entry.water);
        // Only the step shown and the one before it stay built.
        for (const [kept, meshes] of entry.built) {
          if (kept !== step && kept !== entry.step) {
            meshes.mesh.geometry.dispose(); dropWater(meshes.water);
            entry.built.delete(kept);
          }
        }
        entry.step = step; entry.mesh = next.mesh; entry.water = next.water;
        terrain.add(next.mesh);
        if (next.water && $('water-on').checked) terrain.add(next.water);
      }
    }

    /* Built again from scratch at a new height: the old steps are let go. */
    function rebuildGround() {
      for (const entry of chunks) {
        for (const meshes of entry.built.values()) { meshes.mesh.geometry.dispose(); dropWater(meshes.water); }
      }
      installGround();
      if (models) models.scale.y = exaggeration();
      updateDetail(true);
    }

    /* A flat world's map picture paints its rivers', lakes' and sea's
       cells whole, and blurred; the ribbons are its rivers here and the
       water's surface its lakes and sea, each with its own smooth shore,
       so a copy gives the cells back to the ground beside them
       (core.unpaintWater): painted, a river read as two side by side and
       a lake or a coast wore a pale blue fringe past its shore. Null when
       the picture paints none. */
    function withoutWater(source, view) {
      if (!ground?.riverCells || !subject.paintsRivers?.(view) || typeof source?.getContext !== 'function') return null;
      const copy = doc.createElement('canvas');
      copy.width = source.width; copy.height = source.height;
      const context = copy.getContext('2d');
      if (!context) return null;
      context.drawImage(source, 0, 0);
      const image = context.getImageData(0, 0, copy.width, copy.height);
      if (!core.unpaintWater(image.data, copy.width, copy.height, ground.riverCells)) return null;
      context.putImageData(image, 0, 0);
      return copy;
    }

    /* The picture the ground wears: the map's own, or without its water
       while the water shows (withoutWater). */
    function showPicture() {
      if (!pictures) return;
      setPicture(pictures.dry && $('water-on').checked ? pictures.dry : pictures.plain);
    }

    function setPicture(source) {
      picture = source;
      const next = new T.CanvasTexture(source);
      next.colorSpace = T.SRGBColorSpace;
      next.flipY = false;
      next.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
      next.wrapS = T.ClampToEdgeWrapping; next.wrapT = T.ClampToEdgeWrapping;
      next.generateMipmaps = true;
      next.minFilter = T.LinearMipmapLinearFilter;
      texture?.dispose();
      texture = next;
      if (terrainMaterial) { terrainMaterial.map = texture; terrainMaterial.needsUpdate = true; }
    }

    function installModels(list) {
      disposeObject(models);
      models = new T.Group();
      models.name = 'flythrough-models';
      for (const part of list || []) {
        const geometry = new T.BufferGeometry();
        geometry.setAttribute('position', new T.BufferAttribute(part.positions, 3));
        geometry.setIndex(new T.BufferAttribute(part.index, 1));
        geometry.computeBoundingSphere();
        if (part.water) wholeWater(geometry);
        const material = part.water ? waterMaterial : new T.MeshStandardMaterial({
          color: new T.Color(part.colour[0], part.colour[1], part.colour[2]), roughness: 0.85, metalness: 0,
          flatShading: true, side: T.DoubleSide,
        });
        const mesh = new T.Mesh(geometry, material);
        mesh.name = part.name;
        if (part.water) mesh.renderOrder = 2;
        models.add(mesh);
      }
      models.scale.y = exaggeration();
      scene.add(models);
    }

    /* The sun, sky, light and haze for the hour and the season. */
    function lighting() {
      if (!renderer || !ground) return;
      if (ring) { ringLighting(); return; }
      if (torus) { torusLighting(); return; }
      waterMaterial.uniforms.uRingLampOn.value = 0;
      ambient.groundColor.set(0x5a5348);
      skyMaterial.uniforms.uUp.value.set(0, 1, 0);
      const direction = core.sunDirection({ latitude: ground.header.latitude ?? 45,
        tilt: ground.header.axial_tilt_deg ?? 23.5, season: season(), hour: hour() });
      const look = core.skyFor(direction.elevation);
      const vector = new T.Vector3(direction.x, direction.y, direction.z).normalize();
      // Below the horizon the land is lit faintly from above, as by the sky.
      const light = direction.y > 0.02 ? vector : new T.Vector3(direction.x * 0.3, 1, direction.z * 0.3).normalize();
      sun.position.copy(light).multiplyScalar(extent);
      sun.target.position.set(0, 0, 0);
      sun.color.setRGB(...look.sun);
      sun.intensity = Math.max(0.12, look.sunIntensity);
      ambient.intensity = 0.35 + 1.1 * look.ambient;
      ambient.color.setRGB(...look.zenith.map(value => Math.min(1, value * 1.2 + 0.25)));
      skyMaterial.uniforms.uZenith.value.setRGB(...look.zenith);
      skyMaterial.uniforms.uHorizon.value.setRGB(...look.horizon);
      skyMaterial.uniforms.uSun.value.copy(vector);
      skyMaterial.uniforms.uSunColour.value.setRGB(...look.sun);
      const uniforms = waterMaterial.uniforms;
      uniforms.uSun.value.copy(vector);
      uniforms.uSunColour.value.setRGB(...look.sun.map(value => value * Math.min(1, look.sunIntensity)));
      uniforms.uSky.value.setRGB(...look.zenith);
      uniforms.uHorizon.value.setRGB(...look.horizon);
      uniforms.uFog.value.setRGB(...look.horizon);
      scene.fog.color.setRGB(...look.horizon);
      $('hour-value').value = `${String(Math.floor(hour()) % 24).padStart(2, '0')}:${String(Math.round((hour() % 1) * 60)).padStart(2, '0')}`;
    }

    /* A ring's light at the hour of its cycle (world/ringworld.py): a
       central lamp or local lamps light the floor from overhead everywhere,
       and the night is where the screens' bands fall; an orbiting ring
       faces its distant star for half of each turn. The sky at the camera
       is the day's or the night's as its own spot of floor is lit. */
    function ringLighting() {
      const now = hour();
      const clock = now / ring.cycleHours;
      const here = rings.lightAt(ring, cam.x, now, 0.02);
      const look = core.skyFor(-0.3 + 1.35 * here);
      const up = rings.frameAt(ring, cam.x).up;
      let toward;
      if (ring.light === 'orbital') {
        const star = rings.starDirection(ring, now);
        sun.position.set(star[0] * ring.radius * 3, ring.radius + star[1] * ring.radius * 3, star[2] * ring.radius * 3);
        sun.target.position.set(0, ring.radius, 0);
        sun.intensity = 3.2;
        ringUniforms.uRingLamp.value.setRGB(0, 0, 0);
        ringUniforms.uRingNight.value.splice(0, 4, clock, ring.direction, 0.5, 1);
        toward = new T.Vector3(...star);
      } else {
        sun.intensity = 0;
        ringUniforms.uRingLamp.value.setRGB(3.1, 2.95, 2.7);
        ringUniforms.uRingNight.value.splice(0, 4, clock, ring.direction * ring.screens, ring.daylight, 1);
        toward = new T.Vector3(-camera.position.x, ring.radius - camera.position.y, -camera.position.z).normalize();
      }
      const bands = rings.nightBands(ring, now);
      screens.forEach((mesh, index) => { mesh.rotation.z = bands[index]?.centre ?? 0; });
      ambient.intensity = 0.35 + 1.1 * look.ambient;
      ambient.color.setRGB(...look.zenith.map(value => Math.min(1, value * 1.2 + 0.25)));
      ambient.groundColor.copy(ambient.color);
      skyMaterial.uniforms.uZenith.value.setRGB(...look.zenith);
      skyMaterial.uniforms.uHorizon.value.setRGB(...look.horizon);
      skyMaterial.uniforms.uSun.value.copy(toward);
      skyMaterial.uniforms.uSunColour.value.setRGB(...look.sun.map(value => value * (ring.light === 'central' ? 0.35 : 1)));
      skyMaterial.uniforms.uUp.value.set(...up);
      const uniforms = waterMaterial.uniforms;
      uniforms.uSun.value.copy(toward);
      uniforms.uRingLampOn.value = ring.light === 'orbital' ? 0 : 1;
      uniforms.uSunColour.value.setRGB(...look.sun.map(value => value * (ring.light === 'orbital' ? here : 1)));
      uniforms.uSky.value.setRGB(...look.zenith);
      uniforms.uHorizon.value.setRGB(...look.horizon);
      uniforms.uFog.value.setRGB(...look.horizon);
      scene.fog.color.setRGB(...look.horizon);
      const minutes = Math.round(now * 60);
      $('hour-value').value = `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, '0')}`;
    }

    /* A doughnut's sun at the hour of its day (web/flythrough-torus.js
       sunDirection): one sun for the whole doughnut, so the day side and
       the night side lie where they do, the far side of the ring across
       the hole lit or dark by its own light. The ground is lit by it
       everywhere (its night side faces away, and torusShader takes away
       the sky's light there and the sun's where the ring hides it); the
       sky and the haze are the camera's own spot's: its sun's height over
       its horizon, and night while the ring hides the sun. */
    function torusLighting() {
      const now = hour();
      const direction = tori.sunDirection(torus, now, season());
      const up = tori.frameAt(torus, cam.x, cam.z).up;
      const eye = tori.bend(torus, cam.x, Math.max(0, cam.y), cam.z);
      const facing = direction[0] * up[0] + direction[1] * up[1] + direction[2] * up[2];
      const hidden = facing > 0 && tori.sunBlocked(torus, eye, direction);
      const elevation = hidden ? -0.25 : Math.asin(Math.max(-1, Math.min(1, facing)));
      const look = core.skyFor(elevation);
      const vector = new T.Vector3(...direction);
      // A directional light shines from its position toward its target.
      sun.position.copy(vector).multiplyScalar(torus.major * 4);
      sun.target.position.set(0, 0, 0);
      sun.color.setRGB(...core.skyFor(0.5).sun);
      sun.intensity = 3;
      ringUniforms.uTorusSun.value.copy(vector);
      // The sky's light comes from the camera's own up.
      ambient.position.set(...up);
      ambient.intensity = 0.35 + 1.1 * look.ambient;
      ambient.color.setRGB(...look.zenith.map(value => Math.min(1, value * 1.2 + 0.25)));
      ambient.groundColor.set(0x5a5348);
      skyMaterial.uniforms.uZenith.value.setRGB(...look.zenith);
      skyMaterial.uniforms.uHorizon.value.setRGB(...look.horizon);
      skyMaterial.uniforms.uSun.value.copy(vector);
      skyMaterial.uniforms.uSunColour.value.setRGB(...look.sun.map(value => value * (hidden ? 0 : 1)));
      skyMaterial.uniforms.uUp.value.set(...up);
      const uniforms = waterMaterial.uniforms;
      uniforms.uRingLampOn.value = 0;
      uniforms.uSun.value.copy(vector);
      uniforms.uSunColour.value.setRGB(...core.skyFor(0.5).sun);
      uniforms.uSky.value.setRGB(...look.zenith);
      uniforms.uHorizon.value.setRGB(...look.horizon);
      uniforms.uFog.value.setRGB(...look.horizon);
      const angles = tori.anglesOf(torus, cam.x, cam.z);
      ringUniforms.uTorusEye.value.set(angles.u, angles.v);
      scene.fog.color.setRGB(...look.horizon);
      const minutes = Math.round(now * 60);
      $('hour-value').value = `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, '0')}`;
    }

    // -- the camera ---------------------------------------------------------

    function forward(yaw, pitch) {
      return [Math.sin(yaw) * Math.cos(pitch), Math.sin(pitch), -Math.cos(yaw) * Math.cos(pitch)];
    }

    function clearance() {
      return cam.y - core.surfaceAt(ground, cam.x, cam.z, exaggeration());
    }

    function keepAboveGround() {
      if (ring) {
        // Round and round the ring; out past the walls to see it whole,
        // but never across the axis.
        cam.x = rings.wrapX(ring, cam.x);
        const beyond = ring.width / 2 + ring.radius * 3;
        cam.z = Math.max(-beyond, Math.min(beyond, cam.z));
        const ground0 = core.surfaceAt(ground, cam.x, cam.z, exaggeration());
        if (mode() === 'arch') cam.y = ground0 + ringLimits.eye;
        // The ceiling wins: past the belt, or by rims reaching the axis,
        // the ground there may stand higher.
        cam.y = Math.min(Math.max(cam.y, ground0 + 3), ringLimits.ceiling);
        cam.pitch = Math.max(-1.55, Math.min(1.55, cam.pitch));
        return;
      }
      if (torus) {
        // Round and round both ways; up as far as sees the whole doughnut.
        cam.x = tori.wrapX(torus, cam.x);
        cam.z = tori.wrapZ(torus, cam.z);
        const ground0 = core.surfaceAt(ground, cam.x, cam.z, exaggeration());
        cam.y = Math.min(Math.max(cam.y, ground0 + 3), torusLimits.ceiling);
        cam.pitch = Math.max(-1.55, Math.min(1.55, cam.pitch));
        return;
      }
      const floor = core.surfaceAt(ground, cam.x, cam.z, exaggeration()) + 3;
      if (cam.y < floor) cam.y = floor;
      const bound = extent * 1.5;
      cam.x = Math.max(-bound, Math.min(bound, cam.x));
      cam.z = Math.max(-bound, Math.min(bound, cam.z));
      cam.y = Math.min(cam.y, extent * 3);
      cam.pitch = Math.max(-1.55, Math.min(1.55, cam.pitch));
    }

    /* The point the camera looks at, on the ground (or as far as the map). */
    function lookPoint() {
      const [fx, fy, fz] = forward(cam.yaw, cam.pitch);
      if (ring) {
        // Along the straight sight line in the ring's scene, each step
        // read back onto the floor it passes over.
        const from = rings.bend(ring, cam.x, cam.y, cam.z);
        const way = rings.turn(ring, cam.x, fx, fy, fz);
        let travelled = 0;
        const stride = Math.max(5, clearance() * 0.05);
        while (travelled < ring.radius * 2.2) {
          travelled += stride + travelled * 0.02;
          const at = rings.unbend(ring, from[0] + way[0] * travelled, from[1] + way[1] * travelled, from[2] + way[2] * travelled);
          if (at.y <= core.surfaceAt(ground, at.x, at.z, exaggeration())) return { x: at.x, y: at.y, z: at.z, distance: travelled };
        }
        return { x: cam.x + fx * ring.width * 0.2, y: cam.y, z: cam.z + fz * ring.width * 0.2, distance: ring.width * 0.2 };
      }
      if (torus) {
        // Along the straight sight line in the doughnut's scene, each step
        // read back onto the ground it passes over (across the hole too).
        const from = tori.bend(torus, cam.x, cam.y, cam.z);
        const way = tori.turn(torus, cam.x, cam.z, fx, fy, fz);
        let travelled = 0;
        const stride = Math.max(5, clearance() * 0.05);
        while (travelled < (torus.major + torus.minor) * 2.5 + cam.y) {
          travelled += stride + travelled * 0.02;
          const at = tori.unbend(torus, from[0] + way[0] * travelled, from[1] + way[1] * travelled, from[2] + way[2] * travelled);
          if (at.y <= core.surfaceAt(ground, at.x, at.z, exaggeration())) return { x: at.x, y: at.y, z: at.z, distance: travelled };
        }
        const far = torus.width * 0.2;
        return { x: cam.x + fx * far, y: cam.y, z: cam.z + fz * far, distance: far };
      }
      let travelled = 0;
      const stride = Math.max(5, clearance() * 0.05);
      while (travelled < extent * 2) {
        travelled += stride + travelled * 0.02;
        const x = cam.x + fx * travelled, y = cam.y + fy * travelled, z = cam.z + fz * travelled;
        if (y <= core.surfaceAt(ground, x, z, exaggeration())) return { x, y, z, distance: travelled };
      }
      return { x: cam.x + fx * extent * 0.5, y: cam.y + fy * extent * 0.5, z: cam.z + fz * extent * 0.5, distance: extent * 0.5 };
    }

    function startOrbit() {
      const point = lookPoint();
      Object.assign(orbit, { x: point.x, y: point.y, z: point.z, distance: Math.max(20, point.distance) });
    }

    function placeFromOrbit() {
      const [fx, fy, fz] = forward(cam.yaw, cam.pitch);
      cam.x = orbit.x - fx * orbit.distance; cam.y = orbit.y - fy * orbit.distance; cam.z = orbit.z - fz * orbit.distance;
    }

    function applyCamera() {
      const [fx, fy, fz] = forward(cam.yaw, cam.pitch);
      const height = Math.max(1, clearance());
      camera.fov = Number($('fov').value) || 55;
      if (ring) {
        // The camera keeps its flat pose; the ring's scene turns it with
        // the floor under it, up toward the axis.
        const at = rings.bend(ring, cam.x, cam.y, cam.z);
        const way = rings.turn(ring, cam.x, fx, fy, fz);
        const up = rings.frameAt(ring, cam.x).up;
        camera.position.set(at[0], at[1], at[2]);
        camera.up.set(up[0], up[1], up[2]);
        camera.lookAt(at[0] + way[0], at[1] + way[1], at[2] + way[2]);
        camera.far = ring.radius * 8;
      } else if (torus) {
        // The same on a doughnut, up away from the tube's centre.
        const at = tori.bend(torus, cam.x, cam.y, cam.z);
        const way = tori.turn(torus, cam.x, cam.z, fx, fy, fz);
        const up = tori.frameAt(torus, cam.x, cam.z).up;
        camera.position.set(at[0], at[1], at[2]);
        camera.up.set(up[0], up[1], up[2]);
        camera.lookAt(at[0] + way[0], at[1] + way[1], at[2] + way[2]);
        camera.far = torusLimits.far;
      } else {
        camera.position.set(cam.x, cam.y, cam.z);
        camera.up.set(0, 1, 0);
        camera.lookAt(cam.x + fx, cam.y + fy, cam.z + fz);
        camera.far = Math.max(extent * 8, cam.y * 20);
      }
      camera.near = Math.max(0.5, Math.min(height * 0.25, 50));
      camera.updateProjectionMatrix();
      camera.updateMatrixWorld();
      sky.position.copy(camera.position);
      sky.scale.setScalar(camera.far * 0.5);
      // Haze: thin from overhead, deeper toward a low horizon; on a ring
      // thin enough that the Arch shows through it.
      // On a doughnut thin enough that the far side of the ring shows across the hole.
      const near = ring ? ring.radius * 0.25 : torus ? torus.major * 0.4 : Math.max(height * 2, extent * 0.08);
      const far = ring ? ring.radius * 9 : torus ? torus.major * 14 : Math.max(extent * 1.4, height * 30);
      scene.fog.near = near; scene.fog.far = far;
      waterMaterial.uniforms.uFogNear.value = near;
      waterMaterial.uniforms.uFogFar.value = far;
    }

    function overview() {
      const h = ground.header;
      if (ring) {
        // From beside the ring, out past its south wall, the whole ring
        // standing as a hoop.
        Object.assign(cam, { x: 0, y: ringLimits.ceiling, z: ring.width / 2 + ring.radius * 2.3, yaw: 0, pitch: 0 });
        $('mode').value = 'free';
        keepAboveGround();
        return;
      }
      if (torus) {
        // Far over a pole of the tube, the whole doughnut in view.
        Object.assign(cam, tori.overviewPose(torus));
        $('mode').value = 'free';
        keepAboveGround();
        return;
      }
      const top = Math.max(0, h.max_m) * exaggeration();
      Object.assign(cam, { x: 0, y: top + extent * 0.38, z: extent * 0.72, yaw: 0, pitch: -0.5 });
      keepAboveGround();
      if ($('mode').value === 'orbit') startOrbit();
    }

    function pad() {
      const list = win.navigator?.getGamepads?.() || [];
      for (const gamepad of list) if (gamepad?.connected) return gamepad;
      return null;
    }

    /* One frame's flying from the keys held and a gamepad's sticks. */
    function steer(dt) {
      const gamepad = pad();
      const dead = value => (Math.abs(value) < 0.15 ? 0 : value);
      let ahead = 0, side = 0, rise = 0, turn = 0, tilt = 0;
      if (keys.has('KeyW') || keys.has('ArrowUp')) ahead += 1;
      if (keys.has('KeyS') || keys.has('ArrowDown')) ahead -= 1;
      if (keys.has('KeyD') || keys.has('ArrowRight')) side += 1;
      if (keys.has('KeyA') || keys.has('ArrowLeft')) side -= 1;
      if (keys.has('KeyE') || keys.has('PageUp')) rise += 1;
      if (keys.has('KeyQ') || keys.has('PageDown')) rise -= 1;
      if (gamepad) {
        side += dead(gamepad.axes[0] || 0); ahead -= dead(gamepad.axes[1] || 0);
        turn += dead(gamepad.axes[2] || 0); tilt -= dead(gamepad.axes[3] || 0);
        rise += (gamepad.buttons[7]?.value || 0) - (gamepad.buttons[6]?.value || 0);
      }
      if (!ahead && !side && !rise && !turn && !tilt) return false;
      const fast = keys.has('ShiftLeft') || keys.has('ShiftRight') || gamepad?.buttons[0]?.pressed ? 4 : 1;
      cam.yaw += turn * dt * 1.6;
      cam.pitch += tilt * dt * 1.2;
      if ($('mode').value === 'orbit') {
        cam.yaw += side * dt * 0.9;
        cam.pitch -= rise * dt * 0.6;
        orbit.distance = Math.max(10, orbit.distance * Math.exp(-ahead * dt * 1.2));
        cam.pitch = Math.max(-1.5, Math.min(-0.02, cam.pitch));
        placeFromOrbit();
      } else {
        const speed = core.flySpeed(clearance(), extent) * speedFactor * fast;
        const sin = Math.sin(cam.yaw), cos = Math.cos(cam.yaw);
        // On a doughnut a column of the sheet is wider or narrower than it
        // is drawn (web/flythrough-torus.js stretch): the camera keeps its
        // true heading and speed.
        const wide = torus ? tori.stretch(torus, cam.z) : 1;
        cam.x += (sin * ahead + cos * side) * speed * dt / wide;
        cam.z += (-cos * ahead + sin * side) * speed * dt;
        cam.y += rise * speed * dt;
      }
      keepAboveGround();
      return true;
    }

    // -- the pins -----------------------------------------------------------

    function installPins(list) {
      const host = $('pins');
      host.innerHTML = '';
      pins = (list || []).slice(0, MAX_PINS).map((row, index) => {
        const x = (row.fx - 0.5) * ground.header.extent_m[0];
        const z = (row.fy - 0.5) * ground.header.extent_m[1];
        const node = doc.createElement('button');
        node.type = 'button';
        node.className = 'flythrough-pin';
        node.dataset.flyPin = row.id;
        node.title = t('Open the place card for {name}.', {name: row.name});
        node.dataset.kind = row.kind || '';
        node.innerHTML = `<span class="flythrough-pin-mark" aria-hidden="true"></span><span class="flythrough-pin-name">${escapeHtml(row.name)}</span>`;
        host.appendChild(node);
        // The first dozen (the capitals and cities, the largest features)
      // show from anywhere over the map; the rest as the camera nears.
      const reach = (index < 12 ? 3 : PIN_REACH[row.kind] ?? (row.rank <= 1 ? 1.1 : 0.6)) * (ring ? ring.width : torus ? torus.width : extent);
        return { ...row, x, z, node, reach, hidden: false };
      });
    }

    const projected = { x: 0, y: 0, z: 0 };
    function placePins() {
      const on = $('pins-on').checked && !exporting;
      $('pins').hidden = !on;
      if (!on || !pins.length) return;
      const width = stage.clientWidth, height = stage.clientHeight;
      const check = frameIndex % 15 === 0;
      const eye = [cam.x, cam.y, cam.z];
      const point = new T.Vector3();
      for (const pin of pins) {
        const lift = ring ? Math.max(4, ring.width * 0.002) : torus ? Math.max(4, torus.width * 0.002) : Math.max(4, extent * 0.002);
        const y = core.surfaceAt(ground, pin.x, pin.z, exaggeration()) + lift;
        if (ring) point.set(...rings.bend(ring, pin.x, y, pin.z));
        else if (torus) point.set(...tori.bend(torus, pin.x, y, pin.z));
        else point.set(pin.x, y, pin.z);
        const distance = point.distanceTo(camera.position);
        let opacity = core.pinOpacity(distance, pin.reach);
        // On a ring the floor is checked for hills between only nearby,
        // where it is still flat; farther pins stand up the Arch.
        // On a doughnut likewise, the short way round both seams; a pin
        // over the far side of the tube or across the hole is behind the
        // doughnut itself when the line to it passes through it.
        let near = !ring || Math.abs(rings.deltaX(ring, cam.x, pin.x)) < ring.width * 0.5;
        let target = [ring ? cam.x + rings.deltaX(ring, cam.x, pin.x) : pin.x, y, pin.z];
        if (torus) {
          const dx = tori.deltaX(torus, cam.x, pin.x), dz = tori.deltaZ(torus, cam.z, pin.z);
          near = Math.hypot(dx, dz) < torus.width * 0.15;
          target = [cam.x + dx, y, cam.z + dz];
        }
        if (opacity > 0 && check) {
          pin.hidden = near ? core.hidden(ground, eye, target, exaggeration())
            : Boolean(torus) && behindTorus(camera.position, point);
        }
        point.project(camera);
        Object.assign(projected, point);
        if (projected.z > 1 || projected.z < -1 || pin.hidden) opacity = 0;
        if (opacity <= 0.02) {
          if (!pin.node.hidden) pin.node.hidden = true;
          continue;
        }
        pin.node.hidden = false;
        // A name is never cut at the view's edge: past the right edge it
        // reads to the left of its mark, and one that still does not fit
        // (its mark itself past an edge) waits, hidden, until the view
        // turns to it.
        if (!pin.width) [pin.width, pin.height] = [pin.node.offsetWidth, pin.node.offsetHeight];
        const left = (projected.x + 1) / 2 * width, top = (1 - projected.y) / 2 * height;
        const flipped = left + pin.width > width;
        const x = flipped ? left - pin.width : left;
        if (x < 0 || x + pin.width > width || top < 0 || top + pin.height > height) {
          pin.node.hidden = true;
          continue;
        }
        pin.node.classList.toggle('flythrough-pin-flipped', flipped);
        pin.node.style.opacity = opacity.toFixed(2);
        pin.node.style.transform = `translate(${x.toFixed(1)}px, ${top.toFixed(1)}px)`;
      }
    }

    /* Whether the doughnut stands between two scene points (sea level). */
    function behindTorus(from, to) {
      const length = from.distanceTo(to);
      for (let k = 1; k < 24; k++) {
        const t = k / 24;
        const x = from.x + (to.x - from.x) * t, y = from.y + (to.y - from.y) * t, z = from.z + (to.z - from.z) * t;
        if (tori.distance(torus, x, y, z) < -length * 1e-3) return true;
      }
      return false;
    }

    async function showCard(id) {
      const pin = pins.find(row => String(row.id) === String(id));
      const card = $('card');
      const html = subject.card ? await subject.card(id).catch(() => null) : null;
      if (disposed) return;
      if (!html) {
        // No card for it (a city's district): fly to look at it instead.
        if (pin) {
          const y = core.surfaceAt(ground, pin.x, pin.z, exaggeration());
          Object.assign(orbit, { x: pin.x, y, z: pin.z, distance: Math.max(150, extent * 0.08) });
          cam.pitch = -0.6;
          placeFromOrbit(); keepAboveGround();
        }
        return;
      }
      card.innerHTML = `<button type="button" class="flythrough-card-close" data-panel-close data-fly="card-close"
        aria-label="${escapeHtml(t('Close the place card'))}">×</button>${html}`;
      // Only the card's own names stay live: they open their cards here.
      for (const control of card.querySelectorAll('button, a')) {
        if (control.dataset.fly === 'card-close' || control.dataset.continentFeature) continue;
        control.remove();
      }
      card.hidden = false;
    }

    // -- kept views and the flight -----------------------------------------

    function syncViews() {
      const list = $('views');
      list.innerHTML = views.map((view, index) => `<li>
          <span>${escapeHtml(t('View {number}', { number: index + 1 }))}</span>
          <button type="button" class="btn btn-ghost btn-sm" data-tip="Return the camera to this point on the flight path." data-fly-go="${index}">${escapeHtml(t('Go'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-tip="Remove this point from the flight path." data-fly-remove="${index}"
                  aria-label="${escapeHtml(t('Remove view {number}', { number: index + 1 }))}">×</button>
        </li>`).join('');
      const busy = Boolean(exporting);
      $('play').disabled = views.length < 2 || busy;
      $('export').disabled = views.length < 2 || busy || !ground;
      $('keep').disabled = views.length >= MAX_VIEWS || busy || !ground;
      $('clear').disabled = !views.length || busy;
      $('play').textContent = flight ? t('Stop flight') : t('Play flight');
      $('play').setAttribute('aria-pressed', String(Boolean(flight)));
      $('views-note').textContent = views.length >= 2
        ? t('{count} views kept: the flight passes through them in order.', { count: views.length })
        : views.length === 1 ? t('1 view kept: keep one more to fly between them.')
          : t('Keep two views or more to make a flight.');
    }

    function seconds() {
      const value = Math.round(Number($('seconds').value) || 8);
      return Math.max(SECONDS[0], Math.min(SECONDS[1], value));
    }

    function path() {
      return core.cameraPath(views.map(view => ({ ...view })), seconds());
    }

    /* A pose on the path; where the curve between two views would dip
       into a hill, the camera passes over it instead. */
    function setPose(at) {
      Object.assign(cam, { x: at.x, y: at.y, z: at.z, yaw: at.yaw, pitch: at.pitch });
      keepAboveGround();
    }

    function playFlight() {
      if (flight) { flight = null; syncViews(); return; }
      if (views.length < 2) return;
      flight = { route: path(), start: null };
      syncViews();
    }

    // -- where the camera is on the map -------------------------------------

    /* The camera's spot on the map, as shares of its frame (0 the west and
       north edges): where the 2D map is centred on leaving. */
    function where() {
      if (!ground) return null;
      const h = ground.header;
      const x = ring ? rings.wrapX(ring, cam.x) : torus ? tori.wrapX(torus, cam.x) : cam.x;
      const z = torus ? tori.wrapZ(torus, cam.z) : cam.z;
      return { fx: Math.max(0, Math.min(1, x / h.extent_m[0] + 0.5)), fy: Math.max(0, Math.min(1, z / h.extent_m[1] + 0.5)) };
    }

    /* Open over a spot of the map (`start` {fx, fy, mode}): low over it
       looking along the ring (or north), or, for the Arch, standing on it.
       On a ring the hour is the spot's noon. */
    function startAt(start) {
      const h = ground.header;
      const share = value => (Number.isFinite(Number(value)) ? Math.max(0, Math.min(1, Number(value))) : 0.5);
      const fx = share(start.fx), fy = share(start.fy);
      cam.x = (fx - 0.5) * h.extent_m[0];
      cam.z = (fy - 0.5) * h.extent_m[1];
      const ground0 = core.surfaceAt(ground, cam.x, cam.z, exaggeration());
      if (ring) {
        const noon = ((0.5 - rings.clockOffset(ring, cam.x)) % 1 + 1) % 1 * ring.cycleHours;
        $('hour').value = String(noon);
      }
      if (torus) $('hour').value = String(tori.noonAt(torus, cam.x));
      if (ring && start.mode === 'arch') {
        $('mode').value = 'arch';
        enterArch();
        return;
      }
      const span = Math.min(h.extent_m[0], h.extent_m[1]);
      const above = ring ? ringLimits.start : torus ? torusLimits.start : span * 0.04;
      Object.assign(cam, { y: ground0 + above, yaw: ring ? Math.PI / 2 : 0, pitch: -0.22 });
      keepAboveGround();
    }

    /* The Arch: standing on the floor here, facing the farther rim and
       looking up, wide, so the ring rises from both horizons overhead. */
    function enterArch() {
      if (!ring) return;
      const pose = rings.archPose(ring, ground, cam.x, cam.z, exaggeration(), ringLimits.eye);
      Object.assign(cam, { x: pose.x, z: pose.z, yaw: pose.yaw, pitch: pose.pitch });
      $('fov').value = '100';
      $('fov-value').value = '100°';
      // The places' pins would cover the sky; they come back with a click.
      $('pins-on').checked = false;
      keepAboveGround();
    }

    /* The view as it stands, drawn at the Video size and saved as a PNG
       (the Arch makes a cover). */
    async function savePicture() {
      if (!renderer || !ground || exporting) return null;
      const size = SIZES.find(row => row.value === $('size').value) || SIZES[1];
      const limit = Math.min(renderer.capabilities.maxTextureSize || 4096,
        ...(renderer.getContext().getParameter(renderer.getContext().MAX_VIEWPORT_DIMS) || [4096]));
      if (Math.max(size.width, size.height) > limit) {
        exportStatus(t('This graphics device cannot draw frames this large. Choose a smaller size.'));
        return null;
      }
      exporting = { still: true };
      exportStatus(t('Drawing the picture…'));
      try {
        renderer.setPixelRatio(1);
        renderer.setSize(size.width, size.height, false);
        camera.aspect = size.width / size.height;
        rimViewport();
        applyCamera();
        lighting();
        updateDetail(true);
        render();
        const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
        if (!blob) throw new Error(t('The 3D view could not draw this picture.'));
        const stem = String(subject.title || subject.kind).toLowerCase().normalize('NFC')
          .replace(/[^\p{L}\p{N}\p{M}]+/gu, '-').replace(/^-+|-+$/g, '') || subject.kind;
        const name = `${stem}-${mode() === 'arch' ? 'arch' : 'view'}.png`;
        win.AtlasHelpers?.saveBlob?.(blob, name);
        exportStatus(t('Saved {name}', { name }));
        return blob;
      } catch (error) {
        exportStatus(error.message);
        return null;
      } finally {
        exporting = null;
        applyPixelRatio();
        resize();
      }
    }

    // -- the loop -----------------------------------------------------------

    function render() {
      // A river's least width is in the page's pixels (RIVER_PIXELS),
      // however many the drawing buffer has to each.
      riverMaterial.uniforms.uViewSize.value.copy(renderer.getDrawingBufferSize(drawn));
      riverMaterial.uniforms.uMinPixels.value = RIVER_PIXELS * renderer.getPixelRatio();
      renderer.render(scene, camera);
    }

    function loop(now) {
      raf = win.requestAnimationFrame(loop);
      if (!renderer || contextLost || exporting || !ground || dialog.inert) return;
      const dt = last ? Math.min(0.1, (now - last) / 1000) : 0;
      last = now;
      clock += dt;
      frameIndex += 1;
      let moving = Boolean(drag) || Boolean(flight);
      if (flight) {
        if (flight.start === null) flight.start = now;
        const elapsed = (now - flight.start) / 1000;
        setPose(flight.route.at(elapsed));
        if (elapsed >= flight.route.duration) { flight = null; syncViews(); }
      } else if (steer(dt)) moving = true;
      if (moving) idleSince = now;
      // Resting, the view draws a frame in three: the water still moves.
      const resting = now - idleSince > 2500;
      if (resting && frameIndex % 3) return;
      waterMaterial.uniforms.uTime.value = clock;
      applyCamera();
      if (ring) ringLighting();
      else if (torus) torusLighting();
      updateDetail(false);
      placePins();
      try { render(); } catch (error) { message(error.message); return; }
      if (!resting && quality.sample(dt * 1000)) {
        applyPixelRatio(); resize();
        $('quality').textContent = quality.state.scale < 1 || quality.state.bias > 1
          ? t('Drawing lighter to stay smooth ({fps} frames a second).', { fps: Math.round(quality.state.fps) }) : '';
      }
    }

    // -- loading ------------------------------------------------------------

    async function loadPicture() {
      if (!subject.loadPicture || !ground) return;
      pictureController?.abort();
      const controller = pictureController = new AbortController();
      $('loading').hidden = false;
      $('loading').value = 0;
      status(t('Laying the map’s picture on the ground…'));
      try {
        const max = Math.min(Number($('picture')?.value) || 2048, renderer.capabilities.maxTextureSize || 4096);
        const result = await subject.loadPicture({ header: ground.header, view: $('view')?.value || subject.view, season: season(),
          maxSide: max, signal: controller.signal, onProgress: share => { $('loading').value = share; } });
        if (controller !== pictureController || disposed) return;
        pictures = { plain: result, dry: withoutWater(result, $('view')?.value || subject.view) };
        showPicture();
        status('');
      } catch (error) {
        if (error.name !== 'AbortError' && controller === pictureController) status(error.message);
      } finally {
        if (controller === pictureController) $('loading').hidden = true;
      }
    }

    async function load() {
      loadController?.abort();
      const controller = loadController = new AbortController();
      dialog.dataset.ready = 'false';
      status(t('Loading the ground…'));
      $('loading').hidden = false;
      $('loading').removeAttribute('value');
      try {
        if (!renderer) initRenderer();
        const nodes = Number($('detail')?.value) || 1025;
        const loaded = await subject.loadGround({ nodes, signal: controller.signal });
        if (controller !== loadController || disposed) return;
        ground = loaded instanceof ArrayBuffer ? core.decodeGround(loaded) : loaded;
        ring = rings ? rings.ringOf(ground.header) : null;
        ringLimits = ring ? rings.limits(ring, ground.header.max_m) : null;
        torus = !ring && tori ? tori.torusOf(ground.header) : null;
        torusLimits = torus ? tori.limits(torus) : null;
        const first = !picture;
        if (first) setPicture(heightPicture(ground));
        if (first && ring) {
          // A small habitat's relief opens true to scale (its rims reach
          // its axis); a large ring's at twice.
          $('exaggeration').value = String(ringLimits.exaggeration);
          $('exaggeration-value').value = `${exaggeration()}×`;
          // The hour slider runs over the ring's own lighting cycle.
          const slider = $('hour');
          slider.max = String(ring.cycleHours);
          slider.step = String(Math.min(0.25, ring.cycleHours / 96));
        }
        if (first && torus) {
          // The hour slider runs over the doughnut's own day.
          const slider = $('hour');
          slider.max = String(torus.dayHours);
          slider.step = String(Math.min(0.25, torus.dayHours / 96));
        }
        installGround();
        if (first) {
          // The title zoom arrives already on its path: the same spot and
          // heading, held there until the user flies.
          const placed = typeof subject.pose === 'function' ? subject.pose(ground, core, exaggeration()) : null;
          if (placed && Number.isFinite(placed.x)) {
            setPose(placed);
            arrival = { ...cam };
          } else if (subject.start) startAt(subject.start);
          else overview();
        }
        lighting();
        applyCamera();
        updateDetail(true);
        if (subject.models && !models) installModels(await subject.models());
        if (subject.pins && !pins.length) installPins(await subject.pins().catch(() => []));
        status('');
        $('loading').hidden = true;
        if (first && titleReady) {
          await loadPicture();
          if (disposed || controller !== loadController) return;
          render();
        }
        dialog.dataset.ready = 'true';
        if (first) titleReady?.();
        syncViews();
        if (first && !titleReady) loadPicture();
      } catch (error) {
        if (error.name === 'AbortError' || controller !== loadController) return;
        $('loading').hidden = true;
        status('');
        message(error.message || t('The ground could not be loaded.'));
        if (dialog.inert) titleError?.();
      }
    }

    // -- the video ----------------------------------------------------------

    async function json(url, init) {
      const response = await fetcher(url, init);
      let body = {};
      try { body = await response.json(); } catch (_error) { body = {}; }
      return { ok: response.ok, status: response.status, body };
    }

    function post(url, body) {
      return json(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    }

    async function jobStatus(job) {
      const { ok, body } = await json(`/api/generate/status?world_id=${encodeURIComponent(job)}`);
      if (!ok) throw new Error(say(body.i18n?.error, body.error) || t('Export progress is unavailable. Retry from this view.'));
      return body;
    }

    function failed(body) {
      const step = body.current_step ? say(body.i18n?.current_step, body.current_step) : '';
      return new Error(say(body.i18n?.error, body.error) || step || t('Export stopped. Previous exports are kept.'));
    }

    function exportStatus(text) { $('export-status').textContent = text || ''; }
    const wait = ms => new Promise(resolve => win.setTimeout(resolve, ms));

    function exportBusy(value) {
      $('stop').hidden = !value;
      $('export-progress').hidden = !value;
      for (const name of ['size', 'format', 'fps', 'seconds']) $(name).disabled = value;
      syncViews();
    }

    /* One frame of the flight at `time` seconds, drawn whole at the
       video's size, as JPEG. */
    function filmFrame(route, time, width, height) {
      setPose(route.at(time));
      waterMaterial.uniforms.uTime.value = time;
      applyCamera();
      updateDetail(true);
      render();
      return new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.92));
    }

    async function exportVideo() {
      if (exporting || views.length < 2 || !renderer) return null;
      const size = SIZES.find(row => row.value === $('size').value) || SIZES[1];
      const fps = Number($('fps').value) || 30;
      const length = seconds();
      const limit = Math.min(renderer.capabilities.maxTextureSize || 4096,
        ...(renderer.getContext().getParameter(renderer.getContext().MAX_VIEWPORT_DIMS) || [4096]));
      if (Math.max(size.width, size.height) > limit) {
        exportStatus(t('This graphics device cannot draw frames this large. Choose a smaller size.'));
        return null;
      }
      const run = exporting = { stopped: false, job: null };
      flight = null;
      $('download').hidden = true;
      exportBusy(true);
      $('export-progress').value = 0;
      exportStatus(t('Preparing the export…'));
      const saved = { ...cam };
      try {
        const launched = await post('/api/animations', { kind: 'flythrough', world_id: subject.worldId || '',
          format: $('format').value, size: size.value, fps, seconds: length, title: subject.title || '' });
        if (!launched.ok) throw new Error(say(launched.body.i18n?.error, launched.body.error) || t('Animation export could not start.'));
        run.job = launched.body.world_id;
        for (;;) {
          const body = await jobStatus(run.job);
          if (body.status === 'running') break;
          if (['failed', 'cancelled', 'idle', 'completed'].includes(body.status)) throw failed(body);
          if (run.stopped) return null;
          exportStatus(t('Queued; starts when other work finishes.'));
          await wait(STATUS_POLL_MS);
        }
        const route = path();
        const frames = core.frameCount(length, fps);
        renderer.setPixelRatio(1);
        renderer.setSize(size.width, size.height, false);
        camera.aspect = size.width / size.height;
        rimViewport();
        for (let index = 0; index < frames; index += 1) {
          if (run.stopped || contextLost) break;
          const blob = await filmFrame(route, core.frameTime(index, fps), size.width, size.height);
          if (!blob) throw new Error(t('The 3D view could not draw this frame.'));
          const sent = await post('/api/animations/frame', { id: run.job, index, image: await blobBase64(blob) });
          if (!sent.ok) {
            if (sent.status === 410) throw failed(await jobStatus(run.job));
            throw new Error(say(sent.body.i18n?.error, sent.body.error) || t('The frame could not be sent.'));
          }
          $('export-progress').value = (index + 1) / frames * 0.9;
          exportStatus(t('Drawing frame {number} of {total}', { number: index + 1, total: frames }));
        }
        if (contextLost) throw new Error(t('The graphics context was lost during the export. Nothing was saved.'));
        if (run.stopped) return null;
        for (;;) {
          const body = await jobStatus(run.job);
          if (body.status === 'completed') return finished(body.outputs);
          if (['failed', 'cancelled', 'idle'].includes(body.status)) throw failed(body);
          $('export-progress').value = 0.9 + 0.1 * (Number(body.progress) || 0);
          exportStatus(t('Checking the animation…'));
          await wait(STATUS_POLL_MS);
        }
      } catch (error) {
        if (exporting === run) exportStatus(run.stopped ? t('Stopped; nothing was saved.') : error.message);
        if (run.job && !run.stopped) post('/api/generate/cancel', { world_id: run.job }).catch(() => {});
        return null;
      } finally {
        if (exporting === run) {
          exporting = null;
          Object.assign(cam, saved);
          applyPixelRatio();
          resize();
          exportBusy(false);
        }
      }
    }

    function finished(outputs) {
      const url = outputs?.animation || '';
      if (!/^\/api\/animations\/download\?id=animation_[a-f0-9]{32}&file=animation\.(mp4|webm)$/.test(url)) {
        throw new Error(t('The export returned no verified animation download.'));
      }
      const link = $('download');
      const stem = String(subject.title || subject.kind).toLowerCase().normalize('NFC')
        .replace(/[^\p{L}\p{N}\p{M}]+/gu, '-').replace(/^-+|-+$/g, '') || subject.kind;
      const name = `${stem}-flight.${url.endsWith('webm') ? 'webm' : 'mp4'}`;
      // The server names the file (its Content-Disposition outranks this
      // link's download name), so the name goes with the address.
      link.href = `${url}&name=${encodeURIComponent(name)}`;
      link.download = name;
      link.textContent = t('Download {name}', { name });
      link.hidden = false;
      $('export-progress').value = 1;
      exportStatus(t('Ready · {frames} frames', { frames: outputs.frames }));
      return outputs;
    }

    async function stopExport() {
      const run = exporting;
      if (!run) return;
      run.stopped = true;
      exportStatus(t('Stopping…'));
      if (run.job) {
        try { await post('/api/generate/cancel', { world_id: run.job }); } catch (_error) { /* the job stops itself */ }
      }
    }

    // -- the graphics context ----------------------------------------------

    function dropGpu() {
      for (const entry of chunks) {
        for (const meshes of entry.built.values()) { meshes.mesh.geometry.dispose(); dropWater(meshes.water); }
      }
      chunks = [];
      disposeRing();
      seaMap?.dispose(); seaMap = null;
      disposeObject(terrain); disposeObject(sea); disposeObject(models); disposeObject(sky);
      terrain = null; sea = null; models = null; sky = null;
      texture?.dispose(); texture = null;
      terrainMaterial?.dispose(); waterMaterial?.dispose(); seaMaterial?.dispose(); riverMaterial?.dispose(); skyMaterial?.dispose();
      terrainMaterial = null;
      renderer?.dispose(); renderer = null;
    }

    async function onContextLost(event) {
      event.preventDefault();
      contextLost = true;
      reportContext('lost');
      flight = null;
      message(t('The graphics device stopped drawing this view. It draws again when the device recovers; if it does not, close Explore in 3D and open it again.'));
      const settings = await graphicsBridge('graphics_settings');
      if (!disposed && contextLost && settings?.supported && !settings.next && !settings.forced_by) {
        $('safe-graphics').hidden = false;
      }
    }

    function onContextRestored() {
      if (disposed) return;
      contextLost = false;
      reportContext('restored');
      $('safe-graphics').hidden = true;
      message('');
      const keptPicture = picture;
      const keptModels = models ? subject.models : null;
      dropGpu();
      // A fresh canvas: the old one's context is the browser's to keep.
      const replacement = canvas.cloneNode(false);
      canvas.replaceWith(replacement);
      canvas = replacement;
      bindCanvas();
      try {
        initRenderer();
        setPicture(keptPicture || heightPicture(ground));
        installGround(); lighting(); applyCamera(); updateDetail(true);
        if (keptModels) keptModels().then(installModels);
      } catch (error) { message(error.message); }
    }

    // -- input --------------------------------------------------------------

    function bindCanvas() {
      listen(canvas, 'webglcontextlost', onContextLost);
      listen(canvas, 'webglcontextrestored', onContextRestored);
      listen(canvas, 'pointerdown', event => {
        if (!ground || exporting) return;
        canvas.focus();
        flight = null; syncViews();
        canvas.setPointerCapture?.(event.pointerId);
        if ($('mode').value === 'orbit' && !drag) startOrbit();
        drag = { x: event.clientX, y: event.clientY, pan: event.button !== 0 || event.shiftKey };
      });
      listen(canvas, 'pointermove', event => {
        if (!drag) return;
        const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
        drag.x = event.clientX; drag.y = event.clientY;
        if ($('mode').value === 'orbit') {
          if (drag.pan) {
            const step = orbit.distance * 0.0015;
            orbit.x -= (Math.cos(cam.yaw) * dx - Math.sin(cam.yaw) * dy) * step;
            orbit.z -= (Math.sin(cam.yaw) * dx + Math.cos(cam.yaw) * dy) * step;
          } else {
            cam.yaw += dx * 0.005;
            cam.pitch = Math.max(-1.5, Math.min(-0.02, cam.pitch + dy * 0.004));
          }
          placeFromOrbit();
        } else {
          cam.yaw += dx * 0.004;
          cam.pitch -= dy * 0.004;
        }
        keepAboveGround();
      });
      const release = event => {
        drag = null;
        if (canvas.hasPointerCapture?.(event.pointerId)) canvas.releasePointerCapture(event.pointerId);
      };
      listen(canvas, 'pointerup', release);
      listen(canvas, 'pointercancel', release);
      listen(canvas, 'contextmenu', event => event.preventDefault());
      listen(canvas, 'wheel', event => {
        // Scroll out of a view the title zoom opened: back along that path.
        const atEntrance = arrival && ['x', 'y', 'z', 'yaw', 'pitch'].every(key => Math.abs(cam[key] - arrival[key]) < 0.0001);
        if (atEntrance && event.deltaY > 0 && !event.shiftKey && subject.onTitleZoom?.(event)) {
          event.preventDefault();
          return;
        }
        event.preventDefault();
        const factor = Math.exp(Math.max(-150, Math.min(150, event.deltaY)) * 0.003);
        if ($('mode').value === 'orbit') {
          if (!orbit.distance) startOrbit();
          orbit.distance = Math.max(10, Math.min(extent * 3, orbit.distance * factor));
          placeFromOrbit(); keepAboveGround();
        } else if (event.shiftKey) {
          speedFactor = Math.max(0.05, Math.min(20, speedFactor / factor));
          status(t('Speed ×{factor}', { factor: speedFactor.toFixed(2) }));
        } else {
          // Owner 9 Dec: a touchpad's two-finger scroll (and the wheel) moves the
          // camera ahead and back along the view, and sideways; Shift+scroll sets speed.
          const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? 400 : 1;
          const along = -Math.max(-150, Math.min(150, event.deltaY * unit));
          const across = Math.max(-150, Math.min(150, event.deltaX * unit));
          const step = core.flySpeed(clearance(), extent) * speedFactor * 0.004;
          const [fx, fy, fz] = forward(cam.yaw, cam.pitch);
          const wide = torus ? tori.stretch(torus, cam.z) : 1;
          const sin = Math.sin(cam.yaw), cos = Math.cos(cam.yaw);
          cam.x += (fx * along + cos * across) * step / wide;
          cam.y += fy * along * step;
          cam.z += (fz * along + sin * across) * step;
          keepAboveGround();
        }
        idleSince = win.performance.now();
      }, { passive: false });
      listen(canvas, 'keydown', event => {
        if (event.ctrlKey || event.metaKey || event.altKey) return;
        if (event.code === 'Home') { overview(); event.preventDefault(); return; }
        keys.add(event.code);
        if (/^(Key[WASDQE]|Arrow|Page)/.test(event.code)) event.preventDefault();
      });
      listen(canvas, 'keyup', event => keys.delete(event.code));
      listen(canvas, 'blur', () => keys.clear());
    }

    function close() {
      if (disposed) return;
      const left = where();
      disposed = true;
      loadController?.abort(); pictureController?.abort();
      if (exporting) stopExport();
      win.cancelAnimationFrame(raf);
      observer?.disconnect();
      listeners.splice(0).forEach(remove => remove());
      dropGpu();
      if (dialog.open) dialog.close();
      dialog.remove();
      subject.onClose?.(left);
      if (current === api) current = null;
    }

    bindCanvas();
    listen($('close'), 'click', close);
    listen(dialog, 'cancel', event => {
      // Esc puts the place card away first, then the view. A view the
      // title zoom opened goes back along that path instead of closing away.
      event.preventDefault();
      if (!$('card').hidden) { $('card').hidden = true; return; }
      if (subject.onTitleZoom?.(event)) return;
      close();
    });
    listen(dialog, 'click', event => {
      const target = event.target;
      const pin = target.closest?.('[data-fly-pin]');
      if (pin) { showCard(pin.dataset.flyPin); return; }
      if (target.closest?.('[data-fly="card-close"]')) { $('card').hidden = true; return; }
      const feature = target.closest?.('[data-continent-feature]');
      if (feature) { showCard(feature.dataset.continentFeature); return; }
      const go = target.closest?.('[data-fly-go]');
      if (go) {
        flight = null;
        setPose(views[Number(go.dataset.flyGo)]);
        if ($('mode').value === 'orbit') startOrbit();
        syncViews();
        return;
      }
      const remove = target.closest?.('[data-fly-remove]');
      if (remove) { views.splice(Number(remove.dataset.flyRemove), 1); syncViews(); }
    });
    listen($('keep'), 'click', () => {
      if (!ground || views.length >= MAX_VIEWS) return;
      views.push(core.pose(cam.x, cam.y, cam.z, cam.yaw, cam.pitch));
      syncViews();
    });
    listen($('clear'), 'click', () => { views.length = 0; flight = null; syncViews(); });
    listen($('safe-graphics'), 'click', async () => {
      if (!contextLost) return;
      const button = $('safe-graphics');
      button.disabled = true;
      const answer = await graphicsBridge('set_safe_graphics', true);
      button.disabled = false;
      if (disposed || !contextLost) return;
      if (answer?.ok && answer.next) {
        button.hidden = true;
        message(t('Safe graphics is on from the next time CartoVox starts.'));
      } else message(t('Safe graphics could not be saved. You can try again in App settings.'));
    });
    listen($('play'), 'click', playFlight);
    listen($('export'), 'click', exportVideo);
    listen($('stop'), 'click', stopExport);
    listen($('mode'), 'change', () => {
      if (mode() === 'orbit') { startOrbit(); cam.pitch = Math.min(-0.05, cam.pitch); }
      else if (mode() === 'arch') enterArch();
      else if ($('fov').value === '100') { $('fov').value = '55'; $('fov-value').value = '55°'; }
    });
    listen($('fov'), 'input', () => { $('fov-value').value = `${$('fov').value}°`; idleSince = win.performance.now(); });
    listen($('still'), 'click', savePicture);
    listen($('exaggeration'), 'input', () => {
      $('exaggeration-value').value = `${exaggeration()}×`;
      if (!ground) return;
      // The camera keeps its height above the ground as the ground rises.
      const above = clearance();
      rebuildGround();
      cam.y = core.surfaceAt(ground, cam.x, cam.z, exaggeration()) + above;
      keepAboveGround();
    });
    listen($('hour'), 'input', lighting);
    listen($('season'), 'change', () => {
      lighting();
      const chosen = (subject.views || []).find(row => row.value === $('view')?.value);
      if (chosen?.seasonal) loadPicture();
    });
    if ($('view')) listen($('view'), 'change', loadPicture);
    if ($('picture')) listen($('picture'), 'change', loadPicture);
    if ($('detail')) listen($('detail'), 'change', load);
    listen($('pins-on'), 'change', placePins);
    listen($('water-on'), 'change', () => {
      const on = $('water-on').checked;
      if (sea) sea.visible = on && ground.header.min_m < 0;
      showPicture();
      cutUnderSea();
      for (const entry of chunks) {
        if (!entry.water) continue;
        if (on) terrain.add(entry.water); else terrain.remove(entry.water);
      }
    });
    const observer = win.ResizeObserver ? new win.ResizeObserver(resize) : null;
    observer?.observe(stage);

    $('exaggeration-value').value = `${exaggeration()}×`;
    $('fov-value').value = `${$('fov').value}°`;
    if (titleReady) {
      const focused = doc.activeElement;
      dialog.show();
      focused?.focus?.({ preventScroll: true });
    } else dialog.showModal();
    syncViews();
    raf = win.requestAnimationFrame(loop);
    load();
    if (!titleReady) canvas.focus();

    const api = Object.freeze({
      // A non-modal, inert preview leaves input with the title. The same
      // scene becomes modal once the descent reaches its last frame.
      titleSpot(event) {
        if (!ground) return null;
        const box = canvas.getBoundingClientRect();
        const x = (event.clientX - box.left) / box.width * 2 - 1;
        const y = 1 - (event.clientY - box.top) / box.height * 2;
        if (Math.abs(x) > 1 || Math.abs(y) > 1) return null;
        const ray = new T.Raycaster();
        ray.setFromCamera({ x, y }, camera);
        const meshes = chunks.map(entry => entry.mesh).filter(mesh => mesh?.visible);
        const uv = ray.intersectObjects(meshes, false)[0]?.uv;
        if (!uv) return null;
        return subject.mapSpot ? subject.mapSpot(ground.header, uv.x, uv.y) : { fx: uv.x, fy: uv.y };
      },
      titleApproach(amount, rect) {
        if (!arrival || !ground) return;
        const h = Math.min(...ground.header.extent_m);
        const lift = Math.min(h * 0.045, torusLimits?.start ?? Infinity);
        const at = { ...arrival, y: arrival.y + (1 - amount) * lift,
          pitch: arrival.pitch - (1 - amount) * 0.55 };
        if (departure) {
          for (const key of ['x', 'y', 'z', 'yaw', 'pitch']) at[key] += amount * (departure[key] - arrival[key]);
        }
        setPose(at);
        applyCamera();
        render();
        const from = 1 - amount;
        const scale = 1 - from * (1 - Math.min(1, rect.width / stage.clientWidth));
        const x = from * (rect.left + rect.width / 2 - stage.clientWidth / 2);
        const y = from * (rect.top + rect.height / 2 - stage.clientHeight / 2);
        dialog.style.transformOrigin = `${stage.clientWidth / 2}px ${stage.clientHeight / 2}px`;
        dialog.style.transform = `translate(${x}px,${y}px) scale(${scale})`;
        dialog.style.opacity = String(amount);
      },
      enter() {
        dialog.close();
        dialog.classList.remove('title-ground-preview');
        dialog.style.removeProperty('opacity');
        dialog.style.removeProperty('transform');
        dialog.inert = false;
        dialog.showModal();
        canvas.focus();
      },
      preview() {
        if (dialog.inert) return;
        departure = { ...cam };
        dialog.close();
        dialog.classList.add('title-ground-preview');
        dialog.style.opacity = '1';
        dialog.inert = true;
        dialog.show();
      },
      close, dialog, keep: () => $('keep').click(), exportVideo, stopExport,
      state: () => ({ ready: dialog.dataset.ready === 'true', views: views.length, camera: { ...cam },
        chunks: chunks.length, steps: chunks.map(entry => entry.step), pins: pins.length,
        rivers: riverIndex?.lines || 0,
        exporting: Boolean(exporting), contextLost, quality: { ...quality.state },
        ring: Boolean(ring), torus: Boolean(torus), mode: mode(), where: where(),
        rimWalls: Boolean(ringParts?.getObjectByName('flythrough-rim-north')),
        limits: ringLimits ? { ...ringLimits } : torusLimits ? { ...torusLimits } : null,
        drawn: chunks.filter(entry => entry.mesh?.visible !== false && entry.mesh).length }),
      savePicture,
      look: pose => { setPose({ ...cam, ...pose }); keepAboveGround(); },
    });
    return api;
  }

  let current = null;

  /* Explore `subject` in 3D (see createViewer); one view at a time. */
  function open(subject, options = {}) {
    current?.close();
    current = createViewer(subject, options);
    return current;
  }

  return { open, current: () => current, stitchTiles, heightPicture, webglReadout, SIZES, FORMATS, RATES, SECONDS };
}));
