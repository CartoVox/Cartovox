/* SPDX-License-Identifier: MIT
 * Physical wall strips. Keep in step with world/scene_walls.py.
 * Points are in the caller's frame. Gaps are fractions along the spine.
 * The VTT sees the spine, never the displaced outer edge of a rock rim. */
(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CartoVoxWalls = api;
})(globalThis, function() {
  'use strict';
  const t = key => globalThis.AtlasInterfaceLanguage?.t?.(key) ?? key;
  const distance = (a,b) => Math.hypot(b[0]-a[0],b[1]-a[1]);
  const between = (a,b,t) => [a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];

  function arcPoints({centre:[x,y],radius,start_deg=0,sweep_deg}) {
    const steps=Math.ceil(Math.abs(sweep_deg)/2);
    if (!(steps>0 && steps<=180 && radius>0)) throw RangeError(t('Invalid path'));
    const result=[];
    for(let i=0;i<=steps;i++){
      const angle=(start_deg+sweep_deg*(i/steps))*Math.PI/180;
      result.push([x+radius*Math.cos(angle),y+radius*Math.sin(angle)]);
    }
    if(Math.abs(sweep_deg)===360) result[steps]=result[0];
    return result;
  }

  function centreline(points, openings=[]) {
    const line=[],distances=[];
    let total=0;
    for(const point of points){
      if(line.length){
        const length=distance(point,line.at(-1));
        if(!length)continue;
        total+=length;
      }
      line.push(point);distances.push(total);
    }
    if(!total)throw RangeError(t('A wall needs at least two points'));
    if(!openings.length)return [line];
    const pieces=[],eps=total*1e-12;
    let i=1,left=0;
    const at=d=>{
      if(Math.abs(d-distances[i-1])<eps)return line[i-1];
      if(Math.abs(d-distances[i])<eps)return line[i];
      return between(line[i-1],line[i],(d-distances[i-1])/(distances[i]-distances[i-1]));
    };
    for(const gap of [...openings,{start:1,end:1}]){
      const right=total*gap.start;
      if(right>left+eps){
        while(i<line.length-1&&distances[i]<=left+eps)i++;
        const part=[at(left)];
        while(distances[i]<right-eps)part.push(line[i++]);
        part.push(at(right));
        pieces.push(part);
      }
      left=total*gap.end;
    }
    if(!distance(line[0],line.at(-1))&&pieces.length>1&&!distance(pieces[0][0],pieces.at(-1).at(-1)))
      pieces[0]=pieces.pop().slice(0,-1).concat(pieces[0]);
    return pieces;
  }

  function noise(seed,i){
    let h=(seed+Math.imul(i,374761393))>>>0;
    h=Math.imul(h^(h>>>13),1274126177);
    return ((h^(h>>>16))>>>0)/4294967295-.5;
  }

  function strip(line,radius,rim,step){
    if(rim!=null){
      const jagged=[];
      for(let i=1;i<line.length;i++){
        const a=line[i-1],b=line[i],count=Math.max(1,Math.ceil(distance(a,b)/step-1e-9));
        for(let j=0;j<count;j++)jagged.push(between(a,b,j/count));
      }
      line=[...jagged,line.at(-1)];
    }
    const closed=!distance(line[0],line.at(-1)),normals=[];
    for(let i=1;i<line.length;i++){
      const a=line[i-1],b=line[i],length=distance(a,b);
      normals.push([(a[1]-b[1])/length,(b[0]-a[0])/length]);
    }
    const left=[],right=[];
    for(let i=0;i<line.length;i++){
      const [x,y]=line[i],a=normals.at(i||closed?i-1:0),b=normals[i]||normals.at(closed?0:-1);
      let u=a[0]+b[0],v=a[1]+b[1],length=Math.hypot(u,v);
      if(length<1e-9){u=2*b[0];v=2*b[1];length=2;}
      const scale=radius*Math.min(4,2/length)/length;
      const station=closed&&i===normals.length?0:i;
      const push=(edge,side)=>{
        let d=side*scale;
        if(rim!=null)d*=1+.8*noise(rim,station*2+(side===1?1:0));
        edge.push([x+u*d,y+v*d]);
      };
      push(left,1);push(right,-1);
    }
    return left.concat(right.reverse());
  }

  function wallGeometry({line,arc,thickness_ft,openings,rim},unitsPerFt=1){
    if(Boolean(line)===Boolean(arc)||!(thickness_ft>0&&unitsPerFt>0))throw RangeError(t('Invalid path'));
    const points=line||arcPoints(arc),runs=centreline(points,openings);
    const length=rim==null?0:points.slice(1).reduce((sum,b,i)=>sum+distance(points[i],b),0);
    const radius=thickness_ft*unitsPerFt/2,step=Math.max(radius,length/512);
    return {centreline:runs,polygons:runs.map(run=>strip(run,radius,rim,step))};
  }
  return {wallGeometry,arcPoints,centreline};
});
