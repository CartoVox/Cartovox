/* Procedural battle-map textures, drawn here from nothing but a seed: cobbles,
   flagstones, planks, grass, sand and water. Each is one seamless square tile
   (whatever leaves one edge comes back in at the other), kept in a scene as an
   ordinary PNG artwork and repeated on the sheet's grid by a tiling texture
   (world/map_objects.py tiled_art), so the editor, the rendered picture and
   the SVG export all draw the same floor. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasSceneTextures=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const SIZE=256;
  /* What each texture is and how many grid cells one tile spans. */
  const KINDS={
    cobbles:{name:'Cobbles',cells:1.5},
    flagstones:{name:'Flagstones',cells:2},
    planks:{name:'Planks',cells:2},
    grass:{name:'Grass',cells:2},
    dirt:{name:'Dirt',cells:2},
    sand:{name:'Sand',cells:2},
    water:{name:'Water',cells:3},
    deep_water:{name:'Deep water',cells:3},
  };

  function random(seed){
    let state=seed>>>0;
    return()=>{state=(state+0x6d2b79f5)>>>0;let t=state;t=Math.imul(t^(t>>>15),t|1);t^=t+Math.imul(t^(t>>>7),t|61);return((t^(t>>>14))>>>0)/4294967296;};
  }
  /* A colour `amount` (-1..1) lighter or darker. */
  function shade(hex,amount){
    const value=parseInt(hex.slice(1),16),channel=shift=>{
      const c=(value>>shift)&255;
      return Math.round(amount<0?c*(1+amount):c+(255-c)*amount);
    };
    return `rgb(${channel(16)},${channel(8)},${channel(0)})`;
  }

  /* The drawing, as a list of shapes in tile pixels:
     {type:'rect'|'poly'|'ellipse'|'line'|'curve', ...}. A shape near an edge
     is drawn again on the far side, so the tile repeats without a seam. */
  function shapes(kind,seed=1){
    const rand=random(seed*7919+Object.keys(KINDS).indexOf(kind)*104729),out=[];
    const jitter=amount=>(rand()*2-1)*amount;
    const ground=fill=>out.push({type:'rect',x:0,y:0,w:SIZE,h:SIZE,fill});
    if(kind==='cobbles'){
      ground('#5e574f');
      const across=6,step=SIZE/across;
      for(let row=0;row<across;row++)for(let col=0;col<across;col++){
        const offset=row%2?step/2:0;
        out.push({type:'ellipse',x:col*step+offset+step/2+jitter(4),y:row*step+step/2+jitter(4),
          rx:step*.43+jitter(3),ry:step*.4+jitter(3),angle:jitter(.6),
          fill:shade('#9b948a',jitter(.18)),stroke:'#4a443d',width:1.5});
        out.push({type:'ellipse',x:col*step+offset+step/2-5,y:row*step+step/2-6,rx:step*.16,ry:step*.1,angle:-.4,
          fill:'rgba(255,255,255,.12)'});
      }
    }else if(kind==='flagstones'){
      ground('#7d7466');
      const rows=4,tall=SIZE/rows;
      for(let row=0;row<rows;row++){
        let x=rand()*SIZE;const end=x+SIZE;
        while(x<end-24){
          let wide=48+Math.floor(rand()*5)*12;
          if(end-x-wide<40)wide=end-x;
          const top=row*tall,gap=3;
          out.push({type:'poly',points:[[x+gap+jitter(1.5),top+gap+jitter(1.5)],[x+wide-gap+jitter(1.5),top+gap+jitter(1.5)],
            [x+wide-gap+jitter(1.5),top+tall-gap+jitter(1.5)],[x+gap+jitter(1.5),top+tall-gap+jitter(1.5)]],
            fill:shade('#c4baa6',jitter(.12)),stroke:'#6a6255',width:1});
          if(rand()<.35){
            const cx=x+wide*(.3+rand()*.4),cy=top+tall*(.3+rand()*.4);
            out.push({type:'line',points:[[cx,cy],[cx+jitter(10),cy+jitter(8)],[cx+jitter(16),cy+jitter(14)]],stroke:'rgba(70,62,52,.45)',width:1});
          }
          x+=wide;
        }
      }
    }else if(kind==='planks'){
      ground('#5b4129');
      const rows=8,tall=SIZE/rows;
      for(let row=0;row<rows;row++){
        const top=row*tall,tone=jitter(.12);
        let x=rand()*SIZE;const end=x+SIZE;
        while(x<end-8){
          let wide=96+Math.floor(rand()*4)*32;
          if(end-x-wide<64)wide=end-x;
          out.push({type:'rect',x:x+1,y:top+1,w:wide-2,h:tall-2,fill:shade('#b38d5f',tone+jitter(.06)),stroke:'#6b4c2f',width:1});
          for(let line=0;line<3;line++){
            const y=top+5+line*(tall-10)/2+jitter(2);
            out.push({type:'curve',points:[[x+4,y],[x+wide*.35,y+jitter(2.5)],[x+wide*.7,y+jitter(2.5)],[x+wide-4,y]],stroke:'rgba(90,60,32,.35)',width:1});
          }
          if(rand()<.3)out.push({type:'ellipse',x:x+wide*(.2+rand()*.6),y:top+tall/2,rx:4,ry:2.5,angle:0,fill:'rgba(80,52,28,.6)'});
          // Two nails at each end of a board.
          for(const nx of[x+6,x+wide-6])for(const ny of[top+6,top+tall-6])out.push({type:'ellipse',x:nx,y:ny,rx:1.2,ry:1.2,angle:0,fill:'#3b2a1b'});
          x+=wide;
        }
      }
    }else if(kind==='grass'){
      ground('#7f9a5c');
      for(let i=0;i<9;i++)out.push({type:'ellipse',x:rand()*SIZE,y:rand()*SIZE,rx:30+rand()*40,ry:22+rand()*30,angle:jitter(1.5),
        fill:rand()<.5?'rgba(160,184,110,.25)':'rgba(84,110,58,.22)'});
      for(let i=0;i<220;i++){
        const x=rand()*SIZE,y=rand()*SIZE,green=shade('#5f7d3e',jitter(.3)),blades=2+Math.floor(rand()*3);
        for(let blade=0;blade<blades;blade++){
          const lean=jitter(4),tall=5+rand()*6;
          out.push({type:'curve',points:[[x+blade*1.6,y],[x+blade*1.6+lean*.3,y-tall*.5],[x+blade*1.6+lean*.7,y-tall*.8],[x+blade*1.6+lean,y-tall]],stroke:green,width:1.2});
        }
      }
    }else if(kind==='dirt'){
      ground('#9b8765');
      for(let i=0;i<7;i++)out.push({type:'ellipse',x:rand()*SIZE,y:rand()*SIZE,rx:28+rand()*38,ry:18+rand()*26,angle:jitter(1.2),
        fill:rand()<.5?'rgba(166,145,108,.3)':'rgba(97,77,54,.22)'});
      for(let i=0;i<90;i++)out.push({type:'ellipse',x:rand()*SIZE,y:rand()*SIZE,rx:1.2+rand()*2.4,ry:.8+rand()*1.4,angle:jitter(1),fill:rand()<.5?'rgba(76,60,43,.45)':'rgba(218,197,157,.4)'});
      for(let i=0;i<5;i++){
        const x=rand()*SIZE,y=rand()*SIZE,w=14+rand()*22;
        out.push({type:'curve',points:[[x,y],[x+w*.3,y+jitter(5)],[x+w*.7,y+jitter(5)],[x+w,y]],stroke:'rgba(110,86,58,.32)',width:1});
      }
    }else if(kind==='sand'){
      ground('#d8c493');
      for(let i=0;i<7;i++)out.push({type:'ellipse',x:rand()*SIZE,y:rand()*SIZE,rx:40+rand()*40,ry:24+rand()*24,angle:jitter(1),
        fill:rand()<.5?'rgba(240,226,184,.35)':'rgba(176,150,100,.2)'});
      // Ripples run across the whole tile and wrap: a whole number of waves.
      for(let ripple=0;ripple<9;ripple++){
        const y=ripple*SIZE/9+jitter(4),phase=rand()*Math.PI*2,points=[];
        for(let x=0;x<=SIZE;x+=16)points.push([x,y+Math.sin(x/SIZE*Math.PI*4+phase)*4]);
        out.push({type:'line',points,stroke:'rgba(160,132,84,.35)',width:1.4});
      }
      for(let i=0;i<260;i++)out.push({type:'ellipse',x:rand()*SIZE,y:rand()*SIZE,rx:.9,ry:.9,angle:0,fill:rand()<.5?'rgba(120,96,60,.45)':'rgba(255,248,224,.55)'});
    }else if(kind==='water'||kind==='deep_water'){
      const deep=kind==='deep_water',base=deep?'#3f6f86':'#7fb0bf';
      ground(base);
      for(let i=0;i<8;i++)out.push({type:'ellipse',x:rand()*SIZE,y:rand()*SIZE,rx:36+rand()*44,ry:20+rand()*26,angle:jitter(.6),
        fill:deep?'rgba(20,48,66,.14)':'rgba(60,110,130,.1)'});
      for(let i=0;i<34;i++){
        const x=rand()*SIZE,y=rand()*SIZE,wide=14+rand()*22;
        out.push({type:'curve',points:[[x,y],[x+wide*.3,y-4],[x+wide*.7,y-4],[x+wide,y]],stroke:deep?'rgba(150,196,214,.35)':'rgba(236,248,250,.55)',width:1.4});
      }
    }else throw Error(t('Unknown scene texture.'));
    return out;
  }

  /* Draw the shapes on a 2D canvas context, wrapped round the tile's edges. */
  function paint(context,list){
    const near=shape=>{
      if(shape.type==='rect'&&shape.w>=SIZE)return [[0,0]];
      const xs=[],ys=[];
      for(const[x,y]of shape.points||[[shape.x,shape.y],[shape.x+(shape.w||0),shape.y+(shape.h||0)]]){xs.push(x);ys.push(y);}
      const reach=(shape.rx||0)+(shape.width||0)+2;
      const lo=v=>Math.min(...v)-reach,hi=v=>Math.max(...v)+reach,offsets=[];
      for(const dx of[-SIZE,0,SIZE])for(const dy of[-SIZE,0,SIZE]){
        if(hi(xs)+dx<0||lo(xs)+dx>SIZE||hi(ys)+dy<0||lo(ys)+dy>SIZE)continue;
        offsets.push([dx,dy]);
      }
      return offsets;
    };
    for(const shape of list)for(const[dx,dy]of near(shape)){
      context.save();
      context.translate(dx,dy);
      context.beginPath();
      if(shape.type==='rect')context.rect(shape.x,shape.y,shape.w,shape.h);
      else if(shape.type==='ellipse')context.ellipse(shape.x,shape.y,Math.max(.1,shape.rx),Math.max(.1,shape.ry),shape.angle||0,0,Math.PI*2);
      else{
        const[first,...rest]=shape.points;
        context.moveTo(...first);
        if(shape.type==='curve'&&rest.length===3)context.bezierCurveTo(...rest[0],...rest[1],...rest[2]);
        else for(const point of rest)context.lineTo(...point);
        if(shape.type==='poly')context.closePath();
      }
      if(shape.fill){context.fillStyle=shape.fill;context.fill();}
      if(shape.stroke){context.strokeStyle=shape.stroke;context.lineWidth=shape.width||1;context.lineCap='round';context.lineJoin='round';context.stroke();}
      context.restore();
    }
  }

  const made=new Map();
  /* The texture as a PNG data URL (needs a browser canvas). */
  function png(kind,seed=1){
    const key=`${kind}:${seed}`;
    if(!made.has(key)){
      const canvas=document.createElement('canvas');
      canvas.width=canvas.height=SIZE;
      paint(canvas.getContext('2d'),shapes(kind,seed));
      made.set(key,canvas.toDataURL('image/png'));
    }
    return made.get(key);
  }
  /* The scene artwork that carries a texture, under a fixed id so a scene
     keeps one copy however many areas use it. */
  function asset(kind,name=KINDS[kind].name){
    return {id:`scene-texture-${kind.replace('_','-')}`,name,pack:'Scene textures',tags:'texture procedural floor',data:png(kind)};
  }
  /* One tile's width in percent of the sheet, for a grid of `columns`. */
  function tile(kind,columns){return Math.round(Math.max(.5,Math.min(100,KINDS[kind].cells*100/columns))*1e4)/1e4;}

  return {SIZE,KINDS,shapes,paint,png,asset,tile};
}));
