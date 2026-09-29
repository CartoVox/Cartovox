"""Reference images in their own projection, across the date line, or bent to their control points.

A plain reference sits on the sheet by a similarity -- centre, width and
turn (``map_reference``), and a ``version: 1`` calibration only chooses those
four numbers. A reference calibrated with ``version: 2`` is instead drawn
point by point, from where each place in the world falls on the image:

* ``projection`` is what the scanned map itself is drawn in (Mercator,
  Robinson, ...), so its control points are matched in that projection's
  plane rather than on the sheet's longitude/latitude grid;
* ``central_lon`` is that map's central meridian. Longitudes are read
  relative to it, so a map that straddles the date line has its two halves
  side by side instead of 340 degrees apart;
* ``method`` ``fit`` keeps the map's shape (one scale and one turn, least
  squares from three points on), while ``warp`` bends it through every point
  with a thin-plate spline, for hand-drawn maps that are in no projection.

Every function that computes geometry has a twin in
web/render-reference-warp.js; the two agree to 1e-9
(tests/test_reference_warp.py).
"""
import math

import numpy as np

PROJECTIONS = ('plate-carree', 'mercator', 'robinson', 'mollweide', 'sinusoidal', 'equal-earth')
METHODS = ('fit', 'warp')
#: A fit takes as many points as a plain calibration; a warp needs one more
#: than the three that fix its affine part, so each point can be checked
#: against the warp the others make.
MAX_FIT_POINTS = 12
MIN_WARP_POINTS = 4
MAX_WARP_POINTS = 40
#: Mercator runs to infinity at the poles; no printed Mercator map goes past this.
MERCATOR_LIMIT = 85.0
#: Plane units per radian: the sheet's own units (1000 across the world) at the equator.
PLANE = 500 / math.pi
_STEPS = 64

# Robinson's own table (Snyder 1993): parallel length and distance from the
# equator every 5 degrees of latitude, 0 to 90.
_ROBINSON = ((1.0000, 0.0000), (0.9986, 0.0620), (0.9954, 0.1240), (0.9900, 0.1860), (0.9822, 0.2480),
             (0.9730, 0.3100), (0.9600, 0.3720), (0.9427, 0.4340), (0.9216, 0.4958), (0.8962, 0.5571),
             (0.8679, 0.6176), (0.8350, 0.6769), (0.7986, 0.7346), (0.7597, 0.7903), (0.7186, 0.8435),
             (0.6732, 0.8936), (0.6213, 0.9394), (0.5722, 0.9761), (0.5322, 1.0000))
_EE = (1.340264, -0.081106, 0.000893, 0.003796)
_EE_M = math.sqrt(3) / 2


def relative(lon, central):
    """``lon`` seen from the ``central`` meridian, in [-180, 180)."""
    d = lon - central
    return d - 360 * math.floor((d + 180) / 360)


def _bisect(f, target, lo, hi):
    # A fixed number of halvings, so both runtimes take the same steps.
    for _ in range(_STEPS):
        mid = (lo + hi) / 2
        if f(mid) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _robinson(degrees):
    """Robinson's table at ``degrees`` of latitude (0-90), read between rows on a Catmull-Rom curve."""
    t = min(degrees, 90.0) / 5
    i = min(int(t), 17)
    f = t - i

    def row(k):
        if k < 0:
            return _ROBINSON[-k][0], -_ROBINSON[-k][1]
        if k > 18:
            return 2 * _ROBINSON[18][0] - _ROBINSON[17][0], 2 * _ROBINSON[18][1] - _ROBINSON[17][1]
        return _ROBINSON[k]
    out = []
    for c in (0, 1):
        p0, p1, p2, p3 = row(i - 1)[c], row(i)[c], row(i + 1)[c], row(i + 2)[c]
        out.append(p1 + .5 * f * (p2 - p0 + f * (2 * p0 - 5 * p1 + 4 * p2 - p3 + f * (3 * (p1 - p2) + p3 - p0))))
    return out


def _mollweide_theta(phi):
    return _bisect(lambda t: 2 * t + math.sin(2 * t), math.pi * math.sin(phi), -math.pi / 2, math.pi / 2)


def _ee_y(theta):
    a1, a2, a3, a4 = _EE
    t2 = theta * theta
    return theta * (a1 + a2 * t2 + t2 * t2 * t2 * (a3 + a4 * t2))


def _ee_d(theta):
    a1, a2, a3, a4 = _EE
    t2 = theta * theta
    return a1 + 3 * a2 * t2 + t2 * t2 * t2 * (7 * a3 + 9 * a4 * t2)


def row(projection, phi):
    """(g, h) for latitude ``phi`` (radians): every projection here puts a
    point at x = λ·g(φ), y = h(φ) -- straight in longitude -- or None where
    it cannot draw that latitude."""
    if projection == 'plate-carree':
        return 1.0, phi
    if projection == 'mercator':
        if abs(phi) > math.radians(MERCATOR_LIMIT) + 1e-12:
            return None
        return 1.0, math.log(math.tan(math.pi / 4 + phi / 2))
    if projection == 'sinusoidal':
        return math.cos(phi), phi
    if projection == 'mollweide':
        theta = _mollweide_theta(phi)
        return 2 * math.sqrt(2) / math.pi * math.cos(theta), math.sqrt(2) * math.sin(theta)
    if projection == 'robinson':
        x, y = _robinson(abs(math.degrees(phi)))
        return .8487 * x, 1.3523 * (y if phi >= 0 else -y)
    if projection == 'equal-earth':
        theta = math.asin(_EE_M * math.sin(phi))
        return 2 * math.sqrt(3) * math.cos(theta) / (3 * _ee_d(theta)), _ee_y(theta)
    raise ValueError('Unknown reference projection')


def forward(projection, lam, phi):
    """The projected plane point (sheet units, y down) of λ, φ in radians, or None."""
    g = row(projection, phi)
    return None if g is None else (PLANE * lam * g[0], -PLANE * g[1])


def inverse(projection, x, y):
    """λ, φ in radians of a projected plane point (sheet units, y down), or
    None when it lies outside the projection's outline."""
    x, y = x / PLANE, -y / PLANE
    if projection == 'plate-carree':
        if abs(y) > math.pi / 2:
            return None
        lam, phi = x, y
    elif projection == 'mercator':
        lam, phi = x, 2 * math.atan(math.exp(y)) - math.pi / 2
    elif projection == 'sinusoidal':
        if abs(y) > math.pi / 2:
            return None
        c = math.cos(y)
        lam, phi = (x / c if c > 1e-12 else 0.0), y
    elif projection == 'mollweide':
        s = y / math.sqrt(2)
        if abs(s) > 1:
            return None
        theta = math.asin(s)
        phi = math.asin(max(-1.0, min(1.0, (2 * theta + math.sin(2 * theta)) / math.pi)))
        c = math.cos(theta)
        lam = math.pi * x / (2 * math.sqrt(2) * c) if c > 1e-12 else 0.0
    elif projection == 'robinson':
        target = abs(y) / 1.3523
        if target > 1:
            return None
        degrees = _bisect(lambda d: _robinson(d)[1], target, 0.0, 90.0)
        phi = math.radians(degrees) * (1 if y >= 0 else -1)
        lam = x / (.8487 * _robinson(degrees)[0])
    elif projection == 'equal-earth':
        top = math.asin(_EE_M)
        if abs(y) > _ee_y(top):
            return None
        theta = _bisect(_ee_y, y, -top, top)
        phi = math.asin(max(-1.0, min(1.0, math.sin(theta) / _EE_M)))
        lam = 3 * x * _ee_d(theta) / (2 * math.sqrt(3) * math.cos(theta))
    else:
        raise ValueError('Unknown reference projection')
    if abs(lam) > math.pi + 1e-9:
        return None
    return lam, phi


def _number(value, low, high, name):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError('Invalid geographic ' + name)


def check(calibration):
    """The control points of a well-formed ``version: 2`` calibration."""
    if (not isinstance(calibration, dict)
            or set(calibration) != {'version', 'method', 'projection', 'central_lon', 'points'}
            or type(calibration['version']) is not int or calibration['version'] != 2):
        raise ValueError('Unsupported geographic reference calibration')
    if calibration['method'] not in METHODS:
        raise ValueError('Unknown reference calibration method')
    if calibration['projection'] not in PROJECTIONS:
        raise ValueError('Unknown reference projection')
    _number(calibration['central_lon'], -180, 180, 'central meridian')
    points = calibration['points']
    low, high = (2, MAX_FIT_POINTS) if calibration['method'] == 'fit' else (MIN_WARP_POINTS, MAX_WARP_POINTS)
    if not isinstance(points, list) or not low <= len(points) <= high:
        raise ValueError(f'Choose {low} to {high} geographic control points'
                         + (' to warp a reference' if calibration['method'] == 'warp' else ''))
    for p in points:
        if not isinstance(p, dict) or set(p) != {'u', 'v', 'lat', 'lon'}:
            raise ValueError('Invalid geographic control point')
        for key, lo, hi in (('u', 0, 1), ('v', 0, 1), ('lat', -90, 90), ('lon', -180, 180)):
            _number(p[key], lo, hi, key)
        if calibration['projection'] == 'mercator' and abs(p['lat']) > MERCATOR_LIMIT:
            raise ValueError(f'Mercator maps stop at {MERCATOR_LIMIT:g}° north and south; choose control points inside them')
    return points


def _pairs(spec, calibration):
    """Each control point on the image (reference units) and in its projection's plane."""
    ratio = spec['height'] / spec['width']
    return [((p['u'] * 1000, p['v'] * 1000 * ratio),
             forward(calibration['projection'], math.radians(relative(p['lon'], calibration['central_lon'])),
                     math.radians(p['lat'])))
            for p in calibration['points']]


def _similarity(pairs):
    """(scale, turn, image anchor, plane anchor) carrying the image points onto the plane's."""
    n = len(pairs)
    if n == 2:
        (a, b), (c, d) = pairs
        dx, dy, ex, ey = c[0] - a[0], c[1] - a[1], d[0] - b[0], d[1] - b[1]
        before, after = math.hypot(dx, dy), math.hypot(ex, ey)
        if before < 2 or after < 2:
            raise ValueError('Choose distinct control points at least 2 sheet units apart')
        return after / before, math.atan2(ey, ex) - math.atan2(dy, dx), a, b
    sx = sum(a[0] for a, _ in pairs) / n
    sy = sum(a[1] for a, _ in pairs) / n
    tx = sum(b[0] for _, b in pairs) / n
    ty = sum(b[1] for _, b in pairs) / n
    dot = cross = norm = spread = 0.0
    for (x, y), (X, Y) in pairs:
        x, y, X, Y = x - sx, y - sy, X - tx, Y - ty
        dot += x * X + y * Y
        cross += x * Y - y * X
        norm += x * x + y * y
        spread += X * X + Y * Y
    if norm < n or spread < n:
        raise ValueError('Choose control points spread at least 2 sheet units apart')
    # How much of the places' spread one scale and turn explains, from 0 to
    # 1. At 0 (points laid mirror-wise, say) the best fit shrinks the map to
    # a point, and nothing can be carried back onto the image.
    if not math.hypot(dot, cross) > 1e-6 * math.sqrt(norm * spread):
        raise ValueError('These control points do not fit one scale and turn; the map may be '
                         'mirrored. Check each point, or warp the reference instead')
    return math.hypot(dot, cross) / norm, math.atan2(cross, dot), (sx, sy), (tx, ty)


def _kernel(r2):
    return r2 * math.log(r2) if r2 > 0 else 0.0


def _solve(rows):
    """Gaussian elimination with partial pivoting; ``rows`` are augmented with two right-hand sides."""
    size = len(rows)
    for k in range(size):
        pivot = k
        for i in range(k + 1, size):
            if abs(rows[i][k]) > abs(rows[pivot][k]):
                pivot = i
        if abs(rows[pivot][k]) < 1e-12:
            raise ValueError('Warp control points must not all lie along one line')
        rows[k], rows[pivot] = rows[pivot], rows[k]
        for i in range(k + 1, size):
            f = rows[i][k] / rows[k][k]
            if f:
                for j in range(k, size + 2):
                    rows[i][j] -= f * rows[k][j]
    out = [[0.0, 0.0] for _ in range(size)]
    for k in range(size - 1, -1, -1):
        for c in (0, 1):
            total = rows[k][size + c]
            for j in range(k + 1, size):
                total -= rows[k][j] * out[j][c]
            out[k][c] = total / rows[k][k]
    return out


def spline(source, target):
    """The thin-plate spline through every ``source`` → ``target`` pair.

    Sources are centred and scaled to unit spread first, so the system is as
    well conditioned for a 40-point sheet as for a four-point one.
    """
    n = len(source)
    cx = sum(x for x, _ in source) / n
    cy = sum(y for _, y in source) / n
    d = math.sqrt(sum((x - cx) ** 2 + (y - cy) ** 2 for x, y in source) / n)
    if not d > 0:
        raise ValueError('Warp control points must not all lie along one line')
    q = [((x - cx) / d, (y - cy) / d) for x, y in source]
    rows = []
    for i in range(n):
        rows.append([_kernel((q[i][0] - q[j][0]) ** 2 + (q[i][1] - q[j][1]) ** 2) for j in range(n)]
                    + [1.0, q[i][0], q[i][1], float(target[i][0]), float(target[i][1])])
    for k in range(3):
        rows.append([1.0 if k == 0 else q[j][k - 1] for j in range(n)] + [0.0] * 5)
    solution = _solve(rows)
    return dict(cx=cx, cy=cy, d=d, q=q, w=solution[:n], a=solution[n:])


def spline_at(s, x, y):
    qx, qy = (x - s['cx']) / s['d'], (y - s['cy']) / s['d']
    a = s['a']
    fx = a[0][0] + a[1][0] * qx + a[2][0] * qy
    fy = a[0][1] + a[1][1] * qx + a[2][1] * qy
    for (px, py), (wx, wy) in zip(s['q'], s['w']):
        k = _kernel((qx - px) ** 2 + (qy - py) ** 2)
        fx += wx * k
        fy += wy * k
    return fx, fy


def _apart(points, what):
    for i, a in enumerate(points):
        for b in points[i + 1:]:
            if math.hypot(a[0] - b[0], a[1] - b[1]) < 2:
                raise ValueError(f'Choose {what} at least 2 sheet units apart')


def model(spec, calibration):
    """What a ``version: 2`` calibration does, worked out once: the fitted
    similarity, or the forward and inverse splines of a warp. (A warp fits
    both directions, as GDAL does, rather than inverting one numerically.)"""
    check(calibration)
    pairs = _pairs(spec, calibration)
    out = dict(method=calibration['method'], projection=calibration['projection'],
               central=calibration['central_lon'], ratio=spec['height'] / spec['width'])
    if calibration['method'] == 'fit':
        scale, angle, anchor, plane = _similarity(pairs)
        out.update(scale=scale, cos=math.cos(angle), sin=math.sin(angle), anchor=anchor, plane=plane)
    else:
        _apart([a for a, _ in pairs], 'control points on the image')
        _apart([b for _, b in pairs], 'world destinations')
        out.update(forward=spline([a for a, _ in pairs], [b for _, b in pairs]),
                   inverse=spline([b for _, b in pairs], [a for a, _ in pairs]))
    return out


def _to_plane(m, x, y):
    if m['method'] == 'fit':
        dx, dy = x - m['anchor'][0], y - m['anchor'][1]
        return (m['plane'][0] + m['scale'] * (m['cos'] * dx - m['sin'] * dy),
                m['plane'][1] + m['scale'] * (m['sin'] * dx + m['cos'] * dy))
    return spline_at(m['forward'], x, y)


def _from_plane(m, X, Y):
    if m['method'] == 'fit':
        dx, dy = X - m['plane'][0], Y - m['plane'][1]
        return (m['anchor'][0] + (m['cos'] * dx + m['sin'] * dy) / m['scale'],
                m['anchor'][1] + (m['cos'] * dy - m['sin'] * dx) / m['scale'])
    return spline_at(m['inverse'], X, Y)


def _world(m, plane):
    found = inverse(m['projection'], *plane)
    if found is None:
        return None
    return relative(math.degrees(found[0]) + m['central'], 0), math.degrees(found[1])


def to_world(m, u, v):
    """Longitude, latitude of a place on the image (0-1 each way), or None."""
    return _world(m, _to_plane(m, u * 1000, v * 1000 * m['ratio']))


def to_image(m, lon, lat):
    """Where on the image (0-1 each way) a longitude/latitude falls, or None."""
    plane = forward(m['projection'], math.radians(relative(lon, m['central'])), math.radians(lat))
    if plane is None:
        return None
    x, y = _from_plane(m, *plane)
    return x / 1000, y / (1000 * m['ratio'])


def haversine(a, b, radius_km):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius_km * math.asin(min(1.0, math.sqrt(h)))


def residuals(spec, calibration, radius_km=6371.0):
    """How far each control point lies from where the calibration puts it, in km.

    A fit is measured against itself, as a plain calibration is. A warp
    passes through every point exactly, so each point is measured against the
    warp the *other* points make (leave one out): a landmark put in the wrong
    place stands out, where the warp's own zero misses would hide it. A
    point that cannot be checked (the others alone are in a line) is None.
    """
    m = model(spec, calibration)
    points = calibration['points']
    pairs = _pairs(spec, calibration)
    predicted = []
    if m['method'] == 'fit':
        if len(points) == 2:
            predicted = [[p['lat'], p['lon']] for p in points]
        else:
            predicted = [_world(m, _to_plane(m, *image)) for image, _ in pairs]
            predicted = [None if p is None else [p[1], p[0]] for p in predicted]
    else:
        for i, (image, _) in enumerate(pairs):
            others = pairs[:i] + pairs[i + 1:]
            try:
                one = dict(m, forward=spline([a for a, _ in others], [b for _, b in others]))
            except ValueError:
                predicted.append(None)
                continue
            found = _world(one, _to_plane(one, *image))
            predicted.append(None if found is None else [found[1], found[0]])
    out = [None if guess is None else haversine(guess, (p['lat'], p['lon']), radius_km)
           for guess, p in zip(predicted, points)]
    known = [d for d in out if d is not None]
    return dict(points=out, rms_km=math.sqrt(sum(d * d for d in known) / len(known)) if known else 0.0,
                max_km=max(known) if known else 0.0, predicted=predicted)


# ---------------------------------------------------------------------------
# Drawing


def _branch(lon, central):
    d = lon - central
    return d - 360 * np.floor((d + 180) / 360)


def render(spec, source, width, height, size, origin, m=None, rows_per_pass=256):
    """The reference, calibrated, over one window of a whole-world sheet.

    ``source`` is the image as an RGBA uint8 array; the sheet is ``width`` ×
    ``height`` pixels of longitude/latitude, and the window ``size`` pixels at
    ``origin``. Each output pixel is found from its own centre alone, so tiles
    of a render meet without a seam. Returns an RGBA uint8 array with the
    reference's opacity applied.
    """
    m = m or model(spec, spec['calibration'])
    columns, lines = size
    out = np.zeros((lines, columns, 4), np.uint8)
    lon = (np.arange(origin[0], origin[0] + columns) + .5) / width * 360 - 180
    lam = np.radians(_branch(lon, m['central']))
    lat = 90 - (np.arange(origin[1], origin[1] + lines) + .5) / height * 180
    rows = [row(m['projection'], math.radians(value)) for value in lat]
    src_h, src_w = source.shape[:2]
    for start in range(0, lines, rows_per_pass):
        part = rows[start:start + rows_per_pass]
        ok = np.array([r is not None for r in part])
        g = np.array([r[0] if r else 0.0 for r in part])[:, None]
        h = np.array([r[1] if r else 0.0 for r in part])[:, None]
        X = PLANE * lam[None, :] * g
        Y = np.broadcast_to(-PLANE * h, X.shape)
        if m['method'] == 'fit':
            dx, dy = X - m['plane'][0], Y - m['plane'][1]
            x = m['anchor'][0] + (m['cos'] * dx + m['sin'] * dy) / m['scale']
            y = m['anchor'][1] + (m['cos'] * dy - m['sin'] * dx) / m['scale']
        else:
            s = m['inverse']
            qx, qy = (X - s['cx']) / s['d'], (Y - s['cy']) / s['d']
            x = s['a'][0][0] + s['a'][1][0] * qx + s['a'][2][0] * qy
            y = s['a'][0][1] + s['a'][1][1] * qx + s['a'][2][1] * qy
            for (px, py), (wx, wy) in zip(s['q'], s['w']):
                r2 = (qx - px) ** 2 + (qy - py) ** 2
                with np.errstate(divide='ignore', invalid='ignore'):
                    k = np.where(r2 > 0, r2 * np.log(np.where(r2 > 0, r2, 1)), 0.0)
                x = x + wx * k
                y = y + wy * k
        # Image units to pixel positions, pixel centres at .5.
        px = x / 1000 * src_w - .5
        py = y / (1000 * m['ratio']) * src_h - .5
        inside = (ok[:, None] & (px >= -.5) & (px <= src_w - .5) & (py >= -.5) & (py <= src_h - .5))
        if not inside.any():
            continue
        px, py = np.clip(px, 0, src_w - 1), np.clip(py, 0, src_h - 1)
        x0, y0 = np.floor(px).astype(np.intp), np.floor(py).astype(np.intp)
        x1, y1 = np.minimum(x0 + 1, src_w - 1), np.minimum(y0 + 1, src_h - 1)
        fx, fy = (px - x0)[..., None], (py - y0)[..., None]
        # Blend premultiplied, so a transparent neighbour does not bleed its colour.
        def at(yy, xx):
            pixel = source[yy, xx].astype(np.float64)
            pixel[..., :3] *= pixel[..., 3:] / 255
            return pixel
        value = ((at(y0, x0) * (1 - fx) + at(y0, x1) * fx) * (1 - fy)
                 + (at(y1, x0) * (1 - fx) + at(y1, x1) * fx) * fy)
        alpha = value[..., 3:]
        with np.errstate(divide='ignore', invalid='ignore'):
            colour = np.where(alpha > 0, value[..., :3] * 255 / np.where(alpha > 0, alpha, 1), 0)
        alpha = alpha[..., 0] * spec['opacity'] * inside
        block = np.dstack([np.clip(np.round(colour), 0, 255), np.clip(np.round(alpha), 0, 255)]).astype(np.uint8)
        block[~inside] = 0
        out[start:start + len(part)] = block
    return out
