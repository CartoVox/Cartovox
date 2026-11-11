/* Full-detail reference raster; never a stamp or simulated terrain. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderReference=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const warp=typeof module!=='undefined'&&module.exports?require('./render-reference-warp.js'):globalThis.AtlasReferenceWarp;
  const PREFIX='data:image/png;base64,',MAX_BYTES=8*1048576,MAX_PIXELS=16000000,MAX_SIDE=8192;
  let lastData=null,lastSize=null;
  function inspect(data){
    if(data===lastData&&lastSize)return lastSize;
    if(typeof data!=='string'||!data.startsWith(PREFIX)||data.length>PREFIX.length+4*Math.ceil(MAX_BYTES/3))throw Error(t('Reference must be a PNG of at most 8 MiB.'));
    const encoded=data.slice(PREFIX.length);if(encoded.length%4||!/^[A-Za-z0-9+/]*={0,2}$/.test(encoded))throw Error(t('Invalid reference encoding.'));
    let bytes;try{bytes=atob(encoded);}catch(_){throw Error(t('Invalid reference encoding.'));}
    const uint=at=>bytes.charCodeAt(at)*16777216+bytes.charCodeAt(at+1)*65536+bytes.charCodeAt(at+2)*256+bytes.charCodeAt(at+3);
    if(bytes.length>MAX_BYTES||bytes.slice(0,8)!=='\x89PNG\r\n\x1a\n'||bytes.slice(12,16)!=='IHDR')throw Error(t('Choose a PNG reference.'));
    const width=uint(16),height=uint(20);
    if(!width||!height||width>MAX_SIDE||height>MAX_SIDE||width*height>MAX_PIXELS)throw Error(t('Reference supports up to 8192 pixels per side and 16 million pixels.'));
    let at=8,ended=false;while(at+12<=bytes.length){const n=uint(at),type=bytes.slice(at+4,at+8);if(type==='acTL')throw Error(t('Animated reference images are not supported.'));if(at+n+12>bytes.length)throw Error(t('Incomplete reference PNG.'));at+=n+12;if(type==='IEND'){ended=n===0&&at===bytes.length;break;}}
    if(!ended)throw Error(t('Incomplete reference PNG.'));lastData=data;lastSize={width,height};return lastSize;
  }
  /* What the source file said about itself, kept beside its pixels (D-7).
     Same rules as world/map_reference.py: known keys only, short printable
     text, and a positive print density per axis. */
  const METADATA_TEXT=['title','author','description','copyright','software','created'],METADATA_CHARS=300;
  const REQUIRED='data,export,height,name,opacity,rotation,source_format,visible,width,width_percent,x,y'.split(','),OPTIONAL=['calibration','metadata','locked'];
  /* References one sheet may hold: `reference` plus `extra_references`,
     drawn above it in order (world/map_reference.py MAX_REFERENCES). */
  const MAX_REFERENCES=6;
  function cleanMetadata(raw){
    if(!raw||typeof raw!=='object'||Array.isArray(raw)||!Object.keys(raw).length||Object.keys(raw).some(k=>!METADATA_TEXT.includes(k)&&k!=='dpi'))throw Error(t('Invalid reference metadata.'));
    for(const key of METADATA_TEXT)if(Object.hasOwn(raw,key)&&(typeof raw[key]!=='string'||!raw[key].trim()||raw[key]!==raw[key].trim()||raw[key].length>METADATA_CHARS||/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(raw[key])))throw Error(t('Invalid reference {field}.',{field:key}));
    if(Object.hasOwn(raw,'dpi')&&(!Array.isArray(raw.dpi)||raw.dpi.length!==2||raw.dpi.some(v=>typeof v!=='number'||!Number.isFinite(v)||v<=0||v>100000)))throw Error(t('Invalid reference dpi.'));
    return raw;
  }
  function tidy(text){text=String(text).replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/g,'').trim();return text.length>METADATA_CHARS?text.slice(0,METADATA_CHARS-1).trimEnd()+'…':text;}
  function density(x,y,perInch){const round=v=>Math.round(v*perInch*10)/10;return x>0&&y>0&&x*perInch<=100000&&y*perInch<=100000?[round(x),round(y)]:null;}
  function latin1(bytes,start,end){let text='';for(let i=start;i<end;i++)text+=String.fromCharCode(bytes[i]);return text;}
  function utf8(bytes,start,end){return new TextDecoder('utf-8').decode(bytes.subarray(start,end));}
  const PNG_KEYS={Title:'title',Author:'author',Description:'description',Comment:'description',Copyright:'copyright',Software:'software','Creation Time':'created'};
  function pngMetadata(bytes){
    const out={},u32=p=>((bytes[p]<<24)>>>0)+(bytes[p+1]<<16)+(bytes[p+2]<<8)+bytes[p+3];let at=8;
    while(at+12<=bytes.length){
      const length=u32(at),type=latin1(bytes,at+4,at+8),data=at+8,end=data+length;if(end+4>bytes.length||type==='IEND')break;
      if(type==='tEXt'||type==='iTXt'){
        const zero=bytes.indexOf(0,data),field=zero>data&&zero<end?PNG_KEYS[latin1(bytes,data,zero)]:null;let text=null;
        if(field&&type==='tEXt')text=latin1(bytes,zero+1,end);
        else if(field&&bytes[zero+1]===0){const language=bytes.indexOf(0,zero+3),translated=language>=0&&language<end?bytes.indexOf(0,language+1):-1;if(translated>=0&&translated<end)text=utf8(bytes,translated+1,end);}
        if(text!=null&&!Object.hasOwn(out,field)){const value=tidy(text);if(value)out[field]=value;}
      }else if(type==='pHYs'&&length===9&&bytes[data+8]===1){const dpi=density(u32(data),u32(data+4),0.0254);if(dpi)out.dpi=dpi;}
      at=end+4;
    }
    return out;
  }
  function exifMetadata(bytes,base,end){
    const out={},little=latin1(bytes,base,base+2)==='II';
    const u16=p=>little?bytes[p]|bytes[p+1]<<8:bytes[p]<<8|bytes[p+1];
    const u32=p=>(little?bytes[p]|bytes[p+1]<<8|bytes[p+2]<<16|bytes[p+3]<<24:bytes[p]<<24|bytes[p+1]<<16|bytes[p+2]<<8|bytes[p+3])>>>0;
    if(base+8>end||u16(base+2)!==42)return out;
    const ifd=base+u32(base+4);if(ifd+2>end)return out;
    const TAGS={0x010e:'description',0x0131:'software',0x0132:'created',0x013b:'author',0x8298:'copyright'};let xres=0,yres=0,unit=2;
    for(let i=0,count=Math.min(u16(ifd),256);i<count;i++){
      const entry=ifd+2+i*12;if(entry+12>end)break;
      const tag=u16(entry),type=u16(entry+2),n=u32(entry+4),at=n>4?base+u32(entry+8):entry+8;
      if(TAGS[tag]&&type===2&&n>0&&at+n<=end){const value=tidy(utf8(bytes,at,at+n).split('\0')[0]);if(value)out[TAGS[tag]]=value;}
      else if((tag===0x011a||tag===0x011b)&&type===5){const p=base+u32(entry+8);if(p+8<=end&&u32(p+4)){const v=u32(p)/u32(p+4);if(tag===0x011a)xres=v;else yres=v;}}
      else if(tag===0x0128&&type===3)unit=u16(entry+8);
    }
    if(unit===2||unit===3){const dpi=density(xres,yres,unit===2?1:2.54);if(dpi)out.dpi=dpi;}
    return out;
  }
  function jpegMetadata(bytes){
    const out={};let at=2;
    while(at+4<=bytes.length&&bytes[at]===0xff){
      const marker=bytes[at+1];if(marker===0xd9||marker===0xda)break;
      if(marker===0x01||(marker>=0xd0&&marker<=0xd7)){at+=2;continue;}
      const data=at+4,end=at+2+bytes[at+2]*256+bytes[at+3];if(end>bytes.length)break;
      if(marker===0xe0&&latin1(bytes,data,data+5)==='JFIF\0'&&end-data>=12&&!out.dpi&&(bytes[data+7]===1||bytes[data+7]===2)){const dpi=density(bytes[data+8]*256+bytes[data+9],bytes[data+10]*256+bytes[data+11],bytes[data+7]===1?1:2.54);if(dpi)out.dpi=dpi;}
      if(marker===0xe1&&latin1(bytes,data,data+6)==='Exif\0\0')Object.assign(out,exifMetadata(bytes,data+6,end));
      at=end;
    }
    return out;
  }
  /* The file's own description of itself, or nothing when it says nothing. */
  function readMetadata(bytes,format){
    const found=format==='png'?pngMetadata(bytes):format==='jpeg'?jpegMetadata(bytes):{};
    return Object.keys(found).length?cleanMetadata(found):undefined;
  }
  function describeMetadata(meta){
    if(!meta)return '';
    const parts=[];
    if(meta.title)parts.push(`“${meta.title}”`);
    if(meta.author)parts.push(`by ${meta.author}`);
    if(meta.copyright)parts.push(/^(©|\(c\)|copyright\b)/i.test(meta.copyright)?meta.copyright:`© ${meta.copyright}`);
    if(meta.software)parts.push(`made with ${meta.software}`);
    if(meta.created)parts.push(`created ${meta.created}`);
    if(meta.dpi)parts.push(meta.dpi[0]===meta.dpi[1]?`${meta.dpi[0]} dpi`:`${meta.dpi[0]} × ${meta.dpi[1]} dpi`);
    if(meta.description)parts.push(`described as “${meta.description.length>120?meta.description.slice(0,119)+'…':meta.description}”`);
    return parts.length?`Kept from the file: ${parts.join(' · ')}.`:'';
  }
  function validate(raw){
    if(raw==null)return null;
    if(typeof raw==='object'&&!Array.isArray(raw))raw={rotation:0,...raw};
    if(typeof raw!=='object'||Array.isArray(raw)||!REQUIRED.every(k=>Object.hasOwn(raw,k))||Object.keys(raw).some(k=>!REQUIRED.includes(k)&&!OPTIONAL.includes(k)))throw Error(t('Invalid reference-map options.'));
    if(Object.hasOwn(raw,'metadata'))cleanMetadata(raw.metadata);
    if(typeof raw.name!=='string'||!raw.name.trim()||raw.name.length>120||/[\x00-\x1f]/.test(raw.name))throw Error(t('Use a printable reference name up to 120 characters.'));
    if(!['png','jpeg'].includes(raw.source_format)||typeof raw.visible!=='boolean'||typeof raw.export!=='boolean'||(Object.hasOwn(raw,'locked')&&typeof raw.locked!=='boolean'))throw Error(t('Invalid reference format or flags.'));
    for(const [key,lo,hi]of [['x',0,100],['y',0,100],['width_percent',.001,400],['opacity',0,1],['rotation',-180,180]])if(typeof raw[key]!=='number'||!Number.isFinite(raw[key])||raw[key]<lo||raw[key]>hi)throw Error(t('Invalid reference {field}.',{field:key}));
    const size=inspect(raw.data);if(size.width!==raw.width||size.height!==raw.height)throw Error(t('Reference dimensions do not match its image.'));
    // Drawn from its control points; the placement stays the one it was calibrated from.
    if(warped(raw))warp.model(raw,raw.calibration);
    else if(Object.hasOwn(raw,'calibration')){const placement=calibratedTransform(raw,raw.calibration);if(Object.keys(placement).some(k=>Math.abs(raw[k]-placement[k])>1e-6))throw Error(t('Reference calibration does not match its placement.'));}
    return {...raw,name:raw.name.trim()};
  }
  /* The references after the first, drawn above it in order. */
  function validateList(list,first){
    if(!Array.isArray(list)||list.length>MAX_REFERENCES-1)throw Error(t('A sheet holds at most {count} reference images.',{count:MAX_REFERENCES}));
    if(list.length&&!first)throw Error(t('Further reference images need a first one.'));
    return list.map(item=>{if(!item||typeof item!=='object'||Array.isArray(item))throw Error(t('Invalid reference-map options.'));return validate(item);});
  }
  /* Drawn from its control points (a version 2 calibration), not placed by centre, width and turn. */
  function warped(spec){return !!(spec?.calibration&&typeof spec.calibration==='object'&&spec.calibration.version===2);}
  const models=new WeakMap();
  function modelOf(spec){let m=models.get(spec);if(!m){m=warp.model(spec,spec.calibration);models.set(spec,m);}return m;}
  function uncalibrated(spec){const {calibration,...plain}=spec;return plain;}
  function fit(spec,height){spec=uncalibrated(spec);const a=(spec.rotation||0)*Math.PI/180,c=Math.abs(Math.cos(a)),s=Math.abs(Math.sin(a)),ratio=spec.height/spec.width;return {...spec,x:50,y:50,width_percent:Math.min(100/(c+ratio*s),height/10/(s+ratio*c))};}
  function transform(spec,height){return `rotate(${spec.rotation||0} ${spec.x*10} ${spec.y*height/100})`;}
  /* Where a sheet point falls on the image (0-1 each way). On a whole-world
     sheet a reference drawn from its control points answers through them,
     and null means the point is nowhere on it. */
  function imagePoint(spec,height,p,geographic=false){
    if(geographic&&warped(spec)){const q=warp.toImage(modelOf(spec),p.x/1000*360-180,90-p.y/height*180);return q?{x:q[0],y:q[1]}:null;}
    return affinePoint(spec,height,p);
  }
  /* The sheet point (1000 units wide) of a place on the image, or null. */
  function sheetPoint(spec,height,uv,geographic=false){
    if(geographic&&warped(spec)){const w=warp.toWorld(modelOf(spec),uv.x,uv.y);return w?{x:(w[0]+180)/360*1000,y:(90-w[1])/180*height}:null;}
    const a=(spec.rotation||0)*Math.PI/180,c=Math.cos(a),s=Math.sin(a),b=bounds(spec,height),dx=(uv.x-.5)*b.width,dy=(uv.y-.5)*b.height;
    return {x:spec.x*10+c*dx-s*dy,y:spec.y*height/100+s*dx+c*dy};
  }
  function affinePoint(spec,height,p){const a=-(spec.rotation||0)*Math.PI/180,c=Math.cos(a),s=Math.sin(a),dx=p.x-spec.x*10,dy=p.y-spec.y*height/100,b=bounds(spec,height);return {x:(c*dx-s*dy)/b.width+.5,y:(s*dx+c*dy)/b.height+.5};}
  function align(spec,height,points){
    spec=uncalibrated(spec);
    if(!Array.isArray(points)||points.length!==4||points.some(p=>!p||!Number.isFinite(p.x)||!Number.isFinite(p.y)||p.x<0||p.x>1000||p.y<0||p.y>height))throw Error(t('Choose four points inside the canvas.'));
    for(const p of points.slice(0,2)){const q=affinePoint(spec,height,p);if(q.x<0||q.x>1||q.y<0||q.y>1)throw Error(t('Choose the first two landmarks inside the reference image.'));}
    const [a,b,u,v]=points,dx=b.x-a.x,dy=b.y-a.y,ex=v.x-u.x,ey=v.y-u.y;
    const before=Math.hypot(dx,dy),after=Math.hypot(ex,ey);
    if(before<2||after<2)throw Error(t('Choose distinct landmarks at least 2 canvas units apart.'));
    const scale=after/before,angle=Math.atan2(ey,ex)-Math.atan2(dy,dx),c=Math.cos(angle),s=Math.sin(angle),cx=spec.x*10-a.x,cy=spec.y*height/100-a.y;
    const result={...spec,x:(u.x+scale*(c*cx-s*cy))/10,y:(u.y+scale*(s*cx+c*cy))/height*100,width_percent:spec.width_percent*scale,rotation:((spec.rotation||0)+angle*180/Math.PI+540)%360-180};
    // Numerical noise at an exact sheet boundary must not reject a valid fit.
    for(const key of ['x','y'])if(result[key]>-1e-9&&result[key]<100+1e-9)result[key]=Math.max(0,Math.min(100,result[key]));
    try{return validate(result);}catch(error){throw Error(t('Alignment exceeds reference position or size limits. Choose different destination points. {reason}',{reason:error.message}));}
  }
  // Two control points place the image exactly; each one beyond is fitted by
  // least squares and measured against the fit (mirrors world/map_reference.py).
  const MAX_CONTROL_POINTS=12;
  function controlPoints(calibration){
    if(!calibration||typeof calibration!=='object'||Array.isArray(calibration)||Object.keys(calibration).sort().join(',')!=='points,projection,version'||calibration.version!==1||calibration.projection!=='plate-carree')throw Error(t('Unsupported geographic reference calibration.'));
    const points=calibration.points;
    if(!Array.isArray(points)||points.length<2||points.length>MAX_CONTROL_POINTS)throw Error(t('Choose 2 to {count} geographic control points.',{count:MAX_CONTROL_POINTS}));
    for(const p of points){if(!p||typeof p!=='object'||Array.isArray(p)||Object.keys(p).sort().join(',')!=='lat,lon,u,v')throw Error(t('Invalid geographic control point.'));for(const[k,lo,hi]of [['u',0,1],['v',0,1],['lat',-90,90],['lon',-180,180]])if(typeof p[k]!=='number'||!Number.isFinite(p[k])||p[k]<lo||p[k]>hi)throw Error(t('Invalid geographic {field}.',{field:k}));}
    const lons=points.map(p=>p.lon);
    if(Math.max(...lons)-Math.min(...lons)>180)throw Error(t('Control points cross the date line; choose points within one longitude span of 180 degrees.'));
    return points;
  }
  function sheetPairs(spec,points){const ratio=spec.height/spec.width;return points.map(p=>[[p.u*1000,p.v*1000*ratio],[(p.lon+180)/360*1000,(90-p.lat)/180*500]]);}
  function leastSquares(spec,points){
    const pairs=sheetPairs(spec,points),n=pairs.length;
    let sx=0,sy=0,tx=0,ty=0;for(const[[x,y],[X,Y]]of pairs){sx+=x;sy+=y;tx+=X;ty+=Y;}
    sx/=n;sy/=n;tx/=n;ty/=n;
    let dot=0,cross=0,norm=0,spread=0;
    for(const[[x0,y0],[X0,Y0]]of pairs){const x=x0-sx,y=y0-sy,X=X0-tx,Y=Y0-ty;dot+=x*X+y*Y;cross+=x*Y-y*X;norm+=x*x+y*y;spread+=X*X+Y*Y;}
    if(norm<n||spread<n)throw Error(t('Choose control points spread at least 2 sheet units apart.'));
    return {scale:Math.hypot(dot,cross)/norm,angle:Math.atan2(cross,dot),sx,sy,tx,ty};
  }
  /* How far each control point lies from where the fitted image puts it, in km. */
  function residuals(spec,calibration,radiusKm=6371){
    if(calibration?.version===2)return warp.residuals(spec,calibration,radiusKm);
    const points=controlPoints(calibration);
    if(points.length===2)return {points:[0,0],rms_km:0,max_km:0};
    const {scale,angle,sx,sy,tx,ty}=leastSquares(spec,points),c=Math.cos(angle),s=Math.sin(angle),rad=Math.PI/180;
    const out=sheetPairs(spec,points).map(([[x,y]],i)=>{
      const X=tx+scale*(c*(x-sx)-s*(y-sy)),Y=ty+scale*(s*(x-sx)+c*(y-sy)),lat=90-Y/500*180,lon=X/1000*360-180,p=points[i];
      const p1=lat*rad,p2=p.lat*rad,dl=(p.lon-lon)*rad,h=Math.sin((p2-p1)/2)**2+Math.cos(p1)*Math.cos(p2)*Math.sin(dl/2)**2;
      return 2*radiusKm*Math.asin(Math.min(1,Math.sqrt(h)));
    });
    return {points:out,rms_km:Math.sqrt(out.reduce((sum,d)=>sum+d*d,0)/out.length),max_km:Math.max(...out)};
  }
  function calibratedTransform(spec,calibration){
    const points=controlPoints(calibration);
    if(points.length>2){
      const {scale,angle,sx,sy,tx,ty}=leastSquares(spec,points),c=Math.cos(angle),s=Math.sin(angle),cx=500-sx,cy=500*spec.height/spec.width-sy;
      const result={x:(tx+scale*(c*cx-s*cy))/10,y:(ty+scale*(s*cx+c*cy))/5,width_percent:scale*100,rotation:(angle*180/Math.PI+540)%360-180};
      for(const k of ['x','y'])if(result[k]>-1e-9&&result[k]<100+1e-9)result[k]=Math.max(0,Math.min(100,result[k]));
      for(const[k,lo,hi]of [['x',0,100],['y',0,100],['width_percent',.001,400]])if(result[k]<lo||result[k]>hi)throw Error(t('Geographic calibration exceeds reference placement limits.'));
      return result;
    }
    const[a,b]=points,ratio=spec.height/spec.width,ax=a.u*1000,ay=a.v*1000*ratio,dx=(b.u-a.u)*1000,dy=(b.v-a.v)*1000*ratio,ux=(a.lon+180)/360*1000,uy=(90-a.lat)/180*500,ex=(b.lon-a.lon)/360*1000,ey=(a.lat-b.lat)/180*500,before=Math.hypot(dx,dy),after=Math.hypot(ex,ey);
    if(before<2||after<2)throw Error(t('Choose distinct control points at least 2 sheet units apart.'));
    const scale=after/before,angle=Math.atan2(ey,ex)-Math.atan2(dy,dx),c=Math.cos(angle),s=Math.sin(angle),cx=500-ax,cy=500*ratio-ay;
    const result={x:(ux+scale*(c*cx-s*cy))/10,y:(uy+scale*(s*cx+c*cy))/5,width_percent:scale*100,rotation:(angle*180/Math.PI+540)%360-180};
    for(const k of ['x','y'])if(result[k]>-1e-9&&result[k]<100+1e-9)result[k]=Math.max(0,Math.min(100,result[k]));
    for(const[k,lo,hi]of [['x',0,100],['y',0,100],['width_percent',.001,400]])if(result[k]<lo||result[k]>hi)throw Error(t('Geographic calibration exceeds reference placement limits.'));
    return result;
  }
  function calibrate(spec,points){const calibration={version:1,projection:'plate-carree',points:points.map(p=>({...p}))};return validate({...spec,...calibratedTransform(spec,calibration),calibration});}
  /* The calibration an author's choices make: the plain one (Plate Carrée,
     central meridian 0, a fit, points within half the world) exactly as it
     always was, otherwise version 2 -- another projection, a meridian, a
     date-line span or a warp. With no meridian given, Greenwich is read
     unless the points' own middle meridian turns the image markedly less:
     points at 170° and -170° a hand apart are a map across the date line,
     not one turned upside down. */
  const MERIDIAN_TURN=10;
  function calibration(points,{projection='plate-carree',method='fit',central=null}={},spec={width:1,height:1}){
    points=points.map(p=>({u:p.u,v:p.v,lat:p.lat,lon:p.lon}));
    const lons=points.map(p=>p.lon),half=Math.max(...lons)-Math.min(...lons)<=180;
    if(central==null){
      const turn=meridian=>{try{const m=warp.model(spec,{version:2,method:'fit',projection,central_lon:meridian,points});return Math.abs(Math.atan2(m.sin,m.cos))*180/Math.PI;}catch(_){return Infinity;}};
      const other=warp.centralMeridian(points);
      central=other!==0&&turn(other)+MERIDIAN_TURN<turn(0)?other:0;
      if(central===0&&half&&projection==='plate-carree'&&method==='fit')return {version:1,projection,points};
    }
    return {version:2,method,projection,central_lon:central,points};
  }
  /* The reference calibrated as `value` says; a version 2 calibration keeps
     the placement the reference had, which it no longer draws by. */
  function calibrateWith(spec,value){
    if(value.version!==2)return calibrate(spec,value.points);
    return validate({...uncalibrated(spec),calibration:value});
  }
  function bounds(spec,height){const width=spec.width_percent*10,h=width*spec.height/spec.width;return {x:spec.x*10-width/2,y:spec.y*height/100-h/2,width,height:h};}
  async function verify(spec){if(!spec)return;let bitmap;try{bitmap=await createImageBitmap(new Blob([Uint8Array.from(atob(spec.data.slice(PREFIX.length)),c=>c.charCodeAt(0))],{type:'image/png'}));if(bitmap.width!==spec.width||bitmap.height!==spec.height)throw Error();}catch(_){throw Error(t('Reference image could not be decoded.'));}finally{bitmap?.close();}}
  /* A reference drawn from its control points onto a whole-world sheet, as
     an object URL: a working copy of the image (at most WARP_SOURCE_SIDE a
     side) painted through the calibration pixel by pixel, the same way the
     server draws it (reference_warp.render). */
  const WARP_SOURCE_SIDE=2048,WARP_PREVIEW_WIDTH=1200;
  async function warpedPicture(spec,doc){
    const picture=new Image();picture.src=spec.data;await picture.decode();
    const scale=Math.min(1,WARP_SOURCE_SIDE/Math.max(spec.width,spec.height)),w=Math.max(1,Math.round(spec.width*scale)),h=Math.max(1,Math.round(spec.height*scale));
    const source=doc.createElement('canvas');source.width=w;source.height=h;
    const context=source.getContext('2d',{willReadFrequently:true});context.drawImage(picture,0,0,w,h);
    const width=WARP_PREVIEW_WIDTH,height=WARP_PREVIEW_WIDTH/2,out=doc.createElement('canvas');out.width=width;out.height=height;
    const target=out.getContext('2d'),image=target.createImageData(width,height);
    image.data.set(warp.paint(modelOf(spec),context.getImageData(0,0,w,h).data,w,h,width,height));target.putImageData(image,0,0);
    const blob=await new Promise(resolve=>out.toBlob(resolve,'image/png'));
    if(!blob)throw Error(t('The calibrated reference could not be drawn.'));
    return URL.createObjectURL(blob);
  }
  function jpegSize(bytes){
    if(bytes[0]!==255||bytes[1]!==216)throw Error(t('Choose a PNG or JPEG image.'));
    let at=2;
    while(at+4<=bytes.length){
      if(bytes[at++]!==255)throw Error(t('Invalid JPEG header.'));
      while(bytes[at]===255)at++;const marker=bytes[at++];
      if(marker===0xd9||marker===0xda)break;
      if(marker===0x01||(marker>=0xd0&&marker<=0xd7))continue;
      const n=bytes[at]*256+bytes[at+1];if(n<2||at+n>bytes.length)break;
      if([0xc0,0xc1,0xc2].includes(marker)&&n>=8){const height=bytes[at+3]*256+bytes[at+4],width=bytes[at+5]*256+bytes[at+6];if(!width||!height||width>MAX_SIDE||height>MAX_SIDE||width*height>MAX_PIXELS)throw Error(t('Reference supports up to 8192 pixels per side and 16 million pixels.'));return {width,height};}
      at+=n;
    }
    throw Error(t('Unsupported or incomplete JPEG header.'));
  }
  async function importImage(file,doc,height){
    if(file.size>MAX_BYTES||!['image/png','image/jpeg'].includes(file.type))throw Error(t('Choose a still PNG or JPEG up to 8 MiB.'));
    if(file.type==='image/png'){const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(Error(t('Reference could not be read.')));reader.readAsDataURL(file);});inspect(data);}
    const bytes=new Uint8Array(await file.arrayBuffer());
    if(file.type==='image/jpeg')jpegSize(bytes);
    const metadata=readMetadata(bytes,file.type==='image/jpeg'?'jpeg':'png');
    let bitmap;try{
      bitmap=await createImageBitmap(file);
      if(bitmap.width>MAX_SIDE||bitmap.height>MAX_SIDE||bitmap.width*bitmap.height>MAX_PIXELS)throw Error(t('Reference supports up to 8192 pixels per side and 16 million pixels.'));
      const canvas=doc.createElement('canvas');canvas.width=bitmap.width;canvas.height=bitmap.height;canvas.getContext('2d').drawImage(bitmap,0,0);
      const spec=fit({name:file.name.slice(0,120)||'Reference map',data:canvas.toDataURL('image/png'),width:bitmap.width,height:bitmap.height,source_format:file.type==='image/jpeg'?'jpeg':'png',x:50,y:50,width_percent:100,rotation:0,opacity:.5,visible:true,export:false,...(metadata?{metadata}:{})},height);
      return validate(spec);
    }finally{bitmap?.close();}
  }
  return {calibrate,calibration,calibrateWith,calibratedTransform,residuals,MAX_CONTROL_POINTS,MAX_REFERENCES,uncalibrated,validate,validateList,warped,modelOf,warpedPicture,sheetPoint,affinePoint,inspect,jpegSize,fit,bounds,transform,imagePoint,align,verify,importImage,readMetadata,describeMetadata,cleanMetadata,PREFIX,MAX_BYTES,MAX_PIXELS,MAX_SIDE};
}));
