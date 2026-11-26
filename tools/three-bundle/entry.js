// three.js as the app reads it: one global THREE holding only what the planet
// globe (web/globe.js), the 3D terrain viewer (web/voxels.js,
// web/terrain-materials.js) and Explore in 3D (web/flythrough.js) use. Name a
// class here before using it there;
// tests/test_three_bundle.py checks every THREE.X / T.X those files read.
// A plain object, not the module namespace, so tests can wrap WebGLRenderer.
import {
  REVISION, WebGLRenderer, Scene, Group, Mesh, Raycaster,
  PerspectiveCamera, OrthographicCamera,
  AmbientLight, HemisphereLight, DirectionalLight,
  MeshStandardMaterial, MeshBasicMaterial, ShaderMaterial,
  BufferGeometry, BufferAttribute, BoxGeometry, PlaneGeometry, RingGeometry, SphereGeometry,
  Texture, CanvasTexture, DataTexture, TextureLoader, Fog,
  Color, Vector2, Vector3, Quaternion, Matrix3, Matrix4, MathUtils,
  SRGBColorSpace, LinearSRGBColorSpace, NoColorSpace, ACESFilmicToneMapping, PCFShadowMap,
  RGBAFormat, RepeatWrapping, ClampToEdgeWrapping,
  NearestFilter, LinearFilter, LinearMipmapLinearFilter,
  FrontSide, BackSide, DoubleSide, AdditiveBlending,
} from 'three';

const THREE = {
  REVISION, WebGLRenderer, Scene, Group, Mesh, Raycaster,
  PerspectiveCamera, OrthographicCamera,
  AmbientLight, HemisphereLight, DirectionalLight,
  MeshStandardMaterial, MeshBasicMaterial, ShaderMaterial,
  BufferGeometry, BufferAttribute, BoxGeometry, PlaneGeometry, RingGeometry, SphereGeometry,
  Texture, CanvasTexture, DataTexture, TextureLoader, Fog,
  Color, Vector2, Vector3, Quaternion, Matrix3, Matrix4, MathUtils,
  SRGBColorSpace, LinearSRGBColorSpace, NoColorSpace, ACESFilmicToneMapping, PCFShadowMap,
  RGBAFormat, RepeatWrapping, ClampToEdgeWrapping,
  NearestFilter, LinearFilter, LinearMipmapLinearFilter,
  FrontSide, BackSide, DoubleSide, AdditiveBlending,
};
globalThis.THREE = THREE;
