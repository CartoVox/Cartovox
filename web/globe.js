/**
 * 3D planetary globe. Equirectangular maps wrap onto a sphere.
 *
 * The studio tab starts hidden, so the canvas is 0×0 on first paint. We
 * initialise with a fallback size and resize the moment the tab is shown.
 */
class PlanetGlobe {
  constructor(canvasId, containerId) {
    this.canvas = document.getElementById(canvasId);
    this.container = document.getElementById(containerId);
    this.isRotating = true;
    this.textureLoader = null;
    this.sphere = null;
    this.renderer = null;
    this.scene = null;
    this.camera = null;
    this.ready = false;
    this.pendingTexture = null;

    this.isDragging = false;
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
    this.camera.position.z = 2.45;

    this.renderer = new THREE.WebGLRenderer({
      canvas: this.canvas,
      antialias: true,
      alpha: true,
    });
    this.renderer.setSize(width, height);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    if (THREE.sRGBEncoding !== undefined) {
      this.renderer.outputEncoding = THREE.sRGBEncoding;
    }

    this.scene.add(new THREE.AmbientLight(0xffffff, 0.55));
    const dir = new THREE.DirectionalLight(0xfff4dd, 1.05);
    dir.position.set(-4, 2.4, 6);
    this.scene.add(dir);

    const geometry = new THREE.SphereGeometry(0.92, 72, 72);
    this.material = new THREE.MeshStandardMaterial({
      color: 0x1a3348,
      roughness: 0.82,
      metalness: 0.08,
    });
    this.sphere = new THREE.Mesh(geometry, this.material);
    const tilt = (THREE.MathUtils && THREE.MathUtils.degToRad)
      ? THREE.MathUtils.degToRad(12)
      : 0.21;
    this.sphere.rotation.z = tilt;
    this.scene.add(this.sphere);

    const atmos = new THREE.Mesh(
      new THREE.SphereGeometry(0.97, 48, 48),
      new THREE.MeshBasicMaterial({
        color: 0x93c5fd,
        transparent: true,
        opacity: 0.13,
        side: THREE.BackSide,
      })
    );
    this.scene.add(atmos);

    this.textureLoader = new THREE.TextureLoader();
    this.ready = true;
    this.setupEvents();
    this.animate();
    this._hideStatus();

    if (this.pendingTexture) {
      this.updateTexture(this.pendingTexture, this.pendingTextureSource);
    }
  }

  _statusEl() {
    return document.getElementById('globe-status');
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

    this.canvas.addEventListener('mousedown', (e) => {
      this.isDragging = true;
      this.prevMousePos = { x: e.clientX, y: e.clientY };
    });
    window.addEventListener('mouseup', () => { this.isDragging = false; });
    window.addEventListener('mousemove', (e) => {
      if (!this.isDragging || !this.sphere) return;
      const dx = e.clientX - this.prevMousePos.x;
      const dy = e.clientY - this.prevMousePos.y;
      this.sphere.rotation.y += dx * 0.005;
      this.sphere.rotation.x += dy * 0.005;
      this.prevMousePos = { x: e.clientX, y: e.clientY };
      this._updateHud();
    });

    this.canvas.addEventListener('wheel', (e) => {
      e.preventDefault();
      if (!this.camera) return;
      this.camera.position.z += e.deltaY * 0.0015;
      this.camera.position.z = Math.max(1.35, Math.min(3.8, this.camera.position.z));
    }, { passive: false });

    const btnSpin = document.getElementById('btn-toggle-spin');
    if (btnSpin) {
      /* Say which way it is set. This was an unlabelled icon with a title
         and a class nothing styled, so an author could not tell rotation was
         switchable, let alone whether it was on. */
      const syncSpin = () => {
        btnSpin.classList.toggle('active', this.isRotating);
        btnSpin.setAttribute('aria-pressed', String(this.isRotating));
        btnSpin.title = this.isRotating ? 'Stop the planet turning'
                                        : 'Let the planet turn';
      };
      syncSpin();
      btnSpin.addEventListener('click', () => {
        this.isRotating = !this.isRotating;
        syncSpin();
      });
    }
    const btnReset = document.getElementById('btn-reset-globe');
    if (btnReset) {
      btnReset.addEventListener('click', () => {
        if (!this.sphere || !this.camera) return;
        const tilt = (THREE.MathUtils && THREE.MathUtils.degToRad)
          ? THREE.MathUtils.degToRad(12) : 0.21;
        this.sphere.rotation.set(0, 0, tilt);
        this.camera.position.z = 2.45;
      });
    }
  }

  _updateHud() {
    const hud = document.getElementById('globe-coords');
    if (!hud || !this.sphere) return;
    const lon = ((this.sphere.rotation.y * 180 / Math.PI) % 360 + 540) % 360 - 180;
    const lat = Math.max(-90, Math.min(90, -this.sphere.rotation.x * 180 / Math.PI));
    hud.textContent = `${Math.abs(lat).toFixed(1)}°${lat >= 0 ? 'N' : 'S'}  ${Math.abs(lon).toFixed(1)}°${lon >= 0 ? 'E' : 'W'}`;
  }

  onResize() {
    if (!this.renderer || !this.camera || !this.container) return;
    const width = this.container.clientWidth;
    const height = this.container.clientHeight;
    if (width < 8 || height < 8) return;
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(width, height);
  }

  /* `source` may be an already-loaded <img> showing the same URL.
   *
   * The globe and the flat map want identical pixels, and the loader used to
   * fetch them independently: choosing a filter on a world-map view issued
   * two concurrent requests for the same 1.1 MB render. Concurrent, so no
   * cache or validator could collapse them -- the second was already in
   * flight before the first had finished. Handing over the element the map
   * has loaded costs one decode instead of a whole second round trip. */
  updateTexture(imageUrl, source = null) {
    if (!imageUrl) return;
    if (!this.ready || !this.textureLoader || !this.material) {
      this.pendingTexture = imageUrl;
      this.pendingTextureSource = source;
      return;
    }
    this._showStatus('Wrapping map onto the globe…');

    const apply = (texture) => {
      texture.wrapS = THREE.RepeatWrapping;
      texture.wrapT = THREE.ClampToEdgeWrapping;
      if (THREE.sRGBEncoding !== undefined) texture.encoding = THREE.sRGBEncoding;
      this.material.map = texture;
      this.material.color.setHex(0xffffff);
      this.material.needsUpdate = true;
      this._hideStatus();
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
      return;
    }

    this.textureLoader.load(
      imageUrl,
      apply,
      undefined,
      () => {
        this._showStatus('Could not load map texture');
      }
    );
  }

  animate() {
    requestAnimationFrame(() => this.animate());
    /* A hidden globe is not a cheap globe: this spins a sphere and redraws a
       WebGL scene sixty times a second whether or not anyone can see it.
       When the planet is put away, stop. */
    if (!this.canvas?.offsetParent) return;
    if (this.isRotating && this.sphere && !this.isDragging) {
      this.sphere.rotation.y += 0.0016;
      this._updateHud();
    }
    if (this.renderer && this.scene && this.camera) {
      this.renderer.render(this.scene, this.camera);
    }
  }
}

window.planetGlobe = null;
document.addEventListener('DOMContentLoaded', () => {
  window.planetGlobe = new PlanetGlobe('globe-canvas', 'globe-container');
});
