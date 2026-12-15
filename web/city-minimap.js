import {tileBox} from './cartovox-city-tiles.js';

export function cityOverview(view, editor) {
  return {
    listen(refresh, move) {
      let style;
      view.addEventListener('tile', () => {
        if (style !== view.style) { style = view.style; refresh(); }
      });
      view.addEventListener('viewport', move);
      editor.addEventListener('change', refresh);
      view.host.addEventListener('canvas-filter', refresh);
    },
    async render() {
      if (!view.header) return null;
      const {box} = tileBox(view.header, 0, 0, 0);
      const {bitmap} = await view.pool.run('tile',
        {z: 0, x: 0, y: 0, style: view.style, labels: false}, {priority: -1});
      return {box, image: bitmap};
    }
  };
}
