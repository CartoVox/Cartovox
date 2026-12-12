/* The orrery in Sky & planet: the world's stars, its sibling planets and an
   asteroid belt seen from above, turned by a time scrubber, and each
   planet's path through this world's sky across the year, retrograde loops
   drawn bold (world/planetary_system.py orrery). The editor replaces the geometry during playback. */
(function attachAtlasSkyOrrery(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSkyOrrery = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function skyOrreryModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  // How many of the world's years the scrubber reaches.
  const YEARS = 12;
  // One of the world's years passes in this many seconds of play.
  const YEAR_SECONDS = 14;
  const STRIP = Object.freeze({width: 360, height: 150, left: 34, right: 8, top: 8, bottom: 22});

  /* Where a body stands on a local day, AU from the system's centre of
     mass, in the orbit's own plane. Exported for tests. */
  function bodyAt(body, day) {
    const period = Number(body.period_local_days) || Infinity;
    const angle = 2 * Math.PI * day / period + (Number(body.phase_deg) || 0) * Math.PI / 180;
    const radius = Number(body.distance_au ?? body.orbit_au) || 0;
    return [radius * Math.cos(angle), radius * Math.sin(angle)];
  }

  /* The home planet on a day, between the samples of its saved path. */
  function homeAt(home, year, day) {
    const path = home.path || [];
    if (!path.length) return [0, 0];
    const into = ((day % year) + year) % year;
    let i = 0;
    while (i < path.length - 1 && path[i + 1][0] <= into) i++;
    const [d0, x0, y0] = path[i];
    const [d1, x1, y1] = path[Math.min(i + 1, path.length - 1)];
    const k = d1 > d0 ? (into - d0) / (d1 - d0) : 0;
    return [x0 + (x1 - x0) * k, y0 + (y1 - y0) * k];
  }

  /* The paths through the sky: ecliptic longitude against the day, one
     line per planet, its retrograde loops bold. */
  function stripSvg(data) {
    const bodies = data.apparent?.bodies || [];
    if (!bodies.length) return '';
    const {width, height, left, right, top, bottom} = STRIP;
    const year = Number(data.year_local_days) || 1;
    const step = Number(data.apparent.step_days) || 1;
    const x = day => left + day / year * (width - left - right);
    const y = lon => top + (1 - lon / 360) * (height - top - bottom);
    const lines = bodies.map(body => {
      const values = body.longitude_deg || [];
      let path = '';
      values.forEach((lon, i) => {
        const jump = i && Math.abs(lon - values[i - 1]) > 180;
        path += `${i && !jump ? 'L' : 'M'}${x(i * step).toFixed(1)} ${y(lon).toFixed(1)}`;
      });
      const loops = (body.retrograde || []).map(([a, b]) => {
        let loop = '';
        for (let i = Math.ceil(a / step); i <= Math.floor(b / step) && i < values.length; i++) {
          const jump = loop && Math.abs(values[i] - values[i - 1]) > 180;
          loop += `${loop && !jump ? 'L' : 'M'}${x(i * step).toFixed(1)} ${y(values[i]).toFixed(1)}`;
        }
        return loop ? `<path class="sky-orrery-loop" d="${loop}" stroke="${escape(body.colour)}"></path>` : '';
      }).join('');
      return `<path class="sky-orrery-path" d="${path}" stroke="${escape(body.colour)}"></path>${loops}`;
    }).join('');
    const ticks = [0, 90, 180, 270, 360].map(lon => `<text class="sky-orrery-tick" x="${left - 4}" y="${(y(lon) + 3).toFixed(1)}" text-anchor="end">${lon}°</text>`).join('');
    return `<figure class="sky-orrery-strip">
      <figcaption>${escape(t('Paths through this sky'))}</figcaption>
      <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${escape(t('Each planet’s place along the ecliptic through the year; bold stretches are retrograde loops'))}">
        <rect class="sky-orrery-frame" x="${left}" y="${top}" width="${width - left - right}" height="${height - top - bottom}"></rect>
        ${ticks}${lines}
        <text class="sky-orrery-tick" x="${left}" y="${height - 6}">${escape(t('Day {day}', {day: 1}))}</text>
        <text class="sky-orrery-tick" x="${width - right}" y="${height - 6}" text-anchor="end">${escape(t('Day {day}', {day: Math.round(year)}))}</text>
      </svg>
      <p class="side-note">${escape(t('Bold stretches are retrograde loops: the planet seems to turn back as this world overtakes it, or it overtakes this world.'))}</p>
    </figure>`;
  }

  function starTint({temperature_k: k}) {
    return k < 3700 ? '#ff9677' : k < 5200 ? '#ffbc80' : k >= 10000 ? '#a6cfff'
      : k >= 7500 ? '#d9eaff' : k >= 6000 ? '#fff5da' : '#f3cf6b';
  }

  function render(holder, body, options = {}) {
    const win = options.window || globalThis;
    let data = sayAll(body);
    let year = Number(data.year_local_days) || 365;
    const dateText = options.dateText || (day => t('Day {day}', {day: Math.floor(day) + 1}));
    let planets = data.planets || [];
    const events = data.events || [];
    const legend = [
      `<li><i class="sky-orrery-key" style="--sky-orrery-key:#f3cf6b"></i>${escape(data.stars?.map(row => row.display_name).filter(Boolean).join(' · ') || t(data.star_system === 'circumbinary' ? 'The two suns' : 'The sun'))}</li>`,
      `<li><i class="sky-orrery-key" style="--sky-orrery-key:#6fa8dc"></i>${escape(t('This world'))}</li>`,
      ...planets.map(row => `<li><i class="sky-orrery-key" style="--sky-orrery-key:${escape(row.colour)}"></i>${escape(row.name)}</li>`),
      data.belt ? `<li><i class="sky-orrery-key" style="--sky-orrery-key:#9a8f7f"></i>${escape(t('Asteroid belt'))}</li>` : '',
    ].join('');
    const companion = data.stars?.find(row => row.distance_au);
    const paper = data.paper_sizes || [];
    const exportControls = options.download && paper.length ? `
      <div class="sky-fields">
        <label><span>${escape(t('Paper'))}</span><select data-orrery-paper>
          ${paper.map(row => `<option value="${escape(row.id)}" ${row.id === 'a3' ? 'selected' : ''}>${escape(row.label)}</option>`).join('')}
        </select></label>
        <label><span>${escape(t('Format'))}</span><select data-orrery-format>
          <option value="pdf">${escape(t('PDF'))}</option>
          <option value="svg">${escape(t('SVG'))}</option>
        </select></label>
        <button type="button" class="btn btn-secondary btn-sm" data-orrery-download>${escape(t('Export orrery'))}</button>
      </div>
      <p class="side-note" data-orrery-status role="status"></p>` : '';
    holder.innerHTML = `
      <canvas class="sky-orrery-canvas" width="360" height="360" role="img" aria-label="${escape(t('The system from above'))}"></canvas>
      <div class="sky-orrery-time">
        <button type="button" class="btn btn-ghost btn-sm" data-orrery-play title="${escape(t('Play or pause'))}" aria-pressed="false">${escape(t('Play'))}</button>
        <label><span data-orrery-date></span>
          <input type="range" data-orrery-day title="${escape(t('Day of the year'))}" min="0" max="${Math.round(year * YEARS)}" step="${Math.min(.25,year/1500)}" value="0"></label>
      </div>
      <p class="side-note sky-zone" data-zone></p>
      <div class="sky-orrery-details" ${options.editing ? 'hidden' : ''}>
      ${exportControls}
      <ul class="sky-orrery-legend">${legend}</ul>
      ${companion ? `<p class="side-note">${escape(t('The companion star lies {distance} AU away, off the edge of this view, toward the arrow.', {distance: Math.round(companion.distance_au)}))}</p>` : ''}
      ${planets.length ? '' : `<p class="side-note">${escape(t('Add sibling planets and an asteroid belt in the Sky setup to see them here.'))}</p>`}
      ${stripSvg(data)}
      <h3 class="sky-orrery-title">${escape(t('The year’s conjunctions'))}</h3>
      ${events.length ? `<ol class="sky-orrery-events">${events.map(row => `<li><span>${escape(dateText(row.day - 1))}</span>${escape(row.label)}</li>`).join('')}</ol>`
        : `<p class="side-note">${escape(t('No conjunctions this year.'))}</p>`}
      <p class="side-note">${escape(t('Distances drawn on a square-root scale.'))} ${escape(data.limits || '')}</p></div>`;
    const canvas = holder.querySelector('canvas');
    if (options.editing) canvas.width = canvas.height = 900;
    const slider = holder.querySelector('[data-orrery-day]');
    const play = holder.querySelector('[data-orrery-play]');
    const date = holder.querySelector('[data-orrery-date]');
    function zoneLabel() {
      const zone = data.habitable_zone;
      const label = holder.querySelector('[data-zone]');
      label.hidden = !zone;
      if (!zone) return;
      const fmt = n => Number(n.toPrecision(3));
      label.textContent = zone.outer_au ? t('Habitable zone · {inner}–{outer} AU',
        {inner:fmt(zone.inner_au), outer:fmt(zone.outer_au)}) : t('No bounded habitable zone');
      label.title = t('Approximate range for Earth-like sunlight. Climate also depends on the atmosphere.');
    }
    zoneLabel();
    const extent = () => Math.max(
      ...(data.stars || []).map(row => row.orbit_au || 0),
      data.habitable_zone?.outer_au || 0,
      Number(data.home?.distance_au || 1) * (1 + Number(data.home?.eccentricity || 0)),
      ...planets.map(row => Number(row.distance_au) || 0),
      Number(data.belt?.outer_au || 0), 0.05) * 1.08;
    // A belt's rocks: the same scatter every time it is drawn.
    const rocks = [];
    if (data.belt) {
      let seed = 7;
      const next = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
      for (let i = 0; i < 260; i++) {
        rocks.push({
          radius: data.belt.inner_au + (data.belt.outer_au - data.belt.inner_au) * next(),
          angle: next() * 2 * Math.PI });
      }
    }
    let frame = null;
    let last = null;
    let stopped = false;

    function draw() {
      const day = Number(slider.value) || 0;
      const ctx = canvas.getContext?.('2d');
      if (!ctx) return;
      const size = 360;
      if (options.editing) ctx.setTransform(canvas.width/size,0,0,canvas.height/size,0,0);
      const centre = size / 2;
      const reach = extent();
      const scale = au => Math.sqrt(Math.max(au, 0) / reach) * (centre - 10);
      const place = ([x, y]) => {
        const r = Math.hypot(x, y);
        const k = r > 0 ? scale(r) / r : 0;
        return [centre + x * k, centre - y * k];
      };
      ctx.clearRect(0, 0, size, size);
      ctx.fillStyle = '#0d1424';
      ctx.fillRect(0, 0, size, size);
      const zone = data.habitable_zone;
      if (zone?.inner_au && zone.inner_au < reach) {
        const inner = scale(zone.inner_au);
        const outer = scale(Math.min(zone.outer_au || reach, reach));
        ctx.strokeStyle = 'rgba(97,211,162,.27)';
        ctx.lineWidth = outer - inner;
        ctx.beginPath();
        ctx.arc(centre, centre, (inner + outer)/2, 0, Math.PI*2);
        ctx.stroke();
      }
      function highlight(key, x, y, radius) {
        if (data.selected !== key) return;
        ctx.strokeStyle = '#ffffff';
        ctx.beginPath();
        ctx.arc(x, y, radius + 4, 0, Math.PI*2);
        ctx.stroke();
      }
      ctx.lineWidth = 1;
      // The orbits, then the belt, the stars and the planets on them.
      ctx.strokeStyle = 'rgba(160,180,210,.35)';
      for (const row of planets) {
        ctx.beginPath();
        ctx.arc(centre, centre, scale(row.distance_au), 0, 2 * Math.PI);
        ctx.stroke();
      }
      const path = data.home?.path || [];
      ctx.strokeStyle = 'rgba(111,168,220,.6)';
      ctx.beginPath();
      path.forEach(([, x, y], i) => {
        const [px, py] = place([x, y]);
        if (i) ctx.lineTo(px, py); else ctx.moveTo(px, py);
      });
      ctx.closePath();
      ctx.stroke();
      if (data.belt) {
        const turn = 2 * Math.PI * day / ((data.belt.periods_local_days[0] + data.belt.periods_local_days[1]) / 2);
        ctx.fillStyle = 'rgba(154,143,127,.8)';
        for (const rock of rocks) {
          const [px, py] = place([rock.radius * Math.cos(rock.angle + turn), rock.radius * Math.sin(rock.angle + turn)]);
          ctx.fillRect(px, py, 1.4, 1.4);
        }
      }
      for (const star of data.stars || []) {
        if (star.distance_au) {
          // A far companion: an arrow at the edge toward it.
          const angle = (Number(star.longitude_deg) || 0) * Math.PI / 180;
          const ex = centre + Math.cos(angle) * (centre - 8);
          const ey = centre - Math.sin(angle) * (centre - 8);
          ctx.fillStyle = starTint(star);
          ctx.beginPath();
          ctx.arc(ex, ey, 4, 0, 2 * Math.PI);
          ctx.fill();
          highlight('companion', ex, ey, 4);
          continue;
        }
        const [px, py] = star.orbit_au ? place(bodyAt(star, day)) : [centre, centre];
        ctx.fillStyle = starTint(star);
        const radius = Math.min(12, Math.max(3, 7 * Math.pow(star.luminosity_solar || .001, .14)));
        ctx.beginPath();
        ctx.arc(px, py, radius, 0, 2 * Math.PI);
        ctx.fill();
        highlight(star.name === 'first' ? 'primary' : 'companion', px, py, radius);
      }
      function drawMoons(moons, px, py, radius) {
        for (const moon of moons || []) {
          // Distances are exaggerated so moons remain visible at system scale.
          const distance = radius + 3 + Math.log10(moon.distance_km) * 1.4;
          const [x, y] = bodyAt({...moon, distance_au:distance}, day);
          ctx.fillStyle = '#dddce7';
          ctx.beginPath();
          const tilt = (Number(moon.inclination_deg)||0)*Math.PI/180;
          ctx.arc(px+x, py-y*Math.cos(tilt), Math.min(3, 1+moon.radius_km/4000), 0, 2*Math.PI);
          ctx.fill();
        }
      }
      for (const [index,row] of planets.entries()) {
        const [px, py] = place(bodyAt(row, day));
        ctx.fillStyle = row.colour;
        ctx.beginPath();
        const radius = Math.min(10, 2 + Math.sqrt(row.radius_earth || 1) * 1.6);
        ctx.arc(px, py, radius, 0, 2 * Math.PI);
        ctx.fill();
        if (row.type === 'gas' || row.type === 'ice') {
          ctx.save();
          ctx.clip();
          ctx.fillStyle = 'rgba(255,255,255,.42)';
          if (row.type === 'gas') {
            for (const fraction of [-.65, -.12, .32]) ctx.fillRect(px-radius, py+radius*fraction, radius*2, radius*.22);
          } else {
            ctx.fillRect(px-radius,py-radius,radius*2,radius*.65);
          }
          ctx.restore();
        }
        if (row.rings) {
          ctx.strokeStyle = row.colour;
          ctx.beginPath();
          ctx.ellipse(px, py, radius*1.8, radius*.45, -.4, 0, 2*Math.PI);
          ctx.stroke();
        }
        highlight(String(index), px, py, radius);
        drawMoons(row.satellites, px, py, radius);
      }
      const [hx, hy] = place(homeAt(data.home || {}, year, day));
      ctx.fillStyle = '#6fa8dc';
      ctx.beginPath();
      ctx.arc(hx, hy, 5, 0, 2 * Math.PI);
      ctx.fill();
      ctx.strokeStyle = '#ffffff';
      ctx.stroke();
      if (data.selected === 'home') {
        // Axial tilt indicated as a short axis through the home marker.
        const tilt = data.home.tilt_deg*Math.PI/180;
        const dx = 7*Math.sin(tilt), dy = 7*Math.cos(tilt);
        ctx.beginPath();
        ctx.moveTo(hx-dx, hy+dy);
        ctx.lineTo(hx+dx, hy-dy);
        ctx.stroke();
      }
      highlight('home', hx, hy, 5);
      drawMoons(data.home?.satellites, hx, hy, 5);
      const which = Math.floor(day / year) + 1;
      const text = t('Year {year}, {date}', {year: which, date: dateText(day % year)});
      date.textContent = text;
      slider.setAttribute('aria-valuetext', text);
    }

    function pause() {
      if (frame !== null) win.cancelAnimationFrame?.(frame);
      frame = null;
      last = null;
      play.textContent = t('Play');
      play.setAttribute('aria-pressed', 'false');
    }

    function tick(time) {
      if (stopped || !holder.isConnected) { pause(); return; }
      if (last !== null) {
        const next = Number(slider.value) + (time - last) / 1000 * year / YEAR_SECONDS;
        slider.value = String(next >= Number(slider.max) ? 0 : next);
        draw();
      }
      last = time;
      frame = win.requestAnimationFrame(tick);
    }

    play.addEventListener('click', () => {
      if (frame !== null) { pause(); return; }
      if (typeof win.requestAnimationFrame !== 'function') return;
      play.textContent = t('Pause');
      play.setAttribute('aria-pressed', 'true');
      frame = win.requestAnimationFrame(tick);
    });
    slider.addEventListener('input', () => { pause(); draw(); });
    const download = holder.querySelector('[data-orrery-download]');
    download?.addEventListener('click', async () => {
      pause();
      const status = holder.querySelector('[data-orrery-status]');
      download.disabled = true;
      status.textContent = t('Drawing the orrery');
      try {
        await options.download({
          day: slider.value,
          format: holder.querySelector('[data-orrery-format]').value,
          size: holder.querySelector('[data-orrery-paper]').value,
        });
        status.textContent = t('Orrery downloaded.');
      } catch (error) {
        status.textContent = error.message || t('The orrery could not be drawn.');
      } finally {
        download.disabled = false;
      }
    });
    draw();
    return Object.freeze({
      stop() { stopped = true; pause(); },
      update(next) {
        data = next;
        planets = next.planets;
        year = next.year_local_days;
        slider.step = String(Math.min(.25,year/1500));
        slider.max = String(Math.round(year * YEARS));
        play.title=t('Play or pause');
        play.textContent=t(frame===null?'Play':'Pause');
        slider.title=t('Day of the year');
        zoneLabel();
        draw();
      },
      draw,
    });
  }

  return {render, bodyAt, homeAt};
}));
