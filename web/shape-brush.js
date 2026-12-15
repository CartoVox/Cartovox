/* A stroke stays here until pointer release or explicit keyboard commit.
   The brush ring is in ground kilometres on either view of the sphere. */
(function (root) {
  'use strict';
  function create({s, el, t, map, edit, on, click, micro, degrees, read, write,
                   number, request, key, arrows, nudge}) {
    let path = [];
    const ctx = map.ctx;
    const tool = () => el('tool').value;
    const cursor = () => read('x','y');
    const radius = () => s.workshop ? number('radius') : number('radius') / s.view.frame.radius_km * 180/Math.PI;

    const chain = () => tool() === 'archipelago';
    function settings() {
      const count = number('chain-count');
      const shelf = number('chain-shelf') / 100;
      return {look:el('chain-look').value, follow:path.length < 2 ? 'cluster' : el('chain-follow').value,
        count, seed:number('chain-seed'), min_size_km:number('chain-min'), max_size_km:number('chain-max'),
        spacing:number('chain-spacing'), shelf_amount:shelf, ...(shelf ? {shelf_m:number('chain-depth')} : {})};
    }

    function sync(off) {
      el('archipelago').hidden = !chain();
      el('radius').parentNode.hidden = el('hard').parentNode.hidden = chain();
      el('width').hidden = chain();
      el('chain-depth').disabled = !number('chain-shelf');
      const draw = tool() !== 'move';
      el('draw').hidden = !draw;
      el('brush-fields').disabled = off;
      el('height').parentNode.hidden = tool() !== 'add';
      el('depth').parentNode.hidden = tool() !== 'erase';
      if (!s.view || !draw) return;
      el('unpoint').disabled = !path.length;
      el('point').disabled = path.length >= 256;
      el('width').textContent = t('Width: {cells} cells · Points: {points}', {
        cells: (radius()*2*s.view.frame.height/(s.view.frame.span?.[1] || 180)).toLocaleString(document.documentElement.lang, {maximumFractionDigits:1}), points:path.length,
      });
    }

    function reset() {
      path = [];
      sync(s.busy || s.original);
      request();
    }
    function point(p) {
      const xy = micro(p);
      const last = path.at(-1);
      if (last && xy[0] === last[0] && xy[1] === last[1]) return;
      // Keep both endpoints of a long freehand gesture within the wire
      // budget. The native solver connects samples by great-circle arcs.
      if (path.length === 256) path = path.filter((_,i) => i%2 === 0 || i === 255);
      path.push(xy);
      write('x','y',p);
      sync(false);
      request();
    }
    function finish() {
      if (!s.view || s.busy || s.original) return;
      for (const field of el('brush-fields').querySelectorAll('input')) {
        if (field.disabled || field.closest('[hidden]')) continue;
        if (!field.value || !field.reportValidity()) return;
      }
      if (chain() && number('chain-max') < number('chain-min')) {
        el('status').textContent = t('An archipelago largest island cannot be smaller than its smallest');
        return;
      }
      if (!path.length) point(cursor());
      if (chain()) {
        edit({id:key(), kind:tool(), points:path.slice(), ...settings()});
        return;
      }
      edit({id:key(), kind:tool(), points:path.slice(), radius_m:Math.round(number('radius')*1000),
        hardness_ppm:Math.round(number('hard')*10000),
        height_m:tool() === 'add' ? number('height') : -number('depth')});
    }

    function outline(points) {
      let last = null;
      ctx.beginPath();
      for (const p of points) {
        const xy = map.project(p);
        if (xy) {
          const cut=s.workshop && last && s.view.frame.wrap.some((wrap,i)=>
            wrap && Math.abs(last[i]-xy[i])>s.view.frame.span[i]*map.scale/360);
          if (!last || cut || (!s.workshop && Math.abs(last[0]-xy[0])>map.scale)) ctx.moveTo(...xy);
          else ctx.lineTo(...xy);
        }
        last = xy;
      }
      ctx.stroke();
    }

    function draw() {
      ctx.save();
      ctx.strokeStyle = getComputedStyle(el('map')).getPropertyValue('--accent');
      ctx.lineWidth = 2;
      if (tool() === 'erase') ctx.setLineDash([6,4]);
      outline(path.map(degrees));
      const p = cursor();
      if (!chain()) outline(Array.from({length:73},(_,i)=>nudge(p,5*i,radius())));
      else if (path.length && el('archipelago').querySelector(':invalid') === null
          && number('chain-min') <= number('chain-max')) {
        const frame = s.view.frame;
        const stroke = path.map(point => {
          const [lon,lat] = degrees(point);
          return {lon,lat};
        });
        if (s.workshop) {
          const unwrapped=[];
          for (const {lon,lat} of stroke) {
            const p=[lon,lat], last=unwrapped.at(-1);
            unwrapped.push(last ? map.delta(p,last).map((v,i)=>last[i]+v) : p);
          }
          const unit=Math.max(10000,...unwrapped.flat().map(Math.abs));
          const chart=unwrapped.map(([x,y])=>({lon:x/unit,lat:y/unit}));
          const {islands}=root.AtlasSculptEngine.archGenerate({...settings(),path:chart},
            unit*180/Math.PI,frame.span[1]/frame.height);
          for (const island of islands) {
            const centre=[island.lon*unit,island.lat*unit];
            outline(Array.from({length:25},(_,i)=>nudge(centre,15*i,island.radius_km)));
          }
        } else {
          const {islands} = root.AtlasSculptEngine.archGenerate({...settings(), path:stroke},
            frame.radius_km, Math.PI * frame.radius_km / frame.height);
          for (const island of islands) {
            const r = island.radius_km / frame.radius_km * 180/Math.PI;
            outline(Array.from({length:25},(_,i)=>nudge([island.lon,island.lat],15*i,r)));
          }
        }
      }
      const centre = map.project(p);
      if (centre) {
        ctx.setLineDash([]);
        ctx.beginPath();
        ctx.arc(...centre,3,0,2*Math.PI);
        ctx.stroke();
      }
      ctx.restore();
    }

    function keyboard(e) {
      if (e.key in arrows) {
        const step = (s.view.frame.span?.[1] || 180)/s.view.frame.height * (e.shiftKey ? 10 : e.altKey ? .1 : 1);
        write('x','y',nudge(cursor(),arrows[e.key],step));
      } else if (e.key === ' ') point(cursor());
      else if (e.key === 'Enter') finish();
      else if (e.key === 'Backspace') el('unpoint').click();
      else return false;
      return true;
    }
    el('tool').value = 'move';
    on(el('chain-density'),'input',()=>{ el('chain-count').value = Math.round(4 + number('chain-density')*.12); });
    on(el('chain-shelf'),'input',()=>{ el('chain-depth').value = 380 - 3*number('chain-shelf'); });
    click('reroll', () => {
      const seed = root.crypto.getRandomValues(new Uint32Array(1))[0];
      el('chain-seed').value = seed;
      const last = s.ops.at(-1);
      if (!path.length && ['archipelago','reroll'].includes(last?.kind)) {
        edit({kind:'reroll', id:key(), group_id:last.group_id || last.id, seed});
      } else request();
    });
    click('point',()=>point(cursor()));
    click('unpoint',()=>{path.pop();sync(false);request();});
    click('finish',finish);
    on(el('brush-fields'),'input',()=>{sync(false);request();});
    return {sync, reset, point, finish, draw, keyboard,
      start(p){path=[];point(p);},
      get active(){return tool() !== 'move';},
      cancel(){
        if (!path.length) return false;
        reset();
        return true;
      },
    };
  }
  root.AtlasShapeBrush = {create};
}(globalThis));
