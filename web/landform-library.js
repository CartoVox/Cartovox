/* The measured landforms and real island outlines (web/assets/landforms/library.json).

   The file is the small stamps tools/cut_landform_stamps.py cut from NOAA
   ETOPO 2022 and Natural Earth. This script only reads that file: it never
   calls NOAA. Each heightfield is zlib-compressed signed 16-bit metres, which
   the browser inflates and hands to the sculpt engine as
   globalThis.AtlasLandformLibrary before a stamp is placed. */
(function attachAtlasLandformLibrary(root) {
  'use strict';

  async function load() {
    const response = await fetch('/assets/landforms/library.json');
    if (!response.ok) return null;
    const library = await response.json();
    const grids = {};
    for (const item of library.landforms || []) {
      const binary = atob(item.relief);
      const raw = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i += 1) raw[i] = binary.charCodeAt(i);
      const stream = new Blob([raw]).stream().pipeThrough(new DecompressionStream('deflate'));
      const bytes = new Uint8Array(await new Response(stream).arrayBuffer());
      const aligned = bytes.byteOffset % 2 ? bytes.slice() : bytes;
      const view = new Int16Array(aligned.buffer, aligned.byteOffset, item.rows * item.cols);
      grids[item.id] = { rows: item.rows, cols: item.cols, values: Float64Array.from(view) };
    }
    root.AtlasLandformLibrary = { ...library, grids };
    return root.AtlasLandformLibrary;
  }

  root.AtlasLandformLibraryReady = load().catch(() => null);
}(typeof globalThis !== 'undefined' ? globalThis : this));
