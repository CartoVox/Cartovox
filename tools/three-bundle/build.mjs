// Builds web/vendor/three.min.js once; the result is committed like atlas-editor.min.js.
//   cd tools/three-bundle && npm ci && npm run build
// three.js ships only as ES modules since r160. The app loads classic scripts
// that read a global THREE, so this wraps the parts it uses in one IIFE.
import { build } from 'esbuild';
import { readFileSync } from 'node:fs';

const { version } = JSON.parse(readFileSync(new URL('./node_modules/three/package.json', import.meta.url)));

await build({
  entryPoints: ['entry.js'],
  bundle: true,
  minify: true,
  format: 'iife',
  target: ['es2020'],
  legalComments: 'none',
  outfile: '../../web/vendor/three.min.js',
  banner: { js: `/*! three.js r${version.split('.')[1]} (three@${version}). MIT licence, copyright 2010-2026 three.js authors. Built from tools/three-bundle/entry.js. */` },
  footer: { js: 'if (typeof module === "object" && module.exports) module.exports = globalThis.THREE;' },
});
console.log(`built web/vendor/three.min.js from three@${version}`);
