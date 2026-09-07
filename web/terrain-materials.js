/* Local, deterministic surface finish. No downloaded textures or scene assets. */
(function (root) {
  'use strict';
  function terrain(T, result, settings) {
    const material = new T.MeshStandardMaterial({vertexColors: true, roughness: .91, metalness: 0});
    if (!settings.derivatives) return material;
    material.extensions = {derivatives: true};
    material.userData.edges = {value: settings.grid && result.surface === 'voxel' ? 1 : 0};
    material.userData.texture = {value: settings.texture};
    material.userData.atmosphere = {value: settings.atmosphere && result.surface === 'planet' ? 1 : 0};
    material.onBeforeCompile = shader => {
      Object.assign(shader.uniforms, {terrainAtmosphere: material.userData.atmosphere, terrainEdges: material.userData.edges, terrainTexture: material.userData.texture,
        terrainScale: {value: new T.Vector3(result.cell, result.quantum, result.cell)},
        terrainOrigin: {value: new T.Vector3(result.width / 2, 0, result.depth / 2)}});
      shader.vertexShader = 'varying vec3 vTerrainPosition; varying vec3 vTerrainNormal;\n' + shader.vertexShader;
      shader.vertexShader = shader.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvTerrainPosition = position; vTerrainNormal = normal;');
      shader.fragmentShader = `uniform float terrainEdges; uniform float terrainTexture; uniform float terrainAtmosphere;
        uniform vec3 terrainScale; uniform vec3 terrainOrigin;
        varying vec3 vTerrainPosition; varying vec3 vTerrainNormal;
        float grain(vec3 p) { return sin(p.x * 3.7 + sin(p.z * 2.3)) * sin(p.y * 4.1 + p.z * 5.9); }
        ` + shader.fragmentShader;
      // Band-limit the finish at distant zooms to avoid shimmer. This adds a
      // material grain, never invented elevation or geographic information.
      shader.fragmentShader = shader.fragmentShader.replace('#include <color_fragment>', `#include <color_fragment>
        float footprint = length(fwidth(vTerrainPosition));
        float finish = grain(vTerrainPosition * 2.0) * (1.0 - smoothstep(0.15, 0.8, footprint));
        diffuseColor.rgb *= 1.0 + finish * terrainTexture * 0.12;`);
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
  function atmosphere(T, radius, sun) {
    return new T.Mesh(new T.SphereGeometry(radius * 1.035, 96, 48), new T.ShaderMaterial({
      uniforms: {sunDirection: {value: sun.position.clone().normalize()}},
      vertexShader: `varying vec3 vNormal; varying vec3 vWorld;
        void main() { vNormal = normalize(mat3(modelMatrix) * normal);
          vWorld = (modelMatrix * vec4(position, 1.0)).xyz;
          gl_Position = projectionMatrix * viewMatrix * vec4(vWorld, 1.0); }`,
      fragmentShader: `uniform vec3 sunDirection; varying vec3 vNormal; varying vec3 vWorld;
        void main() { vec3 viewDirection = normalize(cameraPosition - vWorld);
          float rim = pow(1.0 - abs(dot(viewDirection, normalize(vNormal))), 3.5);
          float daylight = 0.25 + 0.75 * smoothstep(-0.35, 0.5, dot(normalize(vNormal), sunDirection));
          gl_FragColor = vec4(vec3(0.16, 0.46, 0.78), rim * daylight * 0.58); }`,
      transparent: true, blending: T.AdditiveBlending, side: T.BackSide, depthWrite: false,
    }));
  }
  root.AtlasTerrainMaterials = Object.freeze({terrain, atmosphere});
}(globalThis));
