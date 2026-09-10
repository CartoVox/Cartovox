/* Full-detail reference raster; never a stamp or simulated terrain. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderReference=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const PREFIX='data:image/png;base64,',MAX_BYTES=8*1048576,MAX_PIXELS=16000000,MAX_SIDE=8192;
  let lastData=null,lastSize=null;
  function inspect(data){
    if(data===lastData&&lastSize)return lastSize;
    if(typeof data!=='string'||!data.startsWith(PREFIX)||data.length>PREFIX.length+4*Math.ceil(MAX_BYTES/3))throw Error('Reference must be a PNG of at most 8 MiB.');
    const encoded=data.slice(PREFIX.length);if(encoded.length%4||!/^[A-Za-z0-9+/]*={0,2}$/.test(encoded))throw Error('Invalid reference encoding.');
    let bytes;try{bytes=atob(encoded);}catch(_){throw Error('Invalid reference encoding.');}
    const uint=at=>bytes.charCodeAt(at)*16777216+bytes.charCodeAt(at+1)*65536+bytes.charCodeAt(at+2)*256+bytes.charCodeAt(at+3);
    if(bytes.length>MAX_BYTES||bytes.slice(0,8)!=='\x89PNG\r\n\x1a\n'||bytes.slice(12,16)!=='IHDR')throw Error('Choose a PNG reference.');
    const width=uint(16),height=uint(20);
    if(!width||!height||width>MAX_SIDE||height>MAX_SIDE||width*height>MAX_PIXELS)throw Error('Reference supports up to 8192 pixels per side and 16 million pixels.');
    let at=8,ended=false;while(at+12<=bytes.length){const n=uint(at),type=bytes.slice(at+4,at+8);if(type==='acTL')throw Error('Animated reference images are not supported.');if(at+n+12>bytes.length)throw Error('Incomplete reference PNG.');at+=n+12;if(type==='IEND'){ended=n===0&&at===bytes.length;break;}}
    if(!ended)throw Error('Incomplete reference PNG.');lastData=data;lastSize={width,height};return lastSize;
  }
  function validate(raw){
    if(raw==null)return null;
    if(typeof raw==='object'&&!Array.isArray(raw))raw={rotation:0,...raw};
    if(typeof raw!=='object'||Array.isArray(raw)||![ 'data,export,height,name,opacity,rotation,source_format,visible,width,width_percent,x,y', 'calibration,data,export,height,name,opacity,rotation,source_format,visible,width,width_percent,x,y'].includes(Object.keys(raw).sort().join(',')))throw Error('Invalid reference-map options.');
    if(typeof raw.name!=='string'||!raw.name.trim()||raw.name.length>120||/[\x00-\x1f]/.test(raw.name))throw Error('Use a printable reference name up to 120 characters.');
    if(!['png','jpeg'].includes(raw.source_format)||typeof raw.visible!=='boolean'||typeof raw.export!=='boolean')throw Error('Invalid reference format or flags.');
    for(const [key,lo,hi]of [['x',0,100],['y',0,100],['width_percent',.001,400],['opacity',0,1],['rotation',-180,180]])if(typeof raw[key]!=='number'||!Number.isFinite(raw[key])||raw[key]<lo||raw[key]>hi)throw Error('Invalid reference '+key+'.');
    const size=inspect(raw.data);if(size.width!==raw.width||size.height!==raw.height)throw Error('Reference dimensions do not match its image.');
    if(Object.hasOwn(raw,'calibration')){const placement=calibratedTransform(raw,raw.calibration);if(Object.keys(placement).some(k=>Math.abs(raw[k]-placement[k])>1e-6))throw Error('Reference calibration does not match its placement.');}
    return {...raw,name:raw.name.trim()};
  }
  function uncalibrated(spec){const {calibration,...plain}=spec;return plain;}
  function fit(spec,height){spec=uncalibrated(spec);const a=(spec.rotation||0)*Math.PI/180,c=Math.abs(Math.cos(a)),s=Math.abs(Math.sin(a)),ratio=spec.height/spec.width;return {...spec,x:50,y:50,width_percent:Math.min(100/(c+ratio*s),height/10/(s+ratio*c))};}
  function transform(spec,height){return `rotate(${spec.rotation||0} ${spec.x*10} ${spec.y*height/100})`;}
  function imagePoint(spec,height,p){const a=-(spec.rotation||0)*Math.PI/180,c=Math.cos(a),s=Math.sin(a),dx=p.x-spec.x*10,dy=p.y-spec.y*height/100,b=bounds(spec,height);return {x:(c*dx-s*dy)/b.width+.5,y:(s*dx+c*dy)/b.height+.5};}
  function align(spec,height,points){
    spec=uncalibrated(spec);
    if(!Array.isArray(points)||points.length!==4||points.some(p=>!p||!Number.isFinite(p.x)||!Number.isFinite(p.y)||p.x<0||p.x>1000||p.y<0||p.y>height))throw Error('Choose four points inside the canvas.');
    for(const p of points.slice(0,2)){const q=imagePoint(spec,height,p);if(q.x<0||q.x>1||q.y<0||q.y>1)throw Error('Choose the first two landmarks inside the reference image.');}
    const [a,b,u,v]=points,dx=b.x-a.x,dy=b.y-a.y,ex=v.x-u.x,ey=v.y-u.y;
    const before=Math.hypot(dx,dy),after=Math.hypot(ex,ey);
    if(before<2||after<2)throw Error('Choose distinct landmarks at least 2 canvas units apart.');
    const scale=after/before,angle=Math.atan2(ey,ex)-Math.atan2(dy,dx),c=Math.cos(angle),s=Math.sin(angle),cx=spec.x*10-a.x,cy=spec.y*height/100-a.y;
    const result={...spec,x:(u.x+scale*(c*cx-s*cy))/10,y:(u.y+scale*(s*cx+c*cy))/height*100,width_percent:spec.width_percent*scale,rotation:((spec.rotation||0)+angle*180/Math.PI+540)%360-180};
    // Numerical noise at an exact sheet boundary must not reject a valid fit.
    for(const key of ['x','y'])if(result[key]>-1e-9&&result[key]<100+1e-9)result[key]=Math.max(0,Math.min(100,result[key]));
    try{return validate(result);}catch(error){throw Error('Alignment exceeds reference position or size limits. Choose different destination points. '+error.message);}
  }
  function calibratedTransform(spec,calibration){
    if(!calibration||typeof calibration!=='object'||Array.isArray(calibration)||Object.keys(calibration).sort().join(',')!=='points,projection,version'||calibration.version!==1||calibration.projection!=='plate-carree')throw Error('Unsupported geographic reference calibration.');
    const points=calibration.points;
    if(!Array.isArray(points)||points.length!==2)throw Error('Choose two geographic control points.');
    for(const p of points){if(!p||typeof p!=='object'||Array.isArray(p)||Object.keys(p).sort().join(',')!=='lat,lon,u,v')throw Error('Invalid geographic control point.');for(const[k,lo,hi]of [['u',0,1],['v',0,1],['lat',-90,90],['lon',-180,180]])if(typeof p[k]!=='number'||!Number.isFinite(p[k])||p[k]<lo||p[k]>hi)throw Error('Invalid geographic '+k+'.');}
    if(Math.abs(points[1].lon-points[0].lon)>180)throw Error('Control points cross the date line; choose points within one longitude span of 180 degrees.');
    const[a,b]=points,ratio=spec.height/spec.width,ax=a.u*1000,ay=a.v*1000*ratio,dx=(b.u-a.u)*1000,dy=(b.v-a.v)*1000*ratio,ux=(a.lon+180)/360*1000,uy=(90-a.lat)/180*500,ex=(b.lon-a.lon)/360*1000,ey=(a.lat-b.lat)/180*500,before=Math.hypot(dx,dy),after=Math.hypot(ex,ey);
    if(before<2||after<2)throw Error('Choose distinct control points at least 2 sheet units apart.');
    const scale=after/before,angle=Math.atan2(ey,ex)-Math.atan2(dy,dx),c=Math.cos(angle),s=Math.sin(angle),cx=500-ax,cy=500*ratio-ay;
    const result={x:(ux+scale*(c*cx-s*cy))/10,y:(uy+scale*(s*cx+c*cy))/5,width_percent:scale*100,rotation:(angle*180/Math.PI+540)%360-180};
    for(const k of ['x','y'])if(result[k]>-1e-9&&result[k]<100+1e-9)result[k]=Math.max(0,Math.min(100,result[k]));
    for(const[k,lo,hi]of [['x',0,100],['y',0,100],['width_percent',.001,400]])if(result[k]<lo||result[k]>hi)throw Error('Geographic calibration exceeds reference placement limits.');
    return result;
  }
  function calibrate(spec,points){const calibration={version:1,projection:'plate-carree',points:points.map(p=>({...p}))};return validate({...spec,...calibratedTransform(spec,calibration),calibration});}
  function bounds(spec,height){const width=spec.width_percent*10,h=width*spec.height/spec.width;return {x:spec.x*10-width/2,y:spec.y*height/100-h/2,width,height:h};}
  async function verify(spec){if(!spec)return;let bitmap;try{bitmap=await createImageBitmap(new Blob([Uint8Array.from(atob(spec.data.slice(PREFIX.length)),c=>c.charCodeAt(0))],{type:'image/png'}));if(bitmap.width!==spec.width||bitmap.height!==spec.height)throw Error();}catch(_){throw Error('Reference image could not be decoded.');}finally{bitmap?.close();}}
  function jpegSize(bytes){
    if(bytes[0]!==255||bytes[1]!==216)throw Error('Choose a PNG or JPEG image.');
    let at=2;
    while(at+4<=bytes.length){
      if(bytes[at++]!==255)throw Error('Invalid JPEG header.');
      while(bytes[at]===255)at++;const marker=bytes[at++];
      if(marker===0xd9||marker===0xda)break;
      if(marker===0x01||(marker>=0xd0&&marker<=0xd7))continue;
      const n=bytes[at]*256+bytes[at+1];if(n<2||at+n>bytes.length)break;
      if([0xc0,0xc1,0xc2].includes(marker)&&n>=8){const height=bytes[at+3]*256+bytes[at+4],width=bytes[at+5]*256+bytes[at+6];if(!width||!height||width>MAX_SIDE||height>MAX_SIDE||width*height>MAX_PIXELS)throw Error('Reference supports up to 8192 pixels per side and 16 million pixels.');return {width,height};}
      at+=n;
    }
    throw Error('Unsupported or incomplete JPEG header.');
  }
  async function importImage(file,doc,height){
    if(file.size>MAX_BYTES||!['image/png','image/jpeg'].includes(file.type))throw Error('Choose a still PNG or JPEG up to 8 MiB.');
    if(file.type==='image/png'){const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(Error('Reference could not be read.'));reader.readAsDataURL(file);});inspect(data);}
    if(file.type==='image/jpeg')jpegSize(new Uint8Array(await file.arrayBuffer()));
    let bitmap;try{
      bitmap=await createImageBitmap(file);
      if(bitmap.width>MAX_SIDE||bitmap.height>MAX_SIDE||bitmap.width*bitmap.height>MAX_PIXELS)throw Error('Reference supports up to 8192 pixels per side and 16 million pixels.');
      const canvas=doc.createElement('canvas');canvas.width=bitmap.width;canvas.height=bitmap.height;canvas.getContext('2d').drawImage(bitmap,0,0);
      const spec=fit({name:file.name.slice(0,120)||'Reference map',data:canvas.toDataURL('image/png'),width:bitmap.width,height:bitmap.height,source_format:file.type==='image/jpeg'?'jpeg':'png',x:50,y:50,width_percent:100,rotation:0,opacity:.5,visible:true,export:false},height);
      return validate(spec);
    }finally{bitmap?.close();}
  }
  return {calibrate,calibratedTransform,uncalibrated,validate,inspect,jpegSize,fit,bounds,transform,imagePoint,align,verify,importImage,PREFIX,MAX_BYTES,MAX_PIXELS,MAX_SIDE};
}));
