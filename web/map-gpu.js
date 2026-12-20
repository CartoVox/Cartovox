/* Natural relief, in native world cells. One GL context for the lifetime of
   the tile layer. One draw per settled batch. Between draws the map's normal
   transform moves the canvas and the SVG rivers together. */
(function attach(root) {
  'use strict';

  const vertex = `#version 300 es
  out vec2 corner;
  void main() {
    vec2 p = vec2(gl_VertexID == 1 ? 2. : 0., gl_VertexID == 2 ? 2. : 0.);
    corner = vec2(p.x, 1.-p.y);
    gl_Position = vec4(p*2.-1., 0., 1.);
  }`;

  const fragment = `#version 300 es
  precision highp float;
  precision highp int;
  precision highp sampler2D;
  in vec2 corner;
  out vec4 pixel;
  uniform sampler2D heights, signs, wash;
  uniform vec4 frame, land[10], sea[8], suns[4], ice, built;
  uniform vec3 hollow, sand[7];
  uniform vec2 extent, cells;
  uniform float scale, exaggeration, radius;
  uniform bool curved;
  const float PI = 3.14159265359;

  // world/presentation.inverse_fraction. Longitudes beyond the limb stay
  // unwrapped until validity has been evaluated.
  vec2 project(vec2 p) {
    if (!curved) return p;
    float y = (1.-2.*p.y)*extent.y;
    float a = y / 1.340264;
    float poly = 1.;
    for(int i=0; i<4; ++i) {
      float b=a*a, c=b*b*b;
      float f=a*(1.340264-.081106*b+c*(.000893+.003796*b));
      poly=1.340264-3.*.081106*b+c*(7.*.000893+9.*.003796*b);
      a-=(f-y)/poly;
    }
    float lon=(p.x-.5)*extent.x*3.*poly/(2.*sqrt(3.)*cos(a));
    return vec2(lon/PI+.5, .5-asin(clamp(2.*sin(a)/sqrt(3.),-1.,1.))/PI);
  }

  // coastline._lattice_hash uses both halves of a 64-bit product. ES 3
  // exposes only 32-bit integers. Keep the high word through 16-bit limbs.
  uvec2 product(uvec2 a, uvec2 b) {
    uint x=a.x&65535u, y=a.x>>16, u=b.x&65535u, v=b.x>>16;
    uint carry=((x*u>>16)+(y*u&65535u)+(x*v&65535u))>>16;
    return uvec2(a.x*b.x,a.y*b.x+a.x*b.y+y*v+(y*u>>16)+(x*v>>16)+carry);
  }
  float lattice(ivec2 p,int w,uint key) {
    uint x=uint((p.x%w+w)%w);
    uvec2 h=product(uvec2(x,0),uvec2(0x7f4a7c15u,0x9e3779b9u))
           ^product(uvec2(p.y,p.y>>31),uvec2(0x27d4eb4fu,0xc2b2ae3du))
           ^product(uvec2(key,0),uvec2(0x9e3779f9u,0x165667b1u));
    h.x^=h.y>>1;
    h=product(h,uvec2(0xed558ccdu,0xff51afd7u));
    return float(h.y>>8)/8388608.-1.;
  }
  float noiseAt(vec2 p, int w, uint key) {
    ivec2 q=ivec2(floor(p));
    vec2 f=fract(p);
    f=f*f*f*(f*(f*6.-15.)+10.);
    return mix(mix(lattice(q,w,key),lattice(q+ivec2(1,0),w,key),f.x),
               mix(lattice(q+ivec2(0,1),w,key),lattice(q+ivec2(1),w,key),f.x),f.y);
  }
  // world/coastline.fractal_warp, anchored at saved cell centres.
  vec2 warp(vec2 cell, uint salt) {
    vec2 n=vec2(0.);
    float weight=1., freq=.5;
    for (int i=0;i<5;++i) {
      float fade=clamp((scale/freq-3.)/3.,0.,1.);
      if (fade==0.) break;
      int w=int(roundEven(cells.x*freq));
      vec2 p=cell*vec2(float(w)/cells.x,freq);
      uint key=62u*(0x5eau+salt)+uint(i);
      n+=weight*fade*vec2(noiseAt(p,w,key),noiseAt(p,w,key+31u));
      weight*=.72; freq*=2.;
    }
    vec2 c=cos(PI*cell);
    return .45*(1.-c.x*c.x*c.y*c.y)*clamp(n*(2.2/2.88038656),-1.,1.);
  }
  // Keys cubic interpolation of the two sign fields near a shoreline.
  vec4 weights(float t) {
    float a=t*t, b=a*t;
    return vec4(-.5*b+a-.5*t, 1.5*b-2.5*a+1., -1.5*b+2.*a+.5*t, .5*b-.5*a);
  }
  vec2 edges(vec2 cell) {
    vec4 x=weights(fract(cell.x)), y=weights(fract(cell.y));
    vec2 value=vec2(0.);
    for(int j=0;j<4;j++) for(int i=0;i<4;i++) {
      vec2 uv=(floor(cell)+vec2(i,j)-.5)/cells;
      value+=textureLod(signs,uv,0.).rg*x[i]*y[j];
    }
    return value*255.-128.;
  }
  // world/relief_detail._land_octave: three radial gradient contributions
  // per triangle, with the same phases, octave fade and ridged texture.
  float contribution(ivec2 q, vec2 d, int w, uint key) {
    float angle=PI*lattice(ivec2(q.x+(q.y>>1),q.y),w,key);
    vec2 v=vec2(d.x+.5*d.y,.8660254*d.y);
    float a=max(0.,.75-dot(v,v)); a*=a;
    return a*a*dot(v,vec2(cos(angle),sin(angle)));
  }
  float detail(vec2 cell) {
    float f=1., weight=1., n=0., variance=0.;
    for(int i=0;i<6;++i) {
      float a=weight*clamp((scale/f-2.)/3.,0.,1.);
      if(a==0.) break;
      uint key=0x7e11u*31u+uint(i);
      int w=int(roundEven(cells.x*f*.93060486));
      vec2 phases=.5+.5*vec2(lattice(ivec2(0,1),w,key),lattice(ivec2(1,0),w,key));
      float v=cell.y*float(w)/cells.x*1.15470054+phases.y;
      vec2 p=vec2(cell.x*float(w)/cells.x-.5*v+phases.x,v);
      ivec2 q=ivec2(floor(p)); vec2 d=fract(p);
      int side=d.x+d.y>1.?1:0;
      n+=a*5.8*(contribution(q+ivec2(1,0),d-vec2(1,0),w,key)
           +contribution(q+ivec2(0,1),d-vec2(0,1),w,key)
           +contribution(q+ivec2(side),d-float(side),w,key));
      variance+=a*a; f*=2.; weight*=.5;
    }
    return clamp((.6*(.25*sqrt(variance)-abs(n)/.7)+.4*n/.7)*(3./1.96875),-1.,1.);
  }
  vec2 altitude(vec2 uv) {
    vec4 h=texture(heights,uv)*255.;
    return h.xz*256.+h.yw-32768.;
  }
  vec3 tint(float z, bool dry) {
    vec3 rgb=dry?land[0].rgb:sea[0].rgb;
    for(int i=1;i<10;++i) {
      if (!dry && i>=8) break;
      vec4 a=dry?land[i-1]:sea[min(7,i-1)], b=dry?land[i]:sea[min(7,i)];
      rgb=mix(rgb,b.rgb,clamp((z-a.w)/(b.w-a.w),0.,1.));
    }
    return rgb;
  }
  void main() {
    vec2 uv=project(frame.xy+corner*frame.zw);
    vec2 cell=uv*cells-.5;
    vec4 ink=texture(signs,uv)*255.-128.;
    float coast=ink.r, lake=ink.g;
    if(scale>1.5 && abs(coast)<106.) coast=edges(cell+warp(cell,0u)).r;
    if(scale>1.5 && abs(lake)<106.) lake=edges(cell+warp(cell,1u)).g;
    vec2 z=altitude(uv);
    vec2 slopes;
    // A single continuous surface across every server block. Keep new
    // crests within the local relief, even when zoomed past the last cell.
    vec2 stepX=vec2(1./cells.x,0.), stepY=vec2(0.,1./cells.y);
    vec2 a=altitude(uv-stepX), b=altitude(uv+stepX);
    vec2 c=altitude(uv-stepY), d=altitude(uv+stepY);
    vec2 hi=max(max(a,b),max(c,d)), lo=min(min(a,b),min(c,d));
    vec2 grain=(z-(a+b+c+d)*.25)/max(1.,scale*scale);
    float n=scale>2.?detail(cell):0.;
    vec2 dz=n*max(vec2(0.),min(vec2(.4,.12)*(hi-lo),n>0.?hi-z:z-lo));
    float baseSea=z.y;
    z+=dz;
    bool dry=coast>0.;
    vec2 km=vec2(max(.01,sin(uv.y*PI))*2.,1.)*PI*radius/cells;
    if(curved) {
      // Same five-cell drawing gradient as relief_light, on the smooth
      // height of each side. Do not ship a pair of derived slope fields.
      vec2 dx=vec2(1./cells.x,0.), dy=vec2(0.,1./cells.y);
      vec2 east=32.*(b-a)-4.*(altitude(uv+2.*dx)-altitude(uv-2.*dx));
      vec2 south=32.*(d-c)-4.*(altitude(uv+2.*dy)-altitude(uv-2.*dy));
      for(int i=1;i<=2;i++) {
        float r=float(i), gain=i==1?8.:-1.;
        vec2 nw=altitude(uv-r*(dx+dy)), se=altitude(uv+r*(dx+dy));
        vec2 ne=altitude(uv+r*(dx-dy)), sw=altitude(uv-r*(dx-dy));
        east+=gain*(ne+se-nw-sw);
        south+=gain*(se+sw-ne-nw);
      }
      slopes=(dry?vec2(east.x,south.x):vec2(east.y,south.y))/(72000.*km);
    } else {
      vec2 h=vec2(dry?z.x:z.y,dry?z.x:z.y);
      slopes=vec2(dFdx(h.x),-dFdy(h.y))*scale/(km*1000.);
    }
    // Shelf glow: keep the abrupt chart break in world/map_appearance.
    float depth=max(0.,-z.y);
    float shelf=mix(105.,205.,min(depth/100.,1.));
    float halfWidth=max(1.,fwidth(baseSea));
    float seaDepth=mix(max(750.,depth),shelf,clamp(.5+(baseSea+180.)/halfWidth,0.,1.));
    vec4 mask=texture(wash,uv);
    vec2 ids=texelFetch(wash,ivec2(clamp(floor(vec2(fract(uv.x),uv.y)*cells),vec2(0.),cells-1.)),0).ba;
    int flags=int(round(ids.y*255.)), material=flags&63;
    vec3 rgb=tint(dry?max(z.x,0.):-seaDepth,dry);
    if(dry && (flags&128)!=0) rgb=hollow;
    if(dry && material>0 && material<=7) rgb=mix(rgb,sand[material-1],.72);
    if(dry && round(ids.x*255.)==built.w) rgb=built.rgb;
    rgb=mix(rgb,ice.rgb,ice.w*(dry?smoothstep(0.,1.,mask.g):mask.g));
    rgb*=1.+.035*tanh((dry?grain.x:.3*grain.y)/250.);
    // world/relief_light.hillshade and apply, including the sky/valley term.
    vec3 normal=normalize(vec3(vec2(-1.,1.)*slopes*exaggeration,1.));
    float shade=-suns[0].z-mask.r;
    for(int i=0;i<4;++i) shade+=suns[i].w*max(0.,dot(normal,suns[i].xyz));
    float k=dry?.8:.24;
    rgb*=1.+shade*k;
    rgb+=k/.8*(vec3(-10,0,12)*clamp(-shade,0.,.6)+vec3(15,10,2)*clamp(shade,0.,.4));
    if(dry && (flags&64)!=0) rgb=vec3(226,222,208);
    if(lake>0.) rgb=sea[5].rgb;
    float shore=abs(coast)/max(.001,length(vec2(dFdx(coast),dFdy(coast))));
    float rim=abs(lake)/max(.001,length(vec2(dFdx(lake),dFdy(lake))));
    rgb=mix(rgb,vec3(54,74,57),clamp(.85-shore,0.,.7));
    rgb=mix(rgb,vec3(71,122,136),clamp(.825-rim,0.,.65));
    float alpha=curved?clamp(.5+(.5-abs(uv.x-.5))/max(fwidth(uv.x),1e-7),0.,1.):1.;
    pixel=vec4(rgb/255.,alpha);
  }`;

  function compile(gl) {
    const program = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
      gl.deleteShader(shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      throw Error(gl.getAttachedShaders(program).map(s => gl.getShaderInfoLog(s)).join(' ') || gl.getProgramInfoLog(program));
    }
    gl.useProgram(program);
    return program;
  }

  async function read(response, x, y, revision) {
    const moved = new URL(response.url).searchParams.get('rev');
    if (moved && moved !== revision) throw Object.assign(Error(), { revision: moved });
    if (!response.ok || response.status === 204) throw Error('Unavailable field tile');
    const blob = await response.blob();
    const end = 4 + new DataView(await blob.slice(0, 4).arrayBuffer()).getUint32(0);
    if (end >= blob.size || end > 16384) throw Error('Field header');
    const meta = JSON.parse(await blob.slice(4, end).text());
    const { w, h } = meta;
    if (meta.version !== 2 || meta.x !== x || meta.y !== y || !(w > 0 && w <= 512 && h > 0 && h <= 512)) {
      throw Error('Field dimensions');
    }
    const stream = blob.slice(end).stream().pipeThrough(new DecompressionStream('deflate'));
    const bytes = new Uint8Array(await new Response(stream).arrayBuffer());
    if (bytes.length !== 10 * w * h) throw Error('Incomplete field block');
    return { meta, bytes };
  }

  const preference = () => root.atlasAppSettings?.get()?.workspace?.gpuMap || 'auto';

  function create(context, refresh) {
    const doc = context.document;
    let mode = preference(), gl, canvas, program, renderer, software, measured = false;
    let pending, failed = false, loaded = '', last, textures = [], locations = {};
    const location = key => locations[key] || (locations[key] = gl.getUniformLocation(program, key));

    function enabled(view, projection, key) {
      const look = context.state.mapPresentation;
      return !failed && mode !== 'off' && typeof DecompressionStream === 'function'
        && view.id === 'relief' && !view.flat && view.resolution.tiles.bundle
        && (projection === 'equal-earth' || projection === 'equirectangular')
        && (!look?.map_style || look.map_style === 'natural')
        && (!look?.shallows || look.shallows === 'glow')
        && (!look?.planet_palette || look.planet_palette === 'earth')
        && key !== rejected;
    }

    let rejected = '', checkView = false;
    function init() {
      if (gl) return;
      canvas = doc.createElement('canvas');
      canvas.className = 'map-gpu-ground';
      gl = canvas.getContext('webgl2', { antialias: false, depth: false, stencil: false,
        preserveDrawingBuffer: true, premultipliedAlpha: false });
      if (!gl) throw Error('No WebGL2 context');
      canvas.addEventListener('webglcontextlost', lost);
      const debug = gl.getExtension('WEBGL_debug_renderer_info');
      renderer = gl.getParameter(debug ? debug.UNMASKED_RENDERER_WEBGL : gl.RENDERER);
      software = /swiftshader|llvmpipe|softpipe|software|basic render|lavapipe/i.test(renderer);
      if (software && mode === 'auto') throw Error('Software renderer');
      program = compile(gl);
      gl.disable(gl.DITHER);
    }

    function allocate(meta) {
      const { width, height } = meta;
      if (meta.block !== 512 || !(width > 0 && width <= 4096 && height > 0 && height <= 2048)
          || Math.max(width, height) > gl.getParameter(gl.MAX_TEXTURE_SIZE)) throw Error('Texture size');
      for (const texture of textures) gl.deleteTexture(texture);
      textures = ['heights', 'signs', 'wash'].map((name, unit) => {
        const texture = gl.createTexture();
        gl.activeTexture(gl.TEXTURE0 + unit);
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.texStorage2D(gl.TEXTURE_2D, 1, unit === 1 ? gl.RG8 : gl.RGBA8, width, height);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        gl.uniform1i(location(name), unit);
        return texture;
      });
      for (const name of ['suns', 'land', 'sea', 'ice', 'built']) gl.uniform4fv(location(name), meta[name].flat());
      for (const name of ['hollow', 'sand']) gl.uniform3fv(location(name), meta[name].flat());
      gl.uniform2fv(location('extent'), meta.extent);
      gl.uniform2f(location('cells'), width, height);
      gl.uniform1f(location('exaggeration'), meta.exaggeration);
      gl.uniform1f(location('radius'), meta.radius);
    }

    function upload({ meta, bytes }) {
      const { x, y, w, h } = meta;
      const size = w*h, pixels = new Uint8Array(size*4);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      let start = 0;
      for (let plane = 0; plane < 3; plane++) {
        const channels = plane === 1 ? 2 : 4;
        for (let channel = 0; channel < channels; channel++) {
          for (let i=0; i<size; ++i) pixels[channels*i+channel] = bytes[start+i];
          start += size;
        }
        gl.activeTexture(gl.TEXTURE0 + plane);
        gl.texSubImage2D(gl.TEXTURE_2D, 0, x*512, y*512, w, h, channels === 2 ? gl.RG : gl.RGBA, gl.UNSIGNED_BYTE, pixels);
      }
    }

    function paint({ width, height, frame, scale, curved }) {
      if (canvas.width !== width) canvas.width = width;
      if (canvas.height !== height) canvas.height = height;
      gl.viewport(0, 0, width, height);
      gl.uniform4fv(location('frame'), frame);
      gl.uniform1f(location('scale'), scale);
      gl.uniform1i(location('curved'), curved);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    }

    // Fence just the first small frames. Timing drawArrays alone measures
    // command submission, even on a very slow software rasterizer.
    function calibrate() {
      const pixel = new Uint8Array(4), times = [];
      for (let i = 0; i < 3; i++) {
        const start = performance.now();
        paint({ width: 512, height: 512, scale: 4, curved: true, frame: [.35, .25, .25, .5] });
        gl.readPixels(255, 255, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
        if (i) times.push(performance.now() - start);
      }
      if (gl.getError() !== gl.NO_ERROR || pixel[3] !== 255) throw Error('WebGL drawing failed');
      const ms = Math.min(...times);
      canvas.dataset.sampleMs = ms.toFixed(2);
      measured = true;
      // WebKit can mask a software renderer as "Apple GPU". If the
      // tile cost could add up to a slow full view, fence the first
      // large batch as well. Fast devices never pay that extra readback.
      checkView = ms >= 3;
      if (ms > (software ? 20 : 40)) throw Error('Slow WebGL drawing');
    }

    async function load(endpoint, revision, signal) {
      const get = async (x, y) => {
        const url = endpoint + '?' + new URLSearchParams({ view: 'relief', rev: revision, kind: 'fields', x, y });
        const tile = await read(await context.fetch(url, { signal }), x, y, revision);
        if (signal.aborted) throw Error('Replaced');
        return tile;
      };
      const first = await get(0, 0);
      allocate(first.meta);
      upload(first);
      const { width, height } = first.meta;
      const blocks = [];
      for (let y = 0; y*512 < height; y++) {
        for (let x = 0; x*512 < width; x++) if (x || y) blocks.push([x, y]);
      }
      async function worker() {
        while (blocks.length && !signal.aborted) upload(await get(...blocks.pop()));
      }
      await Promise.all(Array.from({ length: Math.min(4, blocks.length) }, worker));
      if (signal.aborted) throw Error('Replaced');
      if (!measured) {
        try { calibrate(); }
        catch (error) { failed = true; throw error; }
      }
      if (gl.getError() !== gl.NO_ERROR) throw Error('Texture upload failed');
      return width;
    }

    function prepare(endpoint, revision) {
      const key = endpoint + ':' + revision;
      if (pending?.key === key) return pending.promise;
      cancel();
      loaded = '';
      try { init(); }
      catch (error) { failed = true; throw error; }
      const controller = new AbortController();
      pending = { key, controller, promise: load(endpoint, revision, controller.signal)
        .then(width => {
          if (!controller.signal.aborted) loaded = key;
          return width;
        }) };
      return pending.promise;
    }

    function draw(batch, projection, columns, fitted, dpr) {
      const first = batch.tiles[0], end = batch.tiles[batch.tiles.length-1];
      const width = end.left + end.width - first.left, height = end.top + end.height - first.top;
      const ratio = Math.min(1, Math.max(.5, dpr*fitted.width/batch.width));
      const w = Math.ceil(width*batch.width*ratio), h = Math.ceil(height*batch.height*ratio);
      if (w*h > 16*1024*1024 || Math.max(w,h) > gl.getParameter(gl.MAX_RENDERBUFFER_SIZE)) throw Error('Canvas size');
      last = { width:w, height:h, frame:[first.left+batch.offset, first.top, width, height],
        scale:batch.width/columns, curved:projection === 'equal-earth' };
      if (checkView && w*h >= 1024*1024) {
        checkView = false;
        const start = performance.now();
        paint(last);
        gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
        if (performance.now() - start > 80) {
          failed = true;
          throw Error('Slow full view');
        }
      } else {
        paint(last);
      }
      if (gl.isContextLost() || gl.drawingBufferWidth !== w || gl.drawingBufferHeight !== h) throw Error('Lost drawing');
      Object.assign(canvas.style, { position:'absolute', left:first.left*100+'%', top:first.top*100+'%',
        width:width*100+'%', height:height*100+'%' });
      return canvas;
    }

    function cancel() {
      if (pending && loaded !== pending.key) {
        pending.controller.abort();
        pending = null;
      }
      last = null;
    }
    function reset() {
      loaded = '';
      cancel();
      if (canvas) canvas.removeEventListener('webglcontextlost', lost);
      gl?.getExtension('WEBGL_lose_context')?.loseContext();
      gl = canvas = program = null;
      textures = []; locations = {}; measured = false;
    }
    function reject(key) {
      if (gl?.isContextLost()) failed = true;
      rejected = key;
      reset();
    }
    function lost() {
      failed = true;
      reset();
      refresh();
    }
    function visibility() {
      if (last && !doc.hidden && canvas?.isConnected) paint(last);
    }
    function changed() {
      if (preference() === mode) return;
      mode = preference();
      failed = false; rejected = '';
      reset();
      refresh();
    }
    doc.addEventListener('visibilitychange', visibility);
    root.addEventListener('atlas:preferences-changed', changed);
    function dispose() {
      doc.removeEventListener('visibilitychange', visibility);
      root.removeEventListener('atlas:preferences-changed', changed);
      reset();
    }
    return { enabled, prepare, draw, reject, cancel, dispose };
  }

  root.AtlasMapGpu = Object.freeze({ create });
}(globalThis));
