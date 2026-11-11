/* Reference images in their own projection, across the date line, or bent
   to their control points: the browser twin of world/reference_warp.py.

   A `version: 2` calibration names the projection the scanned map is drawn
   in, its central meridian (longitudes are read relative to it, so a map
   that straddles the date line keeps its halves together), and a method:
   `fit` keeps the map's shape (one scale and one turn), `warp` bends it
   through every control point with a thin-plate spline. Every function that
   computes geometry does the same arithmetic in the same order as its Python
   twin; tests/test_reference_warp.py holds them to 1e-9. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasReferenceWarp=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const PROJECTIONS=['plate-carree','mercator','robinson','mollweide','sinusoidal','equal-earth'],METHODS=['fit','warp'];
  const MAX_FIT_POINTS=12,MIN_WARP_POINTS=4,MAX_WARP_POINTS=40,MERCATOR_LIMIT=85,PLANE=500/Math.PI,STEPS=64;
  const NAMES={'plate-carree':'Plate Carrée',mercator:'Mercator',robinson:'Robinson',mollweide:'Mollweide',sinusoidal:'Sinusoidal','equal-earth':'Equal Earth'};
  const ROBINSON=[[1,0],[.9986,.062],[.9954,.124],[.99,.186],[.9822,.248],[.973,.31],[.96,.372],[.9427,.434],[.9216,.4958],[.8962,.5571],
    [.8679,.6176],[.835,.6769],[.7986,.7346],[.7597,.7903],[.7186,.8435],[.6732,.8936],[.6213,.9394],[.5722,.9761],[.5322,1]];
  const EE=[1.340264,-0.081106,0.000893,0.003796],EE_M=Math.sqrt(3)/2,rad=Math.PI/180;
  const relative=(lon,central)=>{const d=lon-central;return d-360*Math.floor((d+180)/360);};
  function bisect(f,target,lo,hi){for(let i=0;i<STEPS;i++){const mid=(lo+hi)/2;if(f(mid)<target)lo=mid;else hi=mid;}return (lo+hi)/2;}
  function robinson(degrees){
    const t=Math.min(degrees,90)/5,i=Math.min(Math.floor(t),17),f=t-i;
    const row=k=>k<0?[ROBINSON[-k][0],-ROBINSON[-k][1]]:k>18?[2*ROBINSON[18][0]-ROBINSON[17][0],2*ROBINSON[18][1]-ROBINSON[17][1]]:ROBINSON[k];
    const out=[];
    for(const c of [0,1]){const p0=row(i-1)[c],p1=row(i)[c],p2=row(i+1)[c],p3=row(i+2)[c];out.push(p1+.5*f*(p2-p0+f*(2*p0-5*p1+4*p2-p3+f*(3*(p1-p2)+p3-p0))));}
    return out;
  }
  const mollweideTheta=phi=>bisect(t=>2*t+Math.sin(2*t),Math.PI*Math.sin(phi),-Math.PI/2,Math.PI/2);
  function eeY(theta){const[a1,a2,a3,a4]=EE,t2=theta*theta;return theta*(a1+a2*t2+t2*t2*t2*(a3+a4*t2));}
  function eeD(theta){const[a1,a2,a3,a4]=EE,t2=theta*theta;return a1+3*a2*t2+t2*t2*t2*(7*a3+9*a4*t2);}
  /* [g, h] for latitude phi (radians): x = λ·g(φ), y = h(φ); null where the projection cannot draw it. */
  function row(projection,phi){
    if(projection==='plate-carree')return [1,phi];
    if(projection==='mercator')return Math.abs(phi)>MERCATOR_LIMIT*rad+1e-12?null:[1,Math.log(Math.tan(Math.PI/4+phi/2))];
    if(projection==='sinusoidal')return [Math.cos(phi),phi];
    if(projection==='mollweide'){const theta=mollweideTheta(phi);return [2*Math.sqrt(2)/Math.PI*Math.cos(theta),Math.sqrt(2)*Math.sin(theta)];}
    if(projection==='robinson'){const[x,y]=robinson(Math.abs(phi/rad));return [.8487*x,1.3523*(phi>=0?y:-y)];}
    if(projection==='equal-earth'){const theta=Math.asin(EE_M*Math.sin(phi));return [2*Math.sqrt(3)*Math.cos(theta)/(3*eeD(theta)),eeY(theta)];}
    throw Error(t('Unknown reference projection.'));
  }
  function forward(projection,lam,phi){const g=row(projection,phi);return g?[PLANE*lam*g[0],-PLANE*g[1]]:null;}
  function inverse(projection,x,y){
    x/=PLANE;y=-y/PLANE;let lam,phi;
    if(projection==='plate-carree'){if(Math.abs(y)>Math.PI/2)return null;lam=x;phi=y;}
    else if(projection==='mercator'){lam=x;phi=2*Math.atan(Math.exp(y))-Math.PI/2;}
    else if(projection==='sinusoidal'){if(Math.abs(y)>Math.PI/2)return null;const c=Math.cos(y);lam=c>1e-12?x/c:0;phi=y;}
    else if(projection==='mollweide'){const s=y/Math.sqrt(2);if(Math.abs(s)>1)return null;const theta=Math.asin(s);phi=Math.asin(Math.max(-1,Math.min(1,(2*theta+Math.sin(2*theta))/Math.PI)));const c=Math.cos(theta);lam=c>1e-12?Math.PI*x/(2*Math.sqrt(2)*c):0;}
    else if(projection==='robinson'){const target=Math.abs(y)/1.3523;if(target>1)return null;const degrees=bisect(d=>robinson(d)[1],target,0,90);phi=degrees*rad*(y>=0?1:-1);lam=x/(.8487*robinson(degrees)[0]);}
    else if(projection==='equal-earth'){const top=Math.asin(EE_M);if(Math.abs(y)>eeY(top))return null;const theta=bisect(eeY,y,-top,top);phi=Math.asin(Math.max(-1,Math.min(1,Math.sin(theta)/EE_M)));lam=3*x*eeD(theta)/(2*Math.sqrt(3)*Math.cos(theta));}
    else throw Error(t('Unknown reference projection.'));
    return Math.abs(lam)>Math.PI+1e-9?null:[lam,phi];
  }
  const number=(value,lo,hi,name)=>{if(typeof value!=='number'||!Number.isFinite(value)||value<lo||value>hi)throw Error(t('Invalid geographic {field}.',{field:name}));};
  function check(calibration){
    if(!calibration||typeof calibration!=='object'||Array.isArray(calibration)||Object.keys(calibration).sort().join(',')!=='central_lon,method,points,projection,version'||calibration.version!==2)throw Error(t('Unsupported geographic reference calibration.'));
    if(!METHODS.includes(calibration.method))throw Error(t('Unknown reference calibration method.'));
    if(!PROJECTIONS.includes(calibration.projection))throw Error(t('Unknown reference projection.'));
    number(calibration.central_lon,-180,180,t('central meridian'));
    const points=calibration.points,warp=calibration.method==='warp',lo=warp?MIN_WARP_POINTS:2,hi=warp?MAX_WARP_POINTS:MAX_FIT_POINTS;
    if(!Array.isArray(points)||points.length<lo||points.length>hi)throw Error(warp?t('Choose {min} to {max} geographic control points to warp a reference.',{min:lo,max:hi}):t('Choose {min} to {max} geographic control points.',{min:lo,max:hi}));
    for(const p of points){
      if(!p||typeof p!=='object'||Array.isArray(p)||Object.keys(p).sort().join(',')!=='lat,lon,u,v')throw Error(t('Invalid geographic control point.'));
      for(const[k,a,b]of [['u',0,1],['v',0,1],['lat',-90,90],['lon',-180,180]])number(p[k],a,b,k);
      if(calibration.projection==='mercator'&&Math.abs(p.lat)>MERCATOR_LIMIT)throw Error(t('Mercator maps stop at {limit}° north and south; choose control points inside them.',{limit:MERCATOR_LIMIT}));
    }
    return points;
  }
  function pairs(spec,calibration){const ratio=spec.height/spec.width;return calibration.points.map(p=>[[p.u*1000,p.v*1000*ratio],forward(calibration.projection,relative(p.lon,calibration.central_lon)*rad,p.lat*rad)]);}
  function similarity(list){
    const n=list.length;
    if(n===2){
      const[[a,b],[c,d]]=list,dx=c[0]-a[0],dy=c[1]-a[1],ex=d[0]-b[0],ey=d[1]-b[1],before=Math.hypot(dx,dy),after=Math.hypot(ex,ey);
      if(before<2||after<2)throw Error(t('Choose distinct control points at least 2 sheet units apart.'));
      return {scale:after/before,angle:Math.atan2(ey,ex)-Math.atan2(dy,dx),anchor:a,plane:b};
    }
    let sx=0,sy=0,tx=0,ty=0;for(const[a]of list){sx+=a[0];}for(const[a]of list){sy+=a[1];}for(const[,b]of list){tx+=b[0];}for(const[,b]of list){ty+=b[1];}
    sx/=n;sy/=n;tx/=n;ty/=n;
    let dot=0,cross=0,norm=0,spread=0;
    for(const[[x0,y0],[X0,Y0]]of list){const x=x0-sx,y=y0-sy,X=X0-tx,Y=Y0-ty;dot+=x*X+y*Y;cross+=x*Y-y*X;norm+=x*x+y*y;spread+=X*X+Y*Y;}
    if(norm<n||spread<n)throw Error(t('Choose control points spread at least 2 sheet units apart.'));
    /* As world/reference_warp.py: a mirrored layout leaves no scale and turn to fit. */
    if(!(Math.hypot(dot,cross)>1e-6*Math.sqrt(norm*spread)))throw Error(t('These control points do not fit one scale and turn; the map may be mirrored. Check each point, or warp the reference instead.'));
    return {scale:Math.hypot(dot,cross)/norm,angle:Math.atan2(cross,dot),anchor:[sx,sy],plane:[tx,ty]};
  }
  const kernel=r2=>r2>0?r2*Math.log(r2):0;
  function solve(rows){
    const size=rows.length;
    for(let k=0;k<size;k++){
      let pivot=k;for(let i=k+1;i<size;i++)if(Math.abs(rows[i][k])>Math.abs(rows[pivot][k]))pivot=i;
      if(Math.abs(rows[pivot][k])<1e-12)throw Error(t('Warp control points must not all lie along one line.'));
      [rows[k],rows[pivot]]=[rows[pivot],rows[k]];
      for(let i=k+1;i<size;i++){const f=rows[i][k]/rows[k][k];if(f)for(let j=k;j<size+2;j++)rows[i][j]-=f*rows[k][j];}
    }
    const out=Array.from({length:size},()=>[0,0]);
    for(let k=size-1;k>=0;k--)for(const c of [0,1]){let total=rows[k][size+c];for(let j=k+1;j<size;j++)total-=rows[k][j]*out[j][c];out[k][c]=total/rows[k][k];}
    return out;
  }
  /* The thin-plate spline through every source → target pair, sources centred and scaled to unit spread. */
  function spline(source,target){
    const n=source.length;let cx=0,cy=0,d=0;
    for(const[x]of source)cx+=x;for(const[,y]of source)cy+=y;cx/=n;cy/=n;
    for(const[x,y]of source)d+=(x-cx)**2+(y-cy)**2;d=Math.sqrt(d/n);
    if(!(d>0))throw Error(t('Warp control points must not all lie along one line.'));
    const q=source.map(([x,y])=>[(x-cx)/d,(y-cy)/d]),rows=[];
    for(let i=0;i<n;i++)rows.push([...q.map(p=>kernel((q[i][0]-p[0])**2+(q[i][1]-p[1])**2)),1,q[i][0],q[i][1],target[i][0],target[i][1]]);
    for(let k=0;k<3;k++)rows.push([...q.map(p=>k===0?1:p[k-1]),0,0,0,0,0]);
    const solution=solve(rows);
    return {cx,cy,d,q,w:solution.slice(0,n),a:solution.slice(n)};
  }
  function splineAt(s,x,y){
    const qx=(x-s.cx)/s.d,qy=(y-s.cy)/s.d,a=s.a;
    let fx=a[0][0]+a[1][0]*qx+a[2][0]*qy,fy=a[0][1]+a[1][1]*qx+a[2][1]*qy;
    for(let i=0;i<s.q.length;i++){const k=kernel((qx-s.q[i][0])**2+(qy-s.q[i][1])**2);fx+=s.w[i][0]*k;fy+=s.w[i][1]*k;}
    return [fx,fy];
  }
  function apart(points,refusal){for(let i=0;i<points.length;i++)for(let j=i+1;j<points.length;j++)if(Math.hypot(points[i][0]-points[j][0],points[i][1]-points[j][1])<2)throw Error(refusal);}
  /* What a calibration does, worked out once: the fitted similarity, or a
     warp's forward and inverse splines (fitted separately, as GDAL does). */
  function model(spec,calibration){
    check(calibration);
    const list=pairs(spec,calibration),out={method:calibration.method,projection:calibration.projection,central:calibration.central_lon,ratio:spec.height/spec.width};
    if(calibration.method==='fit'){const {scale,angle,anchor,plane}=similarity(list);Object.assign(out,{scale,cos:Math.cos(angle),sin:Math.sin(angle),anchor,plane});}
    else{apart(list.map(p=>p[0]),t('Choose control points on the image at least 2 sheet units apart.'));apart(list.map(p=>p[1]),t('Choose world destinations at least 2 sheet units apart.'));out.forward=spline(list.map(p=>p[0]),list.map(p=>p[1]));out.inverse=spline(list.map(p=>p[1]),list.map(p=>p[0]));}
    return out;
  }
  function toPlane(m,x,y){
    if(m.method==='fit'){const dx=x-m.anchor[0],dy=y-m.anchor[1];return [m.plane[0]+m.scale*(m.cos*dx-m.sin*dy),m.plane[1]+m.scale*(m.sin*dx+m.cos*dy)];}
    return splineAt(m.forward,x,y);
  }
  function fromPlane(m,X,Y){
    if(m.method==='fit'){const dx=X-m.plane[0],dy=Y-m.plane[1];return [m.anchor[0]+(m.cos*dx+m.sin*dy)/m.scale,m.anchor[1]+(m.cos*dy-m.sin*dx)/m.scale];}
    return splineAt(m.inverse,X,Y);
  }
  function world(m,plane){const found=inverse(m.projection,plane[0],plane[1]);return found?[relative(found[0]/rad+m.central,0),found[1]/rad]:null;}
  /* [lon, lat] of a place on the image (0-1 each way), or null. */
  const toWorld=(m,u,v)=>world(m,toPlane(m,u*1000,v*1000*m.ratio));
  /* Where on the image (0-1 each way) a longitude/latitude falls, or null. */
  function toImage(m,lon,lat){const plane=forward(m.projection,relative(lon,m.central)*rad,lat*rad);if(!plane)return null;const[x,y]=fromPlane(m,plane[0],plane[1]);return [x/1000,y/(1000*m.ratio)];}
  function haversine(a,b,radiusKm){const p1=a[0]*rad,p2=b[0]*rad,dl=(b[1]-a[1])*rad,h=Math.sin((p2-p1)/2)**2+Math.cos(p1)*Math.cos(p2)*Math.sin(dl/2)**2;return 2*radiusKm*Math.asin(Math.min(1,Math.sqrt(h)));}
  /* Each control point's miss in km. A fit is measured against itself; a
     warp passes through every point, so each is measured against the warp
     the other points make (leave one out). null: cannot be checked. */
  function residuals(spec,calibration,radiusKm=6371){
    const m=model(spec,calibration),points=calibration.points,list=pairs(spec,calibration);let predicted;
    if(m.method==='fit')predicted=points.length===2?points.map(p=>[p.lat,p.lon]):list.map(([image])=>{const p=world(m,toPlane(m,image[0],image[1]));return p?[p[1],p[0]]:null;});
    else predicted=list.map(([image],i)=>{
      const others=list.filter((_,j)=>j!==i);let one;
      try{one={...m,forward:spline(others.map(p=>p[0]),others.map(p=>p[1]))};}catch(_){return null;}
      const found=world(one,toPlane(one,image[0],image[1]));return found?[found[1],found[0]]:null;
    });
    const out=predicted.map((guess,i)=>guess?haversine(guess,[points[i].lat,points[i].lon],radiusKm):null),known=out.filter(d=>d!=null);
    return {points:out,rms_km:known.length?Math.sqrt(known.reduce((sum,d)=>sum+d*d,0)/known.length):0,max_km:known.length?Math.max(...known):0,predicted};
  }
  /* The whole degree nearest the circular mean of the points' longitudes:
     the other meridian worth reading a map from when the author names none
     (render-reference.js calibration weighs it against Greenwich). */
  function centralMeridian(points){
    let x=0,y=0;for(const p of points){x+=Math.cos(p.lon*rad);y+=Math.sin(p.lon*rad);}
    if(Math.hypot(x,y)<1e-9)return 0;
    const value=Math.round(Math.atan2(y,x)/rad);return value<-180?-180:value>180?180:value;
  }
  /* Paint the calibrated reference over a whole-world sheet of `width` ×
     `height` pixels: RGBA pixels of the source (its working copy) in, RGBA
     pixels of the sheet out, opacity left to the caller. */
  function paint(m,pixels,srcW,srcH,width,height){
    const out=new Uint8ClampedArray(width*height*4),lam=new Float64Array(width);
    for(let i=0;i<width;i++)lam[i]=relative((i+.5)/width*360-180,m.central)*rad;
    for(let j=0;j<height;j++){
      const g=row(m.projection,(90-(j+.5)/height*180)*rad);if(!g)continue;
      const Y=-PLANE*g[1];
      for(let i=0;i<width;i++){
        const[x,y]=fromPlane(m,PLANE*lam[i]*g[0],Y),px=x/1000*srcW-.5,py=y/(1000*m.ratio)*srcH-.5;
        if(!(px>=-.5&&px<=srcW-.5&&py>=-.5&&py<=srcH-.5))continue;
        const cx=Math.min(Math.max(px,0),srcW-1),cy=Math.min(Math.max(py,0),srcH-1),x0=Math.floor(cx),y0=Math.floor(cy),x1=Math.min(x0+1,srcW-1),y1=Math.min(y0+1,srcH-1),fx=cx-x0,fy=cy-y0;
        let r=0,gr=0,b=0,a=0;
        for(const[xx,yy,w]of [[x0,y0,(1-fx)*(1-fy)],[x1,y0,fx*(1-fy)],[x0,y1,(1-fx)*fy],[x1,y1,fx*fy]]){const at=(yy*srcW+xx)*4,alpha=pixels[at+3]*w;r+=pixels[at]*alpha;gr+=pixels[at+1]*alpha;b+=pixels[at+2]*alpha;a+=alpha;}
        if(a>0){const at=(j*width+i)*4;out[at]=r/a;out[at+1]=gr/a;out[at+2]=b/a;out[at+3]=a;}
      }
    }
    return out;
  }
  return {PROJECTIONS,METHODS,NAMES,MAX_FIT_POINTS,MIN_WARP_POINTS,MAX_WARP_POINTS,MERCATOR_LIMIT,PLANE,
    relative,row,forward,inverse,check,model,spline,splineAt,toWorld,toImage,residuals,centralMeridian,paint};
}));
