// Builds web/vendor/atlas-editor.min.js once; the result is committed like three.min.js.
//   cd tools/atlas-editor && npm install && npm run build
import { build } from 'esbuild';
import { readFileSync } from 'node:fs';

const versions = ['prosemirror-model', 'prosemirror-state', 'prosemirror-view',
  'prosemirror-markdown', 'markdown-it'].map(name => {
  const pkg = JSON.parse(readFileSync(new URL(`./node_modules/${name}/package.json`, import.meta.url)));
  return `${name}@${pkg.version}`;
}).join(', ');

await build({
  entryPoints: ['entry.js'],
  bundle: true,
  minify: true,
  format: 'iife',
  globalName: 'AtlasEditorKit',
  target: ['es2020'],
  legalComments: 'none',
  outfile: '../../web/vendor/atlas-editor.min.js',
  banner: { js: `/*! Atlas Studio manuscript editor kit. MIT-licensed components: ${versions} (ProseMirror by Marijn Haverbeke; markdown-it by Vitaly Puzrin and Alex Kocharin). Built from tools/atlas-editor/entry.js. */` },
  footer: { js: 'if (typeof module === "object" && module.exports) module.exports = AtlasEditorKit;' },
});
console.log('built web/vendor/atlas-editor.min.js');
