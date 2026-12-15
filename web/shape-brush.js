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
    const radius = () => number('radius') / s.view.frame.radius_km * 180/Math.PI;

    function sync(off) {
      const draw = tool() !== 'move';
      el('draw').hidden = !draw;
      el('brush-fields').disabled = off;
      el('height').parentNode.hidden = tool() !== 'add';
      el('depth').parentNode.hidden = tool() !== 'erase';
      if (!s.view || !draw) return;
      el('unpoint').disabled = !path.length;
      el('point').disabled = path.length >= 256;
      el('width').textContent = t('Width: {cells} cells · Points: {points}', {
        cells: (radius()*2*s.view.frame.height/180).toLocaleString(document.documentElement.lang, {maximumFractionDigits:1}), points:path.length,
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
        if (field.parentNode.hidden) continue;
        if (!field.value || !field.reportValidity()) return;
      }
      if (!path.length) point(cursor());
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
          if (!last || Math.abs(last[0]-xy[0])>map.scale) ctx.moveTo(...xy);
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
      outline(Array.from({length:73},(_,i)=>nudge(p,5*i,radius())));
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
        const step = 180/s.view.frame.height * (e.shiftKey ? 10 : e.altKey ? .1 : 1);
        write('x','y',nudge(cursor(),arrows[e.key],step));
      } else if (e.key === ' ') point(cursor());
      else if (e.key === 'Enter') finish();
      else if (e.key === 'Backspace') el('unpoint').click();
      else return false;
      return true;
    }
    el('tool').value = 'move';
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
