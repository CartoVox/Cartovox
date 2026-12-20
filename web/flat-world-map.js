/* CartoVox World map › a flat world (experimental) (docs/design/flat-worlds.md,
   P2; world/flat_library.py).

   A flat world opens on the World map as its own sheet: the plane is the
   map, so there is no globe behind it. While one is open this module

   * names the sheet to the map's geometry (globalThis.AtlasFlatSheet, read
     by map-geometry.js), so the pointer reads km east and north of the
     sheet's middle and Measure draws straight lines in km;
   * gives the distance scale its km per pixel from the sheet's width
     (map-scale.js useMeasurer), with no parallel to measure along;
   * shows the flat world's card in the planet card's place: its sheet,
     edge, sun and measures, a download of the map on screen, and Sculpt;
   * places Sculpt marks (raise, lower, paint land, paint sea) on the map
     and asks for the whole flat world to be rebuilt with them
     (POST /api/worlds/<id>/flat-sculpt), followed in the job dock;
   * lays Day & night over the map: the night at a month and hour as the
     sun or suns stand (GET /api/worlds/<id>/flat-world/night,
     world/flat_almanac.py).

   Opening any other world puts the planet back. Loads with the World
   workspace. */
(function attachAtlasFlatWorldMap(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasFlatWorldMap = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function flatWorldMapModule() {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const say = (message, english) => globalThis.AtlasInterfaceLanguage?.say?.(message, english) ?? english;
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);

  const MODES = Object.freeze(['raise', 'lower', 'land', 'sea', 'landform', 'island_outline']);
  const EDGE_WORDS = Object.freeze({
    sea: 'Open sea all round', walled: "A wall at the world's end",
    ring: 'Ringworld', wrap: 'Wraps round, east to west and north to south',
    torus: 'Wraps round the hole and round the tube',
  });
  const SUN_WORDS = Object.freeze({
    orbital: 'Orbiting a star', torus: 'A star, shaded by the ring', distributed: 'Local lighting infrastructure', central: 'Central lamp', circling: 'A sun that circles above', fixed: 'A sun that stands still', twin: 'Two suns circling',
  });
  /* The card stands in the planet card's place, so closing it is putting
     the planet away (world-panel-manager.js keeps the same preference). */
  const PLANET_VISIBLE_KEY = 'cartovox.worldPlanetVisible';
  /* The phone and narrow-window layout (as map-interactions.js has it):
     there the card, 300 px of a stage barely wider, covered the map, so a
     tap on the map met the card and the place inspector never opened. It
     starts put away there until the author shows it. */
  const COMPACT_QUERY = '(max-width: 899px)';
  /* A press that moves further than this is a pan of the map, not a mark. */
  const CLICK_SLOP_PX = 5;

  function grouped(value, digits = 0) {
    return localeNumber(Number(value) || 0, {
      minimumFractionDigits: digits, maximumFractionDigits: digits, signDisplay: 'negative',
    });
  }

  /* The sheet the map's geometry reads, from a world's flat-world record. */
  function sheetOf(card) {
    const size = card?.sheet_km || [];
    const width = Number(size[0]);
    const height = Number(size[1]);
    if (!(width > 0) || !(height > 0)) return null;
    return Object.freeze({ width_km: width, height_km: height, wraps: ['wrap', 'ring', 'torus'].includes(card.edge),
      wraps_y: ['wrap', 'torus'].includes(card.edge), edge: card.edge || 'sea' });
  }

  const MATERIAL_WORDS = Object.freeze({
    steel: 'High-strength steel', kevlar: 'Aramid fibre', carbon_fibre: 'Carbon fibre',
    nanotubes: 'Carbon nanotubes', beyond: 'Beyond known materials',
  });
  const ROLE_WORDS = Object.freeze({
    primary: 'Primary', inner: 'Inner', middle: 'Middle', outer: 'Outer',
  });

  /* What holding a ring together asks (world/ringworld.py engineering):
     its air, its floor's material, its stability, gravity with height and a
     traveller's weight on the rim transit. Shown beside the spin, never
     refusing an author's override. */
  function engineeringFacts(ring) {
    if (ring?.air_retained == null) return [];
    const percent = value => grouped(value * 100, 2);
    const signed = value => (value >= 0 ? '+' : '−') + grouped(Math.abs(value) * 100, 2);
    const inset = ring.air_holder === 'field' ? Number(ring.field_inset_km) || 0 : 0;
    const rows = inset > 0
      ? [[t('Air held by'), t('Field set in {distance} from each edge; the ground beyond is exposed to space', {
          distance: Units.format('distance-km', inset, { digits: 0 }) })],
        [t('Exposed to space beyond the field'), ring.exposed_temperature_c == null
          ? t('{distance} at each edge: airless, frozen and bare.', { distance: Units.format('distance-km', inset, { digits: 0 }) })
          : t('{distance} at each edge: airless, frozen and bare, {temperature} on average.', {
            distance: Units.format('distance-km', inset, { digits: 0 }),
            temperature: Units.format('temperature-c', ring.exposed_temperature_c) })]]
      : ring.air_holder === 'field'
      ? [[t('Air held by'), t('A transparent field holds the air at both edges: walk to the rim and look out into space.')]]
      : ring.air_holder === 'dome' ? [[t('Air held by'), t('The roof seals both ends and holds all the air.')]]
      : [[t('Air held by the rim walls'), t('{share}% (scale height {height} at {temperature})', {
        share: percent(ring.air_retained), height: Units.format('distance-km', ring.scale_height_km, { digits: 1 }),
        temperature: Units.format('temperature-c', ring.air_temperature_c) })]];
    if (ring.air_warning) {
      rows.push([t('Air warning'), t('The rim walls are too low to hold the air: {lost}% spills over the rims. Raise them to about {needed} m.', {
        lost: percent(1 - ring.air_retained),
        needed: grouped(Math.ceil(ring.scale_height_km * Math.log(100) / 5) * 5000),
      })]);
    }
    rows.push(
      [t('Floor material needed'), t('{strength} MJ/kg: {material}', {
        strength: grouped(ring.hoop_specific_strength_jkg / 1e6, 2), material: t(MATERIAL_WORDS[ring.material] || ring.material) })],
      [t('Stability'), t(ring.encircles_star
        ? 'A ring round its own sun drifts off-centre without station-keeping thrusters.'
        : 'A free-flying habitat orbits as one body.')],
    );
    if (ring.keel_thickness_km > 0) {
      rows.push([t('Keel thickness (km)'), localeNumber(ring.keel_thickness_km, {maximumSignificantDigits: 4})]);
    }
    if (ring.spin_axis_stable === false) {
      rows.push([t('Spin axis'), t('Longer than its spin can steady: it tumbles unless paired with a counter-spinning twin.')]);
    }
    if (ring.author_override) {
      rows.push([t('Author override'), t('Gravity is the author’s, not the spin’s alone; these readings use it.')]);
    }
    if (ring.peak_gravity_ms2 != null) {
      rows.push([t('Gravity on the highest peak (m/s²)'), t('{gravity} at {height} m', {
        gravity: grouped(ring.peak_gravity_ms2, 3), height: grouped(ring.peak_m) })]);
    }
    if (ring.transit_kmh > 0) {
      rows.push(
        [t('Rim transit'), t(isMappedStretch(ring) ? 'Across the mapped stretch in {hours} h at {speed}'
          : 'Round the ring in {hours} h at {speed}', {
          hours: grouped(ring.transit_hours_round, 1), speed: Units.format('speed-kmh', ring.transit_kmh) })],
        [t('Weight on the rim transit'), t('{spinward}% spinward, {antispinward}% antispinward', {
          spinward: signed(ring.transit_weight_change.spinward),
          antispinward: signed(ring.transit_weight_change.antispinward) })],
      );
    }
    rows.push([t('Sediment'), t('Nothing eroded can drain off the floor: it settles in the seas unless it is pumped up into spill mountains at the rims.')]);
    return rows;
  }

  function isMappedStretch(ring) {
    return Math.abs(ring.physical_circumference_km / ring.mapped_length_km - 1) > 1e-9;
  }

  /* A doughnut planet's own facts (world/torus_world.py properties). */
  const TORUS_LANDFORMS = Object.freeze({ continental: 'Continents anywhere',
    inner_sea: 'A sea round the inner equator', outer_band: 'A band round the outer equator',
    archipelago: 'Island chains' });
  function torusFacts(torus) {
    if (!torus) return [];
    const g = torus.gravity || {};
    const sun = torus.sunlight_wm2 || {};
    const earths = value => grouped((Number(value) || 0) / 9.80665, 2);
    return [
      [t('Terrain pattern'), t(TORUS_LANDFORMS[torus.landform] || TORUS_LANDFORMS.continental)],
      [t('Major radius R'), Units.format('distance-km', torus.major_km)],
      [t('Tube radius r'), Units.format('distance-km', torus.minor_km)],
      [t('Aspect R / r'), grouped(torus.aspect, 2)],
      [t('Outer equator'), Units.format('distance-km', torus.outer_circumference_km)],
      [t('Inner equator'), Units.format('distance-km', torus.inner_circumference_km)],
      [t('Round the tube'), Units.format('distance-km', torus.tube_circumference_km)],
      ...tubeFacts(torus.tube),
      [t('Mass'), t('{mass} Earth masses', { mass: grouped(torus.mass_earths, 3) })],
      [t('Day length (hours)'), grouped(torus.spin_hours, 2)],
      [t('Gravity'), t('Outer equator {outer} g · poles {poles} g · inner equator {inner} g · strongest {most} g at {at}° round the tube', {
        outer: earths(g.outer), poles: earths(g.poles), inner: earths(g.inner), most: earths(g.most),
        at: grouped(g.most_at_deg) })],
      [t('Sunlight (W/m², year mean)'), t('Outer equator {outer} · poles {poles} · inner equator {inner}', {
        outer: grouped(sun.outer), poles: grouped(sun.poles), inner: grouped(sun.inner) })],
      [t('Inner equator in the ring’s shadow'), t('{hours} h a day, on average', { hours: grouped(torus.inner_shadow_hours, 2) })],
      [t('Axial tilt (°)'), grouped(torus.tilt_deg, 2)],
      ...(torus.bead_unstable ? [[t('Stability'), t('Thinner than R / r = 3, a real ring would bead into moons (Dyson 1893). The map holds it together.')]] : []),
      ...(torus.author_override ? [[t('Spin'), t('The author’s, not the shape’s own: the doughnut’s own spin is {hours} h.', { hours: grouped(torus.equilibrium_hours, 2) })]] : []),
      ...(torus.physics_note ? [[t('Lore explanation (optional)'), torus.physics_note]] : []),
    ];
  }

  /* A doughnut's tube section (world/torus_world.py tube_facts): its size
     and shape, the author's scale of it, and what a fatter ring than any
     fluid one could be leaves the ground. */
  function tubeFacts(tube) {
    if (!tube) return [];
    const percent = Math.round((Number(tube.wide_by) - 1) * 100);
    const size = { width: Units.format('distance-km', tube.width_km), height: Units.format('distance-km', tube.height_km), percent };
    const shape = tube.round || percent < 1 ? t('Round, {width} across', size)
      : tube.point === 'inward' ? t('{width} wide and {height} tall: {percent}% wider than tall, its narrow end toward the hole', size)
        : tube.point === 'outward' ? t('{width} wide and {height} tall: {percent}% wider than tall, its narrow end outward', size)
          : t('{width} wide and {height} tall: {percent}% wider than tall', size);
    const rows = [[t('Tube shape'), shape]];
    if (Number(tube.scale) !== 1) {
      rows.push([t('Tube shape'), t('The author’s: {scale}× the departure from round physics gives.', { scale: grouped(tube.scale, 2) })]);
    }
    if (!tube.fluid) {
      rows.push([t('Stability'), t('Fatter than R / r = 2.04 no doughnut of fluid rock can stand: its own pull would close the hole. The map eases its tube toward round.')]);
    }
    if (Number(tube.sideways_ms2) >= 0.05) {
      rows.push([t('Sideways pull'), t('Up to {pull} m/s² along the ground, where its tube is not the level shape', { pull: grouped(tube.sideways_ms2, 2) })]);
    }
    return rows;
  }

  /* The card's facts, as [label, value] rows. */
  function facts(card) {
    const range = (stat, kind, digits = 0) => stat
      ? Units.range(kind, [stat.min, stat.max], { digits, separator: ` ${t('to')} ` }) : '—';
    const sheet = card.sheet_km || [0, 0];
    const grid = card.grid || {};
    const settings = card.workshop?.settings || {};
    const system = card.ring_system || null;
    const activeRing = system?.active_ring || null;
    const pairedPhys = system?.planet ? (card.ring_system_lighting || system.physics || null) : null;
    const isOutside = Boolean(system?.planet && system.habitat_mode === 'outside');
    return [
      ...(system && activeRing ? [
        [t(system.planet ? 'Planet + ring' : 'Ring system'), system.name || ''],
        ...(system.planet ? [[t('Planet'), system.planet.name],
          [t('Habitat mode'), t({inside: 'Inner surface · spin gravity', outside: 'Outer highway · planet gravity',
            orbit: 'Orbiting habitat'}[system.habitat_mode])]] : []),
        [t('Ring'), activeRing.name || ''],
        ...(!system.planet && activeRing.role ? [[t('Ring role'), t(ROLE_WORDS[activeRing.role] || activeRing.role)]] : []),
        [t('Plane tilt (°)'), grouped(activeRing.plane?.tilt_deg || 0, 1)],
        ...(pairedPhys && isOutside ? [
          [t('Altitude above planet'), Units.format('distance-km', pairedPhys.altitude_km || 0)],
          [t('Orbital tethers'), grouped(pairedPhys.tether_count || system.tethers?.length || 0)],
        ] : []),
        ...(pairedPhys && !isOutside ? [
          [t('Planet eclipse'), t('{low}–{high} h per cycle', {
            low: grouped(pairedPhys.eclipse_min_hours || 0, 2),
            high: grouped(pairedPhys.eclipse_max_hours || 0, 2),
          })],
          [t('Planetshine'), t('{visible} W/m² visible · {ir} W/m² thermal', {
            visible: grouped(pairedPhys.planetshine_wm2 || 0, 1),
            ir: grouped(pairedPhys.planet_ir_wm2 || 0, 1),
          })],
        ] : []),
        [t('Story'), t(system.planet
          ? (system.shared_story ? 'Shared across planet and ring' : 'Independent per body')
          : (system.shared_story ? 'Shared across all rings' : 'Independent per ring'))],
        ...(system.shared_story_summary ? [[t(system.planet ? 'Shared links' : 'Inter-ring links'), t('{peoples} spanning peoples · {routes} routes', {
          peoples: grouped(system.shared_story_summary.spanning_peoples_count || 0),
          routes: grouped(system.shared_story_summary.inter_ring_routes_count || 0),
        })]] : []),
        ...(!system.planet && system.clock?.syzygy_days ? [[t('System syzygy'), t('{days} days', { days: grouped(system.clock.syzygy_days, 0) })]] : []),
        ...(card.ring_system_lighting?.eclipses ? [[t('Eclipse bands'), t('{rings} (up to {peak}% dimmed)', {
          rings: (card.ring_system_lighting.eclipses.casters || []).join(', '),
          peak: grouped(card.ring_system_lighting.eclipses.peak_loss_percent || 0, 0),
        })]] : []),
        ...(card.ring_system_lighting?.orbital_seasons ? [[t('Orbital seasons'), t('±{swing}° seasonal tilt', {
          swing: grouped(card.ring_system_lighting.orbital_seasons.seasonal_swing_deg || 0, 1),
        })]] : []),
      ] : []),
      [t('Sheet'), t('{width} × {height}', { width: Units.format('distance-km', sheet[0]), height: Units.format('distance-km', sheet[1]) })],
      ...(card.moon_count ? [[t('Moons in Sky setup'), grouped(card.moon_count)]] : []),
      ...(card.ringworld ? [
        ...(settings.ring_globe ? [
          [t('Terrain source'), settings.ring_globe],
          ...(settings.ring_globe_mode === 'full_wrap'
            ? [[t('Globe placement'), t('The whole globe, stretched onto the belt')]]
            : [[t('Great-circle inclination (°)'), grouped(settings.ring_inclination_deg, 2)],
              [t('Ascending node longitude (°)'), grouped(settings.ring_node_deg, 2)]]),
          ...(settings.ring_path_offsets?.some(Boolean) ? [[t('Offset from the circle'),
            settings.ring_path_offsets.map(value => grouped(value, 4) + '°').join(' · ')]] : []),
          ...(settings.ring_globe_biomes ? [[t('Land biomes'), t('From the source globe')]] : []),
          ...(settings.ring_globe_phase_deg ? [[t('Seam position along the globe (°)'), grouped(settings.ring_globe_phase_deg, 2)]] : []),
          ...(settings.ring_globe_land_mode === 'adjusted' ? [[t('Coasts'), t('Sea re-levelled to the land share')]] : []),
        ] : [[t('Terrain pattern'), t(({continental: 'Continental belt', many: 'Many continents',
          archipelago: 'Island chains', isles: 'Scattered isles', spine: 'Continental spine',
          belt: 'Land belt with straits', strait: 'Central strait', braided: 'Braided ridges',
          inland: 'Inland seas', engineered: 'Engineered sectors'})[card.ringworld.landform] || 'Continental belt')]]),
        ...(card.sun === 'central' && settings.ring_lamp_offset_deg ? [[t('Lamp offset toward the north rim (°)'), grouped(settings.ring_lamp_offset_deg, 2)]] : []),
        ...(card.sun === 'central' && settings.ring_lamp_swing_deg ? [[t('Yearly lamp swing (°)'), grouped(settings.ring_lamp_swing_deg, 2)]] : []),
        ...(isMappedStretch(card.ringworld) ? [
          [t('Mapped stretch'), Units.format('distance-km', card.ringworld.mapped_length_km)],
          [t('Physical circumference'), Units.format('distance-km', card.ringworld.physical_circumference_km)],
        ] : [[t('Circumference'), Units.format('distance-km', card.ringworld.circumference_km)]]),
        [t('Belt width'), Units.format('distance-km', card.ringworld.width_km)],
        [t('Surface gravity (m/s²)'), grouped(card.ringworld.gravity_ms2, 2)],
        [t(isOutside ? 'Day length (hours)' : system?.habitat_mode === 'orbit' ? 'Orbital period (hours)' : 'Spin period (hours)'), grouped(card.ringworld.rotation_hours, 2)],
        [t('Radius'), Units.format('distance-km', card.ringworld.radius_km, { digits: 1 })],
        ...(isOutside || card.ringworld.rpm == null ? [] : [
          [t('Revolutions per minute'), grouped(card.ringworld.rpm, 5)],
          [t('Rim speed'), Units.format('speed-kms', card.ringworld.speed_kms, { digits: 3 })],
          ...(system?.habitat_mode === 'orbit' ? [] : [[t('Gravity from spin (m/s²)'), grouped(card.ringworld.spin_gravity_ms2, 3)]]),
        ]),
        ...(isOutside ? [] : engineeringFacts(card.ringworld)),
        ...(card.ringworld.physics_note ? [[t('Lore explanation (optional)'), card.ringworld.physics_note]] : []),
        [t('Spin direction'), t(card.ringworld.rotation_direction === 'retrograde' ? 'Retrograde' : 'Prograde')],
        [t('Shadow screens'), grouped(card.sun === 'orbital' || card.ringworld.daylight_fraction === 1 ? 0 : card.ringworld.screens)],
        ...(card.ringworld.air_holder === 'field' ? [] : [[t('Rim height'), Units.format('length-m', card.ringworld.rim_height_m)]]),
        [t('Incident light (W/m²)'), grouped(card.ringworld.lamp_wm2)],
        ...(settings.atmospheric_greenhouse_c == null ? [] : [[t('Greenhouse temperature offset'),
          Units.format('temperature-delta-c', settings.atmospheric_greenhouse_c, {sign: true})]]),
        [t('Lighting cycle (hours)'), grouped(card.ringworld.cycle_hours)],
        [t('Daylight fraction'), grouped(card.ringworld.daylight_fraction, 2)],
        ...(settings.ring_globe || settings.trench_depth_m == null ? [] : [[t('Ocean trench relief'),
          Units.format('length-m', -settings.trench_depth_m)]]),
        ...(settings.river_threshold_km2 == null ? [] : [[t('River catchment size'),
          Units.format('area-km2', settings.river_threshold_km2)]]),
      ] : []),
      ...torusFacts(card.torus),
      [t('The edge'), t(EDGE_WORDS[card.edge] || EDGE_WORDS.sea)],
      [t('The sun'), t(SUN_WORDS[card.sun] || SUN_WORDS.circling)],
      [t('Cells'), t('{columns} × {rows}, {km} each', {
        columns: grouped(grid.width), rows: grouped(grid.height), km: Units.format('distance-km', grid.cell_km, { digits: 1 }) })],
      [t('Land'), t('{share}% of the world', { share: grouped((card.land_share || 0) * 100, 1) })],
      [t('Tectonic plates'), grouped(card.plates)],
      [t('Heights'), range(card.elevation_m, 'length-m')],
      [t('Temperature on land'), range(card.temperature_c, 'temperature-c', 1)],
      [t('Rain on land'), range(card.rain_mm, 'precipitation-mm', Units.current() === 'imperial' ? 1 : 0)],
    ];
  }

  /* A mark as the rebuild route takes it. */
  function markRequest(mark) {
    const out = { mode: mark.mode, radius_km: Number(mark.radius_km), amount_m: Number(mark.amount_m) };
    if (Number.isFinite(Number(mark.x_km)) && Number.isFinite(Number(mark.y_km))) {
      out.x_km = Number(mark.x_km);
      out.y_km = Number(mark.y_km);
    } else {
      out.lat = Number(mark.lat);
      out.lon = Number(mark.lon);
    }
    if (mark.height_mode) Object.assign(out, { height_mode: mark.height_mode, target_m: mark.target_m });
    if (mark.mode === 'landform' || mark.mode === 'island_outline') {
      Object.assign(out, {
        landform: mark.landform, island: mark.island, bearing_deg: mark.bearing_deg,
        strength: mark.strength, jitter: mark.jitter, jitter_seed: mark.jitter_seed,
        stamp_blend: mark.stamp_blend, scale: mark.scale,
        width_km: mark.width_km, height_km: mark.height_km,
      });
    }
    return out;
  }

  function create(doc, win) {
    const el = id => doc.getElementById(id);
    const bridge = () => win.AtlasEditorBridge || null;
    const geometry = () => win.AtlasMapGeometry || null;
    const preview = () => win.AtlasSculptPreview;
    let levelPalette = null;
    let world = null;
    let systemWorld = null;
    let card = null;
    let saved = [];
    let added = [];
    let placing = false;
    let busy = false;
    let measuring = false;
    let pressed = null;
    let hover = null;
    let putAway = false;
    let undoClose = false;
    let ringNight = { key: '', url: '' };
    let playing = null;
    let nightExport = null;
    let switchingRing = false;
    let switchTicket = 0;

    function status(text, tone = '') {
      const line = el('flat-sculpt-status');
      if (!line) return;
      line.textContent = text || '';
      if (tone) line.dataset.tone = tone; else delete line.dataset.tone;
    }

    function open() {
      return Boolean(world && card);
    }

    function sheetMeasure() {
      const image = el('active-map-img');
      const sheet = globalThis.AtlasFlatSheet;
      if (!image?.naturalWidth || !sheet) return null;
      const rect = geometry()?.geoRectForImage?.(image, null);
      return rect?.width > 0 ? { kmPerPixel: sheet.width_km / rect.width, lat: NaN } : null;
    }

    function useScale(on) {
      const scale = win.AtlasMapScale?.instance;
      if (!scale?.useMeasurer) return;
      if (on) {
        scale.useMeasurer(sheetMeasure);
        measuring = true;
      } else if (measuring) {
        scale.useMeasurer(null);
        measuring = false;
      }
    }

    /* Put away as the author last left it; never chosen, put away only
       on a compact layout. */
    function storedPutAway() {
      let stored = null;
      try {
        stored = win.localStorage?.getItem(PLANET_VISIBLE_KEY) ?? null;
      } catch (_error) {
        stored = null;
      }
      if (stored === 'false' || stored === 'true') return stored === 'false';
      if (card?.ringworld && win.innerHeight <= 720) return true;
      return Boolean(win.matchMedia?.(COMPACT_QUERY)?.matches);
    }

    /* Close and the View bar's Flat world button, as the planet card's. */
    function setPutAway(next) {
      putAway = Boolean(next);
      undoClose = Boolean(putAway && card?.ringworld);
      // Marks are placed from the card, so a closed card places none.
      if (putAway) setPlacing(false);
      try { win.localStorage?.setItem(PLANET_VISIBLE_KEY, String(!putAway)); }
      catch (_error) { /* private browsing: it works, it just will not last */ }
      win.AtlasRingSystemView?.instance?.noteCardToggled?.(!putAway);
      renderCard();
      if (putAway) {
        const undo = el('ring-preview-undo');
        (undoClose && undo && !win.AtlasRingSystemView?.instance?.isOpen?.() ? undo : el('btn-toggle-flat-world'))?.focus?.({ preventScroll: true });
      }
    }

    async function selectRing(ringId, { worldId: expectedWorld = systemWorld?.id, restoreTab = true, keepSystemClosed = false, force = false } = {}) {
      if (!systemWorld?.id || systemWorld.id !== expectedWorld || (switchingRing && !force)) return false;
      const system = card?.ring_system || systemWorld?.ring_system;
      if (!system) return false;
      const sysView = win.AtlasRingSystemView?.instance;
      if (system.active_ring_id === ringId) {
        if (!keepSystemClosed && sysView?.isOpen?.()) sysView.close({ revealCard: true });
        return true;
      }
      const ticket = ++switchTicket;
      switchingRing = true;
      renderRingPicker();
      const targetWorldId = systemWorld.id;
      try {
        bridge()?.abortPendingOpen?.();
        const response = await win.fetch(`/api/worlds/${encodeURIComponent(targetWorldId)}/ring-system`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ active_ring_id: ringId }),
        });
        const body = await response.json().catch(() => ({}));
        if (ticket !== switchTicket) return false;
        if (!response.ok) {
          status(say(body.i18n?.error, body.error) || t('Could not switch to that ring.'), 'error');
          return false;
        }
        if (systemWorld?.id !== targetWorldId) return false;
        if (!keepSystemClosed && sysView?.isOpen?.()) {
          sysView.close({ revealCard: true });
        }
        await bridge()?.reloadWorld?.(targetWorldId, { restoreTab });
        return systemWorld?.id === targetWorldId && (card?.ring_system || systemWorld?.ring_system)?.active_ring_id === ringId;
      } catch (_error) {
        if (ticket === switchTicket) status(t('Could not switch to that ring.'), 'error');
      } finally {
        if (ticket === switchTicket) {
          switchingRing = false;
          renderRingPicker();
        }
      }
    }

    function renderRingPicker() {
      const picker = el('ring-system-picker');
      const system = card?.ring_system || systemWorld?.ring_system || null;
      const rings = system?.planet ? [system.planet, ...system.rings] : (system?.rings || []);
      const isSystem = Boolean(system && rings.length >= 2);
      const sheetMenu = el('btn-dl-ring-system-sheet');
      if (sheetMenu) sheetMenu.hidden = !isSystem;
      const sheetCard = el('ring-system-sheet-download');
      if (sheetCard) {
        sheetCard.hidden = !isSystem;
        if (isSystem && systemWorld?.id) {
          const lang = globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
          sheetCard.href = `/api/worlds/${encodeURIComponent(systemWorld.id)}/export/ring-system-sheet?format=svg&lang=${encodeURIComponent(lang)}`;
        } else {
          sheetCard.removeAttribute('href');
        }
      }
      const sysDefaultRow = el('flat-card-system-default-row');
      if (sysDefaultRow) sysDefaultRow.hidden = !isSystem;
      const sysToggle = el('btn-ring-system-view');
      if (sysToggle) {
        sysToggle.hidden = !isSystem;
        sysToggle.setAttribute('aria-pressed', String(Boolean(win.AtlasRingSystemView?.instance?.isOpen?.())));
      }
      if (!picker) return;
      if (!isSystem) {
        picker.hidden = true;
        return;
      }
      picker.hidden = false;
      const label = el('ring-system-picker-name');
      if (label) label.textContent = system.name || t('Ring system');
      const host = el('ring-system-picker-rings');
      if (!host) return;
      host.replaceChildren();
      for (const ring of rings) {
        const btn = doc.createElement('button');
        btn.type = 'button';
        btn.className = 'btn btn-ghost btn-sm ring-system-picker-btn';
        btn.dataset.i18nAttrs = 'data-tip';
        btn.dataset.tip = 'Select this ring for the world map and its tools.';
        btn.dataset.ringId = ring.id;
        const active = ring.id === system.active_ring_id;
        btn.setAttribute('aria-pressed', String(active));
        btn.disabled = switchingRing;
        btn.textContent = ring.name || ring.id;
        btn.title = ring.role === 'planet'
          ? t('Switch the map and tools to the central planet {name}.', {name: btn.textContent})
          : t('Switch the map and tools to the habitat ring {name}.', {name: btn.textContent});
        btn.addEventListener('click', () => selectRing(ring.id));
        host.append(btn);
      }
    }

    function renderCard() {
      renderRingPicker();
      const section = el('flat-world-card');
      if (!section) return;
      const system = card?.ring_system || world?.ring_system || null;
      const toggle = el('btn-toggle-flat-world');
      const systemViewOpen = Boolean(win.AtlasRingSystemView?.instance?.isOpen?.());
      if (toggle) {
        toggle.hidden = !open();
        const heading = system ? 'Ring system' : card?.ringworld ? 'Ringworld' : card?.torus ? 'Doughnut planet' : 'Flat world';
        toggle.textContent = t(heading);
        toggle.dataset.i18n = heading;
        const shownOnScreen = open() && !putAway
          && (!systemViewOpen || doc.body?.classList?.contains('ring-system-card-over'));
        toggle.setAttribute('aria-pressed', String(shownOnScreen));
      }
      const reading = el('ring-reading');
      if (reading) {
        reading.hidden = !open() || !card?.ringworld || systemViewOpen;
        if (!reading.hidden) {
          el('ring-measure').textContent = Units.format('distance-km', card.ringworld.mapped_length_km
            || card.ringworld.circumference_km) + ' × ' + Units.format('distance-km', card.ringworld.width_km);
          el('ring-preview').hidden = !putAway || undoClose;
          el('ring-preview-undo').hidden = !undoClose;
        }
      }
      section.hidden = !open() || putAway;
      if (section.hidden) return;
      const title = el('flat-world-card-title');
      if (title) {
        if (system?.active_ring?.name) {
          delete title.dataset.i18n;
          title.textContent = system.active_ring.name;
        } else {
          title.dataset.i18n = card.ringworld ? 'Ringworld' : card.torus ? 'Doughnut planet' : 'Flat world';
          title.textContent = t(title.dataset.i18n);
        }
      }
      const variant = el('ringworld-new-from-settings');
      if (variant) {
        variant.hidden = !card?.workshop || !card.ringworld;
        const variantKey = system?.planet
          ? 'New planet + ring from these settings'
          : system ? 'New ring system from these settings' : 'New ring from these settings';
        variant.dataset.i18n = variantKey;
        variant.textContent = t(variantKey);
      }
      const flatVariant = el('flat-world-new-from-settings');
      if (flatVariant) flatVariant.hidden = !card?.workshop || Boolean(card.ringworld || card.torus);
      const torusVariant = el('torus-new-from-settings');
      if (torusVariant) torusVariant.hidden = !card?.workshop || !card.torus;
      const badge = el('flat-world-card')?.querySelector?.('.flat-world-badge');
      if (badge) {
        badge.hidden = Boolean(card.torus);
        if (system) {
          delete badge.dataset.i18n;
          badge.textContent = system.planet ? t('Planet + ring') : t('{count} rings', { count: localeNumber(Number(system.ring_count || system.rings?.length || 0)) });
        } else {
          badge.dataset.i18n = 'Experimental';
          badge.textContent = t('Experimental');
        }
      }
      const picture = el('ringworld-portrait');
      if (picture) {
        const id = encodeURIComponent(world.id);
        picture.hidden = !card.ringworld && !card.torus;
        if (card.ringworld) {
          if (system?.active_ring_id) {
            picture.src = `/api/worlds/${id}/file/maps/ringworld.png?ring=${encodeURIComponent(system.active_ring_id)}`;
          } else {
            picture.src = `/api/worlds/${id}/file/maps/ringworld.png`;
          }
        } else if (card.torus) picture.src = `/api/worlds/${id}/file/maps/torus.png`;
        else picture.removeAttribute('src');
      }
      const list = el('flat-world-card-facts');
      if (list) {
        list.replaceChildren();
        for (const [label, value] of facts(card)) {
          const term = doc.createElement('dt');
          term.textContent = label;
          const detail = doc.createElement('dd');
          detail.textContent = value;
          list.append(term, detail);
        }
      }
      renderDownload();
      renderMarks();
      syncNightClock();
      renderNight();
    }

    function currentView() {
      const state = bridge()?.state;
      return Array.isArray(state?.mapCatalog)
        ? state.mapCatalog.find(row => row.id === state.activeLayer) : null;
    }

    function renderDownload() {
      const link = el('flat-world-download');
      if (!link) return;
      const view = currentView();
      if (view?.url) {
        link.href = view.url;
        link.setAttribute('download', view.download_name || 'flat-world.png');
        link.removeAttribute('aria-disabled');
      } else {
        link.removeAttribute('href');
        link.setAttribute('aria-disabled', 'true');
      }
    }

    /* Day & night: the night's picture laid over the map in the sheet's
       place, at the card's month and hour. */
    function nightImage() {
      const image = el('active-map-img');
      const parent = image?.offsetParent || el('map-container');
      if (!parent) return null;
      let picture = el('flat-night-overlay');
      if (!picture) {
        picture = doc.createElement('div');
        picture.id = 'flat-night-overlay';
        picture.className = 'flat-night-overlay';
        picture.setAttribute('aria-hidden', 'true');
        parent.appendChild(picture);
      }
      return picture;
    }

    /* The hour shown: the slider's, or while the day plays, the play's own
       (finer than the slider's steps). */
    function nightHour() {
      return playing ? playing.hour : Number(el('flat-night-hour')?.value) || 0;
    }

    function nightClock() {
      const hours = nightHour();
      const minutes = Math.round(hours * 60);
      return `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, '0')}`;
    }

    /* A ringworld's night needs no picture from the server: the shadow
       screens' bands run straight across the belt, so a strip one pixel
       high, stretched over the map, holds it (world/ringworld.py
       ``clock_offset`` and ``lit_at``, as world/flat_almanac.py draws it),
       turned with the map. */
    function ringNightUrl(hour) {
      const ring = card.ringworld;
      const orbital = card.sun === 'orbital';
      const screens = orbital ? 1 : Math.max(1, Number(ring.screens) || 1);
      const daylight = orbital ? 0.5 : Number(ring.daylight_fraction) || 0.5;
      const direction = ring.rotation_direction === 'retrograde' ? -1 : 1;
      const cycle = Number(ring.cycle_hours) || Number(card.day_hours) || 24;
      const turn = (win.AtlasMapProjection?.centreLongitude?.() || 0) / 360;
      const key = [hour, turn, screens, daylight, direction, cycle].join('|');
      if (ringNight.key === key) return ringNight.url;
      const width = 720;
      const canvas = doc.createElement('canvas');
      canvas.width = width;
      canvas.height = 1;
      const context = canvas.getContext('2d');
      const strip = context.createImageData(width, 1);
      for (let i = 0; i < width; i++) {
        // The sheet's x over its width, -0.5 at the west edge, as shown turned.
        const share = (((i + 0.5) / width + turn) % 1 + 1) % 1 - 0.5;
        const phase = ((hour / cycle + direction * screens * share) % 1 + 1) % 1;
        const night = Math.abs(phase - 0.5) > daylight / 2;
        strip.data.set([12, 22, 40, night ? Math.round(255 * 0.74) : 0], 4 * i);
      }
      context.putImageData(strip, 0, 0);
      ringNight = { key, url: canvas.toDataURL('image/png') };
      return ringNight.url;
    }

    function renderNight({ fetch = false } = {}) {
      const show = open() && Boolean(el('flat-night-show')?.checked);
      const picture = el('flat-night-overlay') || (show ? nightImage() : null);
      const line = el('flat-night-status');
      const month = Number(el('flat-night-month')?.value) || 0;
      if (line) {
        if (!open()) line.textContent = '';
        else if (card.ringworld) line.textContent = nightClock();
        else line.textContent = t('Month {month}, {time} on the north edge', {month: month + 1, time: nightClock()});
      }
      if (!picture) return;
      const image = el('active-map-img');
      const rect = show && image && geometry()?.geoRectInLayout?.(image, null);
      picture.hidden = !show || !rect;
      if (!show || !rect) return;
      Object.assign(picture.style, {
        left: `${rect.left}px`, top: `${rect.top}px`, width: `${rect.width}px`, height: `${rect.height}px`,
      });
      const hour = nightHour();
      if (card.ringworld) {
        const strip = ringNightUrl(hour);
        picture.style.backgroundPositionX = '0px';
        if (picture.dataset.src !== strip) {
          picture.dataset.src = strip;
          picture.style.backgroundImage = `url("${strip}")`;
        }
        return;
      }
      const url = `/api/worlds/${encodeURIComponent(world.id)}/flat-world/night?month=${month}&hour=${hour}`;
      picture.style.backgroundPositionX = '0px';
      if (card.torus) {
        // A doughnut's sheet may be turned both ways (map-wrap.js): the
        // night turns with it, repeating round both seams.
        const projection = win.AtlasMapProjection;
        const lon = projection?.centreLongitude?.() || 0;
        const lat = projection?.centreLatitude?.() || 0;
        picture.style.backgroundRepeat = 'repeat';
        picture.style.backgroundPositionX = `${-(((lon / 360) % 1 + 1) % 1) * rect.width}px`;
        picture.style.backgroundPositionY = `${(((lat / 180) % 1 + 1) % 1) * rect.height}px`;
      }
      if (fetch || picture.dataset.src !== url) {
        picture.dataset.src = url;
        picture.style.backgroundImage = `url("${url}")`;
      }
    }

    function syncNightClock() {
      const ring = Boolean(card?.ringworld);
      const play = el('flat-night-play');
      if (play) play.hidden = !ring;
      const exporter = el('ring-night-animation-export');
      if (exporter) exporter.hidden = !ring;
      if (!ring && playing) setPlaying(false);
      const monthLabel = el('flat-night-month')?.closest?.('label');
      if (monthLabel) monthLabel.hidden = ring;
      const hourLabel = el('flat-night-hour')?.closest?.('label')?.querySelector('span');
      const note = el('flat-world-night')?.querySelector?.('p.side-note');
      const hourWord = ring ? 'Hour at the map centre' : "Hour, by the north edge's clock";
      const ringNote = {orbital: 'An orbiting habitat faces the distant star for half of each spin.',
        distributed: 'Local lamps light the floor on the selected cycle.'};
      const noteWord = ring ? ringNote[card.sun] || 'A central lamp lights the inner belt. The lighting cycle is independent of spin.'
        : 'Where it is night on the sheet at a month and hour, as the sun or suns stand.';
      for (const [node, key] of [[hourLabel, hourWord], [note, noteWord]]) {
        if (node) {
          node.dataset.i18n = key;
          node.textContent = t(key);
        }
      }
      const hour = el('flat-night-hour');
      const day = Number(card?.day_hours);
      if (hour && day > 0) {
        hour.max = String(day);
        hour.step = String(Math.min(0.25, day / 96));
        if (Number(hour.value) > day) hour.value = String(day / 2);
      }
    }

    /* Play the day: a ringworld's night bands sweep over the map through one
       lighting cycle in twelve seconds, and round again until stopped. With
       reduced motion it steps an hour at a time instead of gliding. */
    function setPlaying(on) {
      const button = el('flat-night-play');
      if (playing) {
        win.cancelAnimationFrame?.(playing.frame);
        win.clearTimeout?.(playing.timer);
      }
      playing = null;
      if (button) {
        button.setAttribute('aria-pressed', String(Boolean(on)));
        button.dataset.i18n = on ? 'Stop the day' : 'Play the day';
        button.textContent = t(button.dataset.i18n);
      }
      if (!on || !card?.ringworld) return;
      const show = el('flat-night-show');
      if (show && !show.checked) show.checked = true;
      const slider = el('flat-night-hour');
      const cycle = Number(slider?.max) || 24;
      const still = Boolean(win.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
      const advance = hours => {
        if (!slider || !playing) return;
        playing.hour = (playing.hour + hours) % cycle;
        slider.value = String(playing.hour);
        renderNight();
        const line = el('flat-night-status');
        if (line) line.textContent = nightClock();
      };
      playing = { frame: 0, timer: 0, last: 0, hour: Number(slider?.value) || 0 };
      if (still) {
        const step = () => {
          advance(Math.max(1, cycle / 24));
          if (playing) playing.timer = win.setTimeout(step, 1200);
        };
        playing.timer = win.setTimeout(step, 1200);
        return;
      }
      const glide = now => {
        if (!playing) return;
        if (playing.last) advance(cycle * Math.min(0.1, (now - playing.last) / 1000) / 12);
        playing.last = now;
        playing.frame = win.requestAnimationFrame(glide);
      };
      playing.frame = win.requestAnimationFrame(glide);
    }

    function allMarks() {
      return [...saved, ...added];
    }

    function overlay() {
      const image = el('active-map-img');
      const parent = image?.offsetParent || el('map-container');
      if (!parent) return null;
      let svg = el('flat-sculpt-overlay');
      if (!svg) {
        svg = doc.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.id = 'flat-sculpt-overlay';
        svg.setAttribute('class', 'flat-sculpt-overlay');
        svg.setAttribute('aria-hidden', 'true');
        parent.appendChild(svg);
      }
      return svg;
    }

    /* The marks drawn over the map in the sheet's own km, laid out on the
       map picture so they pan and zoom with it. */
    function renderMarks() {
      const svg = el('flat-sculpt-overlay') || (open() ? overlay() : null);
      const marks = open() ? allMarks() : [];
      const sheet = globalThis.AtlasFlatSheet;
      const image = el('active-map-img');
      const rect = image && geometry()?.geoRectInLayout?.(image, null);
      const drawn = hover && placing ? [...marks, hover] : marks;
      if (svg) {
        svg.replaceChildren();
        svg.hidden = !drawn.length || !sheet || !rect;
      }
      if (svg && sheet && rect && drawn.length) {
        Object.assign(svg.style, {
          left: `${rect.left}px`, top: `${rect.top}px`,
          width: `${rect.width}px`, height: `${rect.height}px`,
        });
        const halfW = sheet.width_km / 2;
        const halfH = sheet.height_km / 2;
        svg.setAttribute('viewBox', `${-halfW} ${-halfH} ${sheet.width_km} ${sheet.height_km}`);
        svg.setAttribute('preserveAspectRatio', 'none');
        for (const mark of drawn) {
          const at = Number.isFinite(Number(mark.x_km))
            ? { x: Number(mark.x_km), y: Number(mark.y_km) }
            : geometry()?.sheetPointKm?.({ lat: mark.lat, lon: mark.lon });
          if (!at) continue;
          const radius = Number(mark.radius_km) || 0;
          const copies = (value, span, wraps, offset) => {
            if (!wraps) return [value];
            const centre = value - span * Math.floor(value / span + .5);
            return [centre - span, centre, centre + span].filter(v => Math.abs(v) <= span / 2 + offset);
          };
          const projection = win.AtlasMapProjection;
          const x = at.x - (sheet.wraps ? sheet.width_km * (projection?.centreLongitude?.() || 0) / 360 : 0);
          const y = at.y - (sheet.wraps_y ? sheet.height_km * (projection?.centreLatitude?.() || 0) / 180 : 0);
          const box = measuredBox(mark);
          const reach = box ? Infinity : radius;
          const xs = copies(x, sheet.width_km, sheet.wraps, reach);
          const ys = copies(y, sheet.height_km, sheet.wraps_y, reach);
          for (const east of xs) for (const north of ys) {
            const node = box
              ? measuredShape(east, north, box, mark)
              : doc.createElementNS('http://www.w3.org/2000/svg', 'circle');
            if (!box) {
              node.setAttribute('cx', String(east));
              node.setAttribute('cy', String(-north));
              node.setAttribute('r', String(radius));
            }
            const tone = mark.mode === 'island_outline' ? 'land'
              : mark.mode === 'landform' ? 'raise' : mark.mode;
            node.setAttribute('class', `flat-sculpt-mark flat-sculpt-${tone}`);
            if (!saved.includes(mark)) node.dataset.pending = 'true';
            svg.appendChild(node);
          }
        }
      }
      const count = el('flat-sculpt-status');
      if (count && !busy) {
        status(added.length
          ? t('{count} new marks, {saved} kept. Rebuild to see them.', { count: added.length, saved: saved.length })
          : saved.length ? t('{saved} marks are in this world.', { saved: saved.length })
            : t('No marks yet.'));
      }
      const rebuild = el('flat-sculpt-rebuild');
      if (rebuild) rebuild.disabled = busy || (!added.length && saved.length === (card?.sculpt?.marks || []).length);
      const undo = el('flat-sculpt-undo');
      if (undo) undo.disabled = busy || !added.length;
      const clear = el('flat-sculpt-clear');
      if (clear) clear.disabled = busy || !allMarks().length;
    }

    function setPlacing(on) {
      placing = Boolean(on) && open();
      const button = el('flat-sculpt-place');
      if (button) {
        button.setAttribute('aria-pressed', placing ? 'true' : 'false');
        button.textContent = placing ? t('Stop placing marks') : t('Place marks');
      }
      doc.body?.classList?.toggle('flat-sculpt-placing', placing);
      renderHeightControls();
    }

    function renderHeightControls(refresh = false) {
      if (!preview()) return;
      levelPalette ||= preview().createLevelPalette(el('flat-sculpt-levels'), {
        t, worldId: () => world?.id,
        target: () => preview().readMeasure(el('flat-sculpt-target'), 200),
        choose: height => preview().measureInput(el('flat-sculpt-target'), 'length-m', height, -12000, 12000),
        say: status,
      });
      const modeName = el('flat-sculpt-mode').value;
      const measured = modeName === 'landform' || modeName === 'island_outline';
      const height = ['raise', 'lower'].includes(modeName);
      const mode = el('flat-sculpt-height-mode');
      if (!mode.options.length || refresh) {
        const value = mode.value || 'relative';
        mode.innerHTML = preview().heightModeOptions(t);
        mode.value = value;
      }
      const relative = mode.value === 'relative';
      el('flat-sculpt-height-mode-field').hidden = !height;
      el('flat-sculpt-amount-field').hidden = height && !relative;
      el('flat-sculpt-target-field').hidden = !height || relative;
      el('flat-sculpt-levels').hidden = !height || relative || !open();
      el('flat-sculpt-pick-hint').hidden = !height || !placing;
      el('flat-sculpt-radius')?.closest('label') && (el('flat-sculpt-radius').closest('label').hidden = measured);
      el('flat-sculpt-landform-field').hidden = modeName !== 'landform';
      el('flat-sculpt-island-field').hidden = modeName !== 'island_outline';
      el('flat-sculpt-blend-field').hidden = modeName !== 'landform';
      el('flat-sculpt-scale-field').hidden = modeName !== 'island_outline';
      el('flat-sculpt-turn-field').hidden = !measured;
      el('flat-sculpt-opacity-field').hidden = !measured;
      el('flat-sculpt-jitter-field').hidden = !measured;
      el('flat-sculpt-measured-note').hidden = !measured;
      el('flat-sculpt-source-note').hidden = !measured;
      fillMeasuredLists();
      for (const [id, kind, fallback, min, max] of [
        ['radius', 'distance-km', 300, 10, 5000],
        ['amount', 'length-m', 800, 10, 6000],
        ['target', 'length-m', 200, -12000, 12000],
      ]) {
        const input = el(`flat-sculpt-${id}`);
        preview().measureInput(input, kind, preview().readMeasure(input, fallback), min, max);
      }
      levelPalette.sync(refresh);
    }

    function kindName(kind) {
      if (kind === 'crater') return t('Crater');
      if (kind === 'caldera') return t('Caldera');
      if (kind === 'fjord') return t('Fjord');
      if (kind === 'delta') return t('Delta');
      if (kind === 'atoll') return t('Atoll');
      if (kind === 'mesa') return t('Mesa');
      if (kind === 'canyon') return t('Canyon');
      if (kind === 'volcano') return t('Volcano');
      if (kind === 'ice') return t('Ice sheet');
      if (kind === 'rift') return t('Rift');
      if (kind === 'range') return t('Range');
      if (kind === 'plateau') return t('Plateau');
      return t('Landform');
    }

    function fillMeasuredLists() {
      const library = globalThis.AtlasLandformLibrary;
      const landforms = el('flat-sculpt-landform');
      const islands = el('flat-sculpt-island');
      if (!library || !landforms || landforms.options.length) return;
      const order = ['crater', 'caldera', 'fjord', 'delta', 'atoll', 'mesa', 'canyon',
        'volcano', 'ice', 'rift', 'range', 'plateau'];
      const groups = new Map();
      for (const item of library.landforms || []) {
        const kind = order.includes(item.kind) ? item.kind : 'other';
        if (!groups.has(kind)) groups.set(kind, []);
        groups.get(kind).push(item);
      }
      for (const kind of [...order, 'other']) {
        const items = groups.get(kind);
        if (!items?.length) continue;
        const group = doc.createElement('optgroup');
        group.label = kindName(kind);
        for (const item of items) {
          const option = doc.createElement('option');
          option.value = item.id;
          option.textContent = item.name;
          group.append(option);
        }
        landforms.append(group);
      }
      for (const item of library.islands || []) {
        const option = doc.createElement('option');
        option.value = item.id;
        option.textContent = item.name;
        islands.append(option);
      }
    }

    function measuredBox(mark) {
      if (mark.mode !== 'landform' && mark.mode !== 'island_outline') return null;
      if (Number(mark.width_km) > 0 && Number(mark.height_km) > 0) {
        return { width: Number(mark.width_km), height: Number(mark.height_km),
          bearing: Number(mark.bearing_deg) || 0, ring: null, scale: Number(mark.scale) || 1 };
      }
      const library = globalThis.AtlasLandformLibrary;
      if (!library) return null;
      if (mark.mode === 'landform') {
        const entry = (library.landforms || []).find(item => item.id === mark.landform);
        if (!entry) return null;
        return { width: entry.width_km, height: entry.height_km,
          bearing: Number(mark.bearing_deg) || 0, ring: null, scale: 1 };
      }
      const entry = (library.islands || []).find(item => item.id === mark.island);
      if (!entry) return null;
      const scale = Number(mark.scale) || 1;
      return { width: entry.width_km * scale, height: entry.height_km * scale,
        bearing: Number(mark.bearing_deg) || 0, ring: entry.ring, scale };
    }

    function measuredShape(east, north, box, mark) {
      const turn = (box.bearing || 0) * Math.PI / 180;
      const ct = Math.cos(turn);
      const st = Math.sin(turn);
      const points = box.ring
        ? box.ring.map(point => [point[0] * box.scale, point[1] * box.scale])
        : [[-box.width / 2, -box.height / 2], [box.width / 2, -box.height / 2],
          [box.width / 2, box.height / 2], [-box.width / 2, box.height / 2]];
      const polygon = doc.createElementNS('http://www.w3.org/2000/svg', 'polygon');
      polygon.setAttribute('points', points.map(([right, up]) => {
        const x = east + right * ct + up * st;
        const y = -(north + up * ct - right * st);
        return `${x},${y}`;
      }).join(' '));
      return polygon;
    }

    function brush() {
      const mode = el('flat-sculpt-mode')?.value;
      if (mode === 'landform' || mode === 'island_outline') {
        const opacity = Number(el('flat-sculpt-opacity')?.value);
        const jitter = Number(el('flat-sculpt-jitter')?.value);
        const scale = Number(el('flat-sculpt-scale')?.value);
        return {
          mode, radius_km: 10, amount_m: 0,
          landform: mode === 'landform' ? el('flat-sculpt-landform')?.value : undefined,
          island: mode === 'island_outline' ? el('flat-sculpt-island')?.value : undefined,
          bearing_deg: Number(el('flat-sculpt-turn')?.value) || 0,
          strength: Number.isFinite(opacity) ? opacity : 1,
          jitter: Number.isFinite(jitter) ? jitter : 0,
          jitter_seed: (Date.now() & 0x7fffffff) || 1,
          stamp_blend: el('flat-sculpt-blend')?.value || 'replace',
          scale: Number.isFinite(scale) ? scale : 1,
        };
      }
      const radius = preview().readMeasure(el('flat-sculpt-radius'), 300);
      const amount = preview().readMeasure(el('flat-sculpt-amount'), 800);
      return {
        mode: MODES.includes(mode) ? mode : 'raise',
        radius_km: Number.isFinite(radius) && radius > 0 ? radius : 300,
        amount_m: Number.isFinite(amount) && amount > 0 ? amount : 800,
        ...(['raise', 'lower'].includes(mode) ? preview().heightTargetFields(
          el('flat-sculpt-height-mode').value, preview().readMeasure(el('flat-sculpt-target'), 200)) : {}),
      };
    }

    function onPointerDown(event) {
      pressed = placing ? { x: event.clientX, y: event.clientY } : null;
    }

    function onPointerMove(event) {
      if (!placing || !open()) {
        if (hover) { hover = null; renderMarks(); }
        return;
      }
      const mode = el('flat-sculpt-mode')?.value;
      if (mode !== 'landform' && mode !== 'island_outline') {
        if (hover) { hover = null; renderMarks(); }
        return;
      }
      const image = el('active-map-img');
      const rect = image && geometry()?.geoRectForImage?.(image, null, event);
      const point = rect && geometry().pointToLatLon(rect, event.clientX, event.clientY);
      hover = point ? { ...brush(), lat: point.lat, lon: point.lon } : null;
      renderMarks();
    }

    /* A click on the map while placing marks puts one down there instead of
       opening the cell inspector. */
    async function onClick(event) {
      if (!placing || !open() || win.AtlasMapInteractions?.mapEventTargetsInterface(event)) return;
      const image = el('active-map-img');
      if (!image || !event.target?.closest?.('#map-viewport')) return;
      if (pressed && Math.hypot(event.clientX - pressed.x, event.clientY - pressed.y) > CLICK_SLOP_PX) return;
      const rect = geometry()?.geoRectForImage?.(image, null, event);
      const point = rect && geometry().pointToLatLon(rect, event.clientX, event.clientY);
      if (!point) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      if (event.altKey && ['raise', 'lower'].includes(el('flat-sculpt-mode').value)) {
        const id = world.id;
        try {
          const url = `/api/worlds/${encodeURIComponent(id)}/cell?${new URLSearchParams(point)}`;
          const response = await win.fetch(url);
          const cell = await response.json();
          if (id !== world?.id || !placing) return;
          const height = cell.surface?.elevation_m;
          if (!response.ok || cell.surface?.kind === 'void' || !Number.isFinite(height)) throw new Error();
          const mode = el('flat-sculpt-height-mode');
          if (mode.value === 'relative') mode.value = 'set';
          preview().measureInput(el('flat-sculpt-target'), 'length-m', height, -12000, 12000);
          renderHeightControls();
          status(t('Target height {height}', { height: Units.format('length-m', height) }));
        } catch (_) {
          if (id === world?.id) status(t('The ground under the brush could not be read.'), 'error');
        }
        return;
      }
      added.push({ ...brush(), lat: point.lat, lon: point.lon });
      renderMarks();
    }

    function comparisonSubmission() {
      if (!open()) return null;
      return { world_id: world.id, active_revision: world.active_revision || 'legacy',
        override_strategy: 'replace', overrides: { flat_sculpt: allMarks().map(markRequest) } };
    }

    async function rebuild() {
      if (!open() || busy) return;
      busy = true;
      renderMarks();
      status(t('Starting the rebuild…'));
      const worldId = world.id;
      try {
        const response = await win.fetch(`/api/worlds/${encodeURIComponent(worldId)}/flat-sculpt`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ marks: allMarks().map(markRequest),
            active_revision: world.active_revision ?? null }),
        });
        let body = {};
        try { body = await response.json(); } catch (_error) { body = {}; }
        if (!response.ok) {
          status(say(body.i18n?.error, body.error) || t('The flat world could not be rebuilt.'), 'error');
          return;
        }
        setPlacing(false);
        status(t('Rebuilding the flat world…'));
        bridge()?.attachJob?.(body.world_id || worldId, {
          kind: 'generation',
          startText: t('Rebuilding the flat world…'),
          subtitle: t('Flat world (experimental)'),
          doneText: t('The flat world is rebuilt with your marks.'),
          onComplete: () => bridge()?.reloadWorld?.(worldId),
        });
      } catch (_error) {
        status(t('The flat world could not be rebuilt.'), 'error');
      } finally {
        busy = false;
        renderMarks();
      }
    }

    function openFoldedBelt() {
      if (!card?.ringworld || el('folded-belt')) return;
      const [width, height] = card.sheet_km;
      const rows = Math.ceil(height / 2000);
      const side = height / rows;
      const columns = Math.ceil(width / side);
      const dialog = doc.createElement('dialog');
      dialog.id = 'folded-belt';
      dialog.className = 'flat-world-dialog folded-belt';
      dialog.setAttribute('aria-labelledby', 'folded-belt-title');
      const header = doc.createElement('header');
      header.className = 'panel-title-row';
      const title = doc.createElement('h2');
      title.id = 'folded-belt-title';
      title.textContent = t('Folded belt');
      function button(label, tip, action) {
        const control = doc.createElement('button');
        control.type = 'button';
        control.textContent = t(label);
        control.title = t(tip);
        control.className = 'btn btn-ghost';
        control.addEventListener('click', action);
        return control;
      }
      header.append(title, button('Close', 'Return to the world map.', () => dialog.close()));
      const note = doc.createElement('p');
      note.textContent = t('Follow the belt from left to right across each line. Select a sector to edit on the map or generate finer detail.');
      const sectors = doc.createElement('div');
      sectors.className = 'belt-sectors';
      const toolbar = doc.createElement('div');
      toolbar.className = 'ringworld-toolbar';
      const status = doc.createElement('output');
      let selected;
      let active;
      const focusMap = button('Open on map', 'Zoom the world map to the selected sector.', () => {
        const rect = geometry()?.geoRectInLayout(el('active-map-img'), null);
        const stage = el('map-container');
        if (!rect || !stage || !selected) return;
        const centre = win.AtlasMapProjection?.centreLongitude?.() || 0;
        const x = ((selected.lon - centre + 540) % 360) / 360;
        const point = {x: rect.left + rect.width * x, y: rect.top + rect.height * (0.5 - selected.lat / 180)};
        dialog.close();
        win.AtlasEditorBridge.frameMapPoint(point, Math.max(1, Math.min(
          stage.clientWidth / (rect.width * selected.width / width),
          stage.clientHeight / (rect.height * selected.height / height))));
      });
      const detail = button('Choose sector detail', 'Create a region map of the selected sector for a closer look.', async () => {
        if (!selected || detail.disabled) return;
        detail.disabled = true;
        const extent = selected;
        try {
          const region = await win.AtlasRegionMaps.instance.make(extent);
          if (!dialog.open) return;
          if (!region) {
            status.textContent = el('region-maps-status')?.textContent || t('That region could not be made.');
            return;
          }
          dialog.close();
          if (el('continents-panel').classList.contains('hidden')) el('btn-continents').click();
          const card = el('region-maps-body').querySelector('[data-region-map="' + CSS.escape(region.id) + '"]');
          card?.scrollIntoView({block: 'nearest'});
          card?.querySelector('button')?.focus({preventScroll: true});
        } catch {
          if (dialog.open) status.textContent = t('That region could not be made.');
        } finally {
          detail.disabled = false;
        }
      });
      toolbar.append(status, focusMap, detail);
      const ringPart = card?.ring_system?.active_ring_id
        ? '&ring=' + encodeURIComponent(card.ring_system.active_ring_id) : '';
      const url = '/api/worlds/' + encodeURIComponent(world.id) + '/file/maps/relief.png?rev='
        + encodeURIComponent(world.active_revision || '') + ringPart;
      for (let col = 0; col < columns; col++) {
        const stack = doc.createElement('div');
        stack.className = 'belt-column';
        const sectorWidth = Math.min(side, width - col * side);
        stack.style.setProperty('--column-share', String(sectorWidth / side));
        for (let row = 0; row < rows; row++) {
          const extent = {kind: 'centre', lat: 90 - 180 * (row + 0.5) / rows,
            lon: -180 + 360 * (col * side + sectorWidth / 2) / width,
            width: sectorWidth, height: side, unit: 'km'};
          const label = t('Sector {column} · {row}', {column: col + 1, row: row + 1});
          const tile = button('', 'Select this sector to inspect its size or open it on the map.', () => {
            active?.setAttribute('aria-pressed', 'false');
            tile.setAttribute('aria-pressed', 'true');
            selected = extent;
            active = tile;
            status.textContent = label + ' · ' + t('{width} × {height}', {width: Units.format('distance-km', sectorWidth), height: Units.format('distance-km', side)});
          });
          tile.className = 'belt-sector';
          tile.setAttribute('aria-pressed', 'false');
          tile.setAttribute('aria-label', label);
          const caption = doc.createElement('span');
          caption.textContent = (col + 1) + ' · ' + (row + 1);
          tile.append(caption);
          tile.style.backgroundImage = 'url("' + url + '")';
          tile.style.backgroundSize = (100 * width / sectorWidth) + '% ' + (100 * rows) + '%';
          tile.style.backgroundPosition = (100 * col * side / (width - sectorWidth)) + '% '
            + (rows === 1 ? 0 : 100 * row / (rows - 1)) + '%';
          stack.append(tile);
          if (!active) tile.click();
        }
        sectors.append(stack);
      }
      dialog.append(header, note, toolbar, sectors);
      dialog.addEventListener('close', () => dialog.remove(), {once: true});
      doc.body.append(dialog);
      dialog.showModal();
    }

    function skySaved(id, setup) {
      if (world?.id !== id || !card || card.ringworld || card.torus) return;
      const count = setup.moons.length;
      if (count === (card.moon_count || 0)) return;
      if (count) card.moon_count = count;
      else delete card.moon_count;
      renderCard();
    }

    /* Called as any world opens (app-library.js openWorldNow). */
    function worldOpened(record, openMeta = {}) {
      const previousId = world?.id;
      const previousRevision = world?.active_revision;
      const previousRingId = card?.ring_system?.active_ring_id || null;
      const flat = record?.flat_world || null;
      const sheet = flat ? sheetOf(flat) : null;
      systemWorld = record?.ring_system ? record : null;
      world = flat && sheet ? record : null;
      card = world ? flat : null;
      const nextRingId = card?.ring_system?.active_ring_id || null;
      const folded = el('ringworld-folded-view');
      if (folded) folded.hidden = !card?.ringworld;
      const doughnut = el('torus-doughnut-view');
      if (doughnut) doughnut.hidden = !card?.torus;
      putAway = world ? storedPutAway() : false;
      undoClose = false;
      saved = world ? [...(flat.sculpt?.marks || [])] : [];
      added = [];
      win.AtlasRebuildDrafts?.placePanel?.();
      if (previousId !== world?.id || previousRevision !== world?.active_revision || previousRingId !== nextRingId) {
        const foldedView = el('folded-belt');
        if (foldedView?.open) foldedView.close();
        win.AtlasRebuildDrafts?.worldChanged?.();
      }
      globalThis.AtlasFlatSheet = world ? sheet : null;
      doc.body?.classList?.toggle('flat-world-open', Boolean(world));
      if (playing && (previousId !== world?.id || previousRingId !== nextRingId)) setPlaying(false);
      if (!world) {
        setPlacing(false);
        const night = el('flat-night-overlay');
        if (night) night.hidden = true;
      }
      useScale(Boolean(world));
      win.AtlasRingSystemView?.instance?.worldOpened?.(systemWorld || world, card, {
        fresh: openMeta.fresh ?? (previousId !== (systemWorld?.id || world?.id)),
        changedWorld: openMeta.changedWorld ?? (previousId !== (systemWorld?.id || world?.id)),
        changedRing: openMeta.changedRing ?? (previousId === (systemWorld?.id || world?.id) && previousRingId !== nextRingId),
      });
      renderCard();
      renderHeightControls(true);
      win.AtlasMapScale?.instance?.schedule?.();
      win.AtlasFlatWorld3d?.instance?.worldOpened?.(world, card);
      win.AtlasTorusMap?.instance?.worldOpened?.(world, card);
      win.AtlasSlopeDetailCurve?.instance?.worldOpened?.(world, card);
    }

    function onSystemViewClosed() {
      if (open()) renderCard();
    }

    function init() {
      for (const id of ['flat-sculpt-mode', 'flat-sculpt-height-mode']) {
        el(id)?.addEventListener('change', () => renderHeightControls());
      }
      win.addEventListener?.('atlas:preferences-changed', () => renderHeightControls());
      win.addEventListener?.('atlas:interface-language-changed', () => {
        const landforms = el('flat-sculpt-landform');
        const islands = el('flat-sculpt-island');
        if (landforms) landforms.replaceChildren();
        if (islands) islands.replaceChildren();
        renderHeightControls();
      });
      doc.addEventListener?.('cartovox:map-turned', () => {
        if (card?.ringworld || card?.torus) { renderMarks(); renderNight(); }
      });
      el('ringworld-folded-view')?.addEventListener('click', openFoldedBelt);
      el('flat-sculpt-place')?.addEventListener('click', () => setPlacing(!placing));
      el('flat-sculpt-undo')?.addEventListener('click', () => {
        added.pop();
        renderMarks();
      });
      el('flat-sculpt-clear')?.addEventListener('click', () => {
        saved = [];
        added = [];
        renderMarks();
      });
      el('flat-sculpt-rebuild')?.addEventListener('click', () => rebuild());
      el('ring-fit')?.addEventListener('click', () => el('btn-zoom-reset')?.click());
      for (const key of ['ring-preview', 'ring-preview-undo']) {
        el(key)?.addEventListener('click', () => {
          setPutAway(false);
          el('btn-close-flat-world')?.focus?.({ preventScroll: true });
        });
      }
      el('btn-close-flat-world')?.addEventListener('click', () => setPutAway(true));
      el('btn-toggle-flat-world')?.addEventListener('click', () => {
        const sysView = win.AtlasRingSystemView?.instance;
        if (sysView?.isOpen?.()) {
          const shown = doc.body?.classList?.contains('ring-system-card-over');
          setPutAway(shown);
          return;
        }
        setPutAway(!putAway);
      });
      el('flat-world-card')?.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || event.defaultPrevented) return;
        event.preventDefault();
        setPutAway(true);
      });
      el('flat-night-show')?.addEventListener('change', () => {
        if (!el('flat-night-show').checked && playing) setPlaying(false);
        renderNight();
      });
      el('flat-night-play')?.addEventListener('click', () => setPlaying(!playing));
      // Export animation: the same night through one cycle over the relief
      // map, encoded by the server (world/animation_exports.py ring-night).
      const Animations = win.AtlasAnimationExports;
      nightExport = Animations?.create({ document: doc, window: win, fetch: (...args) => win.fetch(...args),
        id: 'ring-night-animation-export', source: () => ({ kind: 'ring-night', world_id: world?.id || '' }) });
      nightExport?.init();
      for (const id of ['flat-night-month', 'flat-night-hour']) {
        // The readout follows the slider; the picture is asked for once it
        // rests (a ring's night is drawn here, so it follows at once).
        el(id)?.addEventListener('input', () => {
          if (card?.ringworld) { renderNight(); return; }
          const line = el('flat-night-status');
          if (line) line.textContent = t('Month {month}, {time} on the north edge', {
            month: (Number(el('flat-night-month')?.value) || 0) + 1, time: nightClock() });
        });
        el(id)?.addEventListener('change', () => renderNight());
      }
      const viewport = el('map-viewport');
      viewport?.addEventListener('pointerdown', onPointerDown, true);
      viewport?.addEventListener('pointermove', onPointerMove, true);
      viewport?.addEventListener('click', onClick, true);
      globalThis.AtlasLandformLibraryReady?.then(() => { if (open()) fillMeasuredLists(); });
      const image = el('active-map-img');
      image?.addEventListener('load', () => {
        if (!open()) return;
        renderDownload();
        renderMarks();
        renderNight();
      });
      win.addEventListener?.('resize', () => {
        if (!open()) return;
        renderMarks();
        renderNight();
      });
      win.addEventListener?.('atlas:interface-language-changed', () => {
        if (open() || systemWorld) renderCard();
        renderHeightControls(true);
      });
    }

    return Object.freeze({
      init, worldOpened, selectRing, skySaved, rebuild, setPlacing, comparisonSubmission,
      switchRing: selectRing, onSystemViewClosed, worldId: () => world?.id,
      opened: () => ({ world, card }),
      workshopRecipe: () => (card?.workshop && card?.ring_system
        ? { ...card.workshop, ring_system: card.ring_system } : card?.workshop),
      state: () => ({ open: open(), putAway, placing, busy, saved: [...saved], added: [...added] }),
    });
  }

  const api = { create, facts, sheetOf, markRequest };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = create(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));
