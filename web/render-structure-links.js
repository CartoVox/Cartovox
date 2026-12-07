/* Linked copies of saved library structures (C-19), mirroring world/structure_links.py.
   A linked copy's parts are ordinary map objects; `appearance.structure_links`
   remembers which library structure and version they came from and where each
   part sits in it, so the copy can be laid down again from a newer version at
   the place, turn, size and tint the author has given it. */
(function(root,factory){const api=factory(typeof module!=='undefined'&&module.exports);
  if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasStructureLinks=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(node){
  'use strict';
  const Helpers=node?require('./shared-helpers.js'):globalThis.AtlasHelpers;
  const groupTools=node?require('./render-groups.js'):globalThis.AtlasRenderGroups;
  const MAX_LINKS=200,ANCHOR_LIMIT=2000,MIN_SCALE=.1,MAX_SCALE=4;
  const LINK_KEYS='digest,group,id,members,name,structure,tint,tint_strength';
  const MEMBER_KEYS='angle,fill,id,size,source,stroke,x,y';
  const ID=/^[a-zA-Z0-9_-]{1,80}$/,HEX=/^#[0-9a-fA-F]{6}$/,STRUCTURE=/^structure_[0-9a-f]{32}$/,DIGEST=/^[0-9a-f]{64}$/;
  const clone=Helpers.cloneJson;
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  function number(value,low,high,label){
    if(typeof value!=='number'||!Number.isFinite(value)||value<low||value>high)throw Error(t('Linked copy {label} must be a number from {min} to {max}.',{label,min:low,max:high}));
    return value;
  }
  function text(value,limit,label){
    if(typeof value!=='string'||!value.trim()||value.length>limit||/[\x00-\x1f]/.test(value))throw Error(t('Linked copy {label} needs printable text up to {count} characters.',{label,count:limit}));
    return value.trim();
  }
  /* The map's linked copies, checked against its objects (clean() in Python). */
  function validate(value,objects){
    if(value===undefined||value===null)return [];
    if(!Array.isArray(value)||value.length>MAX_LINKS)throw Error(t('A map holds at most {count} linked structure copies.',{count:MAX_LINKS}));
    const present=new Set(objects.map(item=>item.id)),seen=new Set(),claimed=new Set();
    return value.map(raw=>{
      if(!raw||typeof raw!=='object'||Array.isArray(raw)||Object.keys(raw).sort().join(',')!==LINK_KEYS)throw Error(t('Invalid linked structure copy.'));
      for(const key of ['id','group'])if(typeof raw[key]!=='string'||!ID.test(raw[key]))throw Error({id:t('Invalid linked copy id.'),group:t('Invalid linked copy group.')}[key]);
      if(seen.has(raw.id))throw Error(t('Duplicate linked copy ID.'));seen.add(raw.id);
      if(typeof raw.structure!=='string'||!STRUCTURE.test(raw.structure))throw Error(t('A linked copy names an invalid library structure.'));
      if(typeof raw.digest!=='string'||!DIGEST.test(raw.digest))throw Error(t('A linked copy names an invalid structure version.'));
      if(raw.tint!==''&&(typeof raw.tint!=='string'||!HEX.test(raw.tint)))throw Error(t('A linked copy tint is a six-digit colour.'));
      if(!Array.isArray(raw.members)||!raw.members.length||raw.members.length>objects.length)throw Error(t('A linked copy needs its parts.'));
      const sources=new Set();
      const members=raw.members.map(part=>{
        if(!part||typeof part!=='object'||Array.isArray(part)||Object.keys(part).sort().join(',')!==MEMBER_KEYS)throw Error(t('Invalid linked copy part.'));
        for(const key of ['id','source'])if(typeof part[key]!=='string'||!ID.test(part[key]))throw Error({id:t('Invalid linked copy part id.'),source:t('Invalid linked copy part source.')}[key]);
        if(!present.has(part.id))throw Error(t('A linked copy names a part that is not on the map.'));
        if(claimed.has(part.id)||sources.has(part.source))throw Error(t('A map object can belong to one linked copy part.'));
        claimed.add(part.id);sources.add(part.source);
        if(part.fill!=='none'&&(typeof part.fill!=='string'||!HEX.test(part.fill)))throw Error(t('A linked copy part colour is a six-digit colour.'));
        if(typeof part.stroke!=='string'||!HEX.test(part.stroke))throw Error(t('A linked copy part ink is a six-digit colour.'));
        return {id:part.id,source:part.source,x:number(part.x,-ANCHOR_LIMIT,ANCHOR_LIMIT,t('part position')),
          y:number(part.y,-ANCHOR_LIMIT,ANCHOR_LIMIT,t('part position')),size:number(part.size,.25,100,t('part size')),
          angle:number(part.angle,-180,180,t('part turn')),fill:part.fill.toLowerCase(),stroke:part.stroke.toLowerCase()};
      });
      return {id:raw.id,structure:raw.structure,digest:raw.digest,name:text(raw.name,80,t('name')),group:raw.group,
        tint:raw.tint.toLowerCase(),tint_strength:number(raw.tint_strength,0,1,t('tint strength')),members};
    });
  }
  /* Let go of parts the author deleted, and of copies with none left. The
     editor does this before every save, so validate() never sees them. */
  function prune(links,objects){
    const present=new Set(objects.map(item=>item.id));
    return (links||[]).map(link=>({...link,members:link.members.filter(part=>present.has(part.id))})).filter(link=>link.members.length);
  }

  /* ----- the shared arithmetic ----------------------------------------- */
  const normAngle=value=>((value+180)%360+360)%360-180;
  function median(values){
    const ordered=[...values].sort((a,b)=>a-b),middle=Math.floor(ordered.length/2);
    return ordered.length%2?ordered[middle]:(ordered[middle-1]+ordered[middle])/2;
  }
  function tinted(colour,tint,strength){
    if(colour==='none'||!tint||strength<=0)return colour;
    let out='#';
    for(const i of [1,3,5]){
      const base=parseInt(colour.slice(i,i+2),16),target=parseInt(tint.slice(i,i+2),16);
      out+=Math.floor(base+(target-base)*strength+.5).toString(16).padStart(2,'0');
    }
    return out;
  }
  function anchors(spec){
    const xs=spec.objects.map(o=>o.x),ys=spec.objects.map(o=>o.y);
    const cx=(Math.min(...xs)+Math.max(...xs))/2,cy=(Math.min(...ys)+Math.max(...ys))/2;
    return spec.objects.map(o=>({x:(o.x-cx)*10,y:(o.y-cy)*spec.canvas_height/100}));
  }
  /* Where a copy is, read back from its parts (medians of turn and size, so
     one part changed by hand does not tip the whole copy). */
  function pose(link,objects,height){
    const byId=new Map(objects.map(item=>[item.id,item]));
    const pairs=link.members.filter(part=>byId.has(part.id)).map(part=>[part,byId.get(part.id)]);
    if(!pairs.length)throw Error(t('This linked copy has no parts left on the map.'));
    const deltas=pairs.map(([part,item])=>normAngle(item.angle-part.angle)),first=deltas[0];
    const rotation=normAngle(median(deltas.map(d=>first+normAngle(d-first))));
    const scale=median(pairs.map(([part,item])=>item.size/part.size));
    const a=rotation*Math.PI/180,c=Math.cos(a),s=Math.sin(a);
    let tx=0,ty=0;
    for(const [part,item] of pairs){
      tx+=item.x*10-scale*(part.x*c-part.y*s);
      ty+=item.y*height/100-scale*(part.x*s+part.y*c);
    }
    return {x:tx/pairs.length/10,y:ty/pairs.length*100/height,scale,rotation};
  }
  function names(item){const chain=groupTools.path(item);return chain.map((_,i)=>item.group_names?.[i]||'');}
  /* Lay a saved structure down as a linked copy (resolve() in Python). */
  function resolve(spec,where,{linkId,group,prefix=[],prefixNames=[],layer='base',height=500,tint='',strength=0,
    previous=new Map(),previousTint=['',0],objectIds=[],groupIds=[],assets=[],newId=()=>crypto.randomUUID(),structure='',digest=''}){
    const scale=Number(where.scale),rotation=normAngle(Number(where.rotation));
    if(!(scale>=MIN_SCALE-1e-9&&scale<=MAX_SCALE+1e-9))throw Error(t('Choose a copy size from 10% to 400%.'));
    const merged=assets.map(asset=>({...asset})),assetIds=new Set(merged.map(a=>a.id));
    const takenObjects=new Set(objectIds),takenGroups=new Set(groupIds);
    const fresh=taken=>{for(;;){const id=newId();if(!taken.has(id)){taken.add(id);return id;}}};
    const mapped=new Map();
    for(const asset of spec.assets){
      let match=merged.find(a=>a.data===asset.data);
      if(!match){match={...clone(asset),id:fresh(assetIds)};merged.push(match);}
      mapped.set(asset.id,match.id);
    }
    const places=anchors(spec),a=rotation*Math.PI/180,c=Math.cos(a),s=Math.sin(a);
    const xs=places.map(p=>where.x*10+scale*(p.x*c-p.y*s)),ys=places.map(p=>where.y*height/100+scale*(p.x*s+p.y*c));
    if(Math.max(...xs)-Math.min(...xs)>1000+1e-9||Math.max(...ys)-Math.min(...ys)>height+1e-9)throw Error(t('This structure is too large for this canvas at this copy size.'));
    const dx=Math.min(...xs)<0?-Math.min(...xs):Math.max(...xs)>1000?1000-Math.max(...xs):0;
    const dy=Math.min(...ys)<0?-Math.min(...ys):Math.max(...ys)>height?height-Math.max(...ys):0;
    const inner=new Map(),parts=[],members=[];
    spec.objects.forEach((original,index)=>{
      const remapped=groupTools.path(original).map(id=>{if(!inner.has(id))inner.set(id,fresh(takenGroups));return inner.get(id);});
      const full=[...prefix,group,...remapped];
      if(full.length>8)throw Error(t('This copy would be nested deeper than eight groups.'));
      const before=previous.get(original.id),item=clone(original);
      item.id=before?before[1].id:fresh(takenObjects);
      item.x=Math.min(100,Math.max(0,(xs[index]+dx)/10));
      item.y=Math.min(100,Math.max(0,(ys[index]+dy)*100/height));
      item.size=original.size*scale;
      if(!(item.size>=.25-1e-9&&item.size<=100))throw Error(t('At this copy size a part would be smaller or larger than a map object can be.'));
      item.size=Math.min(100,Math.max(.25,item.size));
      item.angle=normAngle(original.angle+rotation);
      item.layer=layer;
      item.asset=original.asset?mapped.get(original.asset)||'':'';
      item.texture=original.texture?mapped.get(original.texture)||'':'';
      item.clip='';
      for(const key of ['fill','stroke']){
        item[key]=tinted(original[key],tint,strength);
        if(before&&before[1][key]!==tinted(before[0][key],...previousTint))item[key]=before[1][key];
      }
      groupTools.assign(item,full);
      const labels=[...prefix.map((_,i)=>prefixNames[i]||''),spec.name,...names(original)];
      item.group_names=labels.some(Boolean)?labels:[];
      parts.push(item);
      members.push({id:item.id,source:original.id,x:places[index].x,y:places[index].y,size:original.size,angle:original.angle,fill:original.fill,stroke:original.stroke});
    });
    return {objects:parts,assets:merged,adjusted:!!(dx||dy),
      link:{id:linkId,structure,digest,name:spec.name,group,tint,tint_strength:strength,members}};
  }
  /* Lay one linked copy down again from `spec` at its current pose (update()
     in Python). Returns {objects, assets, links, adjusted, ids}. */
  function update(appearance,linkId,spec,digest,{height,structure='',newId,absorb=[],where:placed=null}={}){
    const links=appearance.structure_links||[],link=links.find(item=>item.id===linkId);
    if(!link)throw Error(t('That linked copy is no longer on this map.'));
    const objects=appearance.objects,byId=new Map(objects.map(item=>[item.id,item]));
    const present=link.members.filter(part=>byId.has(part.id));
    if(!present.length)throw Error(t('This linked copy has no parts left on the map.'));
    const where=placed||pose(link,objects,height),first=byId.get(present[0].id),chain=groupTools.path(first),labels=names(first);
    const cut=chain.includes(link.group)?chain.indexOf(link.group):chain.length;
    const previous=new Map(present.map(part=>[part.source,[part,byId.get(part.id)]]));
    for(const id of absorb)if(byId.has(id)&&!previous.has(id)){const item=byId.get(id);previous.set(id,[{fill:item.fill,stroke:item.stroke},item]);}
    const oldIds=new Set([...previous.values()].map(([,item])=>item.id));
    const result=resolve(spec,where,{linkId:link.id,group:link.group,prefix:chain.slice(0,cut),prefixNames:labels.slice(0,cut),
      layer:first.layer||'base',height,tint:link.tint,strength:link.tint_strength,previous,previousTint:[link.tint,link.tint_strength],
      // Every id on the map stays taken: kept parts reuse theirs, new parts must not.
      objectIds:objects.map(item=>item.id),groupIds:objects.flatMap(groupTools.path),assets:appearance.assets||[],
      ...(newId?{newId}:{}),structure:structure||link.structure,digest});
    const at=objects.findIndex(item=>oldIds.has(item.id));
    const next=[...objects.slice(0,at).filter(item=>!oldIds.has(item.id)),...result.objects,...objects.slice(at).filter(item=>!oldIds.has(item.id))];
    const used=new Set(next.flatMap(item=>[item.asset,item.texture]).filter(Boolean));
    const dropped=new Set([...previous.values()].flatMap(([,item])=>[item.asset,item.texture]).filter(id=>id&&!used.has(id)));
    return {objects:next,assets:result.assets.filter(asset=>!dropped.has(asset.id)),adjusted:result.adjusted,
      links:links.map(item=>item.id===linkId?result.link:item),ids:result.objects.map(item=>item.id)};
  }
  /* A structure saved from a copy is centred on its own parts, which need
     not be where the copy's centre was; this is the pose that lays the saved
     structure down exactly over the parts it was made from. */
  function recentred(where,spec,height){
    const xs=spec.objects.map(o=>o.x),ys=spec.objects.map(o=>o.y);
    const mx=((Math.min(...xs)+Math.max(...xs))/2-50)*10,my=((Math.min(...ys)+Math.max(...ys))/2-50)*spec.canvas_height/100;
    const a=where.rotation*Math.PI/180,c=Math.cos(a),s=Math.sin(a);
    return {...where,x:where.x+where.scale*(mx*c-my*s)/10,y:where.y+where.scale*(mx*s+my*c)*100/height};
  }
  const detach=(links,linkId)=>(links||[]).filter(item=>item.id!==linkId);
  /* Move, turn, resize and retint a copy in place, without the library: each
     part goes where the copy's new pose takes it from its old one, so parts
     the author nudged keep their nudge, and a part recoloured by hand keeps
     its colour. */
  function transform(appearance,linkId,target,height){
    const link=(appearance.structure_links||[]).find(item=>item.id===linkId);
    if(!link)throw Error(t('That linked copy is no longer on this map.'));
    const scale=Number(target.scale),rotation=normAngle(Number(target.rotation)),strength=Number(target.strength);
    if(!(scale>=MIN_SCALE&&scale<=MAX_SCALE))throw Error(t('Choose a copy size from 10% to 400%.'));
    if(![target.x,target.y].every(v=>Number.isFinite(v)&&v>=0&&v<=100))throw Error(t('Place the copy on the sheet: 0–100% across and down.'));
    if(!(strength>=0&&strength<=1))throw Error(t('Choose a tint strength from 0% to 100%.'));
    const tint=target.tint&&strength>0?target.tint.toLowerCase():'';
    const from=pose(link,appearance.objects,height),factor=scale/from.scale,turn=normAngle(rotation-from.rotation);
    const a=turn*Math.PI/180,c=Math.cos(a),s=Math.sin(a),parts=new Map(link.members.map(part=>[part.id,part]));
    const objects=appearance.objects.map(item=>{
      const part=parts.get(item.id);if(!part)return item;
      const x=item.x*10-from.x*10,y=item.y*height/100-from.y*height/100;
      const next={...item,x:(target.x*10+factor*(x*c-y*s))/10,y:(target.y*height/100+factor*(x*s+y*c))*100/height,
        size:item.size*factor,angle:normAngle(item.angle+turn)};
      if(next.x<-1e-8||next.x>100+1e-8||next.y<-1e-8||next.y>100+1e-8)throw Error(t('That would move part of the copy off the sheet.'));
      if(next.size<.25||next.size>100)throw Error(t('At that size a part would be smaller or larger than a map object can be.'));
      next.x=Math.min(100,Math.max(0,next.x));next.y=Math.min(100,Math.max(0,next.y));
      for(const key of ['fill','stroke'])if(item[key]===tinted(part[key],link.tint,link.tint_strength))next[key]=tinted(part[key],tint,strength);
      return next;
    });
    return {objects,links:appearance.structure_links.map(item=>item.id===linkId?{...item,tint,tint_strength:tint?strength:0}:item)};
  }
  /* The structure a copy's parts now make, in the structure's own frame: the
     copy's pose and tint taken back off, so saving it over the library entry
     and updating the copy leaves it where it is. Selected objects that are
     not parts yet join it. */
  function capture(appearance,linkId,items,height){
    const link=(appearance.structure_links||[]).find(item=>item.id===linkId);
    if(!link)throw Error(t('That linked copy is no longer on this map.'));
    const where=pose(link,appearance.objects,height),a=-where.rotation*Math.PI/180,c=Math.cos(a),s=Math.sin(a);
    const parts=new Map(link.members.map(part=>[part.id,part])),sources=new Set(link.members.map(part=>part.source));
    const local=items.map(item=>{
      const x=(item.x*10-where.x*10)/where.scale,y=(item.y*height/100-where.y*height/100)/where.scale;
      return {item,x:x*c-y*s,y:x*s+y*c};
    });
    const reach=Math.max(...local.map(p=>Math.abs(p.y)));
    if(Math.max(...local.map(p=>Math.abs(p.x)))>500)throw Error(t('These parts are too wide to save as one structure.'));
    const canvas=Math.min(2000,Math.max(500,Math.ceil(reach*2+1)));
    if(reach*2>canvas)throw Error(t('These parts are too tall to save as one structure.'));
    const objects=local.map(({item,x,y})=>{
      const part=parts.get(item.id),chain=groupTools.path(item),at=chain.indexOf(link.group),labels=names(item);
      let id=part?part.source:item.id;
      if(!part&&sources.has(id))id=`${id.slice(0,70)}-${Math.random().toString(36).slice(2,8)}`;
      const copy={...clone(item),id,x:50+x/10,y:50+y*100/canvas,size:item.size/where.scale,angle:normAngle(item.angle-where.rotation),layer:'base',clip:''};
      if(part)for(const key of ['fill','stroke'])if(item[key]===tinted(part[key],link.tint,link.tint_strength))copy[key]=part[key];
      groupTools.assign(copy,at>=0?chain.slice(at+1):[]);
      const kept=at>=0?labels.slice(at+1):[];copy.group_names=kept.some(Boolean)?kept:[];
      return copy;
    });
    const used=new Set(objects.flatMap(item=>[item.asset,item.texture]).filter(Boolean));
    return {format:'atlas-map-structure',version:1,name:link.name,canvas_height:canvas,objects,
      assets:(appearance.assets||[]).filter(asset=>used.has(asset.id))};
  }
  /* Which copy an object belongs to. */
  const linkOf=(links,id)=>(links||[]).find(link=>link.members.some(part=>part.id===id));

  /* ----- the Linked copies panel ---------------------------------------- */
  function panel({document:doc,studio,objects,assets,canvasHeight,change,chosen,selectCopy,layerLocked,request,ownerId,documentId,confirm,message,validateStructure,libraryChanged=()=>{}}){
    const node=id=>doc.getElementById(id),listeners=[];
    let library=new Map(),ready=false,busy=false,alive=true,loadedFor=null,chosenLink='',remote=null,fieldsKey='',noticed=null;
    const links=()=>studio.appearance?.structure_links||[];
    const status=text=>{if(alive&&node('structure-links-status'))node('structure-links-status').textContent=text;};
    const current=()=>links().find(link=>link.id===chosenLink);
    function listen(id,event,fn){const el=node(id);if(!el)return;el.addEventListener(event,fn);listeners.push([el,event,fn]);}
    async function json(url,body){
      const response=await request(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
      const value=await response.json();if(!response.ok)throw Error(value.error||t('The structure library could not be reached.'));return value;
    }
    const track=(action,control)=>Helpers.trackWork(action,{control,region:node('structure-links-list'),
        notice:{title:'Still updating linked copies',detail:'Every saved map that holds a copy is read and saved again on this device; many maps take a moment.'}},doc);
    /* One library conversation at a time, in order: a refresh the library
       panel asks for must not swallow the update offer that follows it. */
    let queue=Promise.resolve();
    function run(action,control=null){
      queue=queue.then(async()=>{
        if(!alive)return;busy=true;sync();
        try{await track(action,control);}catch(error){status(error.message);}
        finally{busy=false;if(alive)sync();}
      });
      return queue;
    }
    /* What the library holds now, for the copies on this map. */
    async function refresh(){
      const result=await json('/api/structure-library');if(!alive)return;
      library=new Map(result.entries.map(entry=>[entry.id,entry]));ready=true;render();
      // Said once per opened map, wherever the author is looking.
      const missing=[...new Set(links().filter(link=>state(link).missing).map(link=>`“${link.name}”`))];
      if(missing.length&&noticed!==studio.appearance){
        noticed=studio.appearance;
        message?.(missing.length===1
          ?t('{names} is no longer in the structure library. Linked copies on this map keep drawing their last version; see Linked copies.',{names:missing.join(', ')})
          :t('{names} are no longer in the structure library. Linked copies on this map keep drawing their last version; see Linked copies.',{names:missing.join(', ')}));
      }
    }
    function state(link){
      const entry=library.get(link.structure);
      if(!ready)return {text:t('checking the library…'),stale:false};
      if(!entry)return {text:t('no longer in the structure library; it keeps drawing its last version'),missing:true};
      if(entry.trashed)return {text:t('in the library trash; it keeps drawing its last version'),missing:true};
      return entry.digest===link.digest?{text:t('up to date')}:{text:t('a newer version is in the library'),stale:true};
    }
    /* Which copies lost their library entry, in words. */
    function missingText(missing){
      const names=[...new Set(missing.map(item=>`“${item.name}”`))].join(', '),one=new Set(missing.map(item=>item.structure)).size===1;
      return t(one
        ?(missing.length===1?'{names} is no longer in the library; that copy keeps drawing its last version. Detach it to make a plain copy.':'{names} is no longer in the library; those copies keep drawing their last version. Detach them to make plain copies.')
        :(missing.length===1?'{names} are no longer in the library; that copy keeps drawing its last version. Detach it to make a plain copy.':'{names} are no longer in the library; those copies keep drawing their last version. Detach them to make plain copies.'),{names});
    }
    function render(){
      if(!alive||!node('structure-links-panel'))return;
      const rows=links(),list=node('structure-links-list');
      if(!rows.some(link=>link.id===chosenLink))chosenLink=rows[0]?.id||'';
      list.replaceChildren();
      rows.forEach((link,index)=>{const option=doc.createElement('option');option.value=link.id;
        option.textContent=`${link.name} · ${t('copy {number}',{number:rows.filter((other,i)=>i<=index&&other.structure===link.structure).length})} · ${state(link).text}`;list.append(option);});
      list.value=chosenLink;
      const link=current(),missing=rows.filter(item=>state(item).missing),stale=rows.filter(item=>state(item).stale);
      node('structure-links-info').textContent=!rows.length
        ?t('No linked copies on this map. Load a saved structure from the library below and place it to keep it linked.')
        :(rows.length===1?t('1 linked copy on this map'):t('{count} linked copies on this map',{count:rows.length}))
          +(stale.length?' · '+t('{count} can be updated',{count:stale.length}):'')
          +(missing.length?'. '+missingText(missing):'.');
      const key=link?JSON.stringify([link.id,link.members.map(part=>objects().find(item=>item.id===part.id)).map(item=>item&&[item.x,item.y,item.size,item.angle]),link.tint,link.tint_strength]):'';
      if(key!==fieldsKey){
        fieldsKey=key;
        try{
          const where=link?pose(link,objects(),canvasHeight()):null;
          for (const [key, value] of Object.entries({
            x: where?.x, y: where?.y, scale: where ? where.scale * 100 : '', rotation: where?.rotation,
          })) {
            const input = node(`structure-link-${key}`);
            input.value = value ?? '';
            input.step = globalThis.AtlasFormatting?.decimalStep(value, input.min) ?? 'any';
          }
          node('structure-link-tint').value=link?.tint||'#b04a2f';node('structure-link-tint-strength').value=link?Math.round(link.tint_strength*100):0;
        }catch(_){fieldsKey='';}
      }
      sync();
    }
    function sync(){
      if(!alive||!node('structure-links-panel'))return;
      const link=current(),entry=link&&library.get(link.structure);
      const usable=!!entry&&!entry.trashed;
      node('structure-links-list').disabled=busy||!links().length;
      for(const id of ['structure-link-x','structure-link-y','structure-link-scale','structure-link-rotation','structure-link-tint','structure-link-tint-strength','btn-structure-link-apply','btn-structure-link-detach'])node(id).disabled=busy||!link;
      node('btn-structure-link-update').disabled=busy||!link||!usable||entry.digest===link.digest;
      node('btn-structure-link-save').disabled=busy||!link||!usable;
      node('btn-structure-links-update-map').disabled=busy||!links().some(item=>state(item).stale);
      node('btn-structure-links-undo-remote').hidden=!remote;node('btn-structure-links-undo-remote').disabled=busy;
    }
    /* Follow the map: a newly opened map reads the library once, and choosing
       a part on the canvas chooses its copy in the list. */
    function follow(){
      if(!alive||!node('structure-links-panel'))return;
      if(loadedFor!==studio.appearance){loadedFor=studio.appearance;remote=null;if(links().length)run(refresh);}
      const picked=chosen().map(item=>linkOf(links(),item.id)).find(Boolean);
      if(picked&&picked.id!==chosenLink)chosenLink=picked.id;
      render();
    }
    function onCanvasLayerLocked(link){
      const locked=link.members.map(part=>objects().find(item=>item.id===part.id)).filter(Boolean).find(layerLocked);
      if(locked)throw Error(t('Unlock and show the {layer} drawing layer to change this copy.',{layer:locked.layer}));
    }
    async function latest(link){
      const result=await json(`/api/structure-library?id=${encodeURIComponent(link.structure)}`);
      const spec=validateStructure(result.structure);
      await json('/api/structure-library',{action:'adopt',id:link.structure,owner:ownerId()});
      return {spec,digest:result.entry.digest};
    }
    /* Update copies on this map as one undoable step. */
    async function updateHere(ids,label='update linked structure copies'){
      const before=studio.appearance,wanted=links().filter(link=>ids.includes(link.id));
      const specs=new Map();
      for(const link of wanted)if(!specs.has(link.structure))specs.set(link.structure,await latest(link));
      if(!alive||before!==studio.appearance)throw Error(t('The map changed while the library was read. Choose Update again.'));
      let adjusted=0,count=0,skipped=[];
      const ok=change(()=>{
        for(const link of wanted){
          try{onCanvasLayerLocked(link);}catch(error){skipped.push(link.name);continue;}
          const {spec,digest}=specs.get(link.structure);
          const result=update(studio.appearance,link.id,spec,digest,{height:canvasHeight()});
          studio.appearance.objects=result.objects;studio.appearance.assets=result.assets;studio.appearance.structure_links=result.links;
          adjusted+=result.adjusted;count++;
        }
      },label);
      if(ok)status((count===1?t('Updated 1 linked copy on this map. Undo puts the earlier version back.'):t('Updated {count} linked copies on this map. Undo puts the earlier version back.',{count}))
        +(adjusted?' '+t('Some copies moved to stay on the sheet.'):'')+(skipped.length?' '+t('Skipped on a hidden or locked layer: {names}.',{names:skipped.join(', ')}):''));
      return ok;
    }
    /* Other saved maps: saved as new versions by the server, with an undo. */
    async function updateElsewhere(structure){
      const skip={owner:ownerId(),document:documentId()};
      const result=await json('/api/structure-library',{action:'update-copies',id:structure,skip});
      const copies=result.changes.reduce((sum,row)=>sum+row.copies,0);
      remote=result.changes.length?result.changes:null;
      const maps=result.changes.length,failed=result.failed.map(row=>`${row.name} (${row.error})`).join(', ');
      const key=(copies===1?'1 copy':'{count} copies')+(maps===1?' in 1 other saved map updated':' in {maps} other saved maps updated')+(result.failed.length?'; not updated: {failed}.':'.');
      return t(key,{count:copies,maps,failed});
    }
    async function offerEverywhere(structure,name){
      const here=links().filter(link=>link.structure===structure&&state(link).stale);
      const usage=await json('/api/structure-library',{action:'usage',id:structure,digest:library.get(structure)?.digest,skip:{owner:ownerId(),document:documentId()}});
      const elsewhere=usage.maps.filter(row=>row.stale);
      const copies=elsewhere.reduce((sum,row)=>sum+row.stale,0);
      if(!here.length&&!elsewhere.length)return t('No other linked copies need updating.');
      const offer=(here.length===1?'{here} other copy on this map':'{here} other copies on this map')+(elsewhere.length===1?' and {copies} in {maps} other saved map':' and {copies} in {maps} other saved maps')
        +' were placed from an earlier version. Updating keeps each copy\'s place, turn, size, tint and hand-picked colours; other changes to single parts are replaced. You can undo it.';
      if(!confirm||!await confirm({eyebrow:t('Linked copies'),title:t('Update copies of “{name}”?',{name}),
        description:t(offer,{here:here.length,copies,maps:elsewhere.length}),
        confirmLabel:t('Update copies')}))return t('Other linked copies were left as they are. Update them from Linked copies whenever you like.');
      if(!alive)return '';
      if(here.length)await updateHere(here.map(link=>link.id));
      return elsewhere.length?await updateElsewhere(structure):'';
    }
    function applyFields(){
      const link=current();if(!link)return;
      try{
        onCanvasLayerLocked(link);
        const value=id=>Number(node(id).value);
        const result=transform(studio.appearance,link.id,{x:value('structure-link-x'),y:value('structure-link-y'),scale:value('structure-link-scale')/100,
          rotation:value('structure-link-rotation'),tint:node('structure-link-tint').value,strength:value('structure-link-tint-strength')/100},canvasHeight());
        if(change(()=>{studio.appearance.objects=result.objects;studio.appearance.structure_links=result.links;},'move linked structure copy'))
          status(t('Moved {name}. The copy keeps this place, turn, size and tint when it is updated.',{name:link.name}));
      }catch(error){status(error.message);}
    }
    function detachChosen(){
      const link=current();if(!link)return;
      if(change(()=>{studio.appearance.structure_links=detach(links(),link.id);},'detach linked structure copy'))
        status(t('Detached {name}. Its parts stay on the map as a plain copy that library changes no longer reach.',{name:link.name}));
    }
    /* Save a copy's parts, and any selected objects, over its library entry. */
    function saveToLibrary(){return run(async()=>{
      const link=current();if(!link)return;
      const entry=library.get(link.structure);if(!entry||entry.trashed)throw Error(t('That structure is not in the library to save over.'));
      const members=new Set(link.members.map(part=>part.id));
      const extra=chosen().filter(item=>!members.has(item.id)&&!linkOf(links(),item.id));
      const items=objects().filter(item=>members.has(item.id)||extra.includes(item));
      const spec=validateStructure(capture(studio.appearance,link.id,items,canvasHeight()));
      if(confirm&&!await confirm({eyebrow:t('Structure library'),title:t('Save this copy over “{name}”?',{name:entry.name}),
        description:t(!extra.length?'The saved structure takes this copy\'s {count} parts. Its name and tags stay. Other linked copies change only when you update them.'
          :extra.length===1?'The saved structure takes this copy\'s {count} parts, including 1 selected object that join it. Its name and tags stay. Other linked copies change only when you update them.'
          :'The saved structure takes this copy\'s {count} parts, including {extra} selected objects that join it. Its name and tags stay. Other linked copies change only when you update them.',{count:items.length,extra:extra.length}),
        confirmLabel:t('Save over the structure')}))return;
      if(!alive)return;
      status(t('Saving the structure to the library…'));
      const saved=await json('/api/structure-library',{action:'replace',id:entry.id,revision:entry.revision,structure:spec,owner:ownerId()});
      library.set(entry.id,saved.entry);libraryChanged();
      const where=recentred(pose(link,objects(),canvasHeight()),spec,canvasHeight());
      const result=update(studio.appearance,link.id,validateStructure({...spec,name:saved.entry.name}),saved.entry.digest,{height:canvasHeight(),absorb:extra.map(item=>item.id),where});
      change(()=>{studio.appearance.objects=result.objects;studio.appearance.assets=result.assets;studio.appearance.structure_links=result.links;},'save linked copy to the library');
      const note=await offerEverywhere(entry.id,saved.entry.name);
      status(`${t('Saved over “{name}” in the library.',{name:saved.entry.name})} ${note}`.trim());
    },node('btn-structure-link-save'));}
    function init(){
      if(!node('structure-links-panel'))return;
      listen('structure-links-panel','toggle',()=>{if(node('structure-links-panel').open&&!ready)run(refresh);});
      listen('structure-links-list','change',event=>{chosenLink=event.target.value;const link=current();if(link)selectCopy(link);render();});
      listen('btn-structure-link-apply','click',applyFields);
      listen('btn-structure-link-detach','click',detachChosen);
      listen('btn-structure-link-update','click',()=>run(async()=>{const link=current();if(link)await updateHere([link.id],'update linked structure copy');},node('btn-structure-link-update')));
      listen('btn-structure-links-update-map','click',()=>run(async()=>{await refresh();await updateHere(links().filter(link=>state(link).stale).map(link=>link.id));},node('btn-structure-links-update-map')));
      listen('btn-structure-link-save','click',saveToLibrary);
      listen('btn-structure-links-undo-remote','click',()=>run(async()=>{
        if(!remote)return;
        const result=await json('/api/structure-library',{action:'undo-copies',changes:remote});remote=null;
        status(t((result.restored.length===1?'Put back the earlier version in 1 saved map':'Put back the earlier version in {count} saved maps')+(result.kept.length?'; left alone because they were saved since: {names}.':'.'),{count:result.restored.length,names:result.kept.join(', ')}));
      },node('btn-structure-links-undo-remote')));
      render();
    }
    return {init,sync:follow,refresh:()=>run(refresh),offerEverywhere:(id,name)=>run(async()=>{await refresh();status(await offerEverywhere(id,name));}),
      dispose(){alive=false;listeners.splice(0).forEach(([el,event,fn])=>el.removeEventListener(event,fn));}};
  }
  return {MAX_LINKS,validate,prune,normAngle,median,tinted,anchors,pose,resolve,update,recentred,detach,transform,capture,linkOf,panel};
}));
