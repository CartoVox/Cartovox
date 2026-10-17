/* CartoVox Reader: local, read-only files; no account, network or authoring API. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;
  if(root){root.CartoVoxReader=api;if(root.document){if(root.document.readyState==='loading')root.document.addEventListener('DOMContentLoaded',()=>api.mount(root.document),{once:true});else api.mount(root.document);}}
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const MiB=1024*1024,MAX_FILE=2*1024*MiB,MAX_ENTRIES=20000,MAX_TEXT=2*MiB,MAX_IMAGE=32*MiB;
  const decoder=new TextDecoder('utf-8',{fatal:true});
  function fail(message){throw Error(message);}
  function safeName(name){return name&&!/[\\\x00-\x1f\x7f]/.test(name)&&!name.startsWith('/')&&!/^[a-z]:/i.test(name)&&name.split('/').every((p,i,parts)=>p!=='.'&&p!=='..'&&(p||i===parts.length-1&&name.endsWith('/')));}
  const crcTable=Array.from({length:256},(_,i)=>{let c=i;for(let k=0;k<8;k++)c=c&1?0xedb88320^(c>>>1):c>>>1;return c>>>0;});
  function crc32(bytes){let c=0xffffffff;for(const byte of bytes)c=crcTable[(c^byte)&255]^(c>>>8);return(c^0xffffffff)>>>0;}
  async function slice(file,start,length){if(start<0||length<0||start+length>file.size)fail('Archive is truncated.');return new Uint8Array(await file.slice(start,start+length).arrayBuffer());}
  async function openArchive(file){
    if(!file||file.size>MAX_FILE||file.size<22)fail('Choose a ZIP packet or .cartovox file smaller than 2 GiB.');
    const tail=await slice(file,Math.max(0,file.size-65557),Math.min(file.size,65557));let end=-1;
    const v=new DataView(tail.buffer);for(let p=tail.length-22;p>=0;p--){if(v.getUint32(p,true)===0x06054b50&&p+22+v.getUint16(p+20,true)===tail.length){end=p;break;}}
    if(end<0)fail('This is not a complete ZIP archive.');
    const count=v.getUint16(end+10,true),size=v.getUint32(end+12,true),offset=v.getUint32(end+16,true);
    if(v.getUint16(end+4,true)||v.getUint16(end+6,true)||v.getUint16(end+8,true)!==count)fail('Split archives are unsupported.');
    if(count===65535||size===0xffffffff||offset===0xffffffff)fail('ZIP64 archives need a smaller exported packet.');
    if(count>MAX_ENTRIES||size>8*MiB||offset+size>file.size-tail.length+end)fail('Archive directory exceeds reader limits.');
    const bytes=await slice(file,offset,size),directory=new DataView(bytes.buffer),entries=new Map();let p=0,total=0;
    for(let i=0;i<count;i++){
      if(p+46>bytes.length||directory.getUint32(p,true)!==0x02014b50)fail('Archive directory is damaged.');
      const flags=directory.getUint16(p+8,true),method=directory.getUint16(p+10,true),compressed=directory.getUint32(p+20,true),length=directory.getUint32(p+24,true);
      const nl=directory.getUint16(p+28,true),extra=directory.getUint16(p+30,true),comment=directory.getUint16(p+32,true),local=directory.getUint32(p+42,true);
      if(p+46+nl+extra+comment>bytes.length)fail('Archive directory is truncated.');
      const nameBytes=bytes.slice(p+46,p+46+nl);if(!(flags&2048)&&nameBytes.some(b=>b>127))fail('Export this packet again with UTF-8 filenames.');
      const name=decoder.decode(nameBytes),mode=directory.getUint32(p+38,true)>>>16;
      if(!safeName(name)||entries.has(name)||flags&1||directory.getUint16(p+34,true)||((mode&0xf000)&&![0x8000,0x4000].includes(mode&0xf000)))fail('Archive has unsafe, duplicate, encrypted or special entries.');
      if(![0,8].includes(method)||[compressed,length,local].includes(0xffffffff))fail('Unsupported archive compression or ZIP64 member.');
      if(local+30+compressed>offset)fail('Archive member overlaps its directory.');
      total+=length;if(total>8*1024*MiB)fail('Archive expands beyond 8 GiB.');
      entries.set(name,{name,flags,method,compressed,length,local,crc:directory.getUint32(p+16,true),nameBytes});p+=46+nl+extra+comment;
    }
    if(p!==bytes.length)fail('Archive directory has unrecognized data.');
    async function read(name,limit=MAX_TEXT){
      const entry=entries.get(name);if(!entry||entry.name.endsWith('/'))fail('This page is missing.');if(entry.length>limit)fail('This member is too large for the reader.');
      const header=await slice(file,entry.local,30),h=new DataView(header.buffer),nl=h.getUint16(26,true),extra=h.getUint16(28,true);
      if(h.getUint32(0,true)!==0x04034b50||h.getUint16(6,true)!==entry.flags||h.getUint16(8,true)!==entry.method)fail('Member header disagrees with the archive directory.');
      const localName=await slice(file,entry.local+30,nl);if(localName.length!==entry.nameBytes.length||localName.some((b,i)=>b!==entry.nameBytes[i]))fail('Member paths disagree.');
      const start=entry.local+30+nl+extra;if(start+entry.compressed>offset)fail('Member data overlaps the directory.');
      let stream=file.slice(start,start+entry.compressed).stream();
      if(entry.method===8){try{stream=stream.pipeThrough(new DecompressionStream('deflate-raw'));}catch(error){fail('This browser cannot unpack ZIPs. Open the reader in a current browser with deflate-raw support.');}}
      const reader=stream.getReader(),chunks=[];let actual=0;
      try{while(true){const item=await reader.read();if(item.done)break;actual+=item.value.length;if(actual>limit||actual>entry.length){await reader.cancel();fail('Decompressed member exceeds its declared size.');}chunks.push(item.value);}}finally{reader.releaseLock();}
      if(actual!==entry.length)fail('Member size is damaged.');const out=new Uint8Array(actual);let pos=0;for(const chunk of chunks){out.set(chunk,pos);pos+=chunk.length;}
      if(crc32(out)!==entry.crc)fail('Member checksum failed.');return out;
    }
    return{entries,read};
  }
  // Plates and city plans are kept as lossless WebP inside a world backup.
  const IMAGE_RE=/\.(png|webp)$/i;
  // A file's four-letter tags, read byte by byte: the strict UTF-8 decoder
  // throws on a PNG's first byte (0x89) before any comparison is made.
  const fourcc=(bytes,start)=>String.fromCharCode(...bytes.slice(start,start+4));
  function webpSize(bytes){const chunk=fourcc(bytes,12);
    if(chunk==='VP8L'&&bytes[20]===0x2f)return{width:1+(((bytes[22]&0x3f)<<8)|bytes[21]),height:1+(((bytes[24]&0x0f)<<10)|(bytes[23]<<2)|((bytes[22]&0xc0)>>6))};
    if(chunk==='VP8X')return{width:1+(bytes[24]|(bytes[25]<<8)|(bytes[26]<<16)),height:1+(bytes[27]|(bytes[28]<<8)|(bytes[29]<<16))};
    fail('This is not a lossless WebP map.');}
  function pngSize(bytes){let w,h;if(bytes.length>=30&&fourcc(bytes,0)==='RIFF'&&fourcc(bytes,8)==='WEBP')({width:w,height:h}=webpSize(bytes));else{if(bytes.length<33||bytes.slice(0,8).some((b,i)=>b!==[137,80,78,71,13,10,26,10][i])||fourcc(bytes,12)!=='IHDR')fail('This is not a PNG map.');const v=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);w=v.getUint32(16);h=v.getUint32(20);}if(!w||!h||w>16384||h>16384||w*h>32e6)fail('Map exceeds 32 million pixels or a 16,384-pixel side.');return{width:w,height:h};}
  async function catalog(archive){
    const names=[...archive.entries.keys()];let title='Reader packet',kind='packet',prefix='';
    if(archive.entries.has('atlas-project.json')){
      const meta=JSON.parse(decoder.decode(await archive.read('atlas-project.json',64*1024)));
      if(meta.format!=='cartovox-project-backup'||meta.schema_version!==1||!['world.json','world_summary.json','world_data.npz'].every(n=>archive.entries.has('project/'+n)))fail('This world backup is incomplete or unsupported.');
      kind='world';prefix='project/';title=typeof meta.project_name==='string'?meta.project_name:'Saved world';
    }else{
      const index=names.filter(n=>/(?:^|\/)(Companion|Index)\.md$/.test(n));if(index.length!==1)fail('Choose a CartoVox reader companion or player vault ZIP.');prefix=index[0].slice(0,index[0].lastIndexOf('/')+1);title=prefix.replace(/\/$/,'')||'Reader packet';
    }
    const pages=[],maps=[];
    for(const name of names){if(!name.startsWith(prefix)||name.endsWith('/'))continue;const path=name.slice(prefix.length),top=path.split('/')[0];
      if(top.startsWith('.')||['revisions','snapshots','linked_scenes','projection_sources','projections','exports','renders'].includes(top)||path.startsWith('codex/_generated/'))continue;
      const entry=archive.entries.get(name);if(/\.(md|markdown|txt)$/i.test(path)&&entry.length<=MAX_TEXT)pages.push({name,path,title:path.split('/').pop().replace(/\.[^.]+$/,'')});
      if(IMAGE_RE.test(path)&&entry.length<=MAX_IMAGE)maps.push({name,path,title:path.replace(IMAGE_RE,'').replace(/_/g,' ')});
    }
    if(pages.length>3000||maps.length>500)fail('Export a smaller packet: reader limits are 3,000 pages and 500 maps.');
    if(!pages.length&&!maps.length)fail('No readable text pages or PNG maps are included.');
    pages.sort((a,b)=>a.path.localeCompare(b.path));maps.sort((a,b)=>a.path.localeCompare(b.path));return{title:title.slice(0,200),kind,pages,maps,prefix};
  }
  function mount(doc){
    const $=id=>doc.getElementById(id);if(!$('reader-file'))return;
    let archive=null,data=null,ticket=0,urls=[],selected=null,zoom=1,selection=0;
    function node(tag,text,attrs={}){const n=doc.createElement(tag);if(text!==null)n.textContent=text;for(const [key,value]of Object.entries(attrs))n.setAttribute(key,value);return n;}
    function status(text){$('reader-status').textContent=text;}
    function clear(){ticket++;selection++;$('reader-count').textContent='';$('reader-scope').textContent='Open a .cartovox backup or a reader companion/player vault ZIP. Maps and text are read-only; simulation and authoring tools stay in CartoVox.';for(const url of urls)URL.revokeObjectURL(url);urls=[];archive=null;data=null;selected=null;$('reader-list').replaceChildren();$('reader-content').replaceChildren();$('reader-title').textContent='CartoVox Reader';$('reader-search').value='';$('reader-download').disabled=true;$('reader-zoom-in').disabled=true;$('reader-zoom-out').disabled=true;status('No file is open.');}
    function list(){const query=$('reader-search').value.trim().toLocaleLowerCase();$('reader-list').replaceChildren();if(!data)return;
      const items=[...data.maps,...data.pages].filter(row=>row.path.toLocaleLowerCase().includes(query));$('reader-count').textContent=`${items.length} of ${data.maps.length+data.pages.length} maps and pages`;
      for(const row of items){const button=node('button',row.path,{type:'button','aria-pressed':String(selected?.name===row.name)});button.addEventListener('click',()=>show(row));$('reader-list').append(button);}
    }
    function wikiLine(parent,text){let pos=0;const pattern=/!?\[\[([^\]\n]+)\]\]/g;let match;while((match=pattern.exec(text))){parent.append(doc.createTextNode(text.slice(pos,match.index)));const [target,label]=match[1].split('|');const matches=[...data.pages,...data.maps].filter(row=>row.title.toLocaleLowerCase()===target.replace(/\.[^.]+$/,'').toLocaleLowerCase()||row.path===target||row.path.replace(/\.[^.]+$/,'')===target);
        if(matches.length===1){const button=node('button',label||target,{type:'button',class:'reader-link'});button.addEventListener('click',()=>show(matches[0]));parent.append(button);}else parent.append(doc.createTextNode(label||target));pos=pattern.lastIndex;}parent.append(doc.createTextNode(text.slice(pos)));}
    async function show(row){const current=ticket,request=++selection,source=archive;status('Opening '+row.path+'…');try{
      const bytes=await source.read(row.name,IMAGE_RE.test(row.path)?MAX_IMAGE:MAX_TEXT);if(current!==ticket||request!==selection)return;
      const image=IMAGE_RE.test(row.path),text=image?null:decoder.decode(bytes);if(image)pngSize(bytes);
      for(const url of urls)URL.revokeObjectURL(url);urls=[];$('reader-content').replaceChildren();selected={...row,bytes};zoom=1;
      $('reader-download').disabled=false;$('reader-zoom-in').disabled=!image;$('reader-zoom-out').disabled=!image;
      $('reader-content').append(node('h2',row.title));
      if(image){const url=URL.createObjectURL(new Blob([bytes],{type:/\.webp$/i.test(row.path)?'image/webp':'image/png'}));urls.push(url);const frame=node('div',null,{class:'reader-map'}),img=node('img',null,{src:url,alt:row.title,id:'reader-map-image'});frame.append(img);$('reader-content').append(frame);}
      else{const article=node('article',null);let code=false;for(const line of text.split('\n')){if(line.startsWith('```'))code=!code;const heading=!code&&/^(#{1,6})\s+(.+)/.exec(line);const item=node(heading?'h'+Math.min(6,heading[1].length+1):'p',null,{class:code?'reader-code':'reader-line'});if(code)item.textContent=line;else wikiLine(item,heading?heading[2]:line||' ');article.append(item);}$('reader-content').append(article);}
      list();status('Reading '+row.path+'. File is unchanged.');
    }catch(error){if(current===ticket&&request===selection)status(error.message);}}
    $('reader-file').addEventListener('change',async event=>{const file=event.target.files[0];clear();event.target.value='';if(!file)return;const current=ticket;status('Checking '+file.name+'…');try{const opened=await openArchive(file),result=await catalog(opened);if(current!==ticket)return;archive=opened;data=result;$('reader-title').textContent=data.title;$('reader-scope').textContent=data.kind==='world'?'Complete world backup: may include private author notes and manuscripts. Use a selected reader/player packet for spoiler-safe sharing.':'Packet: only the files its author included are available. This viewer does not add hidden world content.';list();status(`${data.maps.length} maps and ${data.pages.length} text pages available. No files were imported.`);
      const first=data.pages.find(p=>/(Companion|Index|WORLDBOOK)\.md$/.test(p.path))||data.maps.find(p=>/01_relief\.png$/.test(p.path))||data.pages[0]||data.maps[0];if(first)await show(first);
    }catch(error){if(current===ticket)status(error.message);}});
    $('reader-search').addEventListener('input',list);$('reader-close').addEventListener('click',clear);
    for(const [id,factor]of [['reader-zoom-in',1.5],['reader-zoom-out',1/1.5]])$(id).addEventListener('click',()=>{zoom=Math.min(8,Math.max(.25,zoom*factor));const img=$('reader-map-image');if(img)img.style.width=zoom*100+'%';});
    $('reader-download').addEventListener('click',()=>{if(!selected)return;const url=URL.createObjectURL(new Blob([selected.bytes]));const link=node('a',null,{href:url,download:selected.path.split('/').pop()});link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});
    $('reader-theme').addEventListener('change',event=>doc.documentElement.dataset.theme=event.target.value);
    clear();
  }
  return{openArchive,catalog,crc32,pngSize,mount};
}));
