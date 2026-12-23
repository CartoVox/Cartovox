/**
 * 3D planetary globe. Equirectangular maps wrap onto a sphere.
 *
 * The same texture can also be shown as the double-sided disk of Gott,
 * Goldberg and Vanderbei (2021): the northern hemisphere in the left disk,
 * the southern in the right, each drawn azimuthal-equidistant from its pole
 * so the equator is the shared rim. Click a point and it becomes the centre
 * of its disk; the pair can spin about the axis through both centres. The
 * `gott` sheet projection in map-projection.js lays the flat sheets out the
 * same way; here the layout is computed per pixel on the GPU so it can turn.
 *
 * The studio tab starts hidden, so the canvas is 0×0 on first paint. We
 * initialise with a fallback size and resize the moment the tab is shown.
 */
/* The air round the planet: a shell this much wider than the ground. Thin,
   as Earth's is at this scale, but wide enough to show as a rim. */
const ATMOSPHERE_SCALE = 1.075;
/* Where the light comes from when the sun stands with the viewer: upper
   left and in front, the key light the globe has always had, so a lit
   crescent of night shows at the right-hand limb in the Satellite look. */
const VIEWER_SUN = Object.freeze([-4, 2.4, 6]);
/* The camera's nearest and farthest distance from the planet's centre. */
const ZOOM_RANGE = Object.freeze([1.3, 3.8]);
/* How much of a throw's turn the planet keeps each frame as it coasts. */
const FLING_KEEP = 0.93;
// The most frames a second the planet is drawn while it only turns by itself.
const SPIN_FPS = 30;
// How long the planet takes to turn to the open map's place.
const PLACE_TURN_MS = 450;
/* A planet picture's height in pixels: 4K, sharp enough to print at A4. */
const POSTCARD_SIZE = 3840;
/* A spinning globe's sun when its night side shows: off to the left and a
   little behind, so a third of the face is night, and still while the
   ground turns through it. */
const TURNTABLE_SUN = Object.freeze([-1, 0.35, 0.3]);
/* A spinning globe's camera distance: the planet and its air fill about
   four fifths of the frame's height, clear of a title strap. */
const TURNTABLE_DISTANCE = 3.05;

/* Rings (world/planetary_system.py globe_reading): a thin sheet over the
   equator, banded by radius with a gap two thirds of the way out, lit by
   the globe's own sun and dark where the planet's shadow falls on it. A
   ringed planet is seen tipped toward the camera, so the rings open out
   rather than standing edge-on. */
const RING_PITCH = 0.42;
const RING_VERTEX = `
  varying vec3 vWorld;
  varying float vRadius;
  void main() {
    vRadius = length(position.xy);
    vec4 world = modelMatrix * vec4(position, 1.0);
    vWorld = world.xyz;
    gl_Position = projectionMatrix * viewMatrix * world;
  }
`;
const RING_FRAGMENT = `
  uniform vec3 ringColor;
  uniform float opacity;
  uniform float inner;
  uniform float outer;
  uniform float planetRadius;
  uniform vec3 sunDirection;
  uniform vec3 ringNormal;
  varying vec3 vWorld;
  varying float vRadius;
  void main() {
    float t = clamp((vRadius - inner) / max(outer - inner, 1e-4), 0.0, 1.0);
    float bands = 0.72 + 0.17 * sin(t * 31.0) + 0.11 * sin(t * 89.0 + 1.3);
    float gap = smoothstep(0.6, 0.62, t) * (1.0 - smoothstep(0.65, 0.67, t));
    float edge = smoothstep(0.0, 0.03, t) * (1.0 - smoothstep(0.97, 1.0, t));
    float alpha = opacity * clamp(bands, 0.0, 1.0) * (1.0 - 0.85 * gap) * edge;
    vec3 sun = normalize(sunDirection);
    float along = dot(vWorld, sun);
    float aside = length(vWorld - along * sun);
    float shade = (along < 0.0 && aside < planetRadius) ? 0.22 : 1.0;
    float light = 0.6 + 0.4 * abs(dot(normalize(ringNormal), sun));
    gl_FragColor = vec4(ringColor * light * shade, alpha);
  }
`;

/* The surface: the map's own colours, lit one of two ways.
   An analytic map (biomes, rain, realms) keeps the soft studio light it
   always had -- every part of it must stay readable -- with a faint haze at
   the limb. The Satellite look is lit as a photograph from orbit is: one
   sun with a soft terminator and a dark night side, the air scattering blue
   toward the limb, sun glint on open water (water is told from the map's
   own colour: blue well above red), and the night picture's darkness and
   town lights laid over the side turned from the sun.
   A printed map (the cartographic styles, the paper looks) is shown as a
   printed globe is: its colours on paper with a grain, a graticule in the
   map's ink every 15 degrees, and a varnish catching the studio light. */
const SURFACE_VERTEX = `
  varying vec2 vUv;
  varying vec3 vNormal;
  varying vec3 vWorld;
  varying vec3 vObject;
  void main() {
    vUv = uv;
    vObject = position;
    vNormal = normalize(mat3(modelMatrix) * normal);
    vec4 world = modelMatrix * vec4(position, 1.0);
    vWorld = world.xyz;
    gl_Position = projectionMatrix * viewMatrix * world;
  }
`;
const SURFACE_FRAGMENT = `
  precision highp float;
  uniform sampler2D map;
  uniform float hasMap;
  uniform vec3 baseColor;
  uniform vec3 sunDirection;
  uniform float realism;
  uniform float glint;
  uniform float sunPoint;
  uniform sampler2D night;
  uniform float hasNight;
  uniform sampler2D snow;
  uniform float hasSnow;
  uniform float printed;
  uniform float cityLights;
  varying vec2 vUv;
  varying vec3 vNormal;
  varying vec3 vWorld;
  varying vec3 vObject;
  float hash3(vec3 p) {
    p = fract(p * 0.3183099 + 0.1);
    p *= 17.0;
    return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
  }
  float noise3(vec3 x) {
    vec3 i = floor(x);
    vec3 f = fract(x);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(mix(hash3(i), hash3(i + vec3(1.0, 0.0, 0.0)), f.x),
                   mix(hash3(i + vec3(0.0, 1.0, 0.0)), hash3(i + vec3(1.0, 1.0, 0.0)), f.x), f.y),
               mix(mix(hash3(i + vec3(0.0, 0.0, 1.0)), hash3(i + vec3(1.0, 0.0, 1.0)), f.x),
                   mix(hash3(i + vec3(0.0, 1.0, 1.0)), hash3(i + vec3(1.0, 1.0, 1.0)), f.x), f.y), f.z);
  }
  /* The map printed on a paper globe: grain fixed to the ball (it turns
     with it), the graticule's lines a constant width on screen and fading
     out where they would crowd, meridians stopping short of the poles as
     a globe-maker's do, and a lacquer highlight from the key light. */
  vec3 printedGlobe(vec3 albedo, vec3 n, vec3 v, vec3 l, float facing, float sun) {
    vec3 p = normalize(vObject);
    float fine = noise3(p * 90.0);
    float sharp = 1.0 - smoothstep(0.35, 0.9, length(fwidth(p * 90.0)));
    float grain = mix(0.5, fine, sharp) * 0.5 + noise3(p * 26.0) * 0.3 + noise3(p * 6.0) * 0.2;
    vec3 paper = albedo * vec3(1.0, 0.975, 0.93) * (0.93 + 0.12 * grain);
    vec2 deg = vec2(vUv.x * 360.0 - 180.0, vUv.y * 180.0 - 90.0);
    vec2 cell = deg / 15.0;
    vec2 width = max(fwidth(cell), vec2(1e-4));
    vec2 near = abs(fract(cell - 0.5) - 0.5) / width;
    vec2 line = (1.0 - smoothstep(0.35, 1.1, near)) * (1.0 - smoothstep(0.08, 0.2, width));
    line.x *= 1.0 - smoothstep(76.0, 82.0, abs(deg.y));
    float ink = max(line.x * (abs(deg.x) < 7.5 ? 0.5 : 0.3), line.y * (abs(deg.y) < 7.5 ? 0.5 : 0.3));
    paper = mix(paper, vec3(0.24, 0.17, 0.11), ink);
    vec3 colour = paper * (0.6 + 0.6 * max(sun, 0.0));
    colour *= mix(0.78, 1.0, smoothstep(0.0, 0.55, facing));
    float nh = max(dot(n, normalize(l + v)), 0.0);
    colour += vec3(1.0, 0.97, 0.9) * (pow(nh, 90.0) * 0.3 + pow(nh, 14.0) * 0.05);
    return colour;
  }
  void main() {
    vec3 albedo = hasMap > 0.5 ? texture2D(map, vUv).rgb : baseColor;
    // The season's snow lies on the ground, lit as the ground is.
    if (hasSnow > 0.5) {
      vec4 cover = texture2D(snow, vUv);
      albedo = mix(albedo, cover.rgb, cover.a);
    }
    vec3 n = normalize(vNormal);
    vec3 v = normalize(cameraPosition - vWorld);
    vec3 l = normalize(sunDirection);
    float facing = max(dot(n, v), 0.0);
    float sun = dot(n, l);
    // The studio light: ambient plus one soft key, as the old lit sphere.
    vec3 studio = albedo * (0.55 + 0.95 * max(sun, 0.0));
    studio = mix(studio, vec3(0.42, 0.62, 0.92), pow(1.0 - facing, 3.0) * 0.22);
    if (printed > 0.5) studio = printedGlobe(albedo, n, v, l, facing, sun);
    // Sunlight: a terminator softened over a few degrees, and a night side
    // lit only by a trace of airglow.
    float lit = clamp((sun + 0.05) / 1.05, 0.0, 1.0);
    vec3 photo = albedo * (0.018 + 1.5 * lit);
    vec3 s = sqrt(max(albedo, vec3(0.0)));
    float water = smoothstep(0.05, 0.15, s.b - s.r) * (1.0 - smoothstep(0.55, 0.75, s.r));
    vec3 h = normalize(l + v);
    float nh = max(dot(n, h), 0.0);
    float fresnel = 0.02 + 0.98 * pow(1.0 - facing, 5.0);
    // The sun's own point in the sea, then its spread: sunPoint 0 keeps the
    // sheen and drops the point (the title's planet, where it read as a stray dot).
    // Skipped where its weight is exactly 0, as the town lights below are:
    // the same picture to the bit, without the work.
    float spark = (sunPoint > 0.0 ? pow(nh, 1400.0) * 1.1 * sunPoint : 0.0)
      + pow(nh, 90.0) * 0.16 + pow(nh, 12.0) * 0.03;
    photo += vec3(1.0, 0.95, 0.86) * water * spark * (0.55 + fresnel) * smoothstep(0.0, 0.15, sun) * glint;
    // Lights on the night side's land, for a planet with no night picture of
    // its own (the title screen's): warm clusters with brighter specks in
    // them, fading in past the terminator. Off (0) everywhere else. Not
    // worked out where they are exactly 0 -- by day (dark is 0 from a sun of
    // 0.02 up), at sea or on ice, and between towns -- so most of the title
    // planet no longer pays for three noise lookups that added nothing.
    // Screenshot-identical (tests/test_title_screen.py names the guard).
    if (cityLights > 0.0 && hasNight < 0.5 && sun < 0.02) {
      float ice = smoothstep(0.72, 0.9, min(s.r, min(s.g, s.b)));
      float land = (1.0 - water) * (1.0 - ice);
      vec3 p = normalize(vObject);
      float towns = land > 0.0
        ? smoothstep(0.58, 0.86, noise3(p * 16.0)) * smoothstep(0.35, 0.7, noise3(p * 5.0 + 7.0)) : 0.0;
      if (towns > 0.0) {
        float specks = smoothstep(0.74, 0.97, noise3(p * 150.0));
        float dark = smoothstep(0.02, -0.22, sun);
        photo += vec3(1.0, 0.7, 0.36) * (towns * 0.16 + towns * specks * 0.9) * land * dark * cityLights;
      }
    }
    // Looking through more air toward the limb: blue on the day side,
    // a warm band at the terminator, nothing on the night side.
    float day = smoothstep(-0.2, 0.35, sun);
    float dusk = exp(-pow((sun - 0.02) / 0.09, 2.0));
    vec3 air = mix(vec3(0.95, 0.48, 0.22), vec3(0.32, 0.56, 1.0), smoothstep(-0.02, 0.25, sun));
    float thick = pow(1.0 - facing, 2.6);
    photo = mix(photo, air * (0.12 + 0.7 * day), thick * (0.25 + 0.45 * day) * max(day, dusk * 0.6));
    // Laid over as the map lays it, in display colours. Mixed in linear
    // light, a few percent of the dusk's orange over ground the terminator
    // has already darkened came out as a heavy rust band.
    if (hasNight > 0.5) {
      vec4 dark = texture2D(night, vUv);
      vec3 shown = sRGBTransferOETF(vec4(max(photo, vec3(0.0)), 1.0)).rgb;
      shown = mix(shown, sRGBTransferOETF(vec4(dark.rgb, 1.0)).rgb, dark.a);
      photo = sRGBTransferEOTF(vec4(shown, 1.0)).rgb;
    }
    gl_FragColor = vec4(mix(studio, photo, realism), 1.0);
    #include <colorspace_fragment>
  }
`;
/* Cloud tops stand this much above the ground: enough to clear the
   surface's depth, low enough not to float. */
const CLOUD_SCALE = 1.006;
/* The cloud picture (white cloud over its own soft shadow) lit by the sun:
   bright by day, a faint grey at dusk, near black by night. */
const CLOUD_FRAGMENT = `
  precision highp float;
  uniform sampler2D clouds;
  uniform vec3 sunDirection;
  varying vec2 vUv;
  varying vec3 vNormal;
  varying vec3 vWorld;
  void main() {
    vec4 cloud = texture2D(clouds, vUv);
    float sun = dot(normalize(vNormal), normalize(sunDirection));
    float lit = clamp((sun + 0.08) / 1.08, 0.0, 1.0);
    vec3 colour = cloud.rgb * (0.015 + 1.3 * lit);
    colour = mix(colour, colour * vec3(1.0, 0.72, 0.5), exp(-pow((sun - 0.03) / 0.08, 2.0)) * 0.6);
    gl_FragColor = vec4(colour, cloud.a);
    #include <colorspace_fragment>
  }
`;
/* The shell of air beyond the limb, drawn from inside (its back faces), so
   it glows only round the planet's edge: strongest where the eye grazes
   the ground and fading to nothing at the top of the air. In the Satellite
   look it glows on the day side, warm at the terminator, and not at all
   over the night. */
const ATMOSPHERE_FRAGMENT = `
  precision highp float;
  uniform vec3 sunDirection;
  uniform float realism;
  uniform float strength;
  uniform float limb;
  uniform vec3 dayColour;
  varying vec3 vNormal;
  varying vec3 vWorld;
  void main() {
    vec3 n = normalize(vNormal);
    vec3 v = normalize(cameraPosition - vWorld);
    float depth = clamp(-dot(n, v) / limb, 0.0, 1.0);
    float glow = pow(depth, 2.2);
    float sun = dot(n, normalize(sunDirection));
    float day = mix(1.0, smoothstep(-0.3, 0.3, sun), realism);
    vec3 colour = mix(dayColour, vec3(1.0, 0.56, 0.3),
                      realism * exp(-pow((sun + 0.05) / 0.14, 2.0)));
    gl_FragColor = vec4(colour, glow * day * strength);
    #include <colorspace_fragment>
  }
`;

class PlanetGlobe {
  /* `options.ids` names the controls this globe answers to: the World
     map's planet card has its status, coordinates and four buttons; a
     small globe elsewhere (Create's Choose) passes none and is only turned
     by hand or by its own spin. `options.home` ({lat, lon}) is the place it
     opens on and returns to, north up, standing still until it is turned;
     `options.distance` is how far back the camera starts. */
  constructor(canvasId, containerId, options = {}) {
    this.canvas = document.getElementById(canvasId);
    this.container = document.getElementById(containerId);
    this.options = options;
    this.ids = Object.assign({
      status: 'globe-status', hud: 'globe-coords', spin: 'btn-toggle-spin',
      background: 'btn-globe-background', mode: 'btn-globe-mode', reset: 'btn-reset-globe',
      postcard: 'btn-dl-planet-picture',
    }, options.ids || {});
    // Turning by itself is motion nobody asked for: an author who reduces
    // motion (the app's setting or the system's) starts with a still planet,
    // and the spin button turns it on.
    this.isRotating = !options.home
      && !(document.documentElement?.getAttribute('data-motion') === 'reduced'
      || Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches));
    this.textureLoader = null;
    this.sphere = null;
    this.renderer = null;
    this.scene = null;
    this.camera = null;
    this.ready = false;
    this.pendingTexture = null;
    this.pendingTextureFrame = null;
    this.deferredTexture = null;

    /* 'sphere' or 'disks'. */
    this.mode = 'sphere';
    /* Dark sky by default; light for printing the disks, as on the
       original Gott map page. */
    this.lightBackground = false;
    this.diskScene = null;
    this.diskCamera = null;
    this.diskMaterial = null;
    this.diskOrientation = null;

    this.isDragging = false;
    this.pointerMoved = false;
    this.prevMousePos = { x: 0, y: 0 };

    this.init();
  }

  init() {
    if (typeof THREE === 'undefined') {
      console.warn('Three.js not loaded — 3D globe disabled.');
      this._showStatus('Three.js failed to load');
      return;
    }
    if (!this.canvas || !this.container) return;

    const width = this.container.clientWidth || 420;
    const height = this.container.clientHeight || 420;

    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 1000);
    this.camera.position.z = this.options.distance || 2.45;

    try {
      this.renderer = new THREE.WebGLRenderer({
        canvas: this.canvas,
        antialias: true,
        alpha: true,
      });
    } catch (_) {
      // three.js draws on WebGL2 only. The map and every other tool still work.
      this.renderer = null;
      this._showStatus('This graphics device cannot draw the globe: it needs WebGL 2.');
      return;
    }
    this.renderer.setSize(width, height);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;

    const geometry = new THREE.SphereGeometry(0.92, 96, 96);
    this.material = this._surfaceMaterial();
    this.sphere = new THREE.Mesh(geometry, this.material);
    const tilt = (THREE.MathUtils && THREE.MathUtils.degToRad)
      ? THREE.MathUtils.degToRad(12)
      : 0.21;
    this.sphere.rotation.z = tilt;
    if (this.options.home) this.sphere.quaternion.copy(this._facing(this.options.home));
    this.scene.add(this.sphere);
    if (this._detailSections) this.showDetailSections(this._detailSections);

    this.atmosphere = new THREE.Mesh(new THREE.SphereGeometry(0.92 * ATMOSPHERE_SCALE, 96, 64),
      this._atmosphereMaterial());
    this.scene.add(this.atmosphere);

    if (this.options.disks !== false) this._initDisks();
    this.textureLoader = new THREE.TextureLoader();
    // The World map's planet wears the map's look, which may have been
    // chosen before the planet was made; a small globe elsewhere is lit
    // as its owner asks.
    const mapSky = this.canvas.id === 'globe-canvas' ? window.AtlasMapSatellite?.instance?.sky?.() : null;
    this.setSky(this.options.sky || mapSky || {});

    // Rings noted before the planet was made (setRings).
    if (this.pendingRings !== undefined) this.setRings(this.pendingRings);

    this.ready = true;
    this.setupEvents();
    this.animate();
    this._hideStatus();

    if (this.pendingTexture) {
      this.updateTexture(this.pendingTexture, this.pendingTextureSource,
        this.pendingTextureFrame);
    }
  }

  /* The two-disk map is one full-viewport quad. Every pixel finds its disk,
     reads colatitude from its distance to the centre and longitude from the
     angle round it, turns that direction by the current orientation, and
     samples the equirectangular texture there. The rim is antialiased over
     one device pixel and the sky outside both disks is left transparent. */
  _initDisks() {
    this.diskScene = new THREE.Scene();
    this.diskCamera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 2);
    this.diskCamera.position.z = 1;
    this.diskOrientation = new THREE.Quaternion();
    this.diskMaterial = new THREE.ShaderMaterial({
      transparent: true,
      depthTest: false,
      depthWrite: false,
      uniforms: {
        map: { value: null },
        hasMap: { value: 0 },
        rotation: { value: new THREE.Matrix3() },
        aspect: { value: 1 },
        pixel: { value: 0.01 },
        baseColor: { value: new THREE.Color(0x1a3348) },
        rimColor: { value: new THREE.Color(0x93c5fd) },
      },
      vertexShader: `
        varying vec2 vUv;
        void main() {
          vUv = uv;
          gl_Position = vec4(position.xy, 0.0, 1.0);
        }
      `,
      fragmentShader: `
        precision highp float;
        uniform sampler2D map;
        uniform float hasMap;
        uniform mat3 rotation;
        uniform float aspect;
        uniform float pixel;
        uniform vec3 baseColor;
        uniform vec3 rimColor;
        varying vec2 vUv;
        const float PI = 3.141592653589793;
        void main() {
          // The sheet is four units wide and two tall: unit disks centred
          // at x = -1 (north) and x = +1 (south), fitted to the viewport.
          vec2 p = vUv * 2.0 - 1.0;
          if (aspect >= 2.0) { p.x *= aspect; } else { p.x *= 2.0; p.y *= 2.0 / aspect; }
          bool north = p.x < 0.0;
          // The southern face is mirrored so the two rims meet when folded.
          float dx = north ? p.x + 1.0 : 1.0 - p.x;
          float r = length(vec2(dx, p.y));
          float cover = 1.0 - smoothstep(1.0 - pixel, 1.0 + pixel, r);
          if (cover <= 0.001) discard;
          float lat = (1.0 - min(r, 1.0)) * (PI * 0.5) * (north ? 1.0 : -1.0);
          float lon = atan(p.y, dx);
          vec3 d = vec3(cos(lat) * cos(lon), cos(lat) * sin(lon), sin(lat));
          vec3 w = rotation * d;
          float wlat = asin(clamp(w.z, -1.0, 1.0));
          float wlon = atan(w.y, w.x);
          vec2 uv = vec2(wlon / (2.0 * PI) + 0.5, wlat / PI + 0.5);
          vec3 color = baseColor;
          if (hasMap > 0.5) color = texture2D(map, uv).rgb;
          // A faint line at the rim: the equator, where the faces meet.
          float rim = smoothstep(1.0 - 3.0 * pixel, 1.0 - pixel, r);
          color = mix(color, rimColor, rim * 0.5);
          gl_FragColor = vec4(color, cover);
          #include <colorspace_fragment>
        }
      `,
    });
    const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), this.diskMaterial);
    quad.frustumCulled = false;
    this.diskScene.add(quad);
    this._syncDiskRotation();
  }

  _surfaceMaterial() {
    const sun = new THREE.Vector3(...VIEWER_SUN).normalize();
    const material = new THREE.ShaderMaterial({
      uniforms: {
        map: { value: null },
        hasMap: { value: 0 },
        baseColor: { value: new THREE.Color(0x5a7c91) },
        sunDirection: { value: sun },
        realism: { value: 0 },
        glint: { value: 1 },
        sunPoint: { value: 1 },
        night: { value: null },
        hasNight: { value: 0 },
        snow: { value: null },
        hasSnow: { value: 0 },
        printed: { value: 0 },
        cityLights: { value: this.options.cityLights ? 1 : 0 },
      },
      vertexShader: SURFACE_VERTEX,
      fragmentShader: SURFACE_FRAGMENT,
    });
    /* The texture the planet wears, as the lit sphere's material had it:
       callers and journeys read `material.map`. */
    material.map = null;
    return material;
  }

  _atmosphereMaterial() {
    return new THREE.ShaderMaterial({
      uniforms: {
        sunDirection: this.material.uniforms.sunDirection,
        realism: this.material.uniforms.realism,
        strength: { value: 0.75 },
        dayColour: { value: new THREE.Color(0.42, 0.66, 1.0) },
        // How far the eye looks into the shell at the planet's limb:
        // sqrt(1 - (ground / shell)^2).
        limb: { value: Math.sqrt(1 - 1 / (ATMOSPHERE_SCALE * ATMOSPHERE_SCALE)) },
      },
      vertexShader: SURFACE_VERTEX,
      fragmentShader: ATMOSPHERE_FRAGMENT,
      side: THREE.BackSide,
      transparent: true,
      depthWrite: false,
    });
  }

  /* How the planet is lit, from the Satellite look's settings
     (map-satellite.js): `realistic` lights it by one sun, as an orbital
     photograph; anything else keeps the studio light every analytic map
     needs, and `printed` shows a printed map as a paper globe, without
     air. Exported as the globe's state so a journey can read it. */
  setSky(sky = {}) {
    const realistic = Boolean(sky.realistic);
    this.sky = {
      realistic,
      printed: !realistic && Boolean(sky.printed),
      atmosphere: /^#[a-f\d]{6}$/i.test(sky.atmosphere || '') ? sky.atmosphere : null,
      clouds: realistic && sky.clouds ? String(sky.clouds) : null,
      snow: realistic && sky.snow ? String(sky.snow) : null,
      night: realistic && sky.night?.url ? String(sky.night.url) : null,
      subsolar: realistic && Array.isArray(sky.night?.subsolar) ? sky.night.subsolar.slice(0, 2) : null,
    };
    if (!this.material?.uniforms) return;
    this.material.uniforms.realism.value = realistic ? 1 : 0;
    this.material.uniforms.printed.value = this.sky.printed ? 1 : 0;
    if (this.atmosphere) {
      this.atmosphere.visible = !this.sky.printed;
      const colour = this.atmosphere.material.uniforms.dayColour.value;
      if (this.sky.atmosphere) colour.set(this.sky.atmosphere);
      else colour.setRGB(0.42, 0.66, 1.0);
    }
    /* With the night side shown, the sun stands where it does at the
       author's hour, over the planet's own ground, and turns with it;
       otherwise it stands with the viewer. */
    const [lat, lon] = this.sky.subsolar || [];
    this.sunLocal = this.sky.night && Number.isFinite(lat) && Number.isFinite(lon)
      ? this._surfacePoint(lat, lon, 1).normalize() : null;
    this._syncSun();
    this._wearClouds(this.sky.clouds);
    this._wearSurface('night', this.sky.night);
    this._wearSurface('snow', this.sky.snow);
  }

  /* The world's rings, or none: `rings` is the world's sky_system.rings
     ({inner_radii, outer_radii, tilt_deg, colour, opacity}) or null. A
     planet not yet made notes them for init. */
  setRings(rings) {
    if (!this.sphere) {
      this.pendingRings = rings || null;
      return;
    }
    this.pendingRings = undefined;
    if (this.ringMesh) {
      this.sphere.remove(this.ringMesh);
      this.ringMesh.geometry.dispose();
      this.ringMesh.material.dispose();
      this.ringMesh = null;
    }
    this.rings = rings && Number(rings.outer_radii) > Number(rings.inner_radii) ? rings : null;
    if (this.rings) {
      const radius = 0.92;
      const inner = radius * Number(this.rings.inner_radii);
      const outer = radius * Number(this.rings.outer_radii);
      const material = new THREE.ShaderMaterial({
        uniforms: {
          ringColor: { value: new THREE.Color(this.rings.colour || '#d9c9a3') },
          opacity: { value: Math.max(0.05, Math.min(1, Number(this.rings.opacity) || 0.5)) },
          inner: { value: inner },
          outer: { value: outer },
          planetRadius: { value: radius },
          sunDirection: this.material.uniforms.sunDirection,
          ringNormal: { value: new THREE.Vector3(0, 1, 0) },
        },
        vertexShader: RING_VERTEX,
        fragmentShader: RING_FRAGMENT,
        transparent: true,
        depthWrite: false,
        side: THREE.DoubleSide,
      });
      this.ringMesh = new THREE.Mesh(new THREE.RingGeometry(inner, outer, 192, 1), material);
      // The geometry lies in its own x-y plane: laid over the equator
      // (the sphere's x-z plane), then tilted from it about the x axis.
      this.ringMesh.rotation.x = -Math.PI / 2 + THREE.MathUtils.degToRad(Number(this.rings.tilt_deg) || 0);
      // Its light follows the ring plane as the planet turns.
      this.ringMesh.onBeforeRender = () => this._syncRingNormal();
      this.sphere.add(this.ringMesh);
    }
    this.resetView();
    this._drawnKey = '';
  }

  /* The ring plane's normal as the camera sees it, for the rings' light. */
  _syncRingNormal() {
    if (!this.ringMesh) return;
    const normal = this.ringMesh.material.uniforms.ringNormal.value;
    normal.set(0, 0, 1).applyQuaternion(this.ringMesh.getWorldQuaternion(new THREE.Quaternion()));
  }

  /* How far back the camera stands: far enough for the rings to fit. */
  _ringDistance(distance, aspect = 1) {
    if (!this.rings) return distance;
    const reach = 0.92 * Number(this.rings.outer_radii) * 1.08;
    const half = Math.tan(THREE.MathUtils.degToRad(22.5)) * Math.min(1, aspect);
    return Math.max(distance, reach / half);
  }

  _syncSun() {
    const sun = this.material?.uniforms?.sunDirection?.value;
    if (!sun) return;
    if (this.sunLocal && this.sphere) sun.copy(this.sunLocal).applyQuaternion(this.sphere.quaternion);
    else sun.set(...VIEWER_SUN).normalize();
  }

  /* The season's clouds as a shell just above the ground, turning with
     it and lit by the same sun: white by day, gone dark by night. */
  _wearClouds(url) {
    if (!this.sphere) return;
    if (!url) {
      if (this.cloudShell) this.cloudShell.visible = false;
      this.cloudUrl = null;
      return;
    }
    if (!this.cloudShell) {
      this.cloudShell = new THREE.Mesh(new THREE.SphereGeometry(0.92 * CLOUD_SCALE, 96, 96),
        new THREE.ShaderMaterial({
          uniforms: {
            clouds: { value: null },
            sunDirection: this.material.uniforms.sunDirection,
          },
          vertexShader: SURFACE_VERTEX,
          fragmentShader: CLOUD_FRAGMENT,
          transparent: true,
          depthWrite: false,
        }));
      this.cloudShell.visible = false;
      this.sphere.add(this.cloudShell);
    }
    if (url === this.cloudUrl) {
      this.cloudShell.visible = Boolean(this.cloudShell.material.uniforms.clouds.value);
      return;
    }
    this.cloudUrl = url;
    this._loadLayer(url, (texture) => {
      if (this.cloudUrl !== url) { texture.dispose(); return; }
      const previous = this.cloudShell.material.uniforms.clouds.value;
      this.cloudShell.material.uniforms.clouds.value = texture;
      this.cloudShell.visible = true;
      previous?.dispose();
    });
  }

  /* A picture the map lays over its sheet, laid on the planet's ground:
     `night` (darkness, dusk and town lights for the hour) or `snow` (the
     season's snow). */
  _wearSurface(name, url) {
    const uniforms = this.material?.uniforms;
    if (!uniforms) return;
    const shown = name === 'night' ? 'hasNight' : 'hasSnow';
    this.surfaceUrls = this.surfaceUrls || {};
    if (!url) {
      uniforms[shown].value = 0;
      this.surfaceUrls[name] = null;
      return;
    }
    if (url === this.surfaceUrls[name]) return;
    this.surfaceUrls[name] = url;
    this._loadLayer(url, (texture) => {
      if (this.surfaceUrls[name] !== url) { texture.dispose(); return; }
      const previous = uniforms[name].value;
      uniforms[name].value = texture;
      uniforms[shown].value = 1;
      previous?.dispose();
    });
  }

  _loadLayer(url, apply) {
    this.textureLoader?.load(url, (texture) => {
      texture.colorSpace = THREE.SRGBColorSpace;
      texture.wrapS = THREE.RepeatWrapping;
      texture.wrapT = THREE.ClampToEdgeWrapping;
      texture.anisotropy = Math.min(8, this.renderer?.capabilities?.getMaxAnisotropy?.() || 1);
      apply(texture);
    }, undefined, () => { /* the map says what is unavailable */ });
  }

  _control(key) {
    return this.ids[key] ? document.getElementById(this.ids[key]) : null;
  }

  _statusEl() {
    return this._control('status');
  }

  /* The hints layer turns a control's title into data-tip once at load and
     drops the title, so a state change must write the tip it shows. */
  _setHint(button, text) {
    if (!button) return;
    if (button.hasAttribute('data-tip')) button.setAttribute('data-tip', text);
    else button.title = text;
  }

  _showStatus(msg) {
    const el = this._statusEl();
    if (el) {
      el.textContent = msg;
      el.classList.remove('hidden');
    }
  }

  _hideStatus() {
    const el = this._statusEl();
    if (el) el.classList.add('hidden');
  }

  setupEvents() {
    window.addEventListener('resize', () => this.onResize());

    /* Grab the planet: the ground under the pointer stays under it while it
       moves, in both views. The old rules turned the globe by a fixed angle
       per pixel -- sideways drags spun the two disks about their centres
       (so the top of a disk went one way and the bottom the other, and the
       mirrored south disk the opposite again), and the sphere's pitch was
       unbounded, so past a quarter turn a drag ran backwards. A tester found
       all three: "dragging near the top or sides moves the globe in the
       opposite direction or prevents a full rotation". */
    this.canvas.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      this.isDragging = true;
      // A drag takes the planet from a turn towards the open map's place,
      // and catches a planet still coasting from the last throw.
      this.placeTarget = null;
      this.fling = null;
      this.lastTurn = null;
      this.pointerMoved = false;
      this.prevMousePos = { x: e.clientX, y: e.clientY };
      this.dragStart = { x: e.clientX, y: e.clientY };
      if (this.mode === 'disks') {
        this.dragDisk = this._diskDirection(e.clientX, e.clientY, null);
      } else {
        this.dragBall = this._arcballVector(e.clientX, e.clientY);
      }
      try { this.canvas.setPointerCapture(e.pointerId); } catch (_) { /* synthetic */ }
    });
    const endDrag = () => {
      /* Let go while moving and the planet coasts on, slowing, as a
         globe on a stand does; let go after resting and it stays. */
      if (this.isDragging && this.lastTurn && performance.now() - this.lastTurn.at < 80) {
        this.fling = this.lastTurn.turn;
      }
      this.lastTurn = null;
      this.isDragging = false;
      this.dragDisk = null;
      this.dragBall = null;
    };
    window.addEventListener('pointerup', endDrag);
    window.addEventListener('pointercancel', endDrag);
    window.addEventListener('pointermove', (e) => {
      if (!this.isDragging || !this.sphere) return;
      if (Math.hypot(e.clientX - this.dragStart.x, e.clientY - this.dragStart.y) > 3) {
        this.pointerMoved = true;
      }
      if (this.mode === 'disks') {
        if (!this.dragDisk || !this.diskOrientation) return;
        const next = this._diskDirection(e.clientX, e.clientY, this.dragDisk.north);
        if (!next) return;
        // The world at `dragDisk` must now appear under the pointer: the
        // turn that carries the new sheet direction onto the old one.
        const turn = new THREE.Quaternion().setFromUnitVectors(
          next.vector, this.dragDisk.vector);
        this.diskOrientation.multiply(turn);
        this._syncDiskRotation();
        this.dragDisk = next;
      } else {
        if (!this.dragBall) return;
        const next = this._arcballVector(e.clientX, e.clientY);
        const turn = new THREE.Quaternion().setFromUnitVectors(this.dragBall, next);
        this.sphere.quaternion.premultiply(turn);
        this.dragBall = next;
        this.lastTurn = { turn, at: performance.now() };
      }
      this.prevMousePos = { x: e.clientX, y: e.clientY };
      this._updateHud();
    });
    /* A click (a press that did not drag) on either disk recentres it there. */
    this.canvas.addEventListener('click', (e) => {
      if (this.mode !== 'disks' || this.pointerMoved) return;
      this._recentreDisks(e.clientX, e.clientY);
    });

    // A small globe in a scrolling panel leaves the wheel to the panel.
    this.canvas.addEventListener('wheel', (e) => {
      if (this.options.wheel === false) return;
      if (this.mode === 'disks' || !this.camera) return;
      e.preventDefault();
      // By a share of the distance, eased in over a few frames: a trackpad's
      // stream of small steps and a wheel's notches both glide.
      const from = this.zoomTarget ?? this.camera.position.z;
      this.zoomTo(from * Math.exp(Math.max(-120, Math.min(120, e.deltaY)) * 0.0022));
    }, { passive: false });
    // A double click moves in toward the planet; with Shift, back out.
    this.canvas.addEventListener('dblclick', (e) => {
      if (this.options.wheel === false || this.mode === 'disks' || !this.camera) return;
      e.preventDefault();
      this.zoomTo((this.zoomTarget ?? this.camera.position.z) * (e.shiftKey ? 1.45 : 0.7));
    });
    if (this.ids.reset) this._setupKeys();

    const btnSpin = this._control('spin');
    if (btnSpin) {
      /* Say which way it is set. This was an unlabelled icon with a title
         and a class nothing styled, so an author could not tell rotation was
         switchable, let alone whether it was on. */
      this._syncSpinButton = () => {
        btnSpin.classList.toggle('active', this.isRotating);
        btnSpin.setAttribute('aria-pressed', String(this.isRotating));
        const disks = this.mode === 'disks';
        this._setHint(btnSpin, this.isRotating
          ? (disks ? 'Pause the spinning disks' : 'Stop the planet turning')
          : (disks ? 'Spin the disks' : 'Let the planet turn'));
      };
      this._syncSpinButton();
      btnSpin.addEventListener('click', () => {
        this.isRotating = !this.isRotating;
        this._syncSpinButton();
      });
    }
    const btnBackground = this._control('background');
    if (btnBackground) {
      btnBackground.addEventListener('click', () => {
        this.setLightBackground(!this.lightBackground);
      });
      this._syncBackgroundButton();
    }
    const btnMode = this._control('mode');
    if (btnMode) {
      btnMode.addEventListener('click', () => {
        this.setMode(this.mode === 'disks' ? 'sphere' : 'disks');
      });
      this._syncModeButton();
    }
    const btnReset = this._control('reset');
    if (btnReset) btnReset.addEventListener('click', () => this.resetView());
    const btnPostcard = this._control('postcard');
    if (btnPostcard) {
      btnPostcard.addEventListener('click', async (event) => {
        event.preventDefault();
        if (btnPostcard.getAttribute('aria-busy') === 'true') return;
        btnPostcard.setAttribute('aria-busy', 'true');
        try {
          await this.savePostcard();
        } finally {
          btnPostcard.removeAttribute('aria-busy');
        }
      });
    }
  }

  /* How far the camera may come in and go out: close enough to fill the
     card with a continent, far enough to see the planet whole. */
  zoomTo(distance) {
    // A ringed planet may be seen from far enough back for its rings.
    const far = this._ringDistance(ZOOM_RANGE[1], this.camera?.aspect || 1);
    this.zoomTarget = Math.max(ZOOM_RANGE[0], Math.min(far, distance));
  }

  /* The keyboard, as on a map: the arrows turn the planet (Shift for small
     steps), + and - move in and out, Home or R resets, N turns north up and
     Space starts or stops the spin. The canvas takes focus so these reach
     it, and says so to a screen reader. */
  _setupKeys() {
    if (!this.canvas.hasAttribute('tabindex')) this.canvas.tabIndex = 0;
    this.canvas.addEventListener('keydown', (e) => {
      if (e.ctrlKey || e.metaKey || e.altKey || !this.sphere) return;
      const step = e.shiftKey ? 0.035 : 0.14;
      // As on a map: an arrow moves the view that way, so the ground slides back.
      const turns = { ArrowLeft: [0, 1], ArrowRight: [0, -1], ArrowUp: [1, 0], ArrowDown: [-1, 0] };
      const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
      if (turns[key]) {
        const [pitch, yaw] = turns[key];
        this.placeTarget = null;
        this.fling = null;
        if (this.mode === 'disks') this._spinDisks((yaw || pitch) * step);
        else {
          const axis = new THREE.Vector3(pitch ? 1 : 0, yaw ? 1 : 0, 0);
          this.sphere.quaternion.premultiply(
            new THREE.Quaternion().setFromAxisAngle(axis, (pitch || yaw) * step));
        }
      } else if (key === '+' || key === '=') {
        this.zoomTo((this.zoomTarget ?? this.camera.position.z) * 0.85);
      } else if (key === '-' || key === '_') {
        this.zoomTo((this.zoomTarget ?? this.camera.position.z) / 0.85);
      } else if (key === 'Home' || key === 'r') {
        this.resetView();
      } else if (key === 'n') {
        this.northUp();
      } else if (key === ' ') {
        this.isRotating = !this.isRotating;
        this._syncSpinButton?.();
      } else {
        return;
      }
      e.preventDefault();
      this._updateHud();
    });
  }

  /* Turn the planet about the line of sight until its north pole points
     straight up the screen, keeping the place at the centre where it is. */
  northUp() {
    if (!this.sphere || this.mode === 'disks') return;
    const pole = new THREE.Vector3(0, 1, 0).applyQuaternion(this.sphere.quaternion);
    if (Math.hypot(pole.x, pole.y) < 1e-3) return;
    const angle = Math.atan2(pole.x, pole.y);
    this.fling = null;
    this.placeTarget = null;
    this.sphere.quaternion.premultiply(
      new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), angle));
  }

  /* Back to the opening view: the planet's axis tipped as it starts, at
     the opening distance; the disks to their poles. */
  resetView() {
    if (!this.sphere || !this.camera) return;
    this.placeTarget = null;
    this.zoomTarget = null;
    this.fling = null;
    if (this.mode === 'disks') {
      this.diskOrientation.identity();
      this._syncDiskRotation();
      this._updateHud();
      return;
    }
    const tilt = (THREE.MathUtils && THREE.MathUtils.degToRad)
      ? THREE.MathUtils.degToRad(12) : 0.21;
    // A ringed planet tips toward the camera so its rings open out.
    this.sphere.rotation.set(this.rings ? RING_PITCH : 0, 0, tilt);
    if (this.options.home) this.sphere.quaternion.copy(this._facing(this.options.home));
    this.camera.position.z = this._ringDistance(this.options.distance || 2.45, this.camera.aspect || 1);
    this._updateHud();
  }

  /* The planet as it stands, drawn again at `size` pixels tall (the disks
     twice as wide) on a starfield, or on white with the light background:
     a picture to print or share, sharper than any screenshot of the card.
     Resolves to a PNG blob, or null without a renderer. */
  async postcard(size = POSTCARD_SIZE) {
    if (!this.renderer || !this.camera) return null;
    // A folded or hidden planet has only noted which map to wear.
    if (this.deferredTexture) {
      const [url, source, frame] = this.deferredTexture;
      this.deferredTexture = null;
      await this.updateTexture(url, source, frame, true);
    }
    const disks = this.mode === 'disks';
    const limit = Math.max(512, Math.min(this.renderer.capabilities?.maxTextureSize || 4096, 8192));
    // The card wears the map at the grid's own size, which a 4K picture
    // shows as stepped coasts: for the picture, wear the sharpest sheet the
    // map can draw, then put the card's own back.
    const worn = this.material.map;
    const sharp = size > 1024 ? await this._sharpTexture(limit) : null;
    if (sharp) {
      this.material.uniforms.map.value = sharp;
      if (disks) this._applyDiskTexture(sharp);
    }
    const height = Math.max(64, Math.min(Math.round(size), disks ? Math.floor(limit / 2) : limit));
    const width = disks ? height * 2 : height;
    const ratio = this.renderer.getPixelRatio();
    const shown = this.renderer.getSize(new THREE.Vector2());
    const out = document.createElement('canvas');
    out.width = width;
    out.height = height;
    const context = out.getContext('2d');
    if (!context) return null;
    this._paintSky(context, width, height);
    try {
      this.renderer.setPixelRatio(1);
      this.renderer.setSize(width, height, false);
      this.camera.aspect = width / height;
      this.camera.updateProjectionMatrix();
      this._syncDiskViewport(width, height);
      if (disks) this.renderer.render(this.diskScene, this.diskCamera);
      else this.renderer.render(this.scene, this.camera);
      // In the same task as the draw: the drawing buffer is not kept.
      context.drawImage(this.renderer.domElement, 0, 0, width, height);
    } finally {
      this.renderer.setPixelRatio(ratio);
      this.renderer.setSize(shown.x, shown.y, false);
      this.onResize();
      if (sharp) {
        this.material.uniforms.map.value = this.material.map || worn;
        if (disks && this.material.map) this._applyDiskTexture(this.material.map);
        sharp.dispose();
      }
    }
    return new Promise((resolve) => out.toBlob(resolve, 'image/png'));
  }

  /* The map the planet wears, drawn as many times finer as the server's
     scaled sheets go (four) and the graphics device holds, or null when it
     is no saved world's sheet or cannot be had. */
  async _sharpTexture(limit) {
    const image = this.material.map?.image;
    const source = image?.currentSrc || image?.src;
    const width = image?.naturalWidth || image?.width || 0;
    if (!source || !width || !this.textureLoader?.loadAsync) return null;
    const url = new URL(source, window.location.href);
    if (url.searchParams.get('globe') !== '1' || url.searchParams.get('scale') !== '1') return null;
    const scale = Math.min(4, Math.floor(limit / width));
    if (scale < 2) return null;
    url.searchParams.set('scale', String(scale));
    this._showStatus('Drawing the planet picture…');
    try {
      const texture = await this.textureLoader.loadAsync(`${url.pathname}${url.search}`);
      texture.wrapS = THREE.RepeatWrapping;
      texture.wrapT = THREE.ClampToEdgeWrapping;
      texture.colorSpace = THREE.SRGBColorSpace;
      texture.anisotropy = Math.min(8, this.renderer?.capabilities?.getMaxAnisotropy?.() || 1);
      return texture;
    } catch (_error) {
      return null;
    } finally {
      this._hideStatus();
    }
  }

  /* The sky behind a postcard: deep space with a scatter of stars, the
     same stars every time, or plain paper for the light background. */
  _paintSky(context, width, height) {
    if (this.lightBackground) {
      context.fillStyle = '#ffffff';
      context.fillRect(0, 0, width, height);
      return;
    }
    const glow = context.createRadialGradient(width / 2, height / 2, 0, width / 2, height / 2,
      Math.hypot(width, height) / 2);
    glow.addColorStop(0, '#0d1a2e');
    glow.addColorStop(1, '#03060c');
    context.fillStyle = glow;
    context.fillRect(0, 0, width, height);
    let seed = 0x2f6b9d;
    const random = () => {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      return seed / 4294967296;
    };
    const stars = Math.round(width * height / 2600);
    for (let index = 0; index < stars; index += 1) {
      const x = random() * width;
      const y = random() * height;
      const bright = random();
      const radius = (0.35 + bright * bright * 1.1) * Math.max(1, height / 2048);
      context.fillStyle = `rgba(${230 + Math.round(random() * 25)}, ${232 + Math.round(random() * 20)}, 255, ${(0.18 + 0.7 * bright * bright).toFixed(3)})`;
      context.beginPath();
      context.arc(x, y, radius, 0, Math.PI * 2);
      context.fill();
    }
  }

  async savePostcard(size = POSTCARD_SIZE) {
    const blob = await this.postcard(size);
    if (!blob) {
      this._showStatus('The planet picture could not be drawn.');
      return null;
    }
    // A globe of a world not open (Create's, the title screen's) names its
    // own (options.postcardName).
    const named = this.options.postcardName?.();
    const opened = named || (typeof state !== 'undefined' ? state.activeWorldData?.name || state.activeWorldId : null);
    const world = String(opened || 'planet').replace(/[^\p{L}\p{N}._-]+/gu, '-');
    const link = document.createElement('a');
    const url = URL.createObjectURL(blob);
    link.href = url;
    link.download = `${world}-${this.mode === 'disks' ? 'disks' : 'planet'}.png`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return blob;
  }

  /* Export › Spinning globe (globe-turntable.js): the planet drawn as the
     planet picture draws it, once for every frame of one whole turn about
     its own axis. Frame i is turned i/frames of the way round from the
     place on the card, at the same step every frame, so the frame after
     the last is the first again and the loop has no seam.

     Resolves to { frame(turn) -> Promise<Blob>, finish() }, or null when
     there is no renderer or the device cannot draw a frame this big;
     `turn` is the angle in radians from the first frame, eastward positive
     (globe-turntable.js angle). The card is held still while the frames
     are drawn and put back as it was by finish(). Choices: width and
     height; `tilt` degrees (0 upright); `clouds`; `night` (the Satellite look's
     night side with its town lights, under a sun that stands still while
     the ground turns through it); `clear` (no starfield); `title`, a strap
     along the foot of every frame. */
  async turntable({ width, height, tilt = 0, clouds = true, night = false, clear = false, title = '' } = {}) {
    if (!this.renderer || !this.camera || !this.sphere) return null;
    if (this.deferredTexture) {
      const [url, source, frame] = this.deferredTexture;
      this.deferredTexture = null;
      await this.updateTexture(url, source, frame, true);
    }
    const limit = Math.max(512, Math.min(this.renderer.capabilities?.maxTextureSize || 4096, 8192));
    if (Math.max(width, height) > limit) return null;
    const uniforms = this.material.uniforms;
    const atmosphere = this.atmosphere?.material?.uniforms?.strength;
    const kept = {
      quaternion: this.sphere.quaternion.clone(), camera: this.camera.position.clone(),
      sunLocal: this.sunLocal, hasNight: uniforms.hasNight.value, cityLights: uniforms.cityLights.value,
      clouds: this.cloudShell?.visible, strength: atmosphere?.value, ratio: this.renderer.getPixelRatio(),
      shown: this.renderer.getSize(new THREE.Vector2()), rotating: this.isRotating,
    };
    // The card keeps still: no spin, throw, turn or zoom while frames draw.
    this.turntableActive = true;
    this.isRotating = false;
    this.fling = null;
    this.placeTarget = null;
    this.zoomTarget = null;
    this.parallax = null;
    const worn = this.material.map;
    const sharp = Math.max(width, height) > 1024 ? await this._sharpTexture(limit) : null;
    if (sharp) uniforms.map.value = sharp;
    // The turn starts on the longitude the card faces.
    const facing = new THREE.Vector3(0, 0, 1).applyQuaternion(this.sphere.quaternion.clone().invert());
    const start = Math.atan2(-facing.x, facing.z);
    const axis = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1),
      THREE.MathUtils.degToRad(Number(tilt) || 0));
    // Rings open toward the camera rather than standing edge-on.
    if (this.rings) {
      axis.premultiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), RING_PITCH));
    }
    const yAxis = new THREE.Vector3(0, 1, 0);
    // The map's night picture is one hour's: a planet turning under a still
    // sun shows its town lights drawn on the night side instead.
    const realistic = Boolean(this.sky?.realistic);
    this.sunLocal = null;
    uniforms.hasNight.value = 0;
    uniforms.cityLights.value = realistic && night ? 1 : 0;
    uniforms.sunDirection.value.set(...(realistic && night ? TURNTABLE_SUN : VIEWER_SUN)).normalize();
    if (this.cloudShell) {
      this.cloudShell.visible = Boolean(clouds && this.cloudShell.material.uniforms.clouds.value);
    }
    if (atmosphere) atmosphere.value = 0.75;
    // Far enough back that the air's rim and a title strap clear the edge.
    this.camera.position.set(0, 0, this._ringDistance(TURNTABLE_DISTANCE, width / height));
    this.camera.lookAt(0, 0, 0);
    this.renderer.setPixelRatio(1);
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    const out = document.createElement('canvas');
    out.width = width;
    out.height = height;
    const context = out.getContext('2d');
    // The starfield is the same every frame: painted once, laid under each.
    let sky = null;
    if (!clear) {
      sky = document.createElement('canvas');
      sky.width = width;
      sky.height = height;
      const painted = sky.getContext('2d');
      const light = this.lightBackground;
      this.lightBackground = false;
      if (painted) this._paintSky(painted, width, height);
      this.lightBackground = light;
    }
    const strap = String(title || '').trim();
    const finish = () => {
      if (!this.turntableActive) return;
      this.turntableActive = false;
      this.sphere.quaternion.copy(kept.quaternion);
      this.camera.position.copy(kept.camera);
      this.camera.lookAt(0, 0, 0);
      this.sunLocal = kept.sunLocal;
      uniforms.hasNight.value = kept.hasNight;
      uniforms.cityLights.value = kept.cityLights;
      if (this.cloudShell) this.cloudShell.visible = kept.clouds;
      if (atmosphere) atmosphere.value = kept.strength;
      this._syncSun();
      if (sharp) {
        uniforms.map.value = this.material.map || worn;
        sharp.dispose();
      }
      this.isRotating = kept.rotating;
      this.renderer.setPixelRatio(kept.ratio);
      this.renderer.setSize(kept.shown.x, kept.shown.y, false);
      this.onResize();
      this._drawnKey = '';
      this._updateHud();
    };
    if (!context) {
      finish();
      return null;
    }
    const frame = (turn) => {
      if (!this.turntableActive) return Promise.resolve(null);
      this.sphere.quaternion.copy(axis).multiply(
        new THREE.Quaternion().setFromAxisAngle(yAxis, start + turn));
      context.clearRect(0, 0, width, height);
      if (sky) context.drawImage(sky, 0, 0);
      this.renderer.render(this.scene, this.camera);
      // In the same task as the draw: the drawing buffer is not kept.
      context.drawImage(this.renderer.domElement, 0, 0, width, height);
      if (strap) this._paintStrap(context, width, height, strap);
      return new Promise((resolve) => (clear
        ? out.toBlob(resolve, 'image/png')
        : out.toBlob(resolve, 'image/jpeg', 0.95)));
    };
    return { width, height, frame, finish };
  }

  /* A title along the foot of a turntable frame: a dark band the width of
     the frame, the words centred in the interface's own type. */
  _paintStrap(context, width, height, text) {
    const band = Math.round(height * 0.09);
    const size = Math.round(band * 0.46);
    const family = getComputedStyle(document.documentElement).getPropertyValue('--sans').trim() || 'sans-serif';
    context.save();
    context.fillStyle = 'rgba(6, 10, 18, 0.72)';
    context.fillRect(0, height - band, width, band);
    context.font = `600 ${size}px ${family}`;
    context.fillStyle = '#f2efe4';
    context.textAlign = 'center';
    context.textBaseline = 'middle';
    context.fillText(text, width / 2, height - band / 2, width - band);
    context.restore();
  }

  /* Sphere or two disks. The stage is square for the sphere and 2:1 for
     the disks, so switching changes the viewport's own shape. */
  setMode(mode) {
    if (mode === 'disks' && this.options.disks === false) return;
    this.mode = mode === 'disks' ? 'disks' : 'sphere';
    this.container?.classList.toggle('two-disks', this.mode === 'disks');
    const planet = this.container?.closest?.('#world-planet');
    planet?.classList.toggle('planet-disks', this.mode === 'disks');
    planet?.closest('.studio-layout')?.classList.toggle('planet-disks', this.mode === 'disks');
    this._syncModeButton();
    this._syncSpinButton?.();
    this.onResize();
    this._updateHud();
  }

  /* Light or dark sky behind the planet. The disks' rim line follows so the
     equator stays visible against either. */
  setLightBackground(light) {
    this.lightBackground = Boolean(light);
    this.container?.classList.toggle('light-sky', this.lightBackground);
    if (this.diskMaterial) {
      this.diskMaterial.uniforms.rimColor.value.setHex(
        this.lightBackground ? 0x3b4a5c : 0x93c5fd);
    }
    // Blue air against white paper reads as a smudge: keep only a trace.
    if (this.atmosphere) this.atmosphere.material.uniforms.strength.value = this.lightBackground ? 0.3 : 0.75;
    this._syncBackgroundButton();
  }

  _syncBackgroundButton() {
    const btn = this._control('background');
    if (!btn) return;
    btn.classList.toggle('active', this.lightBackground);
    btn.setAttribute('aria-pressed', String(this.lightBackground));
    this._setHint(btn, this.lightBackground ? 'Dark background'
                                            : 'Light background, for printing the disks');
  }

  _syncModeButton() {
    const btn = this._control('mode');
    if (!btn) return;
    const disks = this.mode === 'disks';
    btn.classList.toggle('active', disks);
    btn.setAttribute('aria-pressed', String(disks));
    this._setHint(btn, disks ? 'Show the planet as a sphere'
                             : 'Show the planet as two disks (Gott double-sided map)');
  }

  /* Viewport fraction (x right, y up, 0..1) to sheet coordinates: the same
     fit the shader applies. */
  _sheetPoint(u, v) {
    const aspect = this.diskMaterial.uniforms.aspect.value;
    let x = u * 2 - 1;
    let y = v * 2 - 1;
    if (aspect >= 2) x *= aspect; else { x *= 2; y *= 2 / aspect; }
    return { x, y };
  }

  _recentreDisks(clientX, clientY) {
    if (!this.diskOrientation) return;
    const rect = this.canvas.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) return;
    const p = this._sheetPoint((clientX - rect.left) / rect.width,
                               1 - (clientY - rect.top) / rect.height);
    const north = p.x < 0;
    const dx = north ? p.x + 1 : 1 - p.x;
    const r = Math.hypot(dx, p.y);
    if (r > 1) return; // sky
    const lat = (1 - r) * (Math.PI / 2) * (north ? 1 : -1);
    const lon = Math.atan2(p.y, dx);
    const clicked = new THREE.Vector3(
      Math.cos(lat) * Math.cos(lon), Math.cos(lat) * Math.sin(lon), Math.sin(lat));
    const centre = new THREE.Vector3(0, 0, north ? 1 : -1);
    /* The shortest turn that carries the clicked direction to its disk's
       centre; applied in the disk frame so the world it shows follows. */
    const turn = new THREE.Quaternion().setFromUnitVectors(centre, clicked);
    this.diskOrientation.multiply(turn);
    this._syncDiskRotation();
    this._updateHud();
  }

  /* The disk-frame direction under a client point: which disk, and where on
     it. `north` pins the disk a drag began on, so crossing to the other disk
     or into the sky keeps turning the one in hand (clamped to its rim). */
  _diskDirection(clientX, clientY, north) {
    const rect = this.canvas.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) return null;
    const p = this._sheetPoint((clientX - rect.left) / rect.width,
                               1 - (clientY - rect.top) / rect.height);
    const onNorth = north === null || north === undefined ? p.x < 0 : north;
    const dx = onNorth ? p.x + 1 : 1 - p.x;
    const r = Math.min(1, Math.hypot(dx, p.y));
    const lat = (1 - r) * (Math.PI / 2) * (onNorth ? 1 : -1);
    const lon = Math.atan2(p.y, dx);
    return {
      north: onNorth,
      vector: new THREE.Vector3(
        Math.cos(lat) * Math.cos(lon), Math.cos(lat) * Math.sin(lon), Math.sin(lat)),
    };
  }

  /* A client point on the sphere, as a view-space unit vector: the visible
     disc maps onto the front hemisphere, and outside it onto the rim, so a
     drag can carry the globe all the way round. */
  _arcballVector(clientX, clientY) {
    const rect = this.canvas.getBoundingClientRect();
    const fov = (this.camera?.fov || 45) * Math.PI / 180;
    const distance = this.camera?.position?.z || 2.45;
    const visibleHeight = 2 * Math.tan(fov / 2) * distance;
    const radiusPx = Math.max(1, 0.92 / visibleHeight * rect.height);
    const x = (clientX - (rect.left + rect.width / 2)) / radiusPx;
    const y = -(clientY - (rect.top + rect.height / 2)) / radiusPx;
    const squared = x * x + y * y;
    if (squared <= 1) return new THREE.Vector3(x, y, Math.sqrt(1 - squared));
    const length = Math.sqrt(squared);
    return new THREE.Vector3(x / length, y / length, 0);
  }

  /* The latitude and longitude facing the viewer, from the sphere's own
     orientation (three.js's sphere: poles on local y, u = 0 at -x). */
  _sphereCentre() {
    const inverse = this.sphere.quaternion.clone().invert();
    const local = new THREE.Vector3(0, 0, 1).applyQuaternion(inverse).normalize();
    const theta = Math.acos(Math.max(-1, Math.min(1, local.y)));
    const phi = Math.atan2(local.z, -local.x);
    const u = ((phi / (2 * Math.PI)) % 1 + 1) % 1;
    return { lat: 90 - theta * 180 / Math.PI, lon: u * 360 - 180 };
  }

  _spinDisks(angle) {
    if (!this.diskOrientation || !angle) return;
    const spin = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), angle);
    this.diskOrientation.multiply(spin);
    this._syncDiskRotation();
  }

  _syncDiskRotation() {
    if (!this.diskMaterial) return;
    const matrix = new THREE.Matrix4().makeRotationFromQuaternion(this.diskOrientation);
    this.diskMaterial.uniforms.rotation.value.setFromMatrix4(matrix);
  }

  _syncDiskViewport(width, height) {
    if (!this.diskMaterial) return;
    const aspect = width / height;
    this.diskMaterial.uniforms.aspect.value = aspect;
    const ratio = this.renderer ? this.renderer.getPixelRatio() : 1;
    // Sheet units per device pixel, for the one-pixel rim antialias.
    this.diskMaterial.uniforms.pixel.value = aspect >= 2
      ? 2 / (height * ratio) : 4 / (width * ratio);
  }

  /* The world point at the centre of the left (northern) disk. */
  _diskCentre() {
    const w = new THREE.Vector3(0, 0, 1).applyQuaternion(this.diskOrientation);
    return {
      lat: Math.asin(Math.max(-1, Math.min(1, w.z))) * 180 / Math.PI,
      lon: Math.atan2(w.y, w.x) * 180 / Math.PI,
    };
  }

  _updateHud() {
    const hud = this._control('hud');
    if (!hud || !this.sphere) return;
    let lon;
    let lat;
    let tail = '';
    if (this.mode === 'disks') {
      if (!this.diskOrientation) return;
      ({ lon, lat } = this._diskCentre());
      tail = ' at left centre · click to recentre';
    } else {
      ({ lon, lat } = this._sphereCentre());
    }
    // A hair west of the meridian is still the meridian, not "0.0°W".
    if (Math.abs(lon) < 0.05) lon = 0;
    if (Math.abs(lat) < 0.05) lat = 0;
    // In the reader's decimal mark (web/formatting.js); compass letters stay.
    const decimal = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    const text = `${decimal(Math.abs(lat).toFixed(1))}°${lat >= 0 ? 'N' : 'S'}  ${decimal(Math.abs(lon).toFixed(1))}°${lon >= 0 ? 'E' : 'W'}${tail}`;
    // Called every frame the planet spins; an unchanged line is not rewritten.
    if (hud.textContent !== text) hud.textContent = text;
  }

  onResize() {
    if (!this.renderer || !this.camera || !this.container) return;
    // The frames of a spinning globe keep their own size until finished.
    if (this.turntableActive) return;
    const width = this.container.clientWidth;
    const height = this.container.clientHeight;
    if (width < 8 || height < 8) return;
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(width, height);
    this._syncDiskViewport(width, height);
  }

  /* `source` may be an already-loaded <img> showing the same URL.
   *
   * The globe and the flat map want identical pixels, and the loader used to
   * fetch them independently: choosing a filter on a world-map view issued
   * two concurrent requests for the same 1.1 MB render. Concurrent, so no
   * cache or validator could collapse them -- the second was already in
   * flight before the first had finished. Handing over the element the map
   * has loaded costs one decode instead of a whole second round trip. */
  updateTexture(imageUrl, source = null, frame = null, force = false) {
    if (!imageUrl) return;
    if (!this.ready || !this.textureLoader || !this.material) {
      this.pendingTexture = imageUrl;
      this.pendingTextureSource = source;
      this.pendingTextureFrame = frame;
      return;
    }
    // Put away, the globe only notes which map it should wear; `animate`
    // wraps it when the planet is shown. Every map switch used to fetch,
    // decode and upload a second copy of the map for a globe nobody saw.
    if (!force && !this.canvas?.offsetParent) {
      this.deferredTexture = [imageUrl, source, frame];
      return;
    }
    this.deferredTexture = null;
    this._showStatus('Wrapping map onto the globe…');
    // Settles once the map is on the planet, or could not be loaded.
    let done = null;
    const wrapped = new Promise((resolve) => { done = resolve; });

    const apply = (loaded) => {
      // The globe endpoint already removed the title and axes frame.
      if (new URL(imageUrl, window.location.href).searchParams.get('globe') === '1') frame = null;
      const texture = this._cropToFrame(loaded, frame);
      texture.wrapS = THREE.RepeatWrapping;
      texture.wrapT = THREE.ClampToEdgeWrapping;
      texture.colorSpace = THREE.SRGBColorSpace;
      // Toward the limb the ground is seen edge on: without anisotropic
      // filtering the coasts there smear into the sea. A planet that is
      // the whole picture (the title screen's) takes all the device has.
      texture.anisotropy = Math.min(this.options.anisotropy || 8,
        this.renderer?.capabilities?.getMaxAnisotropy?.() || 1);
      if (this.options.spinEase && !this.spinFrom) this.spinFrom = performance.now();
      const previous = this.material.map;
      this.material.map = texture;
      this.material.uniforms.map.value = texture;
      this.material.uniforms.hasMap.value = 1;
      if (previous && previous !== texture) previous.dispose?.();
      this._applyDiskTexture(texture);
      this._hideStatus();
      done();
    };

    // Only when the element really is decoded and really is this image;
    // a half-loaded or stale element would wrap the previous map.
    //
    // Compared as resolved URLs. `currentSrc` is always absolute while these
    // callers pass a root-relative path, so a raw === is false every time and
    // silently costs the second fetch this branch exists to avoid.
    if (source && source.complete && source.naturalWidth > 0
        && source.currentSrc === new URL(imageUrl, window.location.href).href) {
      const texture = new THREE.Texture(source);
      texture.needsUpdate = true;
      apply(texture);
      return wrapped;
    }

    this.textureLoader.load(
      imageUrl,
      apply,
      undefined,
      () => {
        this._showStatus('Could not load map texture');
        done();
      }
    );
    return wrapped;
  }

  /* An analytical sheet is a page: the world sits in an axes box beside a
     title band and a colour bar. Its frame says where that box is, and the
     globe wraps only those pixels. A bare plate has no frame and wraps as
     it is. */
  _cropToFrame(texture, frame) {
    const image = texture?.image;
    const rect = frame && image ? window.AtlasMapGeometry?.frameCropRect?.(
      frame, image.naturalWidth || image.width, image.naturalHeight || image.height)
      : null;
    if (!rect || typeof document === 'undefined') return texture;
    const canvas = document.createElement('canvas');
    canvas.width = rect.width;
    canvas.height = rect.height;
    const context = canvas.getContext('2d');
    if (!context) return texture;
    context.drawImage(image, rect.x, rect.y, rect.width, rect.height,
      0, 0, rect.width, rect.height);
    const cropped = new THREE.Texture(canvas);
    cropped.needsUpdate = true;
    if (texture !== this.material?.map) texture.dispose?.();
    return cropped;
  }

  /* The disks read the same image through their own sampler: no mipmaps,
     because longitude jumps a whole turn at the antimeridian and at the disk
     centres, and a mip chain chosen from that jump draws a blurred seam. The
     clone keeps the sRGB colour space: the sampler decodes it and the
     shader's colorspace_fragment encodes it again, so the map's own colours
     come back out, and the base and rim colours read as the hex they say. */
  _applyDiskTexture(texture) {
    if (!this.diskMaterial) return;
    const own = texture.clone();
    own.wrapS = THREE.RepeatWrapping;
    own.wrapT = THREE.ClampToEdgeWrapping;
    own.generateMipmaps = false;
    own.minFilter = THREE.LinearFilter;
    own.magFilter = THREE.LinearFilter;
    own.needsUpdate = true;
    const previous = this.diskMaterial.uniforms.map.value;
    this.diskMaterial.uniforms.map.value = own;
    this.diskMaterial.uniforms.hasMap.value = 1;
    if (previous && previous !== own) previous.dispose();
  }

  /* Stop drawing for good and hand back the graphics memory: the title
     screen's planet, once the author has gone on into the app. */
  /* A point of the sphere's own surface at `lat`, `lon` (three.js's
     sphere: poles on local y, u = 0 at -x), `radius` from its centre. */
  _surfacePoint(lat, lon, radius) {
    const theta = (90 - lat) * Math.PI / 180;
    const phi = (lon + 180) / 360 * 2 * Math.PI;
    return new THREE.Vector3(-radius * Math.sin(theta) * Math.cos(phi), radius * Math.cos(theta),
      radius * Math.sin(theta) * Math.sin(phi));
  }

  /* The pose with `lat`, `lon` facing the viewer, north up: turned about
     the pole until the place's meridian faces the viewer, then tipped about
     the horizontal until the place does. */
  _facing({ lat, lon }) {
    const phi = (lon + 180) / 360 * 2 * Math.PI;
    const tip = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), lat * Math.PI / 180);
    const turn = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), Math.PI / 2 - phi);
    return tip.multiply(turn);
  }

  /* The place a continent or region map shows (continent-maps.js): the
     planet turns to face `lat`, `lon`, north up, holds still while it is
     shown, and outlines `outline` ([[lat, lon], ...], a closed ring) on its
     surface, so the Planet says where the open map is. A drag still turns
     it; the next move of the map turns it back. */
  showPlace(lat, lon, outline = []) {
    if (!this.sphere || !Number.isFinite(lat) || !Number.isFinite(lon)) return;
    if (!this.placeHeld) this.placeHeld = { rotating: this.isRotating };
    this.isRotating = false;
    this.placeTarget = this._facing({ lat, lon });
    this.placeTurn = null;
    if (!this.placeLine) {
      this.placeLine = new THREE.Mesh(new THREE.BufferGeometry(),
        new THREE.MeshBasicMaterial({ color: 0xffd666, side: THREE.DoubleSide }));
      this.placeLine.renderOrder = 2;
      this.sphere.add(this.placeLine);
    }
    const points = outline.filter(([a, b]) => Number.isFinite(a) && Number.isFinite(b))
      .map(([a, b]) => this._surfacePoint(a, b, 0.926));
    this.placeLine.geometry.dispose();
    this.placeLine.geometry = this._ribbon(points, 0.0045);
    this.placeLine.visible = points.length > 2;
  }

  /* A closed ring of surface points as a thin band of triangles lying on
     the sphere (the bundled three.js draws no lines). */
  _ribbon(points, half) {
    const geometry = new THREE.BufferGeometry();
    const n = points.length;
    if (n < 3) return geometry;
    const positions = new Float32Array(n * 2 * 3);
    const index = [];
    for (let i = 0; i < n; i += 1) {
      const p = points[i];
      const along = points[(i + 1) % n].clone().sub(points[(i - 1 + n) % n]);
      const side = p.clone().normalize().cross(along).normalize().multiplyScalar(half);
      positions.set([p.x + side.x, p.y + side.y, p.z + side.z, p.x - side.x, p.y - side.y, p.z - side.z], i * 6);
      const j = (i + 1) % n;
      index.push(2 * i, 2 * i + 1, 2 * j, 2 * j, 2 * i + 1, 2 * j + 1);
    }
    geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    geometry.setIndex(index);
    return geometry;
  }

  /* The open map closed: the outline goes and the planet spins again if it
     did before. */
  /* Stale detail sections (detail-sections.js): an amber outline on the
     sphere for each section edited since its last bake. The map draws the
     same bounds. WebGL may still be starting; the list is kept and drawn
     once the sphere exists. */
  showDetailSections(sections) {
    this._detailSections = Array.isArray(sections) ? sections : [];
    if (!this.sphere) return;
    const stale = this._detailSections.filter(row => row && row.stale && Array.isArray(row.bounds));
    const key = stale.map(row => `${row.id}:${row.bounds.join(',')}`).join('|');
    if (key === this._detailKey && (key ? this._detailGroup : !this._detailGroup)) return;
    this._detailKey = key;
    if (this._detailGroup) {
      this.sphere.remove(this._detailGroup);
      this._detailGroup.traverse(node => {
        node.geometry?.dispose();
        if (node.material && node.material !== this._detailMaterial) node.material.dispose();
      });
      this._detailMaterial?.dispose();
      this._detailMaterial = null;
      this._detailGroup = null;
    }
    if (!stale.length) return;
    const group = new THREE.Group();
    this._detailMaterial = new THREE.MeshBasicMaterial({ color: 0xf0b429, side: THREE.DoubleSide });
    for (const row of stale) {
      const [south, north, west, east] = row.bounds.map(Number);
      if (![south, north, west, east].every(Number.isFinite)) continue;
      const steps = 8;
      const points = [];
      const push = (lat, lon) => points.push(this._surfacePoint(lat, lon, 0.928));
      for (let i = 0; i <= steps; i += 1) push(south, west + (east - west) * i / steps);
      for (let i = 1; i <= steps; i += 1) push(south + (north - south) * i / steps, east);
      for (let i = 1; i <= steps; i += 1) push(north, east - (east - west) * i / steps);
      for (let i = 1; i < steps; i += 1) push(north - (north - south) * i / steps, west);
      const mesh = new THREE.Mesh(this._ribbon(points, 0.0035), this._detailMaterial);
      mesh.renderOrder = 3;
      group.add(mesh);
    }
    this._detailGroup = group;
    this.sphere.add(group);
  }

  clearPlace() {
    if (this.placeLine) this.placeLine.visible = false;
    this.placeTarget = null;
    if (this.placeHeld) this.isRotating = this.placeHeld.rotating;
    this.placeHeld = null;
  }

  /* Lean the view toward a pointer at (x, y), each -1..1 across the
     screen: at most `reach` of the camera's distance, eased in animate.
     (0, 0) settles back to straight on. */
  setParallax(x, y, reach = 0.06) {
    if (!this.camera) return;
    const distance = this.camera.position.z;
    this.parallax = {
      x: Math.max(-1, Math.min(1, Number(x) || 0)) * reach * distance,
      y: Math.max(-1, Math.min(1, Number(y) || 0)) * -reach * distance,
    };
  }

  dispose() {
    this.disposed = true;
    clearTimeout(this._wakeTimer);
    this._shownObserver?.disconnect();
    if (this._visibilityWake) document.removeEventListener('visibilitychange', this._visibilityWake);
    clearTimeout(this._frameTimer);
    if (this._focusWatch) {
      window.removeEventListener('blur', this._focusWatch.blur);
      window.removeEventListener('focus', this._focusWatch.focus);
      this._focusWatch = null;
    }
    this.renderer?.dispose();
    this.renderer?.forceContextLoss?.();
    this.renderer = null;
  }

  /* What the scene would draw: every pose, size, texture and setting a
     frame shows. A frame whose picture would equal the last one is not
     drawn again (see animate). */
  _sceneKey() {
    const q = this.sphere?.quaternion;
    const d = this.diskOrientation;
    const u = this.material?.uniforms;
    const disk = this.diskMaterial?.uniforms;
    const clouds = this.cloudShell?.material?.uniforms?.clouds?.value;
    const sun = u?.sunDirection?.value;
    return [
      this.mode, this.lightBackground, this.canvas?.width, this.canvas?.height,
      this.renderer?.getPixelRatio?.(), this.camera?.position.z, this.camera?.aspect,
      this.camera?.position.x, this.camera?.position.y,
      q && q.x, q && q.y, q && q.z, q && q.w, d && d.x, d && d.y, d && d.z, d && d.w,
      sun && sun.x, sun && sun.y, sun && sun.z,
      u?.map?.value?.uuid, u?.night?.value?.uuid, u?.snow?.value?.uuid, clouds?.uuid,
      u?.hasNight?.value, u?.hasSnow?.value, u?.realism?.value, u?.printed?.value,
      disk?.map?.value?.uuid, disk?.aspect?.value, disk?.pixel?.value, this.atmosphere?.visible,
      this.sky?.atmosphere,
      this.atmosphere?.material?.uniforms?.strength?.value, this.cloudShell?.visible,
      this.placeLine?.visible, this.placeLine?.geometry?.uuid, this.ringMesh?.uuid,
      this._detailKey, this._detailGroup?.uuid,
    ].join('|');
  }

  /* Hidden, the loop sleeps rather than ask for every frame: a pending
     animation frame keeps the page drawing sixty times a second even when
     nothing on it changes, on every tab the planet is not on. It wakes when
     the canvas is shown (it gets its box back), when the window is, and
     four times a second otherwise: the build modal closing has no event. */
  _sleep() {
    if (this._asleep) return;
    this._asleep = true;
    this._wake = this._wake || (() => {
      if (!this._asleep || this.disposed) return;
      this._asleep = false;
      clearTimeout(this._wakeTimer);
      requestAnimationFrame(() => this.animate());
    });
    if (!this._shownObserver && typeof ResizeObserver === 'function' && this.canvas) {
      // Shown again, the canvas gets its box back; hidden, it has none.
      this._shownObserver = new ResizeObserver(() => {
        if (this.canvas?.offsetParent) this._wake();
      });
      this._shownObserver.observe(this.canvas);
    }
    if (!this._visibilityWake) {
      this._visibilityWake = () => { if (!document.hidden) this._wake(); };
      document.addEventListener('visibilitychange', this._visibilityWake);
    }
    this._wakeTimer = setTimeout(this._wake, 250);
  }

  /* A planet asked to rest in the background (the title's) stops drawing
     while another window is in front, and wakes when this one is focused
     again: the title used to turn for as long as it was open. */
  _watchFocus() {
    if (this._focusWatch || typeof window === 'undefined') return;
    this._focusWatch = {
      blur: () => { this._blurred = true; },
      focus: () => { this._blurred = false; this._wake?.(); },
    };
    window.addEventListener('blur', this._focusWatch.blur);
    window.addEventListener('focus', this._focusWatch.focus);
  }

  animate() {
    if (this.disposed) return;
    /* A hidden globe is not a cheap globe: this spins a sphere and redraws a
       WebGL scene sixty times a second whether or not anyone can see it.
       When the planet is put away, or covered by the fullscreen build modal,
       stop rendering, and sleep until it may be seen again (_sleep). */
    const genModal = document.getElementById('generation-modal');
    if (this.options.restInBackground) this._watchFocus();
    if (!this.canvas?.offsetParent || document.hidden || this._blurred
        || (genModal && !genModal.classList.contains('hidden'))) {
      this._drawnKey = '';
      this._sleep();
      return;
    }
    // A planet asked to rest (the title's) waits out the gap to its next
    // spin frame on a timer, rather than asking for every display frame
    // only to skip most of them: at 30 frames a second on a 120 Hz screen
    // that is 30 wake-ups a second, not 120. A drag, a fling or a zoom is
    // drawn every frame as before.
    if (this.options.restInBackground && !this.isDragging && !this.fling
        && this.zoomTarget == null && (this.isRotating || this.placeTarget || this.parallax)
        && this._turnedAt != null) {
      const gap = 1000 / (this.options.fps || SPIN_FPS) - 2 - (performance.now() - this._turnedAt);
      if (gap > 12) {
        clearTimeout(this._frameTimer);
        this._frameTimer = setTimeout(() => {
          this._frameTimer = 0;
          requestAnimationFrame(() => this.animate());
        }, gap - 12);
        return;
      }
    }
    requestAnimationFrame(() => this.animate());
    // A spinning globe's frames are being drawn (turntable): hold still.
    if (this.turntableActive) return;
    const now = performance.now();
    // Only turning by itself (the spin, or turning to the open map's place):
    // drawn at most SPIN_FPS times a second, so the map beside it keeps the
    // rest of the frame. A drag, a fling and a zoom are drawn every frame.
    // While a world build or rebuild runs, pause passive spin once the first
    // frame is drawn so WebGL never stalls UI switches or settings dialogs.
    const handled = this.isDragging || this.fling || this.zoomTarget != null;
    if (!handled && document.body?.dataset?.buildActive === '1' && this._drawnKey) return;
    const step = Math.min(100, now - (this._turnedAt ?? now - 100));
    const fps = this.options.fps || SPIN_FPS;
    if (!handled && (this.isRotating || this.placeTarget || this.parallax) && step < 1000 / fps - 2) return;
    this._turnedAt = now;
    const frames = step / (1000 / 60);
    if (this.deferredTexture) this.updateTexture(...this.deferredTexture);
    if (this.zoomTarget != null && this.camera) {
      const gap = this.zoomTarget - this.camera.position.z;
      if (Math.abs(gap) < 0.002) {
        this.camera.position.z = this.zoomTarget;
        this.zoomTarget = null;
      } else {
        this.camera.position.z += gap * 0.22;
      }
    }
    if (this.fling && this.sphere && !this.isDragging && this.mode !== 'disks') {
      this.sphere.quaternion.premultiply(this.fling);
      this.fling = new THREE.Quaternion().slerp(this.fling, FLING_KEEP);
      if (this.fling.angleTo(new THREE.Quaternion()) < 0.0004) this.fling = null;
      this._updateHud();
    }
    /* Turning to the open map's place (showPlace), unless held by a drag:
       over PLACE_TURN_MS whatever the frame rate, so a slow device draws a
       few frames of the turn rather than the same long turn at fewer
       frames a second. */
    if (this.placeTarget && this.sphere && !this.isDragging && this.mode !== 'disks') {
      if (!this.placeTurn) this.placeTurn = { from: this.sphere.quaternion.clone(), at: now };
      const along = Math.min(1, (now - this.placeTurn.at) / PLACE_TURN_MS);
      if (along >= 1 || this.sphere.quaternion.angleTo(this.placeTarget) < 0.002) {
        this.sphere.quaternion.copy(this.placeTarget);
        this.placeTarget = null;
        this.placeTurn = null;
      } else {
        const eased = along * along * (3 - 2 * along);
        this.sphere.quaternion.slerpQuaternions(this.placeTurn.from, this.placeTarget, eased);
      }
      this._updateHud();
    }
    if (this.isRotating && this.sphere && !this.isDragging) {
      // The same turn a second at any frame rate. A planet asked to ease
      // (the title screen's) gathers its turn over a few seconds once it
      // wears its map, rather than starting at full speed.
      let turn = (this.options.spinSpeed || 0.0016) * frames;
      if (this.options.spinEase) {
        const along = this.spinFrom ? Math.min(1, (now - this.spinFrom) / 3200) : 0;
        turn *= along * along * (3 - 2 * along);
      }
      if (this.mode === 'disks') this._spinDisks(-turn);
      // About the planet's own axis, wherever a drag has left it pointing.
      else this.sphere.rotateY(turn);
      // The spin moves the centre a tenth of a degree a frame, so the readout
      // changed every frame, and each change of text restyles the page under
      // the map beside it. Four times a second is as often as anyone reads it.
      if (!(now - (this._hudAt || 0) < 250)) {
        this._hudAt = now;
        this._updateHud();
      }
    }
    // The pointer's gentle parallax (setParallax): the camera drifts a
    // little toward it, eased, always looking at the planet's centre.
    if (this.parallax && this.camera) {
      const camera = this.camera.position;
      const dx = this.parallax.x - camera.x;
      const dy = this.parallax.y - camera.y;
      if (Math.abs(dx) + Math.abs(dy) < 0.0004) {
        camera.x = this.parallax.x;
        camera.y = this.parallax.y;
        if (!this.parallax.x && !this.parallax.y) this.parallax = null;
      } else {
        camera.x += dx * 0.06 * frames;
        camera.y += dy * 0.06 * frames;
      }
      this.camera.lookAt(0, 0, 0);
    }
    if (!this.renderer) return;
    // A sun over the planet's own ground turns with it.
    if (this.sunLocal) this._syncSun();
    /* A still planet is not drawn again: held on the open map's place, or
       not spinning, the WebGL scene cost a frame's worth of drawing sixty
       times a second for the same picture, and the map beside it ran at
       half speed. */
    const key = this._sceneKey();
    if (key === this._drawnKey) return;
    this._drawnKey = key;
    if (this.mode === 'disks' && this.diskScene) {
      this.renderer.render(this.diskScene, this.diskCamera);
    } else if (this.scene && this.camera) {
      this.renderer.render(this.scene, this.camera);
    }
  }

}

window.planetGlobe = null;
