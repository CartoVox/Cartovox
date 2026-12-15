/* A movable equirectangular sheet and an orthographic view of the same
   cell-centred grid. Geographic picks never use the thumbnail's pixel size. */
(function (root) {
  'use strict';
  const rad = Math.PI / 180;
  const wrap = x => ((x + 180) % 360 + 360) % 360 - 180;
  const clamp = y => Math.min(90, Math.max(-90, y));
  function create(canvas) {
    let x = 0, y = 0, zoom = 1, globe = false, texture;
    const ctx = canvas.getContext('2d');
    const scale = () => Math.min(canvas.width / (globe ? 1 : 2), canvas.height) * zoom;
    function project([lon, lat]) {
      const u = wrap(lon - x), v = lat - y;
      const s = scale() / 2;
      let a = u / 90, b = v / 90;
      if (globe) {
        const c = Math.cos(lat * rad), z = c * Math.cos(u * rad);
        if (z * Math.cos(y * rad) + Math.sin(lat * rad) * Math.sin(y * rad) < 0) return null;
        a = c * Math.sin(u * rad);
        b = Math.sin(lat * rad) * Math.cos(y * rad) - z * Math.sin(y * rad);
      }
      return [canvas.width / 2 + s * a, canvas.height / 2 - s * b];
    }
    function pick(i, j) {
      const a = (2 * i - canvas.width) / scale(), b = (canvas.height - 2 * j) / scale();
      if (!globe) {
        const lat = y + b * 90;
        return Math.abs(lat) > 90 || (zoom === 1 && Math.abs(a) > 2) ? null : [wrap(x + a * 90), lat];
      }
      const r = 1 - a*a - b*b;
      if (r < 0) return null;
      const z = Math.sqrt(r), c = Math.cos(y*rad), s = Math.sin(y*rad);
      return [wrap(x + Math.atan2(a, z*c - b*s)/rad), Math.asin(Math.min(1,Math.max(-1,z*s+b*c)))/rad];
    }
    function draw(img) {
      if (!(img?.naturalWidth ?? img?.width)) return;
      const w = canvas.clientWidth, h = canvas.clientHeight;
      if (!w || !h) return;
      canvas.width = w;
      canvas.height = h;
      if (!globe) {
        const k = scale();
        const left = w/2 - k - k*x/180, top = h/2 - k/2 + k*y/180;
        for (const i of zoom === 1 ? [0] : [-1,0,1]) ctx.drawImage(img,left+i*2*k,top,k*2,k);
        return;
      }
      if (texture?.img !== img) {
        const buffer = document.createElement('canvas');
        buffer.width = img.width;
        buffer.height = img.height;
        const dc = buffer.getContext('2d');
        dc.drawImage(img,0,0);
        texture = {img, pixels:new Uint32Array(dc.getImageData(0,0,img.width,img.height).data.buffer)};
      }
      const image = ctx.createImageData(w,h), pixels = new Uint32Array(image.data.buffer);
      for (let j=0; j<h; j++) for (let i=0; i<w; i++) {
        const p = pick(i+.5,j+.5);
        if (p) pixels[j*w+i] = texture.pixels[Math.min(img.height-1,Math.floor((90-p[1])*img.height/180))*img.width+
          Math.floor((p[0]+180)*img.width/360)];
      }
      ctx.putImageData(image,0,0);
    }
    return {draw, pick, project, ctx, get globe(){return globe;}, get zoom(){return zoom;},
      get centre(){return [x,y];}, get scale(){return scale();},
      toggle(){globe=!globe;}, reset(){x=y=0;zoom=1;},
      centreOn(p,k=zoom){x=wrap(p[0]);y=clamp(p[1]);zoom=Math.min(128,Math.max(1,k));},
    };
  }
  root.AtlasShapeMap = {create,wrap,clamp};
}(globalThis));
