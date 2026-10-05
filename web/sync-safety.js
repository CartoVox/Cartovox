/* Visible sync editions stay local, inert, reviewed and recoverable. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasSyncSafety=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  function create(context){
    const doc=context.document,state=context.state,fetch=context.fetch;
    let sequence=0,status=null,review=null,busy=false,message='',mounted=false;
    const host=()=>doc.getElementById('sync-safety-content');
    function el(tag,text,attrs={}){const node=doc.createElement(tag);if(text!==null)node.textContent=text;for(const [key,value]of Object.entries(attrs))node.setAttribute(key,value);return node;}
    function button(text,fn,disabled=false){const node=el('button',text,{type:'button',class:'btn btn-ghost btn-sm'});node.disabled=busy||disabled;node.addEventListener('click',fn);return node;}
    async function api(body,world){const response=await fetch(`/api/worlds/${encodeURIComponent(world)}/sync-safety`,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});const data=await response.json();if(!response.ok)throw Error(data.error||'Project sync request failed.');return data;}
    async function run(task){if(busy)return;const world=state.activeWorldId,ticket=++sequence;busy=true;message='Checking project editions…';render();try{const done=await task(world);if(ticket===sequence&&world===state.activeWorldId)done?.();}catch(error){if(ticket===sequence&&world===state.activeWorldId)message=error.message;}finally{if(ticket===sequence&&world===state.activeWorldId){busy=false;render();}}}
    function refresh(){if(!state.activeWorldId){clear();return;}return run(async world=>{const data=await api(null,world);return()=>{status=data;review=null;message=data.writable?'No visible conflict copies.':`${data.conflicts.length} edition${data.conflicts.length===1?' needs':'s need'} review before editing.`;};});}
    function preview(id){return run(async world=>{const data=await api({action:'preview',id},world);return()=>{review=data;message='Review both editions. No resolution applied.';};});}
    function resolve(choice){const saved=review;return run(async world=>{const data=await api({action:'resolve',id:saved.id,token:saved.token,choice},world);let fresh=null,warning='';try{fresh=await api(null,world);}catch(error){warning=' Resolution is saved; check project status again: '+error.message;}return()=>{status=fresh;review=null;message=`Editions retained in ${data.recovery}. ${data.writable?'No visible conflict copies remain.':'Review the remaining copies.'}`+warning;Promise.resolve(context.changed?.()).catch(error=>{if(world===state.activeWorldId){message+=' Resolution is saved; refresh its world view: '+error.message;render();}});};});}
    function release(){const token=status?.session?.token;return run(async world=>{await api({action:'release-session',token},world);const data=await api(null,world);return()=>{status=data;review=null;message='Session released; its marker was retained in project recovery.';};});}
    function render(){const root=host();if(!root)return;root.replaceChildren();if(!state.activeWorldId){root.append(el('p','Open a saved world to inspect its sync editions.'));return;}root.append(button('Check project sync safety',refresh),el('p',message,{role:'status','aria-live':'polite',id:'sync-safety-status'}));if(!status)return;
      const session=status.session;
      root.append(el('p',session.owner?session.owned?'This CartoVox session owns editing.':session.stale?'A stale session marker needs review.':'Another session owns editing; this project stays read-only.':'No session owns editing yet.'));
      if(session.owner&&(session.owned||session.stale))root.append(button(session.owned?'Release this edit session':'Release reviewed stale session',release));
      for(const row of status.conflicts){const line=el('article',null);line.append(el('strong',row.id),el('p',`${row.provider} · ${row.canonical}`));if(row.error)line.append(el('p',row.error));else line.append(button('Review '+row.id,()=>preview(row.id),row.placeholder));if(row.placeholder)line.append(el('p','Download this edition in Finder before review.'));root.append(line);}
      if(review){const panel=el('section',null,{'aria-label':'Sync edition review'});panel.append(el('h4',review.canonical),el('p',review.note));for(const key of ['current','incoming']){panel.append(el('h5',key==='current'?'Current edition':'Incoming edition'));const edition=review.editions[key];panel.append(el('p',`${edition.bytes.toLocaleString()} bytes · ${edition.sha256||'No current file'}`));const text=el('textarea',edition.text??'Text preview is unavailable. The edition is retained in full.',{'aria-label':key==='current'?'Current edition text':'Incoming edition text',readonly:'',rows:'7',style:'width:100%;max-width:100%;box-sizing:border-box'});panel.append(text);}for(const choice of review.choices)panel.append(button(choice==='use-incoming'?'Use incoming text; retain both':review.canonical_exists?'Keep current; retain incoming in recovery':'Keep deletion; retain incoming in recovery',()=>resolve(choice)));panel.append(button('Cancel edition review',()=>{review=null;message='No resolution applied.';render();}));root.append(panel);}
    }
    function clear(){sequence++;busy=false;status=null;review=null;message='';render();}
    function mount(){if(mounted)return;mounted=true;doc.getElementById('sync-safety-panel')?.addEventListener('toggle',()=>{if(doc.getElementById('sync-safety-panel').open)refresh();});render();}
    return{mount,refresh,clear,render};
  }
  return{create};
}));
