"""Bounded brief numbers and units, and conversions to existing saved units.

Days/weeks retain the model's day; no fixed conversion from days to hours or
years to days is inferred on a planet with its own rotation and orbital period.
"""
from __future__ import annotations

import math
import re

from .ui_text import Text

#: How every brief reader finds a written number: digits with an optional
#: decimal part after a dot, and thousands grouped by commas or spaces
#: ("1,000", "1 000"). Read its value with :func:`value`.
NUMBER = (r"[+-]?(?:\d{1,3}(?:[, \u00a0\u202f]\d{3})+(?!\d|,\d)(?:\.\d+)?"
          r"|\d+(?:\.\d*)?|\.\d+)")
_GROUPING = re.compile(r"[, \u00a0\u202f]")


def value(text):
    """The number :data:`NUMBER` matched, without its thousands grouping."""
    return float(_GROUPING.sub("", text))


def ambiguous(text):
    """Whether a number reads as one to some authors and a thousand to others.

    "1.000" is one with a decimal point and a thousand with a dot grouping
    the thousands; nothing in the words says which, so it is not read.
    """
    return re.fullmatch(r"[+-]?[1-9]\d{0,2}\.\d{3}", text) is not None


def number(value, label, low, high):
    """A finite number from ``low`` to ``high``, or a ValueError naming it."""
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or not low <= value <= high):
        raise ValueError(Text("{label} must be a finite number from {low} to {high}.",
                              label=label, low=f"{low:g}", high=f"{high:g}"))
    return float(value)


MILE_KM = 1.609344
FOOT_M = .3048
PSI_BAR = .45359237 * 9.80665 / .0254**2 / 100000

# pattern, multiplier, offset, discoverable label. Temperature gradients have
# no Celsius/Fahrenheit origin offset; absolute temperatures do.
UNITS = {
    'mm/°C/day': (
        (r'mm\s*/\s*°?\s*c\s*/\s*day|mm per degree celsius per day|millimet(?:er|re)s? per degree celsius per day',1,0,'mm/°C/day'),
        (r'cm\s*/\s*°?\s*c\s*/\s*day|centimet(?:er|re)s? per degree celsius per day',10,0,'cm/°C/day'),
        (r'mm\s*/\s*°?\s*f\s*/\s*day|mm per degree fahrenheit per day',9/5,0,'mm/°F/day'),
    ),
    'px': ((r'px|pixels?',1,0,'pixels'),),
    '°/Myr': ((r'(?:°|deg(?:rees?)?)\s*/\s*myr|degrees? per million years',1,0,'degrees/Myr'),),
    'km': (
        (r'km|kilomet(?:er|re)s?',1,0,'km'),
        (r'm|met(?:er|re)s?',.001,0,'m'),
        (r'mi|miles?',MILE_KM,0,'miles'),
        (r'ft|feet|foot',FOOT_M/1000,0,'feet'),
    ),
    'm': (
        (r'km|kilomet(?:er|re)s?',1000,0,'km'),
        (r'm|met(?:er|re)s?',1,0,'m'),
        (r'mi|miles?',MILE_KM*1000,0,'miles'),
        (r'ft|feet|foot',FOOT_M,0,'feet'),
        (r'cm|centimet(?:er|re)s?',.01,0,'cm'),
        (r'inches|inch',.0254,0,'inches'),
    ),
    'm/s²': (
        (r'm/s(?:²|2)|met(?:er|re)s? per second squared',1,0,'m/s²'),
        (r'g|earth gravities|standard gravities',9.80665,0,'g'),
    ),
    'hours': (
        (r'hours?|hrs?|h',1,0,'hours'),
        (r'minutes?|mins?',1/60,0,'minutes'),
        (r'seconds?|secs?',1/3600,0,'seconds'),
    ),
    'days': ((r'days?',1,0,'days'),(r'weeks?',7,0,'weeks')),
    'bar': (
        (r'bars?',1,0,'bar'),(r'kpa',.01,0,'kPa'),(r'mpa',10,0,'MPa'),
        (r'pa|pascals?',.00001,0,'Pa'),(r'atm|atmospheres?',1.01325,0,'atm'),
        (r'psi',PSI_BAR,0,'psi'),
    ),
    'ppt': ((r'ppt|parts per thousand',1,0,'ppt'),(r'g/kg',1,0,'g/kg'),
            (r'%|percent',10,0,'%')),
    'lunar masses': ((r'lunar masses|lunar mass|moons?',1,0,'lunar masses'),),
    'solar masses': ((r'solar masses|solar mass',1,0,'solar masses'),),
    'solar luminosities': ((r'solar luminosities|solar luminosity',1,0,'solar luminosities'),),
    'AU': ((r'au|astronomical units?',1,0,'AU'),
           (r'km|kilomet(?:er|re)s?',1/149597870.7,0,'km'),
           (r'mi|miles?',MILE_KM/149597870.7,0,'miles')),
    '°C': (
        (r'°\s*c|degrees? c(?:elsius)?|celsius',1,0,'°C'),
        (r'°\s*f|degrees? f(?:ahrenheit)?|fahrenheit',5/9,-32*5/9,'°F'),
        (r'k|kelvins?',1,-273.15,'K'),
    ),
    '%': ((r'%|percent',.01,0,'%'),),
    '°': ((r'°|degrees?|deg',1,0,'degrees'),(r'radians?|rad',180/math.pi,0,'radians')),
    'mm/year': (
        (r'mm\s*/\s*(?:year|yr)|mm per year|millimet(?:er|re)s? per year',1,0,'mm/year'),
        (r'cm\s*/\s*(?:year|yr)|cm per year|centimet(?:er|re)s? per year',10,0,'cm/year'),
        (r'inch(?:es)?\s*/\s*(?:year|yr)|inch(?:es)? per year',25.4,0,'inches/year'),
    ),
    'km²': (
        (r'km[²2]|square kilomet(?:er|re)s?',1,0,'km²'),
        (r'mi[²2]|square miles?',MILE_KM**2,0,'mi²'),
        (r'ha|hectares?',.01,0,'hectares'),
        (r'm[²2]|square met(?:er|re)s?',.000001,0,'m²'),
    ),
    'M km²': (
        (r'm\s*km[²2]|million\s+(?:km[²2]|square kilomet(?:er|re)s?)',1,0,'M km²'),
        (r'm\s*mi[²2]|million\s+(?:mi[²2]|square miles?)',MILE_KM**2,0,'M mi²'),
        (r'km[²2]|square kilomet(?:er|re)s?',.000001,0,'km²'),
        (r'mi[²2]|square miles?',MILE_KM**2/1000000,0,'mi²'),
        (r'ha|hectares?',.00000001,0,'hectares'),
    ),
    'Myr': ((r'myr|million years?',1,0,'Myr'),(r'kyr|thousand years?',.001,0,'kyr'),
            (r'years?',.000001,0,'years')),
    'W/m²': ((r'w\s*/\s*m[²2]|watts? per square met(?:er|re)',1,0,'W/m²'),
             (r'kw\s*/\s*m[²2]|kilowatts? per square met(?:er|re)',1000,0,'kW/m²')),
    '°C/km': (
        (r'°\s*c\s*/\s*km|degrees? c(?:elsius)? per kilomet(?:er|re)',1,0,'°C/km'),
        (r'k\s*/\s*km|kelvins? per kilomet(?:er|re)',1,0,'K/km'),
        (r'°\s*f\s*/\s*km|degrees? f(?:ahrenheit)? per kilomet(?:er|re)',5/9,0,'°F/km'),
        (r'°\s*c\s*/\s*(?:mi|mile)|degrees? c(?:elsius)? per mile',1/MILE_KM,0,'°C/mile'),
        (r'°\s*f\s*/\s*(?:mi|mile)|degrees? f(?:ahrenheit)? per mile',5/9/MILE_KM,0,'°F/mile'),
    ),
    'm/s': ((r'm\s*/\s*s|met(?:er|re)s? per second',1,0,'m/s'),
            (r'km\s*/\s*h|kilomet(?:er|re)s? per hour',1/3.6,0,'km/h'),
            (r'mph|miles? per hour',.44704,0,'mph'),
            (r'knots?|kn',1852/3600,0,'knots')),
    'm³/s': (
        (r'm[³3]\s*/\s*s|cubic met(?:er|re)s? per second|cumecs?',1,0,'m³/s'),
        (r'ft[³3]\s*/\s*s|cubic (?:feet|foot) per second|cfs',FOOT_M**3,0,'ft³/s'),
        (r'l\s*/\s*s|lit(?:er|re)s? per second',.001,0,'L/s'),
    ),
    'm/km': (
        (r'm\s*/\s*km|met(?:er|re)s? per kilomet(?:er|re)',1,0,'m/km'),
        (r'ft\s*/\s*(?:mi|mile)|(?:feet|foot) per mile',FOOT_M/MILE_KM,0,'feet/mile'),
    ),
    '1/year': ((r'(?:1\s*)?/\s*(?:year|yr)|per year|(?:year|yr)\^-1',1,0,'1/year'),),
    'm/degree': (
        (r'm\s*/\s*(?:degree|deg|°)|met(?:er|re)s? per degree',1,0,'m/degree'),
        (r'ft\s*/\s*(?:degree|deg|°)|(?:feet|foot) per degree',FOOT_M,0,'feet/degree'),
    ),
}


def pattern(unit):
    return '(?:' + '|'.join(row[0] for row in UNITS.get(unit, ())) + ')' if unit else r'(?!)'


def convert(value, source, target, *, difference=False):
    if not target and not source:
        return value
    for expression,scale,offset,_label in UNITS.get(target, ()):
        if re.fullmatch(expression, source or '', re.I):
            return value*scale + (0 if difference else offset)
    raise ValueError(Text('Unsupported instruction unit'))


def said(value, source, target, *, difference=False):
    """A ``target``-unit value said back in the author's ``source`` unit, with its label."""
    for expression, scale, offset, label in UNITS.get(target, ()):
        if re.fullmatch(expression, source or '', re.I):
            return (value - (0 if difference else offset)) / scale, label
    raise ValueError('Unsupported instruction unit')


def labels(unit):
    return [row[3] for row in UNITS.get(unit, ())]
