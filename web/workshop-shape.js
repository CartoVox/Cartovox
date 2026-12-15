/* Workshop coordinates are km from the middle of the sheet. Both the
   keyboard and the pointer commit signed integer metres. */
(function (root) {
  'use strict';
  function key(card) {
    if (!card.system) return JSON.stringify(['workshop',card]);
    const {rings,clock,star,habitat_mode,planet}=card.system;
    const floor=rings.find(row=>row.id===card.band);
    const orbits=rings.map(row=>[row.id,row.plane,row.radius_km,row.width_km,row.tilt_deg,
      row.settings.ring_radius_km,row.settings.flat_height_km]);
    return JSON.stringify([card.workshop,card.band,floor.seed,floor.detail,floor.settings,star,clock,
      habitat_mode,orbits,planet?.radius_km,planet?.day_length_hours]);
  }
  const saved = card => root.AtlasWorkshopRows?.()?.find(row => row.key === key(card));
  function accepted(card) {
    const row = saved(card);
    return row?.useEdits ? row : null;
  }

  async function open(opener,card,done) {
    await root.AtlasLoadShape();
    if (!opener.isConnected) return;
    const row = saved(card) || {key:key(card)};
    root.AtlasShapeEditor.workshop({currentTarget:opener},{card,row,done});
  }

  const metres = p => p.map(x=>Math.round(x*1000));
  const km = p => p.map(x=>x/1000);
  function create({s,el,t,on,request}) {
    const canvas=el('map'), ctx=canvas.getContext('2d');
    let centre=[0,0], zoom=1;
    const frame = () => s.base.frame;
    const scale = () => zoom*Math.min(canvas.width/frame().span[0],canvas.height/frame().span[1]);
    function near(value,i) {
      const size=frame().span[i];
      return frame().wrap[i] ? value-Math.floor(value/size+.5)*size : value;
    }
    const fit = (v,i) => Math.max(-frame().span[i]/2, Math.min(frame().span[i]/2,near(v,i)));
    function stretch(y,dy=0) {
      const {scale,span}=frame();
      if (!scale) return 1;
      const h=scale.length, n=Math.max(1,Math.ceil(Math.abs(dy)*h/span[1]));
      let sum=0;
      for (let j=0;j<n;j++) {
        const row=(.5-(y+dy*(j+.5)/n)/span[1])*h-.5;
        const i=Math.floor(row), k=((i%h)+h)%h;
        sum+=scale[k]+(scale[(k+1)%h]-scale[k])*(row-i);
      }
      return sum/n;
    }
    function nudge([x,y],bearing,step) {
      const angle=bearing*Math.PI/180;
      return [x+step*Math.sin(angle)/stretch(y),y+step*Math.cos(angle)].map(near);
    }
    function delta(a,b) { return a.map((x,i)=>near(x-b[i],i)); }
    const map = {
      ctx, delta, globe:false, get centre(){return centre;}, get zoom(){return zoom;},
      get scale(){return 180*scale();},
      centreOn(p,z=zoom){ centre=p.map(fit); zoom=Math.min(128,Math.max(1,z)); },
      reset(){zoom=1; centre=[0,0];},
      project([x,y]) { return [canvas.width/2+(x-centre[0])*scale(),canvas.height/2-(y-centre[1])*scale()]; },
      pick(i,j) {
        const p=[centre[0]+(i-canvas.width/2)/scale(),centre[1]-(j-canvas.height/2)/scale()];
        if (p.some((v,i)=>Math.abs(v)>=frame().span[i]/2)) return null;
        return p;
      },
      draw(img) {
        canvas.width=canvas.clientWidth;
        canvas.height=canvas.clientHeight;
        const [w,h]=frame().span;
        ctx.imageSmoothingEnabled=zoom<3;
        ctx.drawImage(img,...map.project([-w/2,h/2]),w*scale(),h*scale());
      },
    };
    const saved=[];
    const fields = {x:t('X (km)'),y:t('Y (km)'),lon:t('X (km)'),lat:t('Y (km)'),
      px:t('Pivot X (km)'),py:t('Pivot Y (km)'),step:t('Nudge (km)'),grid:t('Grid (km)')};
    function label(node,text) {
      const original=node.textContent, title=node.title;
      saved.push(()=>{node.textContent=original;node.title=title;});
      node.textContent=text;
      node.title=text;
    }
    for (const [id,text] of Object.entries(fields)) {
      const node=el(id);
      const {min,max,value,title}=node;
      saved.push(()=>Object.assign(node,{min,max,value,title}));
      label(node.previousElementSibling,text);
      node.title=text;
      node.value=0;
      if (id!=='step' && id!=='grid') node.removeAttribute('min');
      node.removeAttribute('max');
    }
    el('globe').hidden=true;
    const note=t('Estimated warmth from light and height');
    label(el('reading').querySelector('summary'),t('Land by warmth'));
    const title=el('tint').title;
    el('tint').title=note;
    on(el('tint'),'change',request);
    const reading = {
      changed(view) {
        if (!Number(el('step').value)) {
          const cell=frame().span[1]/frame().height;
          el('step').value=+cell.toFixed(3);
          el('grid').value=+(cell*5).toFixed(3);
        }
        for (const v of new Set([view,s.base])) {
          const picture=new Image();
          picture.onload=()=>{
            const layer=document.createElement('canvas');
            layer.width=picture.width; layer.height=picture.height;
            const c=layer.getContext('2d');
            c.drawImage(picture,0,0);
            const image=c.getImageData(0,0,layer.width,layer.height);
            const data=image.data;
            v.light=new Uint8Array(data.length/4);
            for (let i=0;i<data.length;i+=4) {
              v.light[i/4]=data[i];
              const heat=data[i+1];
              data[i+3]=data[i+2]?175:0;
              data[i]=heat; data[i+1]=160; data[i+2]=255-heat;
            }
            c.putImageData(image,0,0);
            v.layer=layer;
            request();
          };
          picture.src=v.reading.texture;
        }
      },
      picture(img,view) {
        if (!el('tint').checked || !view.layer) return img;
        if (!view.tint) {
          const layer=document.createElement('canvas');
          layer.width=img.width; layer.height=img.height;
          const c=layer.getContext('2d');
          c.drawImage(img,0,0); c.drawImage(view.layer,0,0,img.width,img.height);
          view.tint=layer;
        }
        return view.tint;
      },
      report(view,selection,op,transform,sample) {
        const bands=view.reading.bands, names=[t('Cold'),t('Mild'),t('Warm')];
        const format=value=>Math.round(value).toLocaleString(document.documentElement.lang);
        el('heat-note').textContent=note;
        bands.forEach((area,i)=>{el('band-'+i).textContent=names[i]+' · '+format(area)+' km²';});
        el('world-area').textContent=format(bands.reduce((a,b)=>a+b,0))+' km²';
        el('picked-area').hidden=!op;
        if (!op) return;
        const [x,y]=km(op.destination), [w,h]=frame().span;
        const [u,v]=km(op.pivot), angle=op.turn_udeg*Math.PI/180e6;
        const co=Math.cos(angle)*op.scale_ppm/1e6, si=Math.sin(angle)*op.scale_ppm/1e6;
        ctx.fillStyle=getComputedStyle(canvas).getPropertyValue('--accent');
        let light=0, count=0;
        for (const p of sample) {
          const [dx,b]=delta(p,[u,v]);
          const a=dx*stretch(v,b), north=co*b-si*a;
          const q=[x+(co*a+si*b)/stretch(y,north),y+north].map(near);
          const [i,j]=map.project(q);
          ctx.fillRect(i-1,j-1,3,3);
          if (view.light) {
            const index=Math.floor((.5-q[1]/h)*view.layer.height)*view.layer.width+Math.floor((q[0]/w+.5)*view.layer.width);
            light+=view.light[index]||0; count++;
          }
        }
        const band=frame().scale ? (Math.abs(y)<h/4?t('Outer wall'):t('Inner wall'))
          : frame().geometry==='ringworld' ? format(h/2-Math.abs(y))+' km'
          : format(Math.abs(Math.hypot(x,y)-view.reading.path))+' km';
        el('picked-area').textContent=band+' · '+names[Math.min(2,Math.floor(light/Math.max(1,count)/85))];
      },
      dispose() {
        saved.forEach(restore=>restore());
        el('tint').title=title;
        el('globe').hidden=false;
      },
    };
    return {map,reading,delta,nudge,metres,km,near,stretch,
      anchor:(x,y,w,h)=>[((x+.5)/w-.5)*frame().span[0],(.5-(y+.5)/h)*frame().span[1]],
      cell:(x,y,w,h)=>[Math.floor((x/frame().span[0]+.5)*w),Math.floor((.5-y/frame().span[1])*h)]};
  }
  root.AtlasWorkshopShape={open,accepted,create};
}(globalThis));
