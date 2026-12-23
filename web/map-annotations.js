/* CartoVox map annotations: one way to draw an author's mark on a map.

   Campaign tracks and regions, regional-project pins and routes, and
   Chronicle events are all the same thing on a map -- a point, a line, an
   area or a disc with a title, a colour and a visibility flag -- and the
   server already agrees (world/annotations.py). Each surface nonetheless
   grew its own projection arithmetic, its own dateline split, its own
   polyline markup and its own handle stride. This module is the one place
   those decisions live on the client: project a coordinate, split a path
   at the seam, and emit the SVG for any shape with the class names each
   surface already styles. The surfaces keep their own state, tools and
   editing; they stop keeping their own geometry.

   Everything here is pure: it takes coordinates and returns strings or
   numbers, so it runs under node in the tests and never touches the page. */
(function attachAtlasMapAnnotations(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapAnnotations = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function mapAnnotationsModule() {
  'use strict';

  const PLATE_WIDTH = 1000;
  const PLATE_HEIGHT = 500;
  const DEFAULT_COLOUR = '#e4b85f';
  const HANDLE_TARGET = 10;

  /* The custom properties each surface's stylesheet reads; a mark sets one
     inline. Written as declarations so the stylesheet audit can see that the
     variables the CSS consumes are set somewhere. */
  const COLOUR_VARIABLES = Object.freeze({
    campaignPin: '--campaign-colour:',
    track: '--track-colour:',
    route: '--route-colour:',
    pin: '--pin-colour:',
    event: '--event-colour:',
    region: '--region-colour:',
  });

  function colourStyle(name, colour) {
    if (!name) return '';
    return ` style="${String(name).replace(/:$/, '')}:${colour}"`;
  }

  function escapeText(value) {
    return String(value ?? '')
      .replaceAll('&', '&amp;').replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;').replaceAll('"', '&quot;');
  }

  /* A whole-world plate: longitude across, latitude down on the
     simulation's own sheet, or wherever the world's presentation
     projection puts the point when one is active. */
  function projectWorld(lon, lat) {
    const projection = typeof globalThis !== 'undefined' ? globalThis.AtlasMapProjection : null;
    if (projection?.isActive?.()) {
      const fraction = projection.activeToFraction(lon, lat);
      return Number.isFinite(fraction.x) && Number.isFinite(fraction.y)
        ? { x: fraction.x * PLATE_WIDTH, y: fraction.y * PLATE_HEIGHT } : null;
    }
    return {
      x: (Number(lon) + 180) / 360 * PLATE_WIDTH,
      y: (90 - Number(lat)) / 180 * PLATE_HEIGHT,
    };
  }

  /* A stationary plate shares the map's projection maths without inheriting
     the World camera's current lens or turn. */
  function plateProjector(id, lens = globalThis.AtlasMapProjection) {
    if (!lens || id === 'equirectangular') {
      return (lon, lat) => ({x: (lon + 180) / 360 * PLATE_WIDTH, y: (90 - lat) / 180 * PLATE_HEIGHT});
    }
    const project = (lon, lat) => {
      const {x, y} = lens.toFraction(id, lon, lat);
      return Number.isFinite(x) && Number.isFinite(y) ? {x: x * PLATE_WIDTH, y: y * PLATE_HEIGHT} : null;
    };
    if (lens.isAtlasProjection?.(id)) project.lineRuns = points => lens.lineRuns(id, points);
    project.splitStep = (...points) => lens.splitStep(id, ...points);
    project.ringPieces = points => lens.ringPieces(id, points);
    return project;
  }

  /* A flat world's sheet at its own proportions: a ring is long, a globe's
     sheet two by one. `width` and `height` are the plate's units. */
  function sheetProjector(width, height) {
    const project = (lon, lat) => ({x: (Number(lon) + 180) / 360 * width, y: (90 - Number(lat)) / 180 * height});
    return Object.assign(project, {width, height});
  }

  /* One face of a disc on its square (web/continent-maps.js discSheet),
     `size` units a side. A place on the other face or past the rim is
     nowhere on it; a line ends on the rim, and an area is cut along it. */
  function discProjector(sheet, disc, size) {
    const project = (lon, lat) => {
      const at = sheet.toFraction(disc, Number(lat), Number(lon));
      return at ? {x: at.x * size, y: at.y * size} : null;
    };
    return Object.assign(project, {width: size, height: size,
      lineRuns: points => sheet.lineRuns(disc, points), ringPieces: points => sheet.ringPieces(disc, points)});
  }

  /* A projector for a regional window [south, north, west, east]; a point
     outside the window projects to null, as the regional surfaces expect. */
  function windowProjector(bounds) {
    const [south, north, west, east] = Array.isArray(bounds) ? bounds : [];
    if (![south, north, west, east].every(Number.isFinite)) return () => null;
    return (lon, lat) => {
      let adjusted = Number(lon);
      while (adjusted < west) adjusted += 360;
      while (adjusted > east) adjusted -= 360;
      if (adjusted < west - 1e-6 || adjusted > east + 1e-6
          || lat < south || lat > north) return null;
      return {
        x: (adjusted - west) / Math.max(0.001, east - west) * PLATE_WIDTH,
        y: (north - Number(lat)) / Math.max(0.001, north - south) * PLATE_HEIGHT,
      };
    };
  }

  /* Split a coordinate list where it crosses the seam, projecting each
     vertex. A run that projects to null (off a regional window) also ends
     the segment, so a route leaving the window is drawn up to its edge. */
  function segments(coordinates, project = projectWorld) {
    const out = [];
    let current = [];
    let previousLon = null;
    // A butterfly's or the icosahedron's cuts part a whole-world line
    // wherever it steps between faces the sheet has parted, however close
    // the jump looks: the run is drawn up to the lobe's edge and on from
    // the next one's, never across the sky between them.
    const lens = typeof globalThis !== 'undefined' ? globalThis.AtlasMapProjection : null;
    const lineRuns = project.lineRuns || (project === projectWorld
      && lens?.isActive?.() && lens.isAtlasProjection?.(lens.activeId?.()) ? lens.activeLineRuns : null);
    if (lineRuns) return lineRuns(coordinates).map(run => run.map(({ lon, lat }) => ({ ...project(lon, lat), lon, lat })));
    const splitStep = project.splitStep
      || (project === projectWorld && lens?.isActive?.() ? lens.activeSplitStep : null);
    (coordinates || []).forEach((point, index) => {
      const lon = Number(point?.[0]);
      const lat = Number(point?.[1]);
      const projected = Number.isFinite(lon) && Number.isFinite(lat) ? project(lon, lat) : null;
      const last = current[current.length - 1];
      if (splitStep && last && projected) {
        for (const [before, after] of splitStep(last.lon, last.lat, lon, lat)) {
          current.push({ ...project(before.lon, before.lat), lon: before.lon, lat: before.lat, index });
          if (current.length > 1) out.push(current);
          current = [{ ...project(after.lon, after.lat), lon: after.lon, lat: after.lat, index }];
        }
      }
      const tail = current[current.length - 1];
      // A run breaks at the seam, at the window's edge, or on any jump of
      // more than half the plate, which is what every surface already did.
      const crossesSeam = previousLon !== null && Math.abs(lon - previousLon) > 180;
      const jumps = Boolean(tail && projected) && Math.abs(projected.x - tail.x) > (project.width || PLATE_WIDTH) / 2;
      if (crossesSeam || jumps || !projected) {
        if (current.length > 1) out.push(current);
        current = [];
      }
      if (projected) current.push({ ...projected, lon, lat, index });
      previousLon = Number.isFinite(lon) ? lon : previousLon;
    });
    if (current.length > 1) out.push(current);
    return out;
  }

  /* A filled area's ring as the pieces it is drawn in, each a list of
     {x, y}: on a whole-world butterfly or icosahedron sheet clipped to each
     face it reaches (map-projection.js ringPieces), so an area over a cut
     is filled up to the lobes' edges and never as one ring spanning the
     gap; elsewhere the points as they are, split at the seam as a line is. */
  function ringRuns(coordinates, project = projectWorld) {
    const lens = typeof globalThis !== 'undefined' ? globalThis.AtlasMapProjection : null;
    const ringPieces = project.ringPieces
      || (project === projectWorld && lens?.isActive?.() ? lens.activeRingPieces : null);
    const pieces = ringPieces?.(coordinates || []);
    if (pieces) {
      return pieces.filter(piece => piece.length >= 3)
        .map(piece => piece.map(([x, y]) => ({ x: x * (project.width || PLATE_WIDTH), y: y * (project.height || PLATE_HEIGHT) })));
    }
    return segments(coordinates, project);
  }

  function pointsAttribute(points) {
    return points.map(point => `${point.x.toFixed(2)},${point.y.toFixed(2)}`).join(' ');
  }

  /* The vertices that get a drag handle: the ends and every nth vertex, so
     a thousand-point route offers about ten handles rather than a thousand. */
  function handleIndexes(count, target = HANDLE_TARGET) {
    const total = Math.max(0, Number(count) || 0);
    if (!total) return [];
    const stride = Math.max(1, Math.ceil(total / target));
    const rows = [];
    for (let index = 0; index < total; index += 1) {
      if (index === 0 || index === total - 1 || index % stride === 0) rows.push(index);
    }
    return rows;
  }

  /* A polyline (or area) with a shadow stroke under a coloured stroke, in
     the class vocabulary of the calling surface:
       { line, shadow, colourVar, colour, title, closed }
     ``colourVar`` is the full custom property name, e.g. '--track-colour',
     so the stylesheet audit can see which variables the surfaces set. */
  function pathMarkup(coordinates, style = {}, project = projectWorld) {
    const colour = escapeText(style.colour || DEFAULT_COLOUR);
    const colourVar = colourStyle(style.colourVar, colour);
    const title = style.title ? `<title>${escapeText(style.title)}</title>` : '';
    const runs = style.closed ? ringRuns(coordinates, project) : segments(coordinates, project);
    return runs.map(points => {
      const value = pointsAttribute(points);
      if (style.closed && points.length >= 3) {
        return `<polygon class="${escapeText(style.line || '')}"${colourVar} points="${value}">${title}</polygon>`;
      }
      const shadow = style.shadow
        ? `<polyline class="${escapeText(style.shadow)}" points="${value}"></polyline>` : '';
      return `${shadow}<polyline class="${escapeText(style.line || '')}"${colourVar} points="${value}">${title}</polyline>`;
    }).join('');
  }

  /* Drag handles along a path, carrying the attributes the surface's own
     pointer handlers already look for:
       { className, attributes: {name: value}, indexAttribute, title, radius } */
  function handleMarkup(coordinates, style = {}, project = projectWorld) {
    const wanted = new Set(handleIndexes((coordinates || []).length, style.target));
    const attributes = Object.entries(style.attributes || {})
      .map(([name, value]) => ` ${name}="${escapeText(value)}"`).join('');
    const radius = Number.isFinite(Number(style.radius)) ? Number(style.radius) : 5.5;
    const title = style.title ? `<title>${escapeText(style.title)}</title>` : '';
    return (coordinates || []).map((point, index) => {
      if (!wanted.has(index)) return '';
      const projected = project(Number(point?.[0]), Number(point?.[1]));
      if (!projected) return '';
      const indexAttribute = style.indexAttribute ? ` ${style.indexAttribute}="${index}"` : '';
      return `<circle class="${escapeText(style.className || '')}"${attributes}${indexAttribute} cx="${projected.x.toFixed(2)}" cy="${projected.y.toFixed(2)}" r="${radius}">${title}</circle>`;
    }).join('');
  }

  /* A point mark: a group translated to the place with a disc, an optional
     label and a hover title:
       { className, colourVar, colour, radius, label, labelOffset, title, attributes, icon }
     ``icon`` names a pin icon (web/pin-icons.js), drawn in the disc when
     that set has loaded. */
  function iconGlyph(icon) {
    const icons = globalThis.AtlasPinIcons
      || (typeof module !== 'undefined' && module.exports ? require('./pin-icons.js') : null);
    const glyph = icon && icons ? icons.glyph(icon) : '';
    return glyph ? `<g class="map-pin-glyph">${glyph}</g>` : '';
  }

  function pointMarkup(lon, lat, style = {}, project = projectWorld) {
    const projected = project(Number(lon), Number(lat));
    if (!projected) return '';
    const colour = escapeText(style.colour || DEFAULT_COLOUR);
    const colourVar = colourStyle(style.colourVar, colour);
    const attributes = Object.entries(style.attributes || {})
      .map(([name, value]) => ` ${name}="${escapeText(value)}"`).join('');
    const radius = Number.isFinite(Number(style.radius)) ? Number(style.radius) : 5;
    const offset = Number.isFinite(Number(style.labelOffset)) ? Number(style.labelOffset) : radius + 4;
    const label = style.label
      ? `<text x="${offset}" y="4">${escapeText(style.label)}</text>` : '';
    const title = style.title ? `<title>${escapeText(style.title)}</title>` : '';
    // A short mark inside the dot (a Chronicle event's number).
    const badge = style.badge != null && style.badge !== ''
      ? `<text class="point-badge" text-anchor="middle" dominant-baseline="central">${escapeText(style.badge)}</text>` : '';
    return `<g class="${escapeText(style.className || '')}"${attributes}${colourVar} transform="translate(${projected.x.toFixed(2)} ${projected.y.toFixed(2)})"><circle r="${radius}"></circle>${iconGlyph(style.icon)}${badge}${label}${title}</g>`;
  }

  /* Any shape in the server's common form: {kind, points, radius_km}. */
  function shapeMarkup(shape, style = {}, project = projectWorld, radiusKm = 6371) {
    if (!shape || !Array.isArray(shape.points) || !shape.points.length) return '';
    const kind = String(shape.kind || 'point');
    if (kind === 'point') {
      const [lon, lat] = shape.points[0];
      return pointMarkup(lon, lat, style, project);
    }
    if (kind === 'circle') {
      const [lon, lat] = shape.points[0];
      const projected = project(Number(lon), Number(lat));
      if (!projected) return '';
      // A disc's radius in plate units: kilometres along a meridian, which is
      // the honest size at the centre latitude of an equirectangular sheet.
      const kmPerUnit = Math.PI * radiusKm / PLATE_HEIGHT;
      const r = Math.max(2, Number(shape.radius_km || 0) / kmPerUnit);
      const colour = escapeText(style.colour || DEFAULT_COLOUR);
      const colourVar = colourStyle(style.colourVar, colour);
      const title = style.title ? `<title>${escapeText(style.title)}</title>` : '';
      return `<circle class="${escapeText(style.className || style.line || '')}"${colourVar} cx="${projected.x.toFixed(2)}" cy="${projected.y.toFixed(2)}" r="${r.toFixed(2)}">${title}</circle>`;
    }
    return pathMarkup(shape.points, { ...style, closed: kind === 'area' }, project);
  }

  /* ---- measurement, so every mark can say how big it is ---------------- */

  function haversineKm(a, b, radiusKm = 6371) {
    const toRad = Math.PI / 180;
    const [lon1, lat1] = a.map(Number);
    const [lon2, lat2] = b.map(Number);
    const dLat = (lat2 - lat1) * toRad;
    const dLon = (lon2 - lon1) * toRad;
    const h = Math.sin(dLat / 2) ** 2
      + Math.cos(lat1 * toRad) * Math.cos(lat2 * toRad) * Math.sin(dLon / 2) ** 2;
    return 2 * radiusKm * Math.asin(Math.min(1, Math.sqrt(h)));
  }

  function lengthKm(coordinates, radiusKm = 6371) {
    const points = (coordinates || []).filter(point =>
      Number.isFinite(Number(point?.[0])) && Number.isFinite(Number(point?.[1])));
    let total = 0;
    for (let index = 1; index < points.length; index += 1) {
      total += haversineKm(points[index - 1], points[index], radiusKm);
    }
    return total;
  }

  /* Spherical polygon area by the signed-excess formula on unit vectors; the
     same answer the map's measuring tool gives, so a Chronicle war zone and
     a measured box agree about the ground they cover. */
  function areaKm2(coordinates, radiusKm = 6371) {
    const points = (coordinates || []).filter(point =>
      Number.isFinite(Number(point?.[0])) && Number.isFinite(Number(point?.[1])));
    if (points.length < 3) return 0;
    const toRad = Math.PI / 180;
    let sum = 0;
    for (let index = 0; index < points.length; index += 1) {
      const [lon1, lat1] = points[index].map(Number);
      const [lon2, lat2] = points[(index + 1) % points.length].map(Number);
      let dLon = (lon2 - lon1) * toRad;
      if (dLon > Math.PI) dLon -= 2 * Math.PI;
      if (dLon < -Math.PI) dLon += 2 * Math.PI;
      sum += dLon * (2 + Math.sin(lat1 * toRad) + Math.sin(lat2 * toRad));
    }
    return Math.abs(sum) * radiusKm * radiusKm / 2;
  }

  function measure(shape, radiusKm = 6371) {
    if (!shape || !Array.isArray(shape.points)) return {};
    const kind = String(shape.kind || 'point');
    if (kind === 'line') return { length_km: lengthKm(shape.points, radiusKm) };
    if (kind === 'area') {
      return { perimeter_km: lengthKm([...shape.points, shape.points[0]], radiusKm),
               area_km2: areaKm2(shape.points, radiusKm) };
    }
    if (kind === 'circle') {
      const r = Number(shape.radius_km || 0);
      return { radius_km: r, area_km2: Math.PI * r * r };
    }
    return {};
  }

  return {
    PLATE_WIDTH, PLATE_HEIGHT, DEFAULT_COLOUR, COLOUR_VARIABLES,
    projectWorld, plateProjector, sheetProjector, discProjector, windowProjector, segments, ringRuns, pointsAttribute, handleIndexes,
    pathMarkup, handleMarkup, pointMarkup, shapeMarkup,
    lengthKm, areaKm2, measure,
  };
}));
