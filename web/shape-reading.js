/* Exact native totals between gestures. During a move only the selected
   samples change. The climate field belongs to one server revision. */
(function (root) {
  'use strict';
  const rad = Math.PI / 180;
  const unpack = data => new Int16Array(Uint8Array.from(atob(data), c => c.charCodeAt(0)).buffer);
  const colours = ['#466dbe','#6da5d1','#91c5c5','#b7cc8d','#efc660','#ea9053','#c94b38'];
  const rgb = colours.map(hex => [1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)));
  const band = (lat,cuts) => (lat < 0 ? 3 : 0) + Number(Math.abs(lat)>=cuts[0]) + Number(Math.abs(lat)>=cuts[1]);
  const sum = a => a.reduce((x,y)=>x+y,0);
  const size = km => Math.round(km).toLocaleString(document.documentElement.lang)+' km²';
  const location = v => Math.hypot(...v) < 1e-7 ? '—' :
    [Math.atan2(v[2], Math.hypot(v[0],v[1]))/rad, Math.atan2(v[1],v[0])/rad]
      .map(n=>n.toFixed(1)+'°').join(' / ');

  function create({s,el,t,on,request,map}) {
    const tint = el('tint');
    const fields = new WeakMap();
    let timer, serial=0;
    on(tint,'change',request);

    function changed(view) {
      clearTimeout(timer);
      const id = ++serial;
      timer = setTimeout(async () => {
        if (s.busy || id !== serial || s.view !== view) return;
        try {
          const result = await s.client.read({climate:true});
          if (!result || s.busy || id !== serial || s.view !== view) return;
          view.reading.refined = result.heat;
          fields.delete(view);
          request();
        } catch { /* The immediate light estimate remains labelled as such. */ }
      }, 500);
    }

    function field(view) {
      if (!fields.has(view)) {
        const data = view.reading;
        const heat = unpack(data.refined || data.heat);
        const heights = unpack(data.height_m);
        const colour = (lon, lat, height) => {
          const x = Math.floor((lon+180)/360*data.width)%data.width;
          const y = Math.min(data.height-1,Math.floor((90-lat)/180*data.height));
          const degrees = heat[y*data.width+x] - data.lapse * Math.max(0,height)/1000;
          return Math.max(0,Math.min(6,Math.floor((degrees+12)/8)));
        };
        fields.set(view,{heights,colour,data});
      }
      return fields.get(view);
    }

    function picture(img,view,labels) {
      if (!tint.checked || !labels || !view?.reading) return img;
      const f=field(view);
      if (f.texture) return f.texture;
      const c=document.createElement('canvas');
      c.width=labels.width; c.height=labels.height;
      const g=c.getContext('2d');
      g.drawImage(img,0,0);
      const pixels=g.getImageData(0,0,c.width,c.height);
      for (let i=0;i<labels.data.length;i++) {
        if (!(labels.data[i]&0xffffff)) continue;
        const lon=((i%c.width)+.5)*360/c.width-180, lat=90-(Math.floor(i/c.width)+.5)*180/c.height;
        const paint=rgb[f.colour(lon,lat,f.heights[i])];
        for(let j=0;j<3;j++) pixels.data[i*4+j]=.45*pixels.data[i*4+j]+.55*paint[j];
      }
      g.putImageData(pixels,0,0);
      return f.texture=c;
    }

    function guides(data) {
      if (!tint.checked) return;
      const g=map.ctx;
      g.save();
      g.globalAlpha=.65;
      g.strokeStyle=getComputedStyle(el('map')).getPropertyValue('--ink');
      for (const lat of [0,...data.lines,...data.lines.map(n=>-n)]) {
        g.setLineDash(lat ? [4,4] : []);
        g.beginPath();
        let last;
        for(let i=0;i<=360;i++) {
          const p=map.project([map.centre[0]+i-180,lat]);
          if (p) {
            if (last && Math.abs(last[0]-p[0])<map.scale) g.lineTo(...p);
            else g.moveTo(...p);
          }
          last=p;
        }
        g.stroke();
      }
      g.restore();
    }

    function report(view,parts,op,move,samples,copying) {
      if (!view?.reading) return;
      const {data,colour,heights}=field(view);
      guides(data);
      const total=data.bands.slice(), group=Array(6).fill(0), vector=[0,0,0];
      const moving=op && (copying || op.turn_udeg || op.scale_ppm!==1000000 ||
        op.pivot.some((n,i)=>n!==op.destination[i]));
      let south=90,north=-90,area=0;
      for (const p of parts) {
        area+=sum(p.bands);
        if (moving) {
          if (!copying) p.bands.forEach((a,i)=>{total[i]-=a;});
        } else {
          p.bands.forEach((a,i)=>{group[i]+=a;});
          p.moment.forEach((v,i)=>{vector[i]+=v;});
          const h=view.frame.height;
          north=Math.max(north,90-(p.extent[1]+.5)*180/h);
          south=Math.min(south,90-(p.extent[3]+.5)*180/h);
        }
      }
      const g=map.ctx;
      g.save();
      g.globalAlpha=.9;
      const accent=getComputedStyle(el('map')).getPropertyValue('--accent');
      for (const sample of samples) {
        const q=move(sample.v);
        if (!q) continue;
        const lat=Math.asin(Math.min(1,Math.max(-1,q[2])))/rad, lon=Math.atan2(q[1],q[0])/rad;
        if (moving) {
          north=Math.max(north,lat); south=Math.min(south,lat);
          group[band(lat,data.cuts)]+=sample.weight;
          for(let j=0;j<3;j++) vector[j]+=q[j]*sample.weight;
        }
        const pos=map.project([lon,lat]);
        if (!pos) continue;
        g.fillStyle=tint.checked ? colours[colour(lon,lat,heights[sample.index])] : accent;
        const r=samples.length<40 ? 4 : 1.5;
        g.fillRect(pos[0]-r,pos[1]-r,2*r,2*r);
      }
      g.restore();
      if (moving) {
        const factor=area*(op.scale_ppm/1e6)**2/(sum(group)||1);
        for(let i=0;i<6;i++) total[i]+=group[i]*=factor;
      }
      function shares(values) {
        const all=sum(values)||1;
        return values.map(n=>Math.round(n*100/all)+'%');
      }
      const rows=shares(total), picked=shares(group);
      const text=(id,value)=>{
        if(el(id).textContent!==value) el(id).textContent=value;
      };
      const latText=(a,b)=>a.toFixed(1)+'°…'+b.toFixed(1)+'°';
      const centre=data.centre ? data.centre.slice().reverse().map(n=>n.toFixed(1)+'°').join(' / ') : '—';
      text('world-area',size(sum(total)) + (!moving && data.extent.length ?
        ' · '+latText(...data.extent)+' · '+centre : ''));
      el('picked-area').hidden=!area;
      if (area) text('picked-area',size(sum(group))+' · '+latText(south,north)+' · '+location(vector));
      const [a,b]=data.cuts.map(n=>Number(n.toFixed(2)));
      const ranges=['0–'+a,a+'–'+b,b+'–90'];
      for (let j=0;j<3;j++) {
        const row=v=>v[j]+' / '+v[j+3];
        text('band-'+j,ranges[j]+'°   '+row(rows)+(area?'   ·   '+row(picked):''));
      }
      text('heat-note', (data.fixed ? t('Fixed light')+' · ' : '') +
        (data.refined ? t('Rough climate') : t('Light estimate'))+
        (moving ? ' · '+t('Approximate area before overlaps') : ''));
      el('heat-note').dataset.refined=String(Boolean(data.refined));
    }
    return {changed,picture,report,dispose(){serial++;clearTimeout(timer);}};
  }
  root.AtlasShapeReading={create};
}(globalThis));
