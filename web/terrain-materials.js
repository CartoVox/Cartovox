/* Local, deterministic surface finish. No downloaded textures or scene assets.
   WebGL2 only: derivatives and textureGrad are core, and the sRGB colour plate
   is decoded by the sampler, so the shader reads linear colour directly. */
(function (root) {
  'use strict';
  function terrain(T, result, settings) {
    const material = new T.MeshStandardMaterial({vertexColors: true, roughness: .91, metalness: 0});
    const colours = result.surfaceColour;
    let map=null;
    if(colours && Math.max(colours.width,colours.height)<=(settings.maxTextureSize||Infinity)){
      map=new T.DataTexture(colours.pixels,colours.width,colours.height,T.RGBAFormat);
      map.colorSpace=T.SRGBColorSpace;
      map.wrapS=map.wrapT=T.ClampToEdgeWrapping;
      map.magFilter=colours.categorical?T.NearestFilter:T.LinearFilter;
      map.generateMipmaps=true;
      map.minFilter=T.LinearMipmapLinearFilter;
      map.anisotropy=settings.anisotropy||1;
      map.needsUpdate=true;
      material.vertexColors=false;
    }
    material.customProgramCacheKey=()=>JSON.stringify([result.surface,result.width,result.depth,
      map&&[colours.width,colours.height,colours.sourceWidth,colours.sourceHeight,colours.wrapX]]);
    material.userData.edges = {value: settings.grid && result.surface === 'voxel' ? 1 : 0};
    material.userData.texture = {value: settings.texture};
    material.userData.atmosphere = {value: settings.atmosphere && result.surface === 'planet' ? 1 : 0};
    // A uniform of its own, not material.map: three.js copies a material's
    // map onto its one shared shadow-depth material, which then sampled the
    // plate in every shadow pass and held each replaced plate on the GPU.
    material.userData.colourPlate = {value: map};
    material.onBeforeCompile = shader => {
      Object.assign(shader.uniforms, {terrainColour: material.userData.colourPlate,
        terrainAtmosphere: material.userData.atmosphere, terrainEdges: material.userData.edges, terrainTexture: material.userData.texture,
        terrainScale: {value: new T.Vector3(result.cell, result.quantum, result.cell)},
        terrainOrigin: {value: new T.Vector3(result.width / 2, 0, result.depth / 2)}});
      shader.vertexShader = 'varying vec3 vTerrainPosition; varying vec3 vTerrainNormal;\n' + shader.vertexShader;
      shader.vertexShader = shader.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvTerrainPosition = position; vTerrainNormal = normal;');
      if(map){
        // Fragment coordinates avoid another large UV buffer at maximum
        // detail and wrap correctly even on triangles crossing the dateline.
        // The gradients are taken before wrapping, so the seam keeps its mip.
        const uv=result.surface==='planet'
          ? 'vec3 direction = normalize(vTerrainPosition); vec2 surfaceUv = vec2(atan(direction.x, direction.z) / 6.28318530718 + 0.5, 0.5 - asin(clamp(direction.y, -1.0, 1.0)) / 3.14159265359);'
          : `vec2 surfaceUv = (vTerrainPosition.xz + vec2(${result.width/2}, ${result.depth/2})) / vec2(${result.width}, ${result.depth});`;
        shader.fragmentShader=shader.fragmentShader.replace('#include <map_fragment>', `${uv}
          vec2 du=dFdx(surfaceUv), dv=dFdy(surfaceUv);
          ${colours.wrapX?'du.x -= floor(du.x + 0.5); dv.x -= floor(dv.x + 0.5);':''}
          vec2 gridScale=vec2(${colours.sourceWidth}.0, ${colours.sourceHeight}.0)/vec2(${colours.width}.0, ${colours.height}.0);
          surfaceUv.x = ${colours.wrapX?'fract(surfaceUv.x)':'clamp(surfaceUv.x, 0.0, 1.0)'};
          vec2 sampleUv = (surfaceUv * vec2(${colours.sourceWidth}.0, ${colours.sourceHeight}.0) + 1.0) / vec2(${colours.width}.0, ${colours.height}.0);
          diffuseColor.rgb *= textureGrad(terrainColour, sampleUv, du * gridScale, dv * gridScale).rgb;`);
      }
      shader.fragmentShader = `${map ? 'uniform sampler2D terrainColour;' : ''}
        uniform float terrainEdges; uniform float terrainTexture; uniform float terrainAtmosphere;
        uniform vec3 terrainScale; uniform vec3 terrainOrigin;
        varying vec3 vTerrainPosition; varying vec3 vTerrainNormal;
        float grain(vec3 p) { return sin(p.x * 3.7 + sin(p.z * 2.3)) * sin(p.y * 4.1 + p.z * 5.9); }
        ` + shader.fragmentShader;
      // Band-limit the finish at distant zooms to avoid shimmer. This adds a
      // material grain, never invented elevation or geographic information.
      shader.fragmentShader = shader.fragmentShader.replace('#include <color_fragment>', `#include <color_fragment>
        float footprint = length(fwidth(vTerrainPosition * 2.0));
        float finish = grain(vTerrainPosition * 2.0) * (1.0 - smoothstep(0.06, 0.24, footprint));
        diffuseColor.rgb *= 1.0 + finish * terrainTexture * 0.12;`);
      // After tone mapping and the sRGB output transform, as before: edges
      // and the planet's horizon haze are drawn in display colour.
      shader.fragmentShader = shader.fragmentShader.replace('#include <dithering_fragment>', `
        vec3 coord = (vTerrainPosition + terrainOrigin) / terrainScale;
        vec3 gridDistance = abs(fract(coord - 0.5) - 0.5) / max(fwidth(coord), vec3(0.0001));
        vec3 axisNormal = abs(vTerrainNormal);
        float edge = axisNormal.y > 0.5 ? min(gridDistance.x, gridDistance.z)
          : (axisNormal.x > 0.5 ? min(gridDistance.y, gridDistance.z) : min(gridDistance.x, gridDistance.y));
        gl_FragColor.rgb *= mix(1.0, 0.86 + 0.14 * smoothstep(0.0, 1.0, edge), terrainEdges);
        float horizon = pow(1.0 - max(0.0, dot(normalize(vTerrainPosition), normalize(cameraPosition - vTerrainPosition))), 4.0);
        gl_FragColor.rgb = mix(gl_FragColor.rgb, vec3(0.24, 0.48, 0.67), horizon * terrainAtmosphere * 0.4);
        #include <dithering_fragment>`);
    };
    return material;
  }
  /* The air seen from inside its shell (back faces): strongest where the
     eye grazes the ground and fading to nothing at the top of the air, as
     the Planet card's globe draws it (web/globe.js). The old rim term was
     brightest at the shell's own silhouette, so the air read as a hard
     blue ring standing off the planet. */
  const AIR_SCALE = 1.035;
  function atmosphere(T, radius, sun) {
    return new T.Mesh(new T.SphereGeometry(radius * AIR_SCALE, 96, 48), new T.ShaderMaterial({
      uniforms: {sunDirection: {value: sun.position.clone().normalize()},
        limb: {value: Math.sqrt(1 - 1 / (AIR_SCALE * AIR_SCALE))}},
      vertexShader: `varying vec3 vNormal; varying vec3 vWorld;
        void main() { vNormal = normalize(mat3(modelMatrix) * normal);
          vWorld = (modelMatrix * vec4(position, 1.0)).xyz;
          gl_Position = projectionMatrix * viewMatrix * vec4(vWorld, 1.0); }`,
      fragmentShader: `uniform vec3 sunDirection; uniform float limb; varying vec3 vNormal; varying vec3 vWorld;
        void main() { vec3 viewDirection = normalize(cameraPosition - vWorld);
          float depth = clamp(-dot(viewDirection, normalize(vNormal)) / limb, 0.0, 1.0);
          float sun = dot(normalize(vNormal), sunDirection);
          float daylight = 0.2 + 0.8 * smoothstep(-0.35, 0.4, sun);
          vec3 colour = mix(vec3(0.42, 0.66, 1.0), vec3(1.0, 0.56, 0.3), exp(-pow((sun + 0.05) / 0.14, 2.0)) * 0.7);
          gl_FragColor = vec4(colour, pow(depth, 2.2) * daylight * 0.8); }`,
      transparent: true, blending: T.AdditiveBlending, side: T.BackSide, depthWrite: false,
    }));
  }
  root.AtlasTerrainMaterials = Object.freeze({terrain, atmosphere});
}(globalThis));
