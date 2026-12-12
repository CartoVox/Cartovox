/* Offline UI messages. Only explicitly marked UI text is translated. */
(function(root,factory){
  'use strict';const api=factory();
  if(typeof module==='object' && module.exports) module.exports=api;
  if(root) {root.AtlasInterfaceLanguage=api;if(root.document) api.install(root);}
}(typeof globalThis==='undefined'?null:globalThis,function(){
  'use strict';
  const LANGUAGES=Object.freeze(['en','de','fr','es','pt','pl']);
  const normalize=value=>LANGUAGES.includes(value)?value:'en';
  const tokens=value=>[...value.matchAll(/\{([A-Za-z][A-Za-z0-9_]*)\}/g)].map(row=>row[1]).sort().join(',');
  // A translation may choose a word by a number's plural category, as
  // Polish needs three forms where English has two: "{count} {count|one:
  // szczyt|few:szczyty|many:szczytów|other:szczytu}". Each form names a
  // CLDR category (Intl.PluralRules); `other` is the fallback. The
  // selector names a value its key has; it is never a token itself.
  const PLURAL=/\{([A-Za-z][A-Za-z0-9_]*)\|([^{}]*)\}/g;
  const CATEGORIES=new Set(['zero','one','two','few','many','other']);
  const LOCALE=Symbol('locale');
  const selectors=value=>[...value.matchAll(PLURAL)];
  const chooses=(key,text)=>selectors(text).every(([,name,forms])=>tokens(key).split(',').includes(name)
    && forms.split('|').every(form=>CATEGORIES.has(form.slice(0,form.indexOf(':')))));
  function catalog(value,language) {
    if(!value || value.locale!==language || !value.messages || typeof value.messages!=='object' || Array.isArray(value.messages)) throw Error('Unsupported interface language catalog');
    const messages=Object.create(null),entries=Object.entries(value.messages);
    if(entries.length>45000) throw Error('Interface language catalog is too large');
    for(const [key,text] of entries) {
      if(typeof text!=='string' || !key || key.length>2000 || text.length>4000 || /[<>\x00-\x08\x0b\x0c\x0e-\x1f]/.test(text) || tokens(key)!==tokens(text) || !chooses(key,text)) throw Error('Invalid interface message');
      messages[key]=text;
    }
    Object.defineProperty(messages,LOCALE,{value:language});
    return Object.freeze(messages);
  }
  // A value as the number it says: 3, "1 234" or "1.234" (grouped), "2,5".
  function counted(value) {
    if(typeof value==='number') return value;
    const text=String(value).replace(/[\s\u00a0\u2009\u202f]/g,'');
    const whole=/^[+-]?\d{1,3}([.,'’]\d{3})+$/.test(text)?text.replace(/[.,'’]/g,''):text.replace(',','.');
    return Number(whole);
  }
  function plural(text,values,language) {
    if(!text.includes('|')) return text;
    return text.replace(PLURAL,(match,name,forms)=>{
      if(!Object.hasOwn(values,name)) return match;
      const table=Object.fromEntries(forms.split('|').map(form=>[form.slice(0,form.indexOf(':')),form.slice(form.indexOf(':')+1)]));
      const number=counted(values[name]);
      let category='other';
      try{if(Number.isFinite(number)) category=new Intl.PluralRules(language||'en').select(number);}catch(_){}
      return table[category] ?? table.other ?? '';
    });
  }
  // A key may end in its context, "Plates|tectonic": one English word that
  // means two things has a message for each meaning, and the English shown
  // is the word without its context (docs/localisation-glossary.md).
  const CONTEXT=/\|[a-z][a-z0-9-]*$/;
  // The attributes a runtime switch says again from what t() said for them.
  const SAID_ATTRIBUTES=Object.freeze(['aria-label','aria-description','title','placeholder','alt','data-tip','data-tip-name']);
  const SAID_SELECTOR=SAID_ATTRIBUTES.map(name=>'['+name+']').join(', ');
  const SAID_LIMIT=20000;
  const english=key=>String(key).replace(CONTEXT,'');
  // A message holds no markup, so English with a sign in it ("Very low
  // (<5%)") is filed under {lt} and {gt}, which its message says back as
  // the signs. Like any value, a filled sign is text, never markup.
  const SIGNS=Object.freeze({lt:'<',gt:'>'});
  const filed=key=>String(key).replace(/</g,'{lt}').replace(/>/g,'{gt}');
  function message(messages,key,values={}) {
    const id=filed(key),found=Object.hasOwn(messages,id);
    const text=plural(found?messages[id]:english(key),values,messages[LOCALE]);
    const given=found && id!==String(key)?{...values,...SIGNS}:values;
    return text.replace(/\{([A-Za-z][A-Za-z0-9_]*)\}/g,(match,name)=>Object.hasOwn(given,name)?String(given[name]):match);
  }
  function install(win) {
    if(win.__atlasInterfaceLanguage) return win.__atlasInterfaceLanguage;
    const doc=win.document,settings=win.AtlasAppSettings,KEY=settings.STORAGE_KEY;
    const cache=new Map(),records=new WeakMap(),history=new Map();
    let language='en',desired='en',messages=Object.freeze(Object.create(null)),generation=0;
    const read=()=>{try{return normalize(settings.read(win.localStorage).appearance.language);}catch(_){return 'en';}};
    const translated=key=>message(messages,key);
    // What t() said, by the words it said, so an attribute a card was built
    // with (a minimap's aria-label, a field's placeholder, a tip) is said
    // again when the language changes, without each card drawing itself
    // again. Only the newest SAID_LIMIT sayings are kept.
    let said=new Map();
    function saying(key,values) {
      const result=message(messages,key,values);
      // Words that are no message, said back as they were shown (a tip
      // ui-hints says when it opens: "Hide Atlas plates"), never replace
      // the message that made them, or a switch could not say them again.
      const known=said.get(result);
      if(known && known[0]!==key && String(key)===result && !Object.hasOwn(messages,filed(key))) return result;
      if(said.size>=SAID_LIMIT) said.delete(said.keys().next().value);
      said.set(result,[key,values]);
      return result;
    }
    // Repeat a previously rendered message in the new language. A live-text
    // marker belongs only on generated leaf text, never on a field or draft.
    // A value that was itself a saying ("Hide {panel}" filled with what
    // t('Atlas plates') said) is said again too, so a label built before
    // the catalogue loaded does not keep its English inside a translation.
    function again(previous,[key,values]) {
      const filled={};
      for(const [name,value] of Object.entries(values||{})) {
        const inner=typeof value==='string'?previous.get(value):null;
        filled[name]=inner && inner[0]!==key?message(messages,inner[0],inner[1]):value;
      }
      return saying(key,filled);
    }
    function resay(previous) {
      if(!previous.size) return;
      for(const element of doc.querySelectorAll('[data-i18n-live]')) {
        if(element.children.length || element.closest('[data-i18n-ignore], [contenteditable]:not([contenteditable="false"]), pre, code')) continue;
        const spoken=previous.get(element.textContent);
        if(spoken) {
          element.textContent=again(previous,spoken);
          element.lang=language;
        }
      }
      for(const element of doc.querySelectorAll(SAID_SELECTOR)) {
        if(element.closest('[data-i18n-ignore], [contenteditable]:not([contenteditable="false"]), pre, code')) continue;
        const marked=(element.getAttribute('data-i18n-attrs')||'').split(' ');
        for(const name of SAID_ATTRIBUTES) {
          if(marked.includes(name) || !element.hasAttribute(name)) continue;
          const spoken=previous.get(element.getAttribute(name));
          if(spoken) element.setAttribute(name,again(previous,spoken));
        }
      }
    }
    function text(element) {
      // Hints and icons appended by other UI helpers keep their own nodes.
      const nodes=[...element.childNodes].filter(node=>node.nodeType===3);
      if(!nodes.length) return;
      const current=nodes.map(node=>node.nodeValue).join(''),trimmed=current.trim();
      let record=records.get(element);if(!record) {record={attrs:new Map()};records.set(element,record);}
      const original=element.getAttribute('data-i18n') || trimmed;
      let key=record.text?.key || original;
      if(record.text && current!==record.text.applied && trimmed!==english(key)) {
        if(Object.hasOwn(messages,trimmed)) key=trimmed;
        else if([...history.values()].some(values=>values[original]===trimmed)) key=original;
        else return; // Never replace a new author/data value.
      }
      const result=translated(key);
      // The words stay where they stood -- the first text node that has any --
      // so a label's words keep their side of its checkbox or icon, and the
      // whitespace between its children stays.
      const target=nodes.find(node=>node.nodeValue.trim())||nodes[0],value=target.nodeValue;
      const next=value.slice(0,value.length-value.trimStart().length)+result+value.slice(value.trimEnd().length);
      if(value!==next) target.nodeValue=next;
      nodes.forEach(node=>{if(node!==target && node.nodeValue.trim()) node.nodeValue='';});
      record.text={key,applied:nodes.map(node=>node.nodeValue).join('')};element.lang=Object.hasOwn(messages,key)?language:'en';
    }
    // An attribute is read from its own words, or from the key its
    // data-i18n-<name> names, so a word with a context ("Plates|tectonic")
    // can be a title too. The named key holds only while the attribute
    // still says that key's English: words a script has since written win.
    function attributes(element) {
      let record=records.get(element);if(!record) {record={attrs:new Map()};records.set(element,record);}
      for(const name of (element.getAttribute('data-i18n-attrs')||'').split(' ')) {
        if(!['aria-label','title','placeholder','alt','data-tip'].includes(name) || !element.hasAttribute(name)) continue;
        const current=element.getAttribute(name),saved=record.attrs.get(name);
        const declared=element.getAttribute('data-i18n-'+name);
        const legacy=saved && [...history.values()].some(values=>values[saved.key]===current);
        // An attribute drawn while another language was showing says the
        // named key's words in that language; it is still that key.
        const fresh=declared && (current===english(declared) || current===translated(declared))?declared:current;
        const key=saved && (current===saved.applied || legacy)?saved.key:fresh;
        const result=translated(key);if(current!==result) element.setAttribute(name,result);
        record.attrs.set(name,{key,applied:result});
        if(Object.hasOwn(messages,key)) element.lang=language;
      }
    }
    // data-i18n-html="Click a place for its {c1}, its {c2}…": an element's
    // own words between its child elements are one message, {cN} standing
    // for its Nth child element. The children stay the page's own nodes
    // (each says its own data-i18n) and a translation only ever becomes
    // text nodes, so no message can add markup. English, a missing message,
    // or words the page has since changed leave the element as it is.
    const own=element=>{
      let count=0;
      return [...element.childNodes].map(node=>node.nodeType===1?'{c'+(++count)+'}':node.nodeType===3?node.nodeValue:'').join('').split(/\s+/).filter(Boolean).join(' ');
    };
    function rich(element) {
      let record=records.get(element);if(!record) {record={attrs:new Map()};records.set(element,record);}
      const key=element.getAttribute('data-i18n-html'),nodes=[...element.childNodes];
      const same=list=>list && list.length===nodes.length && list.every((node,index)=>node===nodes[index]);
      if(!record.rich || !(same(record.rich.nodes) || same(record.rich.built))) {
        if(own(element)!==key) {record.rich=null;return;}
        record.rich={nodes,children:[...element.children],built:null};
      }
      const saved=record.rich,result=Object.hasOwn(messages,key)?messages[key]:null;
      const parts=result===null?null:result.split(/\{c(\d+)\}/);
      const slots=parts?parts.filter((_part,index)=>index%2).map(Number):[];
      if(!parts || slots.length!==saved.children.length || new Set(slots).size!==slots.length || slots.some(slot=>!saved.children[slot-1])) {
        if(!same(saved.nodes)) element.replaceChildren(...saved.nodes);
        saved.built=null;element.removeAttribute('lang');return;
      }
      if(saved.built && same(saved.built) && saved.language===language) return;
      saved.built=parts.map((part,index)=>index%2?saved.children[Number(part)-1]:doc.createTextNode(part)).filter(node=>node.nodeType===1 || node.nodeValue);
      saved.language=language;element.replaceChildren(...saved.built);element.lang=language;
    }
    function apply(element) {
      if(element.nodeType!==1 || element.closest('[data-i18n-ignore], [contenteditable]:not([contenteditable="false"]), pre, code')) return;
      if(element.hasAttribute('data-i18n-html')) rich(element);
      else if(element.hasAttribute('data-i18n')) text(element);
      if(element.hasAttribute('data-i18n-attrs')) attributes(element);
    }
    function scan(node) {
      if(node.nodeType===1) apply(node);
      node.querySelectorAll?.('[data-i18n], [data-i18n-attrs], [data-i18n-html]').forEach(apply);
    }
    function load(chosen) {
      if(!cache.has(chosen)) cache.set(chosen,(async()=>{
        const response=await win.fetch('/locales/'+chosen+'.json');
        if(!response.ok) throw Error('Interface language could not load');
        const source=await response.text();if(source.length>4*1024*1024) throw Error('Interface catalog is too large');
        return catalog(JSON.parse(source),chosen);
      })());
      return cache.get(chosen);
    }
    // Another language's messages, for text set in a language of its own
    // (a book's Contents and chapter labels): English when it cannot load.
    async function translator(value) {
      const chosen=normalize(value);
      let loaded=Object.freeze(Object.create(null));
      if(chosen!=='en') {try{loaded=await load(chosen);}catch(_){cache.delete(chosen);}}
      return (key,values)=>message(loaded,key,values);
    }
    async function set(value) {
      const chosen=normalize(value),ticket=++generation;
      desired=chosen;
      let loaded=Object.freeze(Object.create(null)),failed=false;
      if(chosen!=='en') {
        try{loaded=await load(chosen);}catch(_){cache.delete(chosen);failed=true;}
      }
      if(ticket!==generation) return;
      if(!failed && chosen!=='en') history.set(chosen,loaded);
      const previous=chosen===language?null:said;
      observer.disconnect?.();
      language=chosen;messages=loaded;doc.documentElement.lang=language;
      if(previous) {said=new Map();resay(previous);}
      // Untranslated UI/legal prose keeps English pronunciation; marked
      // messages override this. Authored content is never traversed for text.
      doc.body.setAttribute('lang','en');scan(doc);
      loadFailed=failed;describe();
      if(language!=='en') observer.observe(doc.body, watch);
      win.dispatchEvent(new win.CustomEvent('atlas:interface-language-changed',{detail:{language,failed}}));
    }
    // The note sits in the Settings markup, which mounts on first open; a
    // newly mounted note is registered first so later scans keep this text.
    let loadFailed=false;
    function describe() {
      const note=doc.getElementById('interface-language-status');
      if(note) apply(note);
      if(note) note.textContent=loadFailed?'Language could not load. English remains available.':translated('Some specialist explanations remain in English. Your authored text stays unchanged.');
    }
    // Only a newly inserted subtree needs its descendants translated. A
    // changed title or a chart replacing its SVG does not change its siblings.
    const inserted=new Set(), changed=new Set();
    const watch={subtree:true,childList:true,characterData:true,attributes:true,
      attributeFilter:['aria-label','title','placeholder','alt']};
    let scheduled=false;
    const observer=new win.MutationObserver(changes=>{
      for(const change of changes) {
        if(change.type==='childList') {
          for(const node of change.addedNodes) if(node.nodeType===1) inserted.add(node);
        }
        changed.add(change.target.nodeType===3?change.target.parentElement:change.target);
      }
      if(scheduled) return;
      scheduled=true;
      win.queueMicrotask(()=>{
        scheduled=false;
        if(language!=='en') {
          for(const node of changed) if(node?.isConnected && !inserted.has(node)) apply(node);
          for(const node of inserted) if(node.isConnected) scan(node);
        }
        changed.clear();
        inserted.clear();
      });
    });
    win.addEventListener('atlas:preferences-changed',event=>{const chosen=normalize(event.detail?.preferences?.appearance?.language);if(chosen!==desired) void set(chosen);});
    win.addEventListener('storage',event=>{if(event.key===KEY || event.key===null) void set(read());});
    win.addEventListener('atlas:settings-mounted',describe);
    // A route's error that the server raised with a message (world/ui_text.py
    // error_body) carries it beside its English as i18n.error. Every reader
    // of a JSON answer gets that error in the reader's language without each
    // caller saying it; an English answer is left exactly as it was sent.
    const responseJson=win.Response?.prototype?.json;
    if(responseJson && !responseJson.atlasSaysErrors) {
      const json=async function() {
        const value=await responseJson.call(this);
        const said=value && typeof value==='object' && typeof value.error==='string' ? value.i18n?.error : null;
        if(language!=='en' && said && typeof said==='object') value.error=say(said,value.error);
        return value;
      };
      json.atlasSaysErrors=true;win.Response.prototype.json=json;
    }
    const api=Object.freeze({set,t:saying,language:()=>language,translator});
    win.__atlasInterfaceLanguage=api;void set(read());return api;
  }
  // Text a script renders (a status line, an option, a count): the active
  // catalog's message once the page installed one, English otherwise. Keys
  // are literal t('…') calls, which tools/update_interface_languages.py checks.
  const EMPTY=Object.freeze(Object.create(null));
  const t=(key,values={})=>{const live=globalThis.__atlasInterfaceLanguage;return live?live.t(key,values):message(EMPTY,key,values);};
  // The locale a date or time is written in: the interface language, in the
  // device's own regional form when the device speaks it (en-GB on a British
  // Mac), so a German interface on an English Mac writes "27. Nov. 2026"
  // (web/formatting.js dateLocale says the same for the main window).
  const locale=()=>{
    const chosen=globalThis.__atlasInterfaceLanguage?.language?.()||'en';
    const device=String(globalThis.navigator?.language||'');
    return device.toLowerCase().split('-')[0]===chosen?(device||undefined):chosen;
  };
  // Text the server wrote, from the message it sent beside its English
  // (world/ui_text.py): {key, values}, whose values may be messages too, or
  // pieces said in turn, {join, separator}. Without one, that English.
  // A number the server wrote is said in the reader's figures: a figure,
  // {number, digits, grouping, text}, keeps its English text in English
  // and is written by web/formatting.js otherwise ("2 000", "13,3"); a
  // plain number gets the reader's decimal mark.
  function figure(value) {
    const formatting=globalThis.AtlasFormatting,english=globalThis.__atlasInterfaceLanguage?.language?.()==='en' || !globalThis.__atlasInterfaceLanguage;
    if(typeof value==='number') {
      const shown=String(value);
      return english || !formatting || /e/i.test(shown)?shown:shown.replace('.',formatting.decimalMark(formatting.numberLocale(undefined)));
    }
    if(english || !formatting || !Number.isFinite(value.number)) return value.text;
    const digits=Math.max(0,Math.min(20,Number(value.digits)||0));
    return formatting.number(value.number,{minimumFractionDigits:digits,maximumFractionDigits:digits,useGrouping:Boolean(value.grouping)});
  }
  function say(value,english='') {
    if(typeof value==='number') return figure(value);
    if(value && typeof value==='object' && typeof value.number==='number' && typeof value.text==='string') return figure(value);
    if(value && typeof value==='object') {
      if(Array.isArray(value.join)) return value.join.map(part=>say(part)).join(typeof value.separator==='string'?value.separator:' ');
      if(typeof value.key==='string') {
        const values={},given=value.values && typeof value.values==='object'?value.values:{};
        for(const [name,item] of Object.entries(given)) values[name]=say(item);
        return t(value.key,values);
      }
    }
    return value==null?String(english??''):String(value);
  }
  // A whole answer whose records carry sidecars (world/ui_text.py sidecars):
  // a copy with each field said, i18n left out; in English, the answer itself.
  function sayAll(value) {
    if(globalThis.__atlasInterfaceLanguage?.language?.()==='en' || !value || typeof value!=='object') return value;
    if(Array.isArray(value)) return value.map(sayAll);
    const said=value.i18n && typeof value.i18n==='object'?value.i18n:{},out={};
    for(const [name,item] of Object.entries(value)) {
      if(name==='i18n') continue;
      const message=said[name];
      out[name]=Array.isArray(message) && Array.isArray(item)?item.map((part,index)=>message[index]?say(message[index],part):sayAll(part))
        :message && typeof item==='string'?say(message,item):sayAll(item);
    }
    return out;
  }
  function blazon(arms, fallback = arms.blazon) {
    return arms.blazons?.[globalThis.__atlasInterfaceLanguage?.language?.()] || fallback;
  }
  return Object.freeze({LANGUAGES,normalize,catalog,message,english,install,t,say,sayAll,blazon,locale});
}));
