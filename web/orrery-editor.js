/* Live draft for Sky & planet. Only the visual system is a sky save.
   Home fields leave this editor through Climate Lab's rebuild confirmation. */
(function attachOrreryEditor(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasOrreryEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function orreryEditor() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values) ?? key;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
  const same = (a,b) => JSON.stringify(a) === JSON.stringify(b);
  const classes = [['O',30000,35000],['B',10000,15000],['A',7500,8500],['F',6000,6500],
    ['G',5200,5772],['K',3700,4500],['M',0,3200]];
  const spectral = k => classes.find(([,min]) => k >= min)?.[0];
  const periodLabel = days => t('Orbital period · {days} {days|one:local day|other:local days}', {days:Number(days.toPrecision(5))});

  // Same day zero (northern spring equinox) as sky_observatory.solar_longitude.
  function ellipse(distance, e, year, periapsis) {
    const p = periapsis * Math.PI/180;
    const b = Math.sqrt(1-e*e);
    const start = Math.atan2(-b*Math.sin(p), e+Math.cos(p));
    const mean = start-e*Math.sin(start);
    return Array.from({length:361}, (_,i) => {
      const m = mean + 2*Math.PI*i/360;
      let a = m;
      for (let j=0; j<20; j++) a -= (a-e*Math.sin(a)-m)/(1-e*Math.cos(a));
      const x = distance*(e-Math.cos(a)), y = -distance*b*Math.sin(a);
      return [year*i/360, x*Math.cos(p)-y*Math.sin(p), x*Math.sin(p)+y*Math.cos(p)];
    });
  }

  // Preview mirrors world/planetary_system.py. The server supplies conversion
  // constants and the effective (profile-adjusted) home orbit.
  function preview(body, draft, selected) {
    const cfg = body.editor;
    const {primary,companion} = draft.system;
    const close = companion?.mode === 'circumbinary';
    const total = primary.mass_solar + (close ? companion.mass_solar : 0);
    const period = (au,mass) => cfg.year_days * 24/body.day_hours * Math.sqrt(au**3/mass);
    const stars = [{...primary, name:'first'}];
    if (companion) {
      const sep = companion.separation_au;
      const days = period(sep, primary.mass_solar + companion.mass_solar);
      const second = {...companion, name:'second', period_local_days:days};
      if (close) {
        Object.assign(stars[0], {phase_deg:180, period_local_days:days, orbit_au:sep*companion.mass_solar/total});
        second.orbit_au = sep*primary.mass_solar/total;
      } else second.distance_au = sep;
      stars.push(second);
    }
    const light = primary.luminosity_solar + (close ? companion.luminosity_solar : 0);
    const background = companion && !close ? companion.luminosity_solar/companion.separation_au**2 : 0;
    const edge = flux => flux > background ? Math.sqrt(light/(flux-background)) : null;
    const planets = draft.planets.map(row => ({...row,
      period_local_days:period(row.distance_au, total+row.mass_earth/cfg.solar_mass_earth),
      satellites:row.satellites.map(moon => ({...moon,
        period_local_days:period(moon.distance_km/cfg.au_km,
          (row.mass_earth+moon.mass_lunar*cfg.lunar_mass_earth)/cfg.solar_mass_earth)}))}));
    const value = (key,original) => cfg.home[key] === draft.home[key] ? original : draft.home[key];
    const year = value('year_length_days',body.year_local_days);
    const distance = value('orbital_distance_au',body.home.distance_au);
    const e = value('orbital_eccentricity',body.home.eccentricity);
    // The home moons use the same Earth-Moon calibration as world/tides.py.
    const extras = draft.home.moons.map(moon => ({...moon,
      period_local_days:27.3217*(moon.distance_km/384400)**1.5 * 24/body.day_hours *
        Math.sqrt((1+cfg.lunar_mass_earth)/(cfg.home_mass_earth+moon.mass_lunar*cfg.lunar_mass_earth))}));
    const home = {distance_au:distance,eccentricity:e,tilt_deg:draft.home.axial_tilt_deg,
      path:ellipse(distance,e,year,cfg.periapsis_deg), satellites:[...extras]};
    if (draft.home.moon_mass_lunar > 0) home.satellites.push({
      distance_km:draft.home.moon_distance_km, radius_km:cfg.moon_radius_km, phase_deg:cfg.moon_phase_deg,
      inclination_deg:draft.home.moon_inclination_deg,
      period_local_days:draft.home.moon_orbital_period_days});
    const belt = body.belt && {...body.belt,periods_local_days:[period(body.belt.inner_au,total),period(body.belt.outer_au,total)]};
    return {year_local_days:year, home, stars, planets, belt, selected,
      habitable_zone:{inner_au:edge(1.1),outer_au:edge(.36)}};
  }

  function open(host, body, context) {
    const cfg = body.editor;
    let saved = {system:cfg.system, planets:cfg.planets};
    let draft = structuredClone({...saved,home:cfg.home});
    let selected = 'primary', busy = false, closed = false, editing = null;
    let generated = cfg.generated;
    const stack = [];
    const visual = () => ({system:draft.system,planets:draft.planets});
    const changed = () => !same(saved,visual());
    const homeChanges = () => Object.fromEntries(Object.entries(draft.home).filter(([k,v])=>!same(cfg.home[k],v)));
    const climate = () => Object.keys(homeChanges()).length > 0;
    const $ = selector => host.querySelector(selector);
    const action = name => $('[data-system-action="'+name+'"]');
    const field = name => $('[data-system-field="'+name+'"]');
    const row = () => selected === 'home' ? draft.home : draft.system[selected] || draft.planets[Number(selected)];
    const button = (key,label,title,style='secondary') =>
      `<button type="button" class="btn btn-${style} btn-sm" data-system-action="${key}" data-label="${esc(label)}" data-help="${esc(title)}" title="${esc(t(title))}">${esc(t(label))}</button>`;
    function input(key,label,limits,source=row(),moon='') {
      const type = limits ? `type="number" step="any" min="${limits[0]}" max="${limits[1]}"` :
        key==='colour' ? 'type="color"' : 'type="text" maxlength="80" pattern=".*\\S.*"';
      return `<label title="${esc(t(label))}">${esc(t(label))}<input data-system-field="${key}" data-moon="${moon}"
        ${type} value="${esc(source[key])}" required></label>`;
    }
    const option = (id,label,current) => `<option value="${esc(id)}" ${id===current?'selected':''}>${esc(label)}</option>`;
    const select = (key,label,options,current) => `<label title="${esc(t(label))}">${esc(t(label))}
      <select data-system-field="${key}">${options.map(([id,text])=>option(id,text,current)).join('')}</select></label>`;
    const labels = {orbital_distance_au:'Orbit radius (AU)', orbital_eccentricity:'Eccentricity',
      year_length_days:'Year length (days)', axial_tilt_deg:'Axial tilt (°)', moon_mass_lunar:'Moon mass (lunar)',
      moon_distance_km:'Moon distance (km)', moon_orbital_period_days:'Moon period (days)',moon_inclination_deg:'Moon inclination (°)'};
    const moons = () => selected==='home' ? draft.home.moons : row().satellites;
    const radius = () => selected==='home' ? cfg.home_radius_km : row().radius_earth*cfg.radius_km;
    function moonFields() {
      return `${moons().map((moon,i)=>`<section class="system-moon"><div class="sky-fields">
          ${input('name','Moon name',null,moon,i)}${input('distance_km','Moon distance (km)',[100,1e8],moon,i)}
          ${input('radius_km','Radius (km)',[1,100000],moon,i)}${input('mass_lunar','Moon mass (lunar)',[1e-8,1000],moon,i)}
          ${input('phase_deg','Phase (°)',[0,360],moon,i)}${input('inclination_deg','Inclination (°)',[0,180],moon,i)}</div>
          <p class="system-period" data-moon-period="${i}"></p>
          ${button('remove-'+i,'Remove moon','Remove this moon from its planet.')}</section>`).join('')}
        <div class="system-actions">${moons().length<8 ? button('moon','Add moon','Put a moon in orbit around this planet.') : ''}
        ${selected==='home' ? '' : button('remove-planet','Remove planet','Remove this planet and its moons.')}</div>`;
    }
    function fields() {
      const item = row();
      if (selected === 'home') {
        if (cfg.exomoon) return `<p>${esc(t('This orbit belongs to the host world.'))}</p>`;
        return `<p class="side-note" data-keep-note>${esc(t('These settings affect climate and tides. Applying them rebuilds the world. Set moon mass to zero for no moon.'))}</p>
          <div class="sky-fields">${Object.entries(labels).map(([k,label])=>input(k,label,cfg.limits[k])).join('')}</div>
          <strong>${esc(t('Additional moons'))}</strong>${moonFields()}`;
      }
      const name = input('name','Name');
      if (draft.system[selected]) {
        const extra = selected==='companion' ? select('mode','Binary orbit',[
          ['circumbinary',t('Close pair')],['companion',t('Distant companion')]],item.mode) +
          input('separation_au','Separation (AU)',[.005,100000]) +
          (item.mode==='companion'?input('longitude_deg','Longitude (°)',[0,360]):'') : '';
        return `<div class="sky-fields">${name}
          ${select('class','Spectral class',classes.map(([c])=>[c,c]),spectral(item.temperature_k))}
          ${input('temperature_k','Temperature (K)',[1,1000000])}
          ${input('luminosity_solar','Luminosity (solar)',[selected==='primary' ? .0001 : 0,10000])}
          ${input('mass_solar','Mass (solar)',[.01,100])}${input('age_gyr','Age (billion years)',[0,100])}${extra}</div>
          ${selected==='companion'?button('remove-companion','Remove companion','Return to a single star.'):''}`;
      }
      return `<div class="sky-fields">${name}
        ${select('type','Planet type',[['rocky',t('Rocky')],['gas',t('Gas giant')],['ice',t('Ice giant')]],item.type)}
        ${input('distance_au','Orbit radius (AU)',[.01,1000])}${input('phase_deg','Phase (°)',[0,360])}
        ${input('mass_earth','Mass (Earths)',[.00001,30000])}${input('radius_earth','Radius (Earths)',[.01,100])}
        ${input('colour','Colour')}${input('albedo','Albedo',[.001,1])}
        <label class="system-rings" title="${esc(t('Rings'))}"><input type="checkbox" data-system-field="rings" ${item.rings?'checked':''}>${esc(t('Rings'))}</label></div>
        ${moonFields()}`;
    }
    host.hidden = false;
    host.innerHTML = `<div class="system-stage"><div data-system-view></div><p class="system-period" data-system-period></p></div>
      <div class="system-controls"><label class="system-picker"><span>${esc(t('Star system'))}</span>
      <select data-system-pick title="${esc(t('Star system'))}"></select></label>
      <div class="system-actions">${button('planet','Add planet','Add a planet to this system.')}
      ${button('companion','Add companion','Add a second star.')}</div>
      <div data-system-fields></div><p class="system-period" data-system-help></p></div>
      <div class="system-actions system-foot">${button('back','Back','Return to Sky & planet.','ghost')}
      <span role="status" data-system-status></span>${button('undo','Undo','Undo the last system edit.')}
      ${button('save','Save system','Save the stars and planets without rebuilding.','primary')}
      ${button('review','Review rebuild','Review climate changes before rebuilding.','primary')}</div>`;
    const picker = $('[data-system-pick]');
    const status = $('[data-system-status]');
    const panel = $('[data-system-fields]');
    const view = globalThis.AtlasSkyOrrery.render($('[data-system-view]'),body,{editing:true});
    function names() {
      const list = [['primary',t('The sun')+' · '+draft.system.primary.name],['home',t('This world')]];
      if (draft.system.companion) list.push(['companion',t('Companion star')+' · '+draft.system.companion.name]);
      draft.planets.forEach((p,i)=>list.push([String(i),p.name]));
      picker.innerHTML = list.map(([id,label])=>option(id,label,selected)).join('');
    }
    function draw(focus=false) {
      editing=null;
      names();
      panel.innerHTML=fields();
      action('companion').hidden=!!draft.system.companion;
      action('planet').hidden=draft.planets.length>=16;
      $('[data-system-help]').textContent=selected==='home' ? '' : t('Stars and other planets change the sky only. Body sizes and moon orbits are enlarged.');
      if (focus) {
        $('.system-controls').scrollTop=0;
        (field('name')||field('orbital_distance_au')||picker).focus({preventScroll:true});
      }
      update();
    }
    function issue() {
      if(draft.home.moons.some(m=>m.distance_km<=cfg.home_radius_km+m.radius_km && !cfg.home.moons.some(old=>same(m,old))))
        return t('Move the moon outside its planet.');
      for (const planet of draft.planets) {
        if (planet.satellites.some(m=>m.distance_km<=planet.radius_earth*cfg.radius_km+m.radius_km))
          return t('Move the moon outside its planet.');
      }
      return '';
    }
    function update() {
      const invalid = panel.querySelector(':invalid');
      const problem = issue();
      const home = climate(), dirty = changed();
      const canSave = !invalid && !problem;
      picker.disabled = invalid || !!problem || busy;
      action('save').hidden = home && !dirty;
      action('review').hidden = !home || dirty;
      action('save').disabled = busy || !canSave || !(dirty || generated);
      action('review').disabled = busy || !canSave;
      action('undo').disabled = busy || !stack.length;
      action('planet').disabled = action('companion').disabled = picker.disabled;
      if(action('moon')) action('moon').disabled=picker.disabled;
      status.textContent = problem || (home && dirty ? t('Save the sky first, then review the rebuild.') :
        home ? t('Climate changes need a rebuild.') : dirty ? t('Unsaved form edits') :
        generated ? t('Generated from the seed. Save to keep this system.') : '');
      if (invalid) {
        status.textContent = t('Enter a value')+' · '+invalid.closest('label').textContent.trim()
          +(invalid.type==='number'?' ('+invalid.min+'–'+invalid.max+')':'');
        return;
      }
      const next = preview(body,draft,selected);
      view.update(next);
      const days = selected==='home' ? next.year_local_days :
        next.planets[selected]?.period_local_days || next.stars[1]?.period_local_days;
      $('[data-system-period]').textContent = days ? periodLabel(days) : '';
      const satellites = selected==='home' ? next.home.satellites.slice(0,draft.home.moons.length)
        : next.planets[selected]?.satellites;
      satellites?.forEach((m,i)=>{
        const output=$('[data-moon-period="'+i+'"]');
        if(output) output.textContent=periodLabel(m.period_local_days);
      });
    }
    function remember() {
      stack.push({draft:structuredClone(draft),selected});
      if(stack.length>100) stack.shift();
    }
    picker.onchange=()=>{selected=picker.value;draw();};
    panel.onfocusout=()=>{editing=null;};
    panel.oninput=event=>{
      const el=event.target, key=el.dataset.systemField;
      if (!key || busy) return;
      if(editing!==el) { remember(); editing=el; }
      if(!el.validity.valid) { update(); return; }
      const moon=el.dataset.moon;
      const target=moon ? moons()[Number(moon)] : row();
      if(key==='class') {
        target.temperature_k=classes.find(([c])=>c===el.value)[2];
        field('temperature_k').value=target.temperature_k;
      } else {
        target[key]=el.type==='checkbox'?el.checked:el.type==='number'?el.valueAsNumber:el.value;
        if(key==='temperature_k') field('class').value=spectral(target.temperature_k);
        if(key==='name') names();
        if(key==='mode') { draw(); field(key).focus(); return; }
      }
      update();
    };
    function edit(key) {
      remember();
      if(key==='planet') {
        const number=draft.planets.length+1;
        draft.planets.push({name:t('Planet')+' '+number, type:'rocky',mass_earth:1,radius_earth:1,
          distance_au:Math.min(1000,Number((body.home.distance_au*(1.5+.55*number)).toPrecision(4))),
          phase_deg:(137*number)%360,albedo:.3,colour:'#bc9167',rings:false,satellites:[]});
        selected=String(number-1);
      } else if(key==='companion') {
        draft.system.companion={name:(draft.system.primary.name.slice(0,78)+' B'),temperature_k:4200,
          mass_solar:.65,luminosity_solar:.18,age_gyr:draft.system.primary.age_gyr,
          mode:'circumbinary',separation_au:.15,longitude_deg:120};
        selected='companion';
      } else if(key==='remove-companion') {
        delete draft.system.companion;
        selected='primary';
      } else if(key==='remove-planet') {
        draft.planets.splice(Number(selected),1);
        selected='primary';
      } else if(key==='moon') {
        const i=moons().length+1;
        moons().push({name:t('Moon')+' '+i,distance_km:Math.round(Math.max(200000,radius()*2.5)*i),
          mass_lunar:.1,radius_km:800,phase_deg:137*i%360,inclination_deg:5,node_deg:0,albedo:.12});
      } else moons().splice(Number(key.slice(7)),1);
      draw(true);
      if(key==='moon') panel.querySelector('.system-moon:last-of-type input')?.focus();
    }
    async function run(key) {
      if (busy || closed) return;
      if (key==='back') {
        if((changed() || climate() || panel.querySelector(':invalid')) &&
          !await context.confirm({title:t('Discard changes?'),description:t('Unsaved form edits'),confirmLabel:t('Discard')})) return;
        if(!closed) context.back();
      } else if(key==='undo') {
        const previous=stack.pop();
        if(previous) { draft=previous.draft;selected=previous.selected;draw(); }
      } else if(key==='save' || key==='review') {
        busy=true; $('.system-controls').inert=true; update();
        try {
          if(key==='review') await context.rebuild(homeChanges(), labels);
          else {
            const clean=await context.save(visual());
            if(closed) return;
            saved={system:clean.system,planets:clean.planets};
            Object.assign(draft,structuredClone(saved));
            generated=false;
            draw();
          }
        } finally {
          busy=false;
          if(!closed) {
            $('.system-controls').inert=false;
            update();
            if(key==='save' && !changed() && !climate()) status.textContent=t('Saved');
          }
        }
      } else edit(key);
    }
    host.onclick=event=>{
      const key=event.target.closest('[data-system-action]')?.dataset.systemAction;
      if(key) run(key).catch(error=>{status.textContent=error.message;});
    };
    draw();
    picker.focus();
    return {requestClose:()=>run('back'), translate(){
      host.setAttribute('aria-label',t('Edit star system'));
      $('.system-picker span').textContent=picker.title=t('Star system');
      for(const el of host.querySelectorAll('[data-system-action]')) {
        el.textContent=t(el.dataset.label);el.title=t(el.dataset.help);
      }
      if(!panel.querySelector(':invalid')) draw();
    }, close(){
      closed=true;view.stop();host.hidden=true;host.onclick=null;host.replaceChildren();
    }};
  }
  return {open,preview,ellipse};
}));
