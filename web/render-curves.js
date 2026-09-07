/* Cubic handles are stored in the same local frame as drawing anchors. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderCurves=api;}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const mix=(a,b,t=.5)=>a.map((v,i)=>v+(b[i]-v)*t),clamp=v=>Math.max(-1,Math.min(1,v));
  function validate(value,kind,points){
    if(!Array.isArray(value))throw Error('Curve handles must be a list.');if(!value.length)return [];
    if(!['path','polygon'].includes(kind)||points.length<(kind==='polygon'?3:2)||points.length>64||value.length!==points.length)throw Error('Curves need matching handles for 2–64 anchors (3 for polygons).');
    return value.map(pair=>{if(!Array.isArray(pair)||pair.length!==2)throw Error('Each anchor needs incoming and outgoing handles.');return pair.map(p=>{if(!Array.isArray(p)||p.length!==2||p.some(v=>!['number','string'].includes(typeof v)||String(v).trim()===''||!Number.isFinite(Number(v))||Math.abs(Number(v))>1))throw Error('Invalid curve handle.');return p.map(Number);});});
  }
  function segments(item){return Array.from({length:item.kind==='polygon'?item.points.length:item.points.length-1},(_,i)=>{const j=(i+1)%item.points.length;return [item.points[i],item.handles[i][1],item.handles[j][0],item.points[j]];});}
  function path(item){return `M ${item.points[0].join(',')} `+segments(item).map(s=>`C ${s.slice(1).map(p=>p.join(',')).join(' ')}`).join(' ')+(item.kind==='polygon'?' Z':'');}
  function smooth(item){
    if(!['path','polygon'].includes(item.kind)||item.points.length<2||item.points.length>64)throw Error('Choose a drawing with 2–64 anchors to smooth.');
    const p=item.points,n=p.length,closed=item.kind==='polygon';
    return p.map((point,i)=>{const before=p[closed?(i+n-1)%n:Math.max(0,i-1)],after=p[closed?(i+1)%n:Math.min(n-1,i+1)],delta=after.map((v,k)=>(v-before[k])/6);return [point.map((v,k)=>clamp(v-delta[k])),point.map((v,k)=>clamp(v+delta[k]))];});
  }
  function split(item,index){
    if(!['path','polygon'].includes(item.kind)||item.points.length<2||index<0||index>=(item.kind==='polygon'?item.points.length:item.points.length-1))throw Error('Choose an anchor with a segment after it.');
    if(item.points.length>=(item.handles.length?64:256))throw Error('This drawing has reached its anchor limit.');
    const j=(index+1)%item.points.length;
    if(!item.handles.length){item.points.splice(index+1,0,mix(item.points[index],item.points[j]));return;}
    const [p,a,b,q]=[item.points[index],item.handles[index][1],item.handles[j][0],item.points[j]],pa=mix(p,a),ab=mix(a,b),bq=mix(b,q),left=mix(pa,ab),right=mix(ab,bq),mid=mix(left,right);
    item.handles[index][1]=pa;item.handles[j][0]=bq;item.points.splice(index+1,0,mid);item.handles.splice(index+1,0,[left,right]);
  }
  function remove(item,index){if(item.points.length<=(item.kind==='polygon'?3:2))throw Error('Keep at least two anchors, or three for a polygon.');item.points.splice(index,1);if(item.handles.length)item.handles.splice(index,1);}
  function sample(item,limit=256){
    if(!item.handles?.length)return item.points.map(p=>[...p]);
    const curves=segments(item),steps=Math.max(1,Math.floor((limit-1)/curves.length)),points=[[...item.points[0]]];
    for(const [p,a,b,q] of curves)for(let i=1;i<=steps;i++){const t=i/steps,u=1-t;points.push(p.map((v,k)=>u*u*u*v+3*u*u*t*a[k]+3*u*t*t*b[k]+t*t*t*q[k]));}
    return points;
  }
  return {validate,path,smooth,split,remove,sample};
}));
