"""CS-20. Mean CIEDE2000 over corresponding core tokens under D65."""
import itertools
import math

from world import looks

KEYS = 'paper land water road roof ink'.split()


def lab(rgb):
    def linear(c):
        return c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4

    def f(t):
        return t ** (1/3) if t > (6/29)**3 else (29/6)**2 * t/3 + 4/29

    r, g, b = (linear(c / 255) for c in bytes.fromhex(rgb[1:]))
    x = f((.4124564*r + .3575761*g + .1804375*b)/.95047)
    y = f(.2126729*r + .7151522*g + .0721750*b)
    z = f((.0193339*r + .1191920*g + .9503041*b)/1.08883)
    return 116*y-16, 500*(x-y), 200*(y-z)


def delta(a, b):
    from math import atan2, cos, degrees, exp, hypot, radians, sin, sqrt

    def factor(c):
        return sqrt(c**7 / (c**7 + 25**7))

    l1, a1, b1 = a
    l2, a2, b2 = b
    scale = 1 + .5*(1-factor((hypot(a1,b1)+hypot(a2,b2))/2))
    c1, c2 = hypot(a1*scale,b1), hypot(a2*scale,b2)
    h1, h2 = degrees(atan2(b1,a1*scale))%360, degrees(atan2(b2,a2*scale))%360
    dh = h2-h1
    h = (h1+h2)/2
    if c1*c2 == 0:
        dh, h = 0, h1+h2
    elif abs(dh) > 180:
        dh += -360 if dh>0 else 360
        h += 180 if h<180 else -180
    t = 1-.17*cos(radians(h-30))+.24*cos(radians(2*h))+.32*cos(radians(3*h+6))-.20*cos(radians(4*h-63))
    c = (c1+c2)/2
    u = ((l1+l2)/2-50)**2
    light = (l2-l1)/(1+.015*u/sqrt(20+u))
    chroma = (c2-c1)/(1+.045*c)
    hue = 2*sqrt(c1*c2)*sin(radians(dh/2))/(1+.015*c*t)
    rotation = -2*factor(c)*sin(radians(60*exp(-((h-275)/25)**2)))
    return sqrt(light**2+chroma**2+hue**2+rotation*chroma*hue)


def distance(a, b):
    return sum(delta(lab(a[k]), lab(b[k])) for k in KEYS) / len(KEYS)


def test_ciede2000_reference_pairs():
    for a, b, expected in [((50, 2.6772, -79.7751), (50, 0, -82.7485), 2.0425),
                           ((50, 0, 0), (50, -1, 2), 2.3669),
                           ((50, 2.49, -.001), (50, -2.49, .0011), 7.2195)]:
        assert math.isclose(delta(a, b), expected, abs_tol=.00005)
        assert math.isclose(delta(b, a), expected, abs_tol=.00005)


def test_featured_pairs_are_separated():
    selected = {key: looks.resolve(key) for key in looks.ids(featured=True)}
    pairs = [(distance(selected[a], selected[b]), a, b) for a, b in itertools.combinations(selected, 2)]
    assert min(pairs)[0] >= 25, min(pairs)
    assert len(selected) == 10


def test_all_pre_picker_looks_and_seasons_still_resolve_identically():
    import hashlib
    import json

    names = 'plan adventure engraved tabletop ink-and-wash atlas-colour old-map night survey default classic ' \
            'parchment blueprint bw ink ancient colour simple woodcut watercolour portolan admiralty'
    styles = {name+s: looks.resolve(name+s) for name in names.split() for s in ('', '@spring', '@autumn', '@winter')}
    assert hashlib.sha256(json.dumps(styles, sort_keys=True).encode()).hexdigest() == \
        '7145f03a9f6ab9ed92f28e8c7634af7220e481e27918fb764ae02efe3c771e4f'
