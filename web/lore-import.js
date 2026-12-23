/* Reviewed imports use author-owned vault pages and the existing inert renderer. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasLoreImport=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  const Helpers=typeof module!=='undefined'&&module.exports?require('./shared-helpers.js'):globalThis.AtlasHelpers;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  function shapedPlace(lat,lon){
    return globalThis.AtlasMapGeometry?.shapedPointText?.({lat:Number(lat),lon:Number(lon)})||null;
  }
  const mergeCount=count=>count===1?t('Merge 1 page'):t('Merge {count} pages',{count});
  function create(context){
    const {document:doc,state,renderMarkdown}=context;
    const request = context.fetch;
    const locationEditor=globalThis.AtlasLoreLocation.create(context);
    const relationshipEditor=globalThis.AtlasLoreRelationships.create(context);
    let pageView=null,reviewFocus='',entityFilter='all',relationshipFocus=false;
    // The page being edited and what has been typed so far, kept across redraws.
    let editing=null,editingText='';
    // The world's own entries a page could be merged with, keyed batch:page.
    let mergeMatches=null;
    // Records that may be the same thing as the one open, keyed batch:page.
    let duplicateRows=null;
    // "Merge every exact match": the reviewed matches of the open batch, and
    // the last such step, which can be taken back as one.
    let bulkMerge=null,lastBulk=null;
    // A page's category: a note, or a typed record (world/lore_scope.py names them).
    const recordTypes=['note','place','character','faction','event','item','creature','faith','phenomenon','magic','era'];
    const catalogApi=globalThis.AtlasLoreCatalog;
    const typeLabel=kind=>kind==='note'?'Note (page only)':catalogApi?.CATEGORY_LABELS?.[kind]||kind[0].toUpperCase()+kind.slice(1);
    // What a page applies to, chosen in the review and changed after it.
    const scopeControl=(options)=>catalogApi.scopeControl(doc,{...options,loadTargets:()=>context.loadScopeTargets?.()||Promise.resolve([])});
    // What a CSV column can be; the first seven are one column each.
    const columnRoles=[['title','Title'],['kind','Kind'],['body','Page text'],['aliases','Aliases (separated by ;)'],['links','Links'],['latitude','Latitude'],['longitude','Longitude'],['field','Keep as a field'],['skip','Leave out']];
    const singleRoles=new Set(columnRoles.slice(0,7).map(([role])=>role));
    let sourceApp='',owner=null,sequence=0,files=[],review=null,selected=new Set(),batches=[],opened=null,message='',busy=false;
    const host=()=>doc.getElementById('dossier-content');
    const active=()=>state.activeCodexView==='lore_import';
    function element(tag,text,attrs={}){const el=doc.createElement(tag);if(text!==null)el.textContent=text;for(const [key,value]of Object.entries(attrs))el.setAttribute(key,value);return el;}
    function button(text,fn,disabled=false,tip=''){const el=element('button',text,{type:'button',class:'btn btn-ghost btn-sm'});if(tip)el.dataset.tip=tip;el.disabled=disabled||busy;el.addEventListener('click',fn);return el;}
    async function api(body,world=owner){if(['preview','commit'].includes(body.action)&&sourceApp)body={...body,source_app:sourceApp};const response=await request(`/api/worlds/${encodeURIComponent(world)}/lore-import`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const data=await response.json();if(!response.ok)throw Error(data.error||t('Lore import request failed.'));return data;}
    async function run(task){
      if(busy)return;
      const ticket=++sequence,world=owner;busy=true;message=t('Working…');render();
      try{const result=await task(world);if(ticket!==sequence||world!==state.activeWorldId)return;result?.();context.aliasesChanged?.();}
      catch(error){if(ticket===sequence&&world===state.activeWorldId)message=error.message;}
      finally{if(ticket===sequence&&world===state.activeWorldId){busy=false;render();}}
    }
    function download(name,text,type='application/json'){
      Helpers.saveBlob(new Blob([text],{type}),name,{document:doc});
    }
    function refresh(){return run(async world=>{const data=await api({action:'list'},world);return()=>{batches=data.batches;message=t('Import history refreshed.');};});}
    async function choose(event){
      const input=event.target,chosen=Array.from(input.files||[]);input.value='';if(!chosen.length)return;
      await run(async world=>{
        // Images and other attachments have their own allowance: 8 MiB each, 16 MiB a batch.
        const image=f=>/\.(png|jpe?g|webp|gif|pdf|txt|rtf|docx|odt|epub|mp3|ogg|wav|m4a)$/i.test(f.name),texts=chosen.filter(f=>!image(f)),images=chosen.filter(image);
        if(sourceApp){if(chosen.length>50||chosen.reduce((sum,f)=>sum+f.size,0)>18*1024*1024)throw Error(t('Portable exports allow 50 files and 18 MiB in total.'));}
        else if(chosen.length>50||texts.some(f=>f.size>(/\.(geo)?json$/i.test(f.name)?2:0.5)*1024*1024)||texts.reduce((sum,f)=>sum+f.size,0)>2*1024*1024)throw Error(t('Choose up to 50 files, 512 KiB each (2 MiB for exported lore records) and 2 MiB of text in total.'));
        if(!sourceApp&&(images.some(f=>f.size>8*1024*1024)||images.reduce((sum,f)=>sum+f.size,0)>16*1024*1024))throw Error(t('Images and other attachments are at most 8 MiB each and 16 MiB per batch.'));
        const payload=[];
        for(const file of chosen){const bytes=new Uint8Array(await file.arrayBuffer());let binary='';for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,i+8192));payload.push({name:file.name,data:btoa(binary)});}
        let data=await api({action:'preview',files:payload},world);
        // A CartoVox typed records export carries each record's own type and
        // pin; the review starts with them chosen, still changeable per row.
        const suggested=suggestedConversion(data.pages);
        if(suggested)data=await api({action:'preview',files:payload,conversion:suggested},world);
        const untitled=(data.columns||[]).filter(row=>row.error).map(row=>row.name);
        return()=>{files=payload;review=data;selected=new Set(data.pages.filter(p=>!p.error).map(p=>p.id));opened=null;pageView=null;message=untitled.length?t('Review ready. Choose the column that holds each page’s title in {files}. No pages have been saved.',{files:untitled.join(', ')}):suggested?t('Review ready. Record types and locations from the file are chosen; change any before importing. No pages have been saved.'):t('Review ready. No pages have been saved.');};
      });
    }
    function suggestedConversion(pages){
      const choices={};
      for(const page of pages||[])if(page.suggested&&(page.suggested.type!=='note'||page.suggested.scope))choices[page.id]={type:page.suggested.type,coordinates:!!page.suggested.coordinates,...(page.suggested.scope?{scope:page.suggested.scope}:{})};
      return Object.keys(choices).length?choices:null;
    }
    // The column roles the author chose, by CSV; the rest are read by their names.
    function chosenColumns(){
      const out={};for(const row of review?.columns||[])if(row.chosen)out[row.key??String(row.source)]=row.roles;
      return Object.keys(out).length?out:undefined;
    }
    function recolumn(key,header,role,focusId,whole){return run(async world=>{
      const columns=chosenColumns()||{},row=review.columns.find(item=>(item.key??String(item.source))===key);let roles={...row.roles};
      // A role that is one column moves here from wherever it was.
      if(singleRoles.has(role))for(const [other,value]of Object.entries(roles))if(value===role)roles[other]='field';
      roles[header]=role;
      // A whole sheet read or left out at once.
      if(whole)roles=whole;
      columns[key]=roles;
      const data=await api({action:'preview',files,columns},world);
      return()=>{review=data;selected=new Set(data.pages.filter(p=>!p.error).map(p=>p.id));pageView=null;reviewFocus=focusId;
        const waiting=(data.columns||[]).filter(item=>item.error).map(item=>item.name);
        message=waiting.length?t('Choose the column that holds each page’s title in {files}.',{files:waiting.join(', ')}):t('Columns updated; every valid row is selected again and record types start as notes. No pages have been saved.');};
    });}
    function convert(pageId,type,coordinates,focusId,scope=review.conversion?.[pageId]?.scope){return run(async world=>{
      // A row's scope stays with it when its category changes, and back.
      const conversion={...review.conversion,[pageId]:{type,coordinates,...(scope?{scope}:{})}},keep=new Set(selected);
      const data=await api({action:'preview',files,conversion,columns:chosenColumns()},world);
      return()=>{review=data;selected=new Set(data.pages.filter(p=>keep.has(p.id)&&!p.error).map(p=>p.id));pageView=null;reviewFocus=focusId;message=t('Conversion review updated. No records have been saved. Review the types, locations and selected rows before importing.');};
    });}
    function commit(){return run(async world=>{
      const data=await api({action:'commit',files,token:review.token,selected:[...selected],conversion:review.conversion,columns:chosenColumns()},world);
      // Keep a successful commit visible even if the subsequent history refresh fails.
      let history;try{history=await api({action:'list'},world);}catch(_){}
      return()=>{review=null;files=[];selected.clear();opened={...data,trash:false};relationshipEditor.clear();pageView=null;entityFilter='all';context.locationsChanged?.();if(history)batches=history.batches;message=data.already_imported?t('This batch was already imported. No duplicate pages were created.'):t('Lore imported. Original files and the review report were retained. Your lore lists every page by category and by what it applies to.');};
    });}
    function openBatch(row){return run(async world=>{const data=await api({action:'read',id:row.id,trash:row.trash},world);return()=>{opened={...data,trash:row.trash};relationshipEditor.clear();pageView=null;entityFilter='all';message=t('Opened {title}.',{title:row.title});};});}
    function move(row){return run(async world=>{const data=await api({action:row.trash?'restore':'trash',id:row.id,revision:row.revision},world);return()=>{batches=data.batches;opened=null;pageView=null;context.locationsChanged?.();message=row.trash?t('Lore batch restored.'):t('Lore batch moved to trash. Restore it from Import history.');};});}
    function sourceDownload(){const saved=opened;return run(async world=>{const data=await api({action:'originals',id:saved.report.id,trash:saved.trash},world);return()=>{download('atlas-lore-originals.json',JSON.stringify({format:'atlas-lore-originals',version:1,files:data.files},null,2));message=t('Original files exported as a lossless JSON source package (base64 bytes).');};});}
    function reviewRelationship(source,target,type,target_batch,details){const saved=opened;return run(async world=>{
      const value=await api({action:'relationship-preview',id:saved.report.id,revision:saved.revision,source,target,type,target_batch,details},world);
      return()=>{relationshipEditor.accept(value);relationshipFocus=true;message=t('Relationship review ready. No link saved.');};
    });}
    function reviewMentions(source){const saved=opened;return run(async world=>{
      const value=await api({action:'relationship-links-preview',id:saved.report.id,revision:saved.revision,source},world);
      return()=>{relationshipEditor.acceptMentions(value);message=value.targets.length?t('Relationship review ready. No link saved.'):t('No mentioned record is left to relate.');};
    });}
    function openRelated(other){return run(async world=>{
      const data=await api({action:'read',id:other.batch_id,trash:other.status==='trashed'},world);
      return()=>{opened={...data,trash:other.status==='trashed'};relationshipEditor.clear();pageView={id:other.id,report:data.report};entityFilter='all';message=t('Opened related record {name}.',{name:other.name});};
    });}
    function refreshRelationships(){const saved=opened,id=pageView?.id;return run(async world=>{
      const data=await api({action:'read',id:saved.report.id,trash:saved.trash},world);
      return()=>{opened={...data,trash:saved.trash};relationshipEditor.clear();pageView=id?{id,report:data.report}:null;message=t('Relationship targets refreshed. Review again before saving.');};
    });}
    function saveRelationship(pageId,body){const saved=opened;return run(async world=>{
      const data=await api({action:'relationship',id:saved.report.id,revision:saved.revision,...body},world);
      return()=>{opened={...data,trash:false};pageView={id:pageId,report:data.report};relationshipEditor.clear();const row=batches.find(b=>b.id===saved.report.id);if(row)row.revision=data.revision;message=data.already_saved?t('This relationship was already saved. No duplicate link added.'):t('Relationships saved.');};
    });}
    function savePage(pageId,operation,text){const id=opened.report.id,revision=opened.revision;return run(async world=>{
      const data=await api({action:'edit-page',id,revision,page_id:pageId,operation,markdown:text},world);
      return()=>{opened={...data,trash:false};const row=batches.find(b=>b.id===id);if(row)row.revision=data.revision;
        if(operation==='set'){editing=null;editingText='';pageView={id:pageId,report:data.report};reviewFocus='lore-page-edit';message=t('Page text saved. Undo page edit takes it back; the original file stays with the import.');}
        else{editing=null;message=operation==='undo'?t('Page edit undone.'):t('Page edit redone.');}};
    });}
    /* Merging an imported page with the world's own place, people or person
       (world/lore_merges.py): suggestions by name, then the author's pick. */
    function findMatches(pageId){const id=opened.report.id;return run(async world=>{
      const data=await api({action:'merge-suggest',id,page_id:pageId},world);
      return()=>{mergeMatches={key:`${id}:${pageId}`,rows:data.suggestions||[]};pageView={id:pageId,report:opened.report};reviewFocus='lore-page-merge';
        message=data.suggestions?.length?t('Choose what this page is in the world.'):t('Nothing in the world has this page’s name or aliases.');};
    });}
    function saveMerge(pageId,entity){const id=opened.report.id;return run(async world=>{
      const data=await api({action:entity?'merge':'unmerge',id,page_id:pageId,entity},world);
      if(state.activeWorldId===world)context.locationsChanged?.();
      return()=>{opened={...data,trash:false};mergeMatches=null;pageView={id:pageId,report:data.report};reviewFocus='lore-page-merge';
        const merged=data.merges?.[pageId];message=merged?t('Merged with {name}: its dossier now carries this page.',{name:merged.name}):t('Merge undone. The page and the world’s entry stand apart again.');};
    });}
    /* A record's type, aliases and fields, edited over its import report,
       and two records for one thing merged (world/lore_records.py). */
    function saveRecord(pageId,body,done){const id=opened.report.id,revision=opened.revision;return run(async world=>{
      const data=await api({id,revision,page_id:pageId,...body},world);
      if(state.activeWorldId===world)context.locationsChanged?.();
      return()=>{opened={...data,trash:false};duplicateRows=null;const row=batches.find(b=>b.id===id);if(row)row.revision=data.revision;
        pageView=pageId?{id:pageId,report:data.report}:pageView&&{id:pageView.id,report:data.report};reviewFocus='lore-record-save';message=done;};
    });}
    function previewBulkMerge(){const id=opened.report.id;return run(async world=>{
      const data=await api({action:'merge-all-preview',id},world);
      return()=>{bulkMerge={id,...data,chosen:new Set(data.rows.map(row=>row.page_id))};reviewFocus='lore-merge-all-review';
        message=data.rows.length?t(data.rows.length===1?'{count} page names exactly one of the world’s own entries. Untick any that are not the same thing.':'{count} pages name exactly one of the world’s own entries. Untick any that are not the same thing.',{count:data.rows.length}):t('No page’s title or alias is the name of exactly one entry in the world.');};
    });}
    function applyBulkMerge(){const id=bulkMerge.id,pages=[...bulkMerge.chosen],token=bulkMerge.token;return run(async world=>{
      const data=await api({action:'merge-all',id,token,pages},world);
      if(state.activeWorldId===world)context.locationsChanged?.();
      return()=>{opened={...data,trash:false};bulkMerge=null;lastBulk={id,group:data.bulk,count:pages.length};reviewFocus='lore-merge-all-undo';
        message=t(pages.length===1?'Merged {count} page with the world’s own entries; their dossiers carry them now.':'Merged {count} pages with the world’s own entries; their dossiers carry them now.',{count:pages.length});};
    });}
    function undoBulkMerge(){const {id,group}=lastBulk;return run(async world=>{
      const data=await api({action:'unmerge-all',id,bulk:group},world);
      if(state.activeWorldId===world)context.locationsChanged?.();
      return()=>{opened={...data,trash:false};lastBulk=null;reviewFocus='lore-merge-all';message=t(data.unmerged===1?'{count} merge undone. The pages and the world’s entries stand apart again.':'{count} merges undone. The pages and the world’s entries stand apart again.',{count:data.unmerged});};
    });}
    function bulkMergePanel(panel){
      if(opened.trash)return;
      const box=element('section',null,{class:'lore-merge-all','aria-label':t('Merge every exact match')});
      if(bulkMerge?.id===opened.report.id){
        box.id='lore-merge-all-review';box.tabIndex=-1;box.append(element('h4',t('Merge every exact match')));
        for(const row of bulkMerge.rows){
          const label=element('label',null),check=element('input',null,{type:'checkbox','aria-label':t('Merge {page} with {entry}',{page:row.title,entry:row.entity.name})});
          check.checked=bulkMerge.chosen.has(row.page_id);check.disabled=busy;
          check.addEventListener('change',()=>{check.checked?bulkMerge.chosen.add(row.page_id):bulkMerge.chosen.delete(row.page_id);apply.disabled=busy||!bulkMerge.chosen.size;apply.textContent=mergeCount(bulkMerge.chosen.size);});
          label.append(check,doc.createTextNode(` ${t('{title} is {name} · {kind}',{title:row.title,name:row.entity.name,kind:row.entity.kind_label||row.entity.kind})}`));box.append(label);
        }
        if(bulkMerge.skipped.length){const left=element('details',null);left.append(element('summary',t('{count} left alone',{count:bulkMerge.skipped.length})));const list=element('ul',null);for(const row of bulkMerge.skipped)list.append(element('li',`${row.title}: ${row.reason}`));left.append(list);box.append(left);}
        const apply=button(mergeCount(bulkMerge.chosen.size),applyBulkMerge,!bulkMerge.chosen.size);apply.id='lore-merge-all-apply';
        box.append(apply,button(t('Cancel'),()=>{bulkMerge=null;message=t('Nothing was merged.');render();}));
      }else{
        const start=button(t('Merge every exact match'),previewBulkMerge);start.id='lore-merge-all';box.append(start);
        if(lastBulk?.id===opened.report.id){const undo=button(lastBulk.count===1?t('Undo these 1 merge'):t('Undo these {count} merges',{count:lastBulk.count}),undoBulkMerge);undo.id='lore-merge-all-undo';box.append(undo);}
      }
      panel.append(box);
    }
    function findDuplicates(pageId){const id=opened.report.id;return run(async world=>{
      const data=await api({action:'duplicates',id,page_id:pageId},world);
      return()=>{duplicateRows={key:`${id}:${pageId}`,rows:data.records||[]};pageView={id:pageId,report:opened.report};reviewFocus='lore-record-duplicates';
        message=data.records?.some(row=>row.same_name)?t('Records that share a name with this one are listed first.'):t('No other record shares this one’s name; any of the same type can still be merged.');};
    });}
    function recordFields(text){
      const out={};
      for(const line of String(text||'').split('\n')){const at=line.indexOf(':');if(at<1)continue;const key=line.slice(0,at).trim(),value=line.slice(at+1).trim();if(key&&value)out[key]=value;}
      return out;
    }
    function recordEditor(page,report,target){
      const box=element('div',null,{class:'lore-record-edit'});
      if(page.merged_into){
        box.append(element('p',t('Merged into {title}. Its names, fields and relationships belong to that record now; this page is kept as a note.',{title:page.merged_into.title})));
        const undo=button(t('Unmerge'),()=>saveRecord(page.id,{action:'unmerge-record'},t('Unmerged. Both records and their relationships stand as they were.')));undo.id='lore-record-unmerge';box.append(undo);
        target.append(box);return;
      }
      const title=page.title||'Untitled page';
      box.append(element('h4',t('Record')));
      const type=element('select',null,{'aria-label':t('Record type of {page}',{page:title})});
      for(const kind of recordTypes){const option=element('option',kind==='note'?t('Note (no record)'):t(typeLabel(kind)),{value:kind});if(kind===(page.entity_type||'note'))option.selected=true;type.append(option);}
      // What it applies to: the whole world, some of the world's entries, or the map (world/lore_scope.py).
      let scope=page.scope||null;
      const scopeBox=scopeControl({label:title,scope,onChange:value=>{scope=value;},disabled:busy,idPrefix:`lore-record-scope-${page.id}`});
      const aliases=element('input',null,{type:'text','aria-label':t('Aliases of {page}, separated by ;',{page:title}),placeholder:t('Other names, separated by ;')});aliases.value=(page.aliases||[]).join('; ');
      const fields=element('textarea',null,{rows:'4','aria-label':t('Custom fields of {page}, one per line as Name: value',{page:title}),placeholder:t('Name: value, one per line')});
      fields.value=Object.entries(page.fields||{}).map(([key,value])=>`${key}: ${value}`).join('\n');
      for(const control of [type,aliases,fields])control.disabled=busy;
      const save=button(t('Save record'),()=>saveRecord(page.id,{action:'edit-record',type:type.value,aliases:aliases.value,fields:recordFields(fields.value),...(JSON.stringify(scope)!==JSON.stringify(page.scope||null)?{scope}:{})},t('Record saved. Undo record edit takes it back; the import’s report stays as it was.')));save.id='lore-record-save';
      const labelled=(text,control)=>{const label=element('label',null,{class:'lore-record-field'});label.append(element('span',text),control);return label;};
      box.append(labelled(t('Category'),type),scopeBox,labelled(t('Other names'),aliases),labelled(t('Custom fields'),fields),save);
      if(page.imported_as)box.append(element('p',t('Imported as a {kind}; changed here.',{kind:t(typeLabel(page.imported_as.entity_type||'note')).toLowerCase()}),{class:'side-note'}));
      if((page.entity_type||'note')==='note'){target.append(box);return;}
      const find=button(t('Find duplicates'),()=>findDuplicates(page.id));find.id='lore-record-duplicates';box.append(find);
      if(duplicateRows?.key===`${report.id}:${page.id}`){
        const list=element('div',null,{class:'lore-record-duplicates'});
        for(const row of duplicateRows.rows){
          const label=t('Merge into {title} · {type}',{title:row.title,type:row.entity_type})+(row.batch===report.id?'':' · '+row.batch_title);
          const pick=button(label,()=>saveRecord(page.id,{action:'merge-record',target_batch:row.batch,target_page:row.page},t('Merged into {title}. Its relationships now point there; Unmerge takes it back.',{title:row.title})),!row.same_type);
          if(!row.same_type)pick.title=t('Give both records the same type first');list.append(pick);
        }
        if(!duplicateRows.rows.length)list.append(element('p',t('No other imported record to merge with.')));
        box.append(list);
      }
      target.append(box);
    }
    /* Files kept with a record, downloaded from the world's own files. One
       attached here, after the import, can be taken off again; what came with
       the import stays with it and its originals (world/lore_import.py). */
    const attachAccept='.pdf,.txt,.rtf,.docx,.odt,.epub,.xlsx,.ods,.mp3,.ogg,.wav,.m4a,.png,.jpg,.jpeg,.gif,.webp';
    function fileUrl(path){return `/api/worlds/${encodeURIComponent(state.activeWorldId)}/file/${String(path).split('/').map(encodeURIComponent).join('/')}`;}
    function fileSize(bytes){return bytes>=1048576?`${decimalText((bytes/1048576).toFixed(1))} MB`:`${Math.max(1,Math.round(bytes/1024))} KB`;}
    function saveAttachment(pageId,body,done){const id=opened.report.id,revision=opened.revision;return run(async world=>{
      const data=await api({...body,id,revision,page_id:pageId},world);
      return()=>{opened={...data,trash:false};const row=batches.find(b=>b.id===id);if(row)row.revision=data.revision;pageView={id:pageId,report:data.report};reviewFocus='lore-attach-file';message=done;};
    });}
    async function attachFile(pageId,file){
      if(file.size>8*1024*1024){message=t('{name} is larger than 8 MiB, the most one attachment can be.',{name:file.name});render();return;}
      const bytes=new Uint8Array(await file.arrayBuffer());let binary='';for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,i+8192));
      return saveAttachment(pageId,{action:'attach',name:file.name,data:btoa(binary)},t('{name} attached. It goes into the Obsidian vault with the page.',{name:file.name}));
    }
    function attachmentList(page,target){
      const rows=(opened?.attachments||[]).filter(row=>row.pages.includes(page.id));
      const box=element('div',null,{class:'lore-attachments'});box.append(element('h4',t('Attached files')));
      if(!rows.length)box.append(element('p',t('No files are attached to this page.'),{class:'side-note'}));
      const list=element('ul',null);
      for(const row of rows){
        const item=element('li',null);
        item.append(element('a',row.name,{href:fileUrl(row.path),download:row.name,'aria-label':t('Download {file}',{file:row.name})}),doc.createTextNode(` · ${fileSize(row.bytes)}${row.added?'':` · ${t('came with the import')}`}`));
        if(row.added&&!opened.trash){const off=button(t('Take off'),()=>saveAttachment(page.id,{action:'detach',name:row.name},t('{name} taken off this page.',{name:row.name})));off.setAttribute('aria-label',t('Take {name} off this page',{name:row.name}));item.append(doc.createTextNode(' '),off);}
        list.append(item);
      }
      if(rows.length)box.append(list);
      if(!opened.trash){
        const input=element('input',null,{type:'file',id:'lore-attach-file',accept:attachAccept,'aria-label':t('Attach a file to {page}',{page:page.title||t('Untitled page')})});input.disabled=busy;
        input.addEventListener('change',()=>{const file=input.files?.[0];input.value='';if(file)attachFile(page.id,file);});
        const label=element('label',t('Attach a file: PDF, text, document, spreadsheet, audio or image, 8 MiB at most')+' ',{class:'lore-attach'});label.append(input);box.append(label);
      }
      target.append(box);
    }
    function saveLocation(pageId,operation,point,index){const id=opened.report.id,revision=opened.revision;return run(async world=>{
      const data=await api({action:'location',id,revision,page_id:pageId,operation,point,index},world);
      if(state.activeWorldId===world)context.locationsChanged?.();
      return()=>{opened={...data,trash:false};pageView={id:pageId,report:data.report};const row=batches.find(b=>b.id===id);if(row)row.revision=data.revision;message=t('Note locations saved.');};
    });}
    async function openMappedNote(batchId,pageId){
      // Supersede any initial history request so it cannot replace the mapped note.
      // Busy before the first render: its buttons stay off while the note loads,
      // instead of taking a click that run() would quietly drop.
      const world=state.activeWorldId,ticket=++sequence;busy=true;
      context.openImportView?.();render();
      try{const data=await api({action:'read',id:batchId,trash:false},world);if(ticket!==sequence||state.activeWorldId!==world)return;opened={...data,trash:false};pageView={id:pageId,report:data.report};message=t('Opened mapped lore note.');}
      catch(error){if(ticket===sequence)message=error.message;}
      finally{if(ticket===sequence){busy=false;render();}}
    }
    function summary(report,target){
      target.append(element('p',t('Selected pages are saved separately in your Compendium. The original files and this review report stay with the import.')));
      if(report.search_truncated)target.append(element('p',t('The vault name index reached its limit. Duplicate and link checks may be incomplete.')));
      if(report.source_label)target.append(element('p',t('{source} portable import: {count} pages reviewed.',{source:report.source_label,count:report.pages.length})));
      if(report.adapter_skipped?.length){const omitted=element('details',null);omitted.append(element('summary',t('{count} export members retained only in the original',{count:report.adapter_skipped.length})));const list=element('ul',null);for(const name of report.adapter_skipped)list.append(element('li',name));omitted.append(list);target.append(omitted);}
      const sources=element('ul',null);for(const file of report.files)sources.append(element('li',t('{name} · {bytes} bytes',{name:file.name,bytes:deviceNumber(file.bytes)})));target.append(sources);
      const details=element('details',null);details.append(element('summary',t('What is preserved and what is not')),element('p',report.note));target.append(details);
    }
    /* An embed of one of the batch's own images becomes a trusted figure
       served from the world's files once the batch is imported; before
       that, the review says where it will appear. Other embeds stay as
       written. */
    function withFigures(page,report){
      const names=new Set((report.attachments||[]).filter(row=>row.kind!=='file').map(row=>row.name));
      const imported=opened?.report===report&&!opened.trash&&report.selected?.includes(page.id);
      const figures=[];
      const text=String(page.markdown||'').replace(/!\[\[([^\]|#\n]+)(?:[|#][^\]\n]*)?\]\]/g,(match,raw)=>{
        const name=raw.trim();
        if(!names.has(name))return match;
        if(!imported)return `*(image ${name}: shown here after import)*`;
        const path=['codex','Imported lore',report.id,'attachments',name].map(encodeURIComponent).join('/');
        const index=figures.push({src:`/api/worlds/${encodeURIComponent(state.activeWorldId)}/file/${path}`,alt:name})-1;
        return `[${name}](#atlas-figure-${index})`;
      });
      return {text,figures};
    }
    function showPage(page,report){
      pageView={id:page.id,report};
      const target=doc.getElementById('lore-import-page');target.replaceChildren();
      target.append(element('h3',page.title||t('Untitled page')));
      target.append(element('p',t('Record type: {type}. Source kind: {kind}.',{type:page.entity_type||'note',kind:page.kind})));
      if(page.import_point&&!opened){const place=shapedPlace(page.import_point.lat,page.import_point.lon);target.append(element('p',place?t('Source place: {place}. These will be copied on import.',{place}):t('Source place coordinates: {latitude}° latitude, {longitude}° longitude. These will be copied on import.',{latitude:page.import_point.lat,longitude:page.import_point.lon})));}
      if(opened?.report===report&&report.selected.includes(page.id)&&!opened.trash){
        locationEditor.mount(target,{page,record:opened,disabled:busy,
          save:(operation,point,index)=>saveLocation(page.id,operation,point,index),
          showMap:(point,pin=1)=>context.showNoteMap?.(point,'imported_'+report.id+'_'+page.id+(pin>1?'_pin'+pin:''))});
      }
      if(opened?.report===report&&report.selected.includes(page.id)&&!opened.trash){
        const edit=element('div',null,{class:'lore-page-edit'});
        if(page.edited)edit.append(element('p',t('Edited here. The file as imported stays with the import’s original sources.')));
        if(editing===`${report.id}:${page.id}`){
          const box=element('textarea',null,{id:'lore-page-editor','aria-label':t('Page text for {page}',{page:page.title||t('Untitled page')}),rows:'14',spellcheck:'true'});
          box.value=editingText;box.disabled=busy;box.addEventListener('input',()=>{editingText=box.value;});
          edit.append(box,button(t('Save page text'),()=>savePage(page.id,'set',box.value)),button(t('Cancel editing'),()=>{editing=null;editingText='';reviewFocus='lore-page-edit';render();}));
          const world=state.activeWorldId,key=`${report.id}:${page.id}`;
          const links=globalThis.AtlasLoreWritingTools?.links;
          if(links)edit.append(links({document:doc,text:box,changed:()=>{editingText=box.value;},
            api:body=>api(body,world),exclude:`lore:${report.id}:${page.id}`,title:()=>page.title||'',
            active:()=>state.activeWorldId===world&&editing===key&&box.isConnected&&!busy}));
        }else{
          const start=button(t('Edit page text'),()=>{editing=`${report.id}:${page.id}`;editingText=String(page.markdown||'');render();doc.getElementById('lore-page-editor')?.focus();});
          start.id='lore-page-edit';edit.append(start);
        }
        target.append(edit);
        const merge=element('div',null,{class:'lore-page-merge'});
        const merged=(opened.merges||{})[page.id];
        if(merged){
          merge.append(element('p',t('The world’s own: {name} ({kind}). Its dossier carries this page.',{name:merged.name,kind:merged.kind_label||merged.kind})));
          const undo=button(t('Undo merge'),()=>saveMerge(page.id,null));undo.id='lore-page-merge';merge.append(undo);
        }else{
          const find=button(t('Find it in the world'),()=>findMatches(page.id));find.id='lore-page-merge';merge.append(find);
          if(mergeMatches?.key===`${report.id}:${page.id}`){
            for(const row of mergeMatches.rows){const pick=button(t('This is {name} · {kind}',{name:row.name,kind:row.kind_label||row.kind}),()=>saveMerge(page.id,row.id));pick.dataset.mergeEntity=row.id;merge.append(pick);}
            if(!mergeMatches.rows.length)merge.append(element('p',t('Nothing in the world has this page’s name or aliases.')));
          }
        }
        target.append(merge);
        recordEditor(page,report,target);
      }
      if(opened?.report===report&&report.selected.includes(page.id))attachmentList(page,target);
      if(opened?.report===report)relationshipEditor.mount(target,{page,record:opened,disabled:busy,feedback:message,preview:reviewRelationship,save:value=>saveRelationship(page.id,{source:value.source.id,target:value.target.id,type:value.type,token:value.token,revision:value.revision,target_batch:value.target.batch_id,target_revision:value.target_revision,details:value.details}),change:(operation,relationship_id,details)=>saveRelationship(page.id,{operation,relationship_id,details}),previewMentions:reviewMentions,relateMentions:value=>saveRelationship(page.id,{operation:'add-links',source:value.source.id,token:value.token}),open:openRelated,refresh:refreshRelationships});
      const shown=withFigures(page,report);
      const body=element('div',null,{class:'dossier-content'});renderMarkdown(body,shown.text,[],shown.figures);target.append(body);
      const linkStatus=element('p',t('Wiki links keep their original text. Use matched-page buttons below for ambiguous names.'),{role:'status'});target.append(linkStatus);
      body.addEventListener('click',event=>{const link=event.target.closest('.wikilink');if(!link)return;event.preventDefault();event.stopPropagation();const match=(page.links||[]).find(row=>row.target===link.dataset.wikilink);if(match?.status==='unique'&&match.pages.length===1){const dest=report.pages.find(row=>row.id===match.pages[0]);if(dest){showPage(dest,report);return;}}
        // One page elsewhere in the vault, or another import's page by a title or alias: the Compendium opens it.
        if(match?.status==='unique'&&match.existing.length===1&&context.openCodexArticle){context.openCodexArticle(link.dataset.wikilink);return;}
        linkStatus.textContent=t('No unique imported page for this link. Review its matches below.');});
      const related=element('div',null);related.append(element('h4',t('Wiki-link review')));
      for(const link of page.links||[]){
        const line=element('p',`${link.target}: ${link.status}. `);
        for(const id of link.pages){const dest=report.pages.find(p=>p.id===id);if(dest)line.append(button(t('Read {title}',{title:dest.title}),()=>showPage(dest,report)));}
        if(link.existing.length)line.append(element('small',t('Existing vault matches: {list}',{list:link.existing.join(', ')})));
        related.append(line);
      }
      if(page.links?.length)target.append(related);
      target.tabIndex=-1;target.focus({preventScroll:true});target.scrollIntoView({block:'start'});
    }
    function renderReview(parent){
      const panel=element('section',null,{'aria-label':t('Lore import review')});panel.append(element('h3',t('Review pages before import')));
      summary(review,panel);
      panel.append(element('p',t('Note keeps a page only; other categories become records with stable IDs.'),{'data-hint':''}));
      for(const row of review.columns||[]){
        const key=row.key??String(row.source),slug=key.replace('#','-');
        const set=element('fieldset',null,{class:'lore-import-columns'});set.append(element('legend',t('Columns in {name}',{name:row.name})));
        row.headers.forEach((header,index)=>{
          const id=`lore-column-${slug}-${index}`,label=element('label',`${header} `),select=element('select',null,{id,'aria-label':t('Role of column {column} in {file}',{column:header,file:row.name})});
          for(const [role,text]of columnRoles)select.append(element('option',t(text),{value:role}));
          select.value=row.roles[header];select.disabled=busy;select.addEventListener('change',()=>recolumn(key,header,select.value,id));
          label.append(select);set.append(label);
        });
        if(row.note)set.append(element('p',row.note,{class:'side-note'}));
        // Each sheet of a workbook is read or left out as a whole.
        if(row.sheet&&row.headers.length){
          const out=row.headers.every(header=>row.roles[header]==='skip'),id=`lore-sheet-${slug}`;
          const toggle=button(out?t('Read {sheet}',{sheet:row.sheet}):t('Leave {sheet} out',{sheet:row.sheet}),()=>recolumn(key,row.headers[0],row.roles[row.headers[0]],id,out?row.suggested:Object.fromEntries(row.headers.map(header=>[header,'skip']))));
          toggle.id=id;set.append(toggle);
        }
        if(row.error)set.append(element('p',row.error,{class:'error'}));
        panel.append(set);
      }
      const counts=element('p',t('{count} selected of {total} pages',{count:selected.size,total:review.pages.length}),{role:'status'});panel.append(counts);
      const images=review.attachments||[];
      const pictures=images.filter(row=>row.kind!=='file'),others=images.filter(row=>row.kind==='file');
      const more=(rows,limit=6)=>rows.length>limit?`; ${t('and {count} more',{count:rows.length-limit})}`:'';
      if(pictures.length){const list=pictures.slice(0,6).map(row=>row.pages.length?(row.pages.length===1?t('{name} (embedded by 1 page)',{name:row.name}):t('{name} (embedded by {count} pages)',{name:row.name,count:row.pages.length})):t('{name} (no page embeds it)',{name:row.name})).join('; ')+more(pictures);
        panel.append(element('p',pictures.length===1?t('1 image to keep beside the pages: {list}.',{list}):t('{count} images to keep beside the pages: {list}.',{count:pictures.length,list})));}
      if(others.length){const list=others.slice(0,6).map(row=>row.pages.length?(row.pages.length===1?t('{name} (carried by 1 page)',{name:row.name}):t('{name} (carried by {count} pages)',{name:row.name,count:row.pages.length})):t('{name} (no page links it yet; attach it after import)',{name:row.name})).join('; ')+more(others);
        panel.append(element('p',others.length===1?t('1 file to keep beside the pages: {list}.',{list}):t('{count} files to keep beside the pages: {list}.',{count:others.length,list})));}
      const commitButton=button(t('Import selected lore pages'),commit,!selected.size);panel.append(commitButton,button(t('Discard review'),()=>{review=null;files=[];selected.clear();pageView=null;message=t('Review discarded. No pages saved.');render();}));
      const list=element('div',null,{class:'lore-import-rows'});
      for(const page of review.pages){
        const item=element('article',null),label=element('label',null),check=element('input',null,{type:'checkbox','aria-label':t('Import row {row}: {page}',{row:page.id,page:page.title||t('Untitled')})});check.disabled=busy||!!page.error;check.checked=selected.has(page.id);
        check.addEventListener('change',()=>{check.checked?selected.add(page.id):selected.delete(page.id);counts.textContent=t('{count} selected of {total} pages',{count:selected.size,total:review.pages.length});commitButton.disabled=busy||!selected.size;});
        label.append(check,doc.createTextNode(` ${page.title||t('Untitled')} · ${page.kind} · ${review.files[page.source].name}${page.sheet?` › ${page.sheet}`:''}, ${t('record {number}',{number:page.row})}`));item.append(label);
        const categoryLabel=element('label',t('Category')+' '),typeId='lore-record-type-'+page.id,type=element('select',null,{id:typeId,'aria-label':t('Record type for row {row}',{row:page.id})});
        for(const value of recordTypes)type.append(element('option',t(typeLabel(value)),{value}));
        type.value=page.entity_type||'note';type.disabled=busy;type.addEventListener('change',()=>convert(page.id,type.value,false,typeId));categoryLabel.append(type);item.append(categoryLabel);
        // Lore about the whole world, or a realm or a people, is not a pin.
        item.append(scopeControl({label:t('row {number}',{number:page.id}),scope:page.scope||null,disabled:busy||!!page.error,idPrefix:`lore-review-scope-${page.id}`,
          onChange:value=>convert(page.id,page.entity_type||'note',!!review.conversion?.[page.id]?.coordinates,`lore-review-scope-${page.id}-mode`,value)}));
        if(page.entity_type==='place'&&page.source_coordinates){
          const locationId='lore-source-location-'+page.id,locationLabel=element('label',null),location=element('input',null,{type:'checkbox',id:locationId,'aria-label':t('Use source coordinates for row {row}',{row:page.id})});
          location.checked=!!review.conversion?.[page.id]?.coordinates;location.disabled=busy;
          location.addEventListener('change',()=>convert(page.id,'place',location.checked,locationId));
          const sourcePlace=shapedPlace(page.source_coordinates.latitude,page.source_coordinates.longitude);
          locationLabel.append(location,doc.createTextNode(` ${sourcePlace?t('Copy source place {place}',{place:sourcePlace}):t('Copy source latitude {latitude}, longitude {longitude}',{latitude:page.source_coordinates.latitude||t('(missing)'),longitude:page.source_coordinates.longitude||t('(missing)')})}`));item.append(locationLabel);
        }
        if(page.entity_type==='place'&&!page.import_point)item.append(element('p',t('No location will be copied. Place it on the world map after import.')));
        if(page.import_point){const place=shapedPlace(page.import_point.lat,page.import_point.lon);item.append(element('p',place?t('Place location to import: {place}.',{place}):t('Place location to import: {latitude}° latitude, {longitude}° longitude.',{latitude:page.import_point.lat,longitude:page.import_point.lon})));}
        const fields=Object.entries(page.fields||{});
        if(fields.length&&page.entity_type&&page.entity_type!=='note')
          item.append(element('p',t('Custom fields kept on the record: {list}.',{list:fields.slice(0,6).map(([key,value])=>`${key}: ${value}`).join('; ')+(fields.length>6?`; ${t('and {count} more',{count:fields.length-6})}`:'')})));
        if(page.error)item.append(element('p',page.error,{class:'error'}));
        for(const warning of page.warnings)item.append(element('p',warning));
        item.append(button(t('Preview row {id}',{id:page.id}),()=>showPage(page,review)));list.append(item);
      }
      panel.append(list);parent.append(panel);
    }
    function render(){
      if(!active())return;
      if(owner!==state.activeWorldId){locationEditor.clear();relationshipEditor.clear();owner=state.activeWorldId;sequence++;busy=false;files=[];review=null;selected.clear();opened=null;pageView=null;batches=[];message='';bulkMerge=null;lastBulk=null;if(owner)queueMicrotask(refresh);}
      const root=host();if(!root)return;root.replaceChildren();
      const main=element('div',null,{class:'lore-import-view'});root.append(main);main.append(element('h2',t('Import lore')));
      if(!owner){main.append(element('p',t('Open a saved world to import lore into its Compendium.')));return;}
      main.append(element('p',t('Originals are kept; generated lore is not changed.')));
      const sourceLabel=element('label',t('Source tool')+' '),source=element('select',null,{'aria-label':t('Lore source tool'),id:'lore-source-tool'});
      for(const [value,text]of [['','General files'],['world-anvil','World Anvil'],['kanka','Kanka'],['legendkeeper','LegendKeeper'],['campfire','Campfire']])source.append(element('option',value?text:t(text),{value}));
      source.value=sourceApp;source.disabled=busy;source.addEventListener('change',()=>{sourceApp=source.value;files=[];review=null;selected.clear();message=t('Source changed. Choose its portable export to review.');render();});sourceLabel.append(source);main.append(sourceLabel);
      if(sourceApp)main.append(element('p',({
        'world-anvil':t('Choose a world HTML export, article JSON or ZIP. BBCode is retained as text.'),
        kanka:t('Choose a campaign Markdown or JSON ZIP, or exported entries. Campaign settings stay in the original.'),
        legendkeeper:t('Choose a Markdown or HTML export, including ZIP. Native LK/JSON maps and boards are not converted.'),
        campfire:t('Choose exported HTML or DOCX lore elements, including ZIP. Native project backups are not converted.')
      })[sourceApp]+' '+t('Portable text: 512 KiB per member, 2 MiB total; ZIP: 500 members, 32 MiB expanded. Maps, permissions and native relationships are not reconstructed. Originals stay with the import.'),{'data-keep-note':''}));
      const label=element('label',t('Files: CSV, spreadsheets, Markdown, GeoJSON or lore JSON, with attachments')+' '),input=element('input',null,{'data-tip':'Review files and choose what to add to this world’s lore.',type:'file',multiple:'',accept:sourceApp?'.zip,.html,.htm,.md,.markdown,.json,.docx,.png,.jpg,.jpeg,.webp,.gif':'.csv,.tsv,.xlsx,.ods,.md,.markdown,.json,.geojson,.png,.jpg,.jpeg,.webp,.gif,.pdf,.txt,.rtf,.docx,.odt,.epub,.mp3,.ogg,.wav,.m4a','aria-label':t('Choose lore files')});input.disabled=busy;input.addEventListener('change',choose);label.append(input);main.append(label);
      main.append(element('p',t('Up to 50 files and 600 pages per import; attachments 8 MiB each.')));
      main.append(button(t('Download CSV template'),()=>download('atlas-lore-template.csv','title,kind,body,aliases,links,latitude,longitude\nHarbor Watch,faction,Guards the east quay.,The Watch,[[East Quay]],,\nEast Quay,place,The old landing place.,Old Landing,[[Harbor Watch]],12.5,-45\n','text/csv'),false,'Download a sample CSV with the columns the lore importer reads.'));
      main.append(element('p',message,{role:'status','aria-live':'polite',id:'lore-import-status'}));
      if(review)renderReview(main);
      main.append(element('h3',t('Import history')),button(t('Refresh import history'),refresh,false,'Read the saved list of lore imports again.'));
      if(!batches.length)main.append(element('p',t('No imported lore batches yet.')));
      for(const row of batches){const line=element('article',null);line.append(element('strong',row.trash?t('Trash · {title}',{title:row.title||row.id}):(row.title||row.id)));
        if(row.error)line.append(element('p',row.error));
        else line.append(element('p',t('{count} pages · {date}',{count:row.count,date:new Date(row.created*1000).toLocaleString(globalThis.AtlasInterfaceLanguage?.locale?.())})),button(t('Open {title}',{title:row.title}),()=>openBatch(row)),button(row.trash?t('Restore lore batch'):t('Move lore batch to trash'),()=>move(row)));
        main.append(line);
      }
      if(opened){const panel=element('section',null,{'aria-label':t('Imported lore batch')});panel.append(element('h3',opened.trash?t('Trashed batch: {name}',{name:opened.report.files[0].name}):t('Imported batch: {name}',{name:opened.report.files[0].name})));summary(opened.report,panel);
        for(const [index,file]of opened.report.files.entries())panel.append(button(t('Download source {name}',{name:file.name}),()=>{const saved=opened;return run(async world=>{const data=await api({action:'originals',id:saved.report.id,trash:saved.trash},world);return()=>{const source=data.files[index];download(source.name,Uint8Array.from(atob(source.data),c=>c.charCodeAt(0)),'application/octet-stream');message=t('Original source downloaded.');};});}));
        panel.append(button(t('Export note locations (GeoJSON)'),()=>download('atlas-note-locations.geojson',JSON.stringify(globalThis.AtlasLoreLocation.geojson(opened.report,opened.locations?.points||{},opened.locations?.extras||{}),null,2))));
        panel.append(button(t('Export typed lore records (JSON)'),()=>download('atlas-lore-records.json',JSON.stringify({format:'atlas-authored-lore-records',version:1,records:opened.entities||[],relationships:opened.relationship_records||[],relationship_targets:(opened.relationship_context?.links||[]).filter(link=>link.owner===opened.report.id).map(link=>({relationship_id:opened.report.id+'_'+link.id,...link.target}))},null,2)),!(opened.entities||[]).length));
        const filterLabel=element('label',t('Show imported record type')+' '),filter=element('select',null,{'aria-label':t('Show imported record type'),id:'lore-record-filter'});
        for(const value of ['all',...recordTypes])filter.append(element('option',value==='all'?t('All pages and records'):value,{value}));filter.value=entityFilter;filter.disabled=busy;
        filter.addEventListener('change',()=>{entityFilter=filter.value;pageView=null;render();doc.getElementById('lore-record-filter')?.focus({preventScroll:true});});filterLabel.append(filter);panel.append(filterLabel);
        panel.append(element('p',t('{count} typed records in this batch. Export includes all typed records, regardless of this filter. Locations use the latest saved pin positions. Relationships are owned by this batch; external target IDs and availability are included, but other batches’ full records are not copied. Refresh relationship targets to update availability.',{count:(opened.entities||[]).length})));
        panel.append(button(t('Download preservation report'),()=>download('atlas-lore-report.json',JSON.stringify(opened.report,null,2))),button(t('Download original source package'),sourceDownload));
        const kept=opened.attachments||[];
        if(kept.length){
          const files=element('details',null,{class:'lore-batch-files'});files.append(element('summary',kept.length===1?t('1 file kept with this batch'):t('{count} files kept with this batch',{count:kept.length})));
          const list=element('ul',null);
          for(const row of kept){const item=element('li',null);const titles=row.pages.map(id=>opened.report.pages.find(page=>page.id===id)?.title).filter(Boolean);
            item.append(element('a',row.name,{href:fileUrl(row.path),download:row.name}),doc.createTextNode(` · ${fileSize(row.bytes)} · ${titles.length?titles.join(', '):t('no page carries it')}`));list.append(item);}
          files.append(list);panel.append(files);
        }
        if(!opened.trash&&(opened.edits?.undo||opened.edits?.redo))panel.append(button(t('Undo page edit'),()=>savePage(null,'undo'),!opened.edits.undo),button(t('Redo page edit'),()=>savePage(null,'redo'),!opened.edits.redo));
        bulkMergePanel(panel);
        if(!opened.trash&&(opened.record_edits?.undo||opened.record_edits?.redo))panel.append(button(t('Undo record edit'),()=>saveRecord(null,{action:'edit-record',operation:'undo'},t('Record edit undone.')),!opened.record_edits.undo),button(t('Redo record edit'),()=>saveRecord(null,{action:'edit-record',operation:'redo'},t('Record edit redone.')),!opened.record_edits.redo));
        for(const page of opened.report.pages){if(entityFilter!=='all'&&(page.entity_type||'note')!==entityFilter)continue;if(opened.report.selected.includes(page.id))panel.append(button(t('Read {title}',{title:page.title}),()=>showPage(page,opened.report)));else panel.append(element('p',t('Not imported: {title} — {reason}',{title:page.title||t('Untitled'),reason:page.error||t('not selected')})));}
        main.append(panel);
      }
      main.append(element('section',null,{id:'lore-import-page','aria-label':t('Lore page preview')}));
      if(pageView){const report=pageView.report.id&&opened?.report.id===pageView.report.id?opened.report:pageView.report;const page=report.pages.find(p=>p.id===pageView.id);if(page)showPage(page,report);}
      // After the page view, which takes focus when it opens.
      if(reviewFocus){doc.getElementById(reviewFocus)?.focus({preventScroll:true});reviewFocus='';}
      if(relationshipFocus){const target=doc.querySelector('[data-relationship-review] button');if(target){target.focus({preventScroll:true});target.scrollIntoView({block:'center'});}relationshipFocus=false;}
    }
    return {render,openMappedNote};
  }
  return {create};
}));
