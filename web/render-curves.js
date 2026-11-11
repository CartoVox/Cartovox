/* Cubic handles are stored in the same local frame as drawing anchors. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderCurves=api;}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  // Said where a local `t` (a curve parameter) hides the helper above.
  const BACKTRACKING=()=>t('Compound cubic handles must progress along their segment; loops and backtracking are unsupported.'),SELF_INTERSECTING=()=>t('Self-intersecting polygons are unsupported.'),AMBIGUOUS=()=>t('Touching or numerically ambiguous boundaries are unsupported; move an anchor slightly.'),BOUNDARIES_TOO_CLOSE=()=>t('Boolean boundaries are too close to resolve safely; the originals were kept.');
  const mix=(a,b,t=.5)=>a.map((v,i)=>v+(b[i]-v)*t),clamp=v=>Math.max(-1,Math.min(1,v));
  const signedArea=r=>r.reduce((s,p,i)=>s+p[0]*r[(i+1)%r.length][1]-p[1]*r[(i+1)%r.length][0],0)/2;
  function insideRing(p,r){let yes=false;for(let i=0,j=r.length-1;i<r.length;j=i++){const u=r[i],v=r[j];if((u[1]>p[1])!==(v[1]>p[1])&&p[0]<(v[0]-u[0])*(p[1]-u[1])/(v[1]-u[1])+u[0])yes=!yes;}return yes;}
  const ringsPath=(rings,handles=[])=>rings.map((r,i)=>handles[i]?.length?path({kind:'polygon',points:r,handles:handles[i]}):`M ${r.map(p=>p.join(',')).join(' L ')} Z`).join(' ');
  function touching(a,b,c,d,eps=1e-10){
    if(Math.max(a[0],b[0])<Math.min(c[0],d[0])-eps||Math.max(c[0],d[0])<Math.min(a[0],b[0])-eps||Math.max(a[1],b[1])<Math.min(c[1],d[1])-eps||Math.max(c[1],d[1])<Math.min(a[1],b[1])-eps)return false;
    const orient=(p,q,r)=>(q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0]);
    const on=(p,q,r)=>Math.abs(orient(p,q,r))<=eps&&Math.min(p[0],q[0])-eps<=r[0]&&r[0]<=Math.max(p[0],q[0])+eps&&Math.min(p[1],q[1])-eps<=r[1]&&r[1]<=Math.max(p[1],q[1])+eps;
    const x=orient(a,b,c),y=orient(a,b,d),z=orient(c,d,a),w=orient(c,d,b);
    return ((x>eps&&y<-eps||x<-eps&&y>eps)&&(z>eps&&w<-eps||z<-eps&&w>eps))||on(a,b,c)||on(a,b,d)||on(c,d,a)||on(c,d,b);
  }
  function validateRings(value,kind,points,handles){
    if(!Array.isArray(value)||value.length<1||value.length>32)throw Error(t('Compound polygons need 1–32 rings.'));
    if(kind!=='polygon'||points.length||handles.length)throw Error(t('Compound polygons use rings, without single-ring points or cubic handles.'));
    if(value.some(r=>!Array.isArray(r)||r.length<3||r.length>256))throw Error(t('Compound rings need 3–256 anchors each.'));
    if(value.reduce((n,r)=>n+r.length,0)>1024)throw Error(t('Compound polygons are limited to 1024 anchors.'));
    const result=[],faults=[];
    for(const raw of value){
      try{
        const r=raw.map(p=>{if(!Array.isArray(p)||p.length!==2||p.some(v=>!['number','string'].includes(typeof v)||typeof v==='string'&&!/^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/.test(v.replace(/^[ \t\n\r\f\v]+|[ \t\n\r\f\v]+$/g,''))||!Number.isFinite(Number(v))||Math.abs(Number(v))>1))throw Error(t('Compound coordinates must be finite decimal numbers within the local frame.'));return p.map(Number);});
        if(Math.abs(signedArea(r))<=1e-10)throw Error(t('Compound ring has no safely resolved filled area.'));
        result.push(r);
      }catch(error){faults.push([result.length,-1,0,error]);break;}
    }
    // The message is the first fault met walking ring by ring and edge by
    // edge, as the check once did pair by pair: at each edge, coincident
    // anchors, then a contact further along its own ring, then a contact
    // with an earlier ring. Edges are compared only where their boxes come
    // near (touching() is false beyond 1e-10). clean_rings checks the same
    // pairs but, as it always did, reports a ring's contact with an earlier
    // ring after all of its own faults.
    const edges=result.flatMap((r,k)=>r.map((a,i)=>[k,i,a,r[(i+1)%r.length]]));
    for(const [k,i,a,b] of edges)if(Math.hypot(a[0]-b[0],a[1]-b[1])<=1e-10)faults.push([k,i,0,'Compound ring has coincident anchors.']);
    const boxes=edges.map(([,,a,b])=>[Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[0],b[0]),Math.max(a[1],b[1])]);
    for(const [x,y] of nearPairs(boxes,NEAR)){
      const [k,i,a,b]=edges[x],[l,j,c,d]=edges[y];
      if(k===l&&(j===i+1||i===0&&j===result[k].length-1)||!touching(a,b,c,d))continue;
      faults.push(k===l?[k,i,1,'Compound rings must be simple, non-touching boundaries.']:[l,j,2,'Compound rings cannot cross or touch each other.']);
    }
    if(faults.length){
      const before=(f,m)=>f[0]!==m[0]?f[0]<m[0]:f[1]!==m[1]?f[1]<m[1]:f[2]<m[2];
      const first=faults.reduce((m,f)=>before(f,m)?f:m);
      throw first[3] instanceof Error?first[3]:Error(first[3]);
    }
    return result;
  }
  function validate(value,kind,points){
    if(!Array.isArray(value))throw Error(t('Curve handles must be a list.'));if(!value.length)return [];
    if(!['path','polygon'].includes(kind)||points.length<(kind==='polygon'?3:2)||points.length>64||value.length!==points.length)throw Error(t('Curves need matching handles for 2–64 anchors (3 for polygons).'));
    return value.map(pair=>{if(!Array.isArray(pair)||pair.length!==2)throw Error(t('Each anchor needs incoming and outgoing handles.'));return pair.map(p=>{if(!Array.isArray(p)||p.length!==2||p.some(v=>!['number','string'].includes(typeof v)||String(v).trim()===''||!Number.isFinite(Number(v))||Math.abs(Number(v))>1))throw Error(t('Invalid curve handle.'));return p.map(Number);});});
  }
  // Conservative cubic contract: each segment progresses along its chord,
  // and its entire control hull is separated from every other segment hull
  // (neighbours may share only their anchor). This certifies simple curves
  // without a sampled intersection solver or unbounded subdivision.
  function hull(points){
    const p=[...new Map(points.map(q=>[q.join(','),q])).values()].sort((a,b)=>a[0]-b[0]||a[1]-b[1]);
    const cross=(a,b,c)=>(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
    const half=values=>{const out=[];for(const q of values){while(out.length>1&&cross(out.at(-2),out.at(-1),q)<=0)out.pop();out.push(q);}return out;};
    return [...half(p).slice(0,-1),...half([...p].reverse()).slice(0,-1)];
  }
  function separated(a,b,adjacent){
    // Include chord directions as well as normals: collinear line hulls
    // otherwise have no axis that separates their endpoints.
    for(const p of [a,b])for(let i=0;i<p.length;i++){
      const q=p[(i+1)%p.length],d=[q[0]-p[i][0],q[1]-p[i][1]],length=Math.hypot(...d);
      if(!length)continue;
      for(const axis of [[d[0]/length,d[1]/length],[-d[1]/length,d[0]/length]]){
        const x=a.map(v=>v[0]*axis[0]+v[1]*axis[1]),y=b.map(v=>v[0]*axis[0]+v[1]*axis[1]);
        const gap=Math.max(Math.min(...y)-Math.max(...x),Math.min(...x)-Math.max(...y));
        if(!adjacent&&gap>1e-10)return true;
        if(adjacent&&gap>=-1e-12){
          const forward=Math.min(...y)-Math.max(...x)>=Math.min(...x)-Math.max(...y);
          const edgeA=forward?Math.max(...x):Math.min(...x),edgeB=forward?Math.min(...y):Math.max(...y);
          const tangent=v=>-v[0]*axis[1]+v[1]*axis[0];
          const aa=a.filter((v,k)=>Math.abs(x[k]-edgeA)<=1e-10).map(tangent),bb=b.filter((v,k)=>Math.abs(y[k]-edgeB)<=1e-10).map(tangent);
          if(Math.min(Math.max(...aa),Math.max(...bb))-Math.max(Math.min(...aa),Math.min(...bb))<=1e-10)return true;
        }
      }
    }return false;
  }
  // Two convex hulls whose boxes are this far apart on x or y are at least
  // that far apart, and separated() then finds a gap of at least that over
  // sqrt(2) on an edge direction or normal it tests: always over 1e-10, so
  // the pair needs no test. Mirrors NEAR in world/map_compound.py.
  const NEAR=1e-9;
  // Index pairs (i<j) of [minX,minY,maxX,maxY] boxes no farther apart than
  // margin on either axis, by a sweep along the axis the boxes span least
  // rather than by comparing every box with every other.
  function nearPairs(boxes,margin){
    const axis=boxes.reduce((s,b)=>s+b[2]-b[0],0)<=boxes.reduce((s,b)=>s+b[3]-b[1],0)?0:1,other=1-axis;
    const order=boxes.map((_,i)=>i).sort((i,j)=>boxes[i][axis]-boxes[j][axis]||i-j),pairs=[];
    for(let n=0;n<order.length;n++){const i=order[n],a=boxes[i];
      for(let m=n+1;m<order.length;m++){const j=order[m],b=boxes[j];
        if(b[axis]-a[axis+2]>margin)break;
        if(b[other]-a[other+2]<=margin&&a[other]-b[other+2]<=margin)pairs.push(i<j?[i,j]:[j,i]);
      }
    }
    return pairs;
  }
  function validateRingHandles(value,rings){
    if(!Array.isArray(value)||value.length&&value.length!==rings.length)throw Error(t('Compound handles need one list per ring.'));
    if(!value.length)return [];
    for(const h of value)if(Array.isArray(h))for(const pair of h)if(Array.isArray(pair))for(const p of pair)if(Array.isArray(p)&&p.some(v=>typeof v==='string'&&!/^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/.test(v.replace(/^[ \t\n\r\f\v]+|[ \t\n\r\f\v]+$/g,''))))throw Error(t('Compound handle coordinates must be finite decimal numbers.'));
    const handles=value.map((h,i)=>validate(h,'polygon',rings[i]));
    if(handles.reduce((n,h)=>n+h.length,0)>256)throw Error(t('Compound curves are limited to 256 curved anchors (64 per ring).'));
    if(!handles.some(h=>h.length))return [];
    const edges=[];
    rings.forEach((r,ring)=>r.forEach((p,i)=>{
      const q=r[(i+1)%r.length],pair=handles[ring],quad=pair.length?[p,pair[i][1],pair[(i+1)%r.length][0],q]:[p,q];
      if(pair.length){
        const d=q.map((v,k)=>v-p[k]),length2=d[0]*d[0]+d[1]*d[1],t=quad.slice(1,3).map(v=>((v[0]-p[0])*d[0]+(v[1]-p[1])*d[1])/length2);
        if(t[0]<0||t[1]>1||t[0]>t[1])throw Error(BACKTRACKING());
      }
      edges.push({ring,index:i,hull:hull(quad)});
    }));
    // Neighbours share an anchor, so their boxes always meet and are tested.
    const boxes=edges.map(({hull:h})=>[Math.min(...h.map(p=>p[0])),Math.min(...h.map(p=>p[1])),Math.max(...h.map(p=>p[0])),Math.max(...h.map(p=>p[1]))]);
    for(const [i,j] of nearPairs(boxes,NEAR)){
      const a=edges[i],b=edges[j],adjacent=a.ring===b.ring&&(b.index===a.index+1||a.index===0&&b.index===rings[a.ring].length-1);
      if(!separated(a.hull,b.hull,adjacent))throw Error(t('Compound cubic control hulls cross, touch or cannot be separated safely. Shorten the handles.'));
    }
    return handles;
  }
  function validateRingLinks(value,handles,rings){
    if(!Array.isArray(value)||value.length&&(!handles.length||value.length!==rings.length))throw Error(t('Compound linked tangents need one list per ring.'));
    if(!value.length)return [];
    const links=value.map((v,i)=>validateLinks(v,handles[i],rings[i]));
    return links.some(v=>v.length)?links:[];
  }
  function ringView(item,ring){return {kind:'polygon',points:item.rings[ring],handles:item.ring_handles?.[ring]||[],linked_handles:item.ring_linked_handles?.[ring]||[]};}
  function ringSamples(item){return item.rings.map((r,i)=>item.ring_handles?.[i]?.length?sample(ringView(item,i),Math.min(2049,r.length*32+1)).slice(0,-1):r);}
  function commitRings(item,edited){
    item.rings=edited.rings;
    for(const key of ['ring_handles','ring_linked_handles'])if(edited[key]?.some(v=>v.length))item[key]=edited[key];else delete item[key];
  }
  // A drag edits the same starting geometry on every step. It is validated
  // on the first step and remembered, so each later step validates only its
  // own result. Callers copy what they are given; nothing here is mutated.
  const started=new Map();
  function startingGeometry(item){
    const ownHandles=Object.hasOwn(item,'ring_handles')?item.ring_handles:[],ownLinks=Object.hasOwn(item,'ring_linked_handles')?item.ring_linked_handles:[];
    const key=JSON.stringify([item.kind,item.points,item.handles||[],item.rings,ownHandles,ownLinks]);
    let held=started.get(key);
    if(!held){
      const rings=validateRings(item.rings,item.kind,item.points,item.handles||[]);
      held={rings,handles:validateRingHandles(ownHandles,rings),
        links:()=>held.checked||(held.checked=validateRingLinks(ownLinks,held.handles,rings))};
      started.set(key,held);
      if(started.size>4)started.delete(started.keys().next().value);
    }
    return held;
  }
  function editRingGeometry(item,ring,index,edit){
    const start=startingGeometry(item),before=start.rings,existingHandles=start.handles;
    if(!Number.isInteger(ring)||ring<0||ring>=before.length||!Number.isInteger(index)||index<0||index>=before[ring].length)throw Error(t('Choose an existing ring anchor.'));
    const handles=existingHandles,links=start.links();
    const candidate={...item,rings:before.map(r=>r.map(p=>[...p])),ring_handles:handles.length?structuredClone(handles):before.map(()=>[]),ring_linked_handles:links.length?structuredClone(links):before.map(()=>[])};
    edit(candidate,ringView(candidate,ring));
    validateRings(candidate.rings,item.kind,item.points,item.handles||[]);
    candidate.ring_handles=validateRingHandles(candidate.ring_handles,candidate.rings);
    candidate.ring_linked_handles=validateRingLinks(candidate.ring_handles.length?candidate.ring_linked_handles:[],candidate.ring_handles,candidate.rings);
    for(let i=0;i<before.length;i++){
      if(Math.sign(signedArea(before[i]))!==Math.sign(signedArea(candidate.rings[i])))throw Error(t('Keep the ring orientation; this edit would reverse a boundary.'));
      for(let j=0;j<before.length;j++)if(i!==j&&insideRing(before[i][0],before[j])!==insideRing(candidate.rings[i][0],candidate.rings[j]))throw Error(t('Keep holes and islands inside their existing boundaries.'));
    }
    commitRings(item,candidate);
  }
  function setRingHandle(item,ring,index,side,point){if(Array.isArray(point)&&point.some(v=>typeof v==='string'&&!/^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/.test(v.replace(/^[ \t\n\r\f\v]+|[ \t\n\r\f\v]+$/g,''))))throw Error(t('Compound handle coordinates must be finite decimal numbers.'));editRingGeometry(item,ring,index,(_,view)=>setHandle(view,index,side,point));}
  function curveRing(item,ring,straight=false){editRingGeometry(item,ring,0,(candidate,view)=>{
    candidate.ring_handles[ring]=straight?[]:smooth(view);candidate.ring_linked_handles[ring]=[];
  });}
  // Straight compound edits keep every boundary and its containment relation.
  // Validate detached geometry before assigning anything to the author's item.
  function editRing(item,ring,index,edit){
    const start=startingGeometry(item),before=start.rings;
    start.links();
    if(!Number.isInteger(ring)||ring<0||ring>=before.length||!Number.isInteger(index)||index<0||index>=before[ring].length)throw Error(t('Choose an existing ring anchor.'));
    const candidate=before.map(r=>r.map(p=>[...p]));
    edit(candidate[ring]);
    const after=validateRings(candidate,item.kind,item.points,item.handles||[]);
    for(let i=0;i<before.length;i++){
      if(Math.sign(signedArea(before[i]))!==Math.sign(signedArea(after[i])))throw Error(t('Keep the ring orientation; this edit would reverse a boundary.'));
      for(let j=0;j<before.length;j++)if(i!==j&&insideRing(before[i][0],before[j])!==insideRing(after[i][0],after[j]))throw Error(t('Keep holes and islands inside their existing boundaries.'));
    }
    item.rings=after;
  }
  function setRingAnchor(item,ring,index,point){
    if(item.ring_handles?.some(h=>h.length))return editRingGeometry(item,ring,index,(_,view)=>{
      const delta=point.map((v,k)=>v-view.points[index][k]);view.points[index]=point;
      if(view.handles.length)view.handles[index]=view.handles[index].map(p=>p.map((v,k)=>v+delta[k]));
    });
    editRing(item,ring,index,r=>{r[index]=point;});
  }
  // A curved segment is split at t=1/2 by de Casteljau, halving as
  // world/map_curves.flatten does, so both halves trace the curve exactly.
  function splitRing(item,ring,index){
    const insert=(r,j)=>r.splice(index+1,0,mix(r[index],r[j]));
    if(!item.ring_handles?.some(h=>h.length))return editRing(item,ring,index,r=>insert(r,(index+1)%r.length));
    editRingGeometry(item,ring,index,(_,view)=>{
      const r=view.points,h=view.handles,j=(index+1)%r.length;
      if(!h.length)return insert(r,j);
      const half=(a,b)=>[(a[0]+b[0])/2,(a[1]+b[1])/2];
      const pa=half(r[index],h[index][1]),ab=half(h[index][1],h[j][0]),bq=half(h[j][0],r[j]),left=half(pa,ab),right=half(ab,bq);
      h[index][1]=pa;h[j][0]=bq;r.splice(index+1,0,half(left,right));h.splice(index+1,0,[left,right]);
      if(view.linked_handles.length)view.linked_handles.splice(index+1,0,false);
    });
  }
  // One cubic for two that meet at an anchor: the outer anchors and their
  // tangent directions stay, and the two handle lengths are a least-squares
  // fit to samples of both curves (Schneider's fit). Each curve's samples get
  // the share of the parameter its join ratio gives, so two halves made by a
  // de Casteljau split are joined back into the curve they came from.
  function mergeCubics(a,b){
    const distance=(u,v)=>Math.hypot(v[0]-u[0],v[1]-u[1]),p=a[0],q=b[3],chord=distance(p,q);
    const polygon=c=>distance(c[0],c[1])+distance(c[1],c[2])+distance(c[2],c[3]);
    const inner=distance(a[2],a[3])+distance(b[0],b[1]),share=inner>0?distance(a[2],a[3])/inner:polygon(a)/(polygon(a)+polygon(b));
    const direction=(from,points)=>{for(const c of points){const d=distance(from,c);if(d>0)return [(c[0]-from[0])/d,(c[1]-from[1])/d];}return [0,0];};
    const t1=direction(p,[a[1],a[2],a[3]]),t2=direction(q,[b[2],b[1],b[0]]);
    const at=(c,u)=>{const v=1-u;return [0,1].map(k=>v*v*v*c[0][k]+3*v*v*u*c[1][k]+3*v*u*u*c[2][k]+u*u*u*c[3][k]);};
    const samples=[];for(let k=1;k<8;k++)samples.push([at(a,k/8),share*k/8],[at(b,k/8),share+(1-share)*k/8]);samples.push([a[3],share]);
    let c11=0,c12=0,c22=0,x1=0,x2=0;
    for(const [d,s] of samples){
      const v=1-s,b0=v*v*v,b1=3*v*v*s,b2=3*v*s*s,b3=s*s*s,u1=t1.map(x=>x*b1),u2=t2.map(x=>x*b2);
      const rest=[0,1].map(k=>d[k]-p[k]*(b0+b1)-q[k]*(b2+b3)),dot=(x,y)=>x[0]*y[0]+x[1]*y[1];
      c11+=dot(u1,u1);c12+=dot(u1,u2);c22+=dot(u2,u2);x1+=dot(u1,rest);x2+=dot(u2,rest);
    }
    const det=c11*c22-c12*c12;
    let alpha=Math.abs(det)>1e-12*c11*c22?[(x1*c22-x2*c12)/det,(c11*x2-c12*x1)/det]:[NaN,NaN];
    // A fit that turns a handle round falls back to the join's own lengths.
    if(!(alpha[0]>1e-6*chord&&alpha[1]>1e-6*chord))alpha=[distance(p,a[1])/share,distance(q,b[2])/(1-share)];
    if(!(alpha[0]>0&&alpha[1]>0)||!alpha.every(Number.isFinite))alpha=[chord/3,chord/3];
    // Shorten, along its tangent, a handle that would leave the local frame.
    return [[p,t1,alpha[0]],[q,t2,alpha[1]]].map(([o,t,length])=>{
      for(let k=0;k<2;k++)if(t[k])length=Math.min(length,((t[k]>0?1:-1)-o[k])/t[k]);
      return [o[0]+t[0]*length,o[1]+t[1]*length];
    });
  }
  function removeRingAnchor(item,ring,index){
    if(!item.ring_handles?.some(h=>h.length))return editRing(item,ring,index,r=>{
      if(r.length<=3)throw Error(t('Keep at least three anchors in every compound ring.'));
      r.splice(index,1);
    });
    editRingGeometry(item,ring,index,(_,view)=>{
      const r=view.points,h=view.handles,n=r.length,i=(index+n-1)%n,j=(index+1)%n;
      if(n<=3)throw Error(t('Keep at least three anchors in every compound ring.'));
      if(h.length)[h[i][1],h[j][0]]=mergeCubics([r[i],h[i][1],h[index][0],r[index]],[r[index],h[index][1],h[j][0],r[j]]);
      r.splice(index,1);if(h.length)h.splice(index,1);
      if(view.linked_handles.length)view.linked_handles.splice(index,1);
    });
  }
  // Polyline within `tolerance` of a cubic drawing: each piece is halved by
  // de Casteljau until both its handles lie within tolerance of its chord,
  // where the convex hull keeps the curve too (depth 12 at most). Throws
  // once the polyline would pass `limit` points.
  function flatten(points,handles,closed=false,tolerance=.25,limit=Infinity){
    const result=[[...points[0]]],half=(a,b)=>[(a[0]+b[0])/2,(a[1]+b[1])/2];
    const off=(v,p,q)=>{const d=[q[0]-p[0],q[1]-p[1]],l=d[0]*d[0]+d[1]*d[1],t=l>0?Math.max(0,Math.min(1,((v[0]-p[0])*d[0]+(v[1]-p[1])*d[1])/l)):0;return Math.hypot(v[0]-p[0]-d[0]*t,v[1]-p[1]-d[1]*t);};
    const visit=(c,depth)=>{
      if(depth>=12||Math.max(off(c[1],c[0],c[3]),off(c[2],c[0],c[3]))<=tolerance){
        if(result.push([...c[3]])>limit)throw RangeError('flatten limit');return;
      }
      const a=[half(c[0],c[1]),half(c[1],c[2]),half(c[2],c[3])],b=[half(a[0],a[1]),half(a[1],a[2])],m=half(b[0],b[1]);
      visit([c[0],a[0],b[0],m],depth+1);visit([m,b[1],a[2],c[3]],depth+1);
    };
    for(const s of segments({kind:closed?'polygon':'path',points,handles}))visit(s,0);
    return result;
  }
  // Compound rings on the sheet, curves traced within a quarter of a sheet
  // unit (a quarter pixel on a 1000-pixel sheet) for the straight-edged
  // Boolean and clipping code. `at` maps a local point to the sheet.
  const FLATTEN_TOLERANCE=.25;
  function flattenRings(rings,handles,at){
    return rings.map((r,i)=>{
      const points=r.map(at);
      if(!handles?.[i]?.length)return points;
      try{return flatten(points,handles[i].map(pair=>pair.map(at)),true,FLATTEN_TOLERANCE,257).slice(0,-1);}
      catch(error){if(error instanceof RangeError)throw Error(t('Tracing ring {ring}\'s curves as straight edges needs more than 256 points. Remove some of its anchors or make it straight first.',{ring:i+1}));throw error;}
    });
  }
  function validateLinks(value, handles, points){
    if(!Array.isArray(value)||value.some(flag=>typeof flag!=='boolean')
      ||(value.length&&(!handles.length||value.length!==points.length)))throw Error(t('Linked tangents need one true/false flag per curved anchor.'));
    return value.some(Boolean)?[...value]:[];
  }
  function setHandle(item,index,side,point){
    if(!Number.isInteger(index)||index<0||index>=item.points.length||![0,1].includes(side)||!item.handles?.length)throw Error(t('Choose a cubic handle.'));
    const handles=validate(item.handles,item.kind,item.points),links=validateLinks(Object.hasOwn(item,'linked_handles')?item.linked_handles:[],handles,item.points);
    if(!Array.isArray(point)||point.length!==2||point.some(v=>!['number','string'].includes(typeof v)||String(v).trim()===''||!Number.isFinite(Number(v))||Math.abs(Number(v))>1))throw Error(t('Handle coordinates must be numbers from -1 to 1 in the drawing’s local frame.'));
    const pair=handles[index],anchor=item.points[index],target=point.map(Number);
    if(links[index]){
      const vector=target.map((v,k)=>v-anchor[k]),length=Math.hypot(...vector);
      const oppositeLength=Math.hypot(...pair[1-side].map((v,k)=>v-anchor[k]));
      // A zero-length handle supplies no direction. Keep the other exactly;
      // a later nonzero move supplies the tangent again.
      if(length>0){
        const opposite=anchor.map((v,k)=>v-vector[k]*oppositeLength/length);
        if(opposite.some(v=>Math.abs(v)>1))throw Error(t('The linked opposite handle would leave the local frame. Unlink tangents or shorten that handle first.'));
        pair[1-side]=opposite;
      }
    }
    pair[side]=target;
    item.handles[index]=pair;
  }
  function segments(item){return Array.from({length:item.kind==='polygon'?item.points.length:item.points.length-1},(_,i)=>{const j=(i+1)%item.points.length;return [item.points[i],item.handles[i][1],item.handles[j][0],item.points[j]];});}
  function path(item){return `M ${item.points[0].join(',')} `+segments(item).map(s=>`C ${s.slice(1).map(p=>p.join(',')).join(' ')}`).join(' ')+(item.kind==='polygon'?' Z':'');}
  function smooth(item){
    if(!['path','polygon'].includes(item.kind)||item.points.length<2||item.points.length>64)throw Error(t('Choose a drawing with 2–64 anchors to smooth.'));
    const p=item.points,n=p.length,closed=item.kind==='polygon';
    return p.map((point,i)=>{const before=p[closed?(i+n-1)%n:Math.max(0,i-1)],after=p[closed?(i+1)%n:Math.min(n-1,i+1)],delta=after.map((v,k)=>(v-before[k])/6);return [point.map((v,k)=>clamp(v-delta[k])),point.map((v,k)=>clamp(v+delta[k]))];});
  }
  function split(item,index){
    if(!['path','polygon'].includes(item.kind)||item.points.length<2||index<0||index>=(item.kind==='polygon'?item.points.length:item.points.length-1))throw Error(t('Choose an anchor with a segment after it.'));
    if(item.points.length>=(item.handles.length?64:256))throw Error(t('This drawing has reached its anchor limit.'));
    const j=(index+1)%item.points.length;
    if(!item.handles.length){item.points.splice(index+1,0,mix(item.points[index],item.points[j]));return;}
    const [p,a,b,q]=[item.points[index],item.handles[index][1],item.handles[j][0],item.points[j]],pa=mix(p,a),ab=mix(a,b),bq=mix(b,q),left=mix(pa,ab),right=mix(ab,bq),mid=mix(left,right);
    item.handles[index][1]=pa;item.handles[j][0]=bq;item.points.splice(index+1,0,mid);item.handles.splice(index+1,0,[left,right]);
    if(item.linked_handles?.length)item.linked_handles.splice(index+1,0,false);
  }
  function remove(item,index){if(item.points.length<=(item.kind==='polygon'?3:2))throw Error(t('Keep at least two anchors, or three for a polygon.'));item.points.splice(index,1);if(item.handles.length)item.handles.splice(index,1);if(item.linked_handles?.length){item.linked_handles.splice(index,1);if(!item.linked_handles.some(Boolean))delete item.linked_handles;}}
  function sample(item,limit=256){
    if(item.rings?.length)throw Error(t('Compound rings cannot be flattened to a single copied path.'));
    if(!item.handles?.length)return item.points.map(p=>[...p]);
    const curves=segments(item),steps=Math.max(1,Math.floor((limit-1)/curves.length)),points=[[...item.points[0]]];
    for(const [p,a,b,q] of curves)for(let i=1;i<=steps;i++){const t=i/steps,u=1-t;points.push(p.map((v,k)=>u*u*u*v+3*u*u*t*a[k]+3*u*t*t*b[k]+t*t*t*q[k]));}
    return points;
  }
  // Planar boundary arrangement. Work is bounded to two ring collections; every
  // source edge is split at crossings, then retained only where result fill
  // differs across it. Coincident pieces collapse before rings are stitched.
  function booleanRings(first,second,operation){
    if(!['union','intersection','subtract'].includes(operation))throw Error(t('Unknown Boolean operation.'));
    const eps=1e-7,tiny=1e-10,MAX_CROSSINGS=1024,MAX_PIECES=2048,MAX_VERTICES=1024,cross=(a,b)=>a[0]*b[1]-a[1]*b[0],sub=(a,b)=>a.map((v,i)=>v-b[i]);
    const area=r=>r.reduce((s,p,i)=>s+cross(p,r[(i+1)%r.length]),0)/2;
    const equal=(a,b)=>Math.hypot(...sub(a,b))<eps;
    function ring(raw){
      if(!Array.isArray(raw)||raw.length<3||raw.length>256||raw.some(p=>!Array.isArray(p)||p.length!==2||p.some(v=>!Number.isFinite(v)||Math.abs(v)>1e6)))throw Error(t('Boolean shapes need 3–256 finite points per polygon.'));
      const r=raw.map(p=>[...p]);if(equal(r[0],r.at(-1)))r.pop();
      if(r.length<3||Math.abs(area(r))<eps)throw Error(t('A polygon has no filled area.'));
      for(let i=0;i<r.length;i++){
        if(equal(r[i],r[(i+1)%r.length]))throw Error(t('Remove coincident polygon anchors first.'));
        for(let j=i+1;j<r.length;j++){
          if(j===i+1||(i===0&&j===r.length-1))continue;
          const a=r[i],b=r[(i+1)%r.length],c=r[j],d=r[(j+1)%r.length],u=sub(b,a),v=sub(d,c),w=sub(c,a),den=cross(u,v);
          if(Math.abs(den)<eps){if(Math.abs(cross(w,u))<eps){const k=Math.abs(u[0])>Math.abs(u[1])?0:1;const t=[(c[k]-a[k])/u[k],(d[k]-a[k])/u[k]].sort((x,y)=>x-y);if(t[1]>=-eps&&t[0]<=1+eps)throw Error(SELF_INTERSECTING());}}
          else{const t=cross(w,v)/den,s=cross(w,u)/den;if(t>=-eps&&t<=1+eps&&s>=-eps&&s<=1+eps)throw Error(SELF_INTERSECTING());}
        }
      }
      return r;
    }
    const rawOperands=[first,second].map(raw=>Array.isArray(raw?.[0]?.[0])?raw:[raw]);
    if(rawOperands.flat().reduce((n,r)=>n+(Array.isArray(r)?r.length:0),0)>512)throw Error(t('Boolean geometry exceeds the original 512 input-edge budget. Simplify the originals first.'));
    function operand(rr){if(rr.length>32)throw Error(t('Boolean operands exceed 32 rings.'));const rings=rr.map(ring);
      for(let i=0;i<rings.length;i++)for(let j=i+1;j<rings.length;j++)for(let a=0;a<rings[i].length;a++)for(let b=0;b<rings[j].length;b++)if(touching(rings[i][a],rings[i][(a+1)%rings[i].length],rings[j][b],rings[j][(b+1)%rings[j].length],eps))throw Error(t('Operand rings cross or touch; the originals were kept.'));return rings;}
    const a=operand(rawOperands[0]),b=operand(rawOperands[1]);
    if([...a,...b].reduce((n,r)=>n+r.length,0)>512)throw Error(t('Boolean geometry exceeds the original 512 input-edge budget. Simplify the originals first.'));
    const inside=(p,rr)=>rr.reduce((yes,r)=>yes!==insideRing(p,r),false);
    const fill=p=>{const x=inside(p,a),y=inside(p,b);return operation==='union'?x||y:operation==='intersection'?x&&y:x&&!y;};
    const edges=rr=>rr.flatMap(r=>r.map((p,i)=>({p,q:r[(i+1)%r.length],cuts:[0,1]}))),aa=edges(a),bb=edges(b);
    let crossings=0;
    const countCrossing=()=>{if(++crossings>MAX_CROSSINGS)throw Error(t('Boolean geometry is too complex (over 1024 crossings). Simplify the originals first.'));};
    for(const e of aa)for(const f of bb){
      const u=sub(e.q,e.p),v=sub(f.q,f.p),w=sub(f.p,e.p),den=cross(u,v);
      if(Math.abs(den)>eps){const t=cross(w,v)/den,s=cross(w,u)/den;if(t>=-eps&&t<=1+eps&&s>=-eps&&s<=1+eps){countCrossing();e.cuts.push(Math.max(0,Math.min(1,t)));f.cuts.push(Math.max(0,Math.min(1,s)));}}
      else if(Math.abs(cross(w,u))<eps){for(const [edge,points] of [[e,[f.p,f.q]],[f,[e.p,e.q]]]){const d=sub(edge.q,edge.p),k=Math.abs(d[0])>Math.abs(d[1])?0:1;for(const p of points){const t=(p[k]-edge.p[k])/d[k];if(t>=0&&t<=1){countCrossing();edge.cuts.push(t);}}}}
    }
    let splitPieces=0;
    for(const e of [...aa,...bb]){
      e.cuts=[...new Set(e.cuts)].sort((x,y)=>x-y);
      splitPieces+=e.cuts.length-1;
      if(splitPieces>MAX_PIECES)throw Error(t('Boolean geometry is too complex (over 2048 split edges). Simplify the originals first.'));
    }
    const vertices=[],index=p=>{let i=vertices.findIndex(q=>equal(p,q));if(i>=0&&Math.hypot(...sub(p,vertices[i]))>1e-9)throw Error(t('Boolean vertices are too close to resolve safely.'));if(i<0){if(vertices.length>=MAX_VERTICES)throw Error(t('Boolean geometry is too complex (over 1024 vertices). Simplify the originals first.'));i=vertices.length;vertices.push(p);}return i;},pieces=new Map();
    for(const e of [...aa,...bb]){
      const cuts=e.cuts;
      for(let i=1;i<cuts.length;i++){
        const p=mix(e.p,e.q,cuts[i-1]),q=mix(e.p,e.q,cuts[i]),v=sub(q,p),len=Math.hypot(...v);if(len===0)continue;
        if(len<=eps)throw Error(t('Boolean edges are too close to resolve safely; the originals were kept.'));
        const m=mix(p,q);let delta=Math.min(1e-5,len*1e-4);
        // Keep classification probes inside narrow slivers rather than
        // stepping across an unrelated boundary and dropping that geometry.
        for(const other of [...aa,...bb]){
          const d=sub(other.q,other.p),w=sub(m,other.p),length2=d[0]*d[0]+d[1]*d[1],t=Math.max(0,Math.min(1,(w[0]*d[0]+w[1]*d[1])/length2));
          const distance=Math.hypot(...sub(m,mix(other.p,other.q,t)));
          if(distance>tiny&&distance<=eps)throw Error(BOUNDARIES_TOO_CLOSE());
          if(distance>eps)delta=Math.min(delta,distance/4);
        }
        if(delta<eps/10)throw Error(t('Boolean boundaries are too close to resolve safely.'));
        const normal=[-v[1]*delta/len,v[0]*delta/len];
        const left=fill(m.map((x,k)=>x+normal[k])),right=fill(m.map((x,k)=>x-normal[k]));if(left===right)continue;
        const start=index(left?p:q),end=index(left?q:p);pieces.set(`${start}:${end}`,[start,end]);
      }
    }
    const outgoing=new Map(),incoming=new Map();for(const [key,[s,t]] of pieces){if(outgoing.has(s)||incoming.has(t))throw Error(AMBIGUOUS());outgoing.set(s,{key,t});incoming.set(t,s);}
    const result=[];while(pieces.size){const start=pieces.values().next().value[0],r=[];let at=start;do{const next=outgoing.get(at);if(!next||!pieces.has(next.key))throw Error(t('Boolean boundary could not be resolved safely.'));r.push(vertices[at]);pieces.delete(next.key);at=next.t;}while(at!==start);
      // Simplify collinear splits without changing the boundary.
      let changed=true;while(changed&&r.length>3){changed=false;for(let i=0;i<r.length;i++){const p=r[(i+r.length-1)%r.length],q=r[i],s=r[(i+1)%r.length];if(Math.abs(cross(sub(q,p),sub(s,q)))<eps){r.splice(i,1);changed=true;break;}}}
      if(r.length>256||result.length>=32)throw Error(t('Boolean result exceeds 32 rings or 256 anchors per ring.'));result.push(r);
    }
    return result;
  }
  function booleanObjects(items,operation,height){
    if(!Array.isArray(items)||items.length!==2)throw Error(t('Select exactly two polygon drawings.'));
    if(!Number.isFinite(height)||height<=0)throw Error(t('Invalid sheet height.'));
    const transforms=typeof module!=='undefined'&&module.exports?require('./render-transforms.js'):globalThis.AtlasRenderTransforms;
    for(const item of items){
      if(item.origin)throw Error(t('Convert terrain-linked polygons to ordinary author drawings before combining them.'));
      if(item.kind!=='polygon'||(!item.points?.length&&!item.rings?.length))throw Error(t('Select two freeform polygon drawings.'));
      if(item.masks?.length||item.texture||item.asset||item.clip||item.blend!=='normal')throw Error(t('Use ordinary polygons without textures, masks, clips or blend effects.'));
      if(item.layer!==items[0].layer||JSON.stringify(item.group_path)!==JSON.stringify(items[0].group_path)||item.group!==items[0].group)throw Error(t('Choose polygons on the same layer and in the same group.'));
      validate(item.handles||[],item.kind,item.points);
      if(item.rings?.length)validateRingHandles(item.ring_handles||[],validateRings(item.rings,item.kind,item.points,item.handles||[]));
    }
    // Curved rings enter as straight edges traced along their curves.
    const input=items.map(item=>{const at=p=>{const q=transforms.toSheet(item,p,height);return [q.x,q.y];};return item.rings?.length?flattenRings(item.rings,item.ring_handles,at):[sample(item,129).map(at)];});
    const rings=booleanRings(...input,operation);
    // Replacing two shapes with nothing would read as a deletion.
    if(!rings.length)throw Error(operation==='intersection'
      ?t('These shapes do not overlap, so their intersection is empty. The originals were kept.')
      :t('Subtracting this shape leaves nothing. The originals were kept.'));
    const compound=rings.some(r=>signedArea(r)<0);
    return (compound?[rings]:rings.map(r=>[r])).map((parts,i)=>{
      const all=parts.flat(),xs=all.map(p=>p[0]),ys=all.map(p=>p[1]),left=Math.min(...xs),right=Math.max(...xs),top=Math.min(...ys),bottom=Math.max(...ys),cx=(left+right)/2,cy=(top+bottom)/2;
      // Wider than 4:1, the frame grows past the height so aspect stays within 4.
      const scale=Math.max((bottom-top)/2,(right-left)/8,.25*5),aspect=Math.max(.25,(right-left)/(2*scale));
      if(scale>500||aspect>4||cx<0||cx>1000||cy<0||cy>height)throw Error(t('Boolean result exceeds the drawing frame limits. Move or resize the originals first.'));
      const local=parts.map(r=>r.map(p=>[clamp((p[0]-cx)/(scale*aspect)),clamp((p[1]-cy)/scale)]));
      const result={...items[0],name:`${operation} ${i+1}`,x:cx/10,y:cy*100/height,size:scale/5,aspect,angle:0,flip:false,shear_x:0,shear_y:0,handles:[],points:compound?[]:local[0]};
      delete result.linked_handles;delete result.rings;delete result.ring_handles;delete result.ring_linked_handles;if(compound)result.rings=validateRings(local,'polygon',[],[]);return result;
    });
  }
  return {booleanRings,booleanObjects,flatten,flattenRings,mergeCubics,validateRings,validateRingHandles,validateRingLinks,ringView,ringSamples,commitRings,setRingHandle,curveRing,setRingAnchor,splitRing,removeRingAnchor,ringsPath,insideRing,touching,signedArea,validate,validateLinks,setHandle,path,smooth,split,remove,sample};
}));
