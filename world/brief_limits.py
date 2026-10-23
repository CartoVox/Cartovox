"""Author-facing choices backed by the existing candidate measurements."""
from __future__ import annotations

from .analysis import CONTINENT_MIN_AREA_KM2, ISLAND_DEFINITION
from .story_contract import MAX_CONTINENTS

# Rule phrases already measured by world.metrics in all three intent modes.
FEATURES = (
    ('islands', 'Many islands', 'many islands', 'Land & sea'),
    ('some-islands', 'Some islands', 'some islands', 'Land & sea'),
    ('few-islands', 'Few islands', 'few islands', 'Land & sea'),
    ('graded-sizes', 'Large and small continents', 'graded continent sizes', 'Land & sea'),
    ('even-sizes', 'Continents of a similar size', 'even continent sizes', 'Land & sea'),
    ('inner-sea', 'Significant inland seas', 'inland sea', 'Land & sea'),
    ('twin-lands', 'Two comparable landmasses', 'matched continents', 'Land & sea'),
    ('dominant-land', 'One dominant landmass', 'great continent', 'Land & sea'),
    ('oceanic', 'Mostly ocean', 'mostly ocean', 'Land & sea'),
    ('land-rich', 'Mostly land', 'mostly land', 'Land & sea'),
    ('fragmented', 'Many separate landmasses', 'many landmasses', 'Land & sea'),
    ('nearby', 'Continents near each other', 'close continents', 'Land & sea'),
    ('distant', 'Continents far apart', 'distant continents', 'Land & sea'),
    ('broken-coast', 'An indented coastline', 'broken coast', 'Coasts & relief'),
    ('long-coast', 'A long coastline', 'long coastline', 'Coasts & relief'),
    ('peaks', 'High mountain peaks', 'high mountains', 'Coasts & relief'),
    ('trench', 'Deep ocean trenches', 'deep trench', 'Coasts & relief'),
    ('frontier', 'Land at high latitudes', 'high latitude land', 'Latitude'),
    ('polar', 'Land near the poles', 'polar land', 'Latitude'),
    ('tropical', 'Land in the tropics', 'tropical', 'Latitude'),
    ('temperate', 'Less land in the tropics', 'temperate world', 'Latitude'),
    ('north-majority', 'Most land in the north', 'northern land majority', 'Latitude'),
    ('south-majority', 'Most land in the south', 'southern land majority', 'Latitude'),
    ('north-pole-land', 'Land at the north pole', 'land at the north pole', 'Latitude'),
    ('north-pole-sea', 'Open sea at the north pole', 'sea at the north pole', 'Latitude'),
    ('south-pole-land', 'Land at the south pole', 'land at the south pole', 'Latitude'),
    ('south-pole-sea', 'Open sea at the south pole', 'sea at the south pole', 'Latitude'),
)


def metric_ranges():
    """Each measured range an author may set, with the bounds it accepts."""
    from .metrics import COUNT_METRICS
    metrics = []

    def add(key, label, low, high, step, unit, note, *, percent=False, both=False):
        metrics.append(dict(id=key, label=label, min=low, max=high, step=step,
                            unit=unit, percent=percent, both=both, note=note,
                            integer=key in COUNT_METRICS))

    add('major_continent_count', 'Major continents', 1, MAX_CONTINENTS, 1, '',
        f'Connected landmasses of at least {CONTINENT_MIN_AREA_KM2 / 1e6:g} million km². '
        'Set both bounds; their midpoint also guides generated continent placement.', both=True)
    add('island_count', 'Mapped islands', 0, 500, 1, '', f'Counts {ISLAND_DEFINITION}.')
    add('land_component_count', 'Separate mapped landmasses', 0, 500, 1, '',
        'Counts connected land areas visible at the candidate resolution.')
    for key, label, note in (
        ('land_fraction', 'Land coverage', 'Share of the whole planet covered by land. This checks seeds; set Land coverage in Land to change its target.'),
        ('largest_land_share', 'Largest landmass', 'Share of all land in the largest connected landmass.'),
        ('second_land_share', 'Second landmass', 'Share of all land in the second-largest connected landmass.'),
        ('twin_mass_ratio', 'Landmass pair ratio', 'Second-largest area divided by largest area; 100% means equal areas.'),
        ('polar_land_share', 'Land near the poles', 'Share of land beyond 66° north or south.'),
        ('high_latitude_land_share', 'Land at high latitudes', 'Share of land beyond 55° north or south.'),
        ('tropical_land_share', 'Land in the tropics', 'Share of land between the tropics.'),
        ('northern_land_share', 'Land in the north', 'Share of land north of the equator; 50% is an even split.'),
        ('north_pole_land_share', 'Land at the north pole', 'Share of the cap beyond 80° north that is land.'),
        ('south_pole_land_share', 'Land at the south pole', 'Share of the cap beyond 80° south that is land.'),
        ('inland_sea_share', 'Enclosed inland water', 'Share of the whole planet in enclosed water basins; excludes the main ocean.'),
    ):
        add(key, label, 0, 100, 1, '%', note, percent=True)
    add('shallow_sea_share', 'Shelf-to-land area', 0, 1000, 1, '%',
        'Ocean area shallower than 200 m divided by total land area; can exceed 100%.', percent=True)
    add('highest_peak_m', 'Highest mountain peak', 0, 20000, 100, 'm',
        'Highest land elevation above sea level. Finer builds and erosion can change this.')
    add('deepest_trench_m', 'Deepest sea floor', -20000, 0, 100, 'm',
        'Elevation below sea level: −8000 m means 8 km deep. Less negative numbers are shallower.')
    add('inland_sea_area_mkm2', 'Enclosed water area', 0, 500, .1, 'M km²',
        'Combined area of mapped enclosed water bodies in million km²; excludes the main ocean and depends on planet size.')
    add('land_area_mkm2', 'Total land area', 0, 2000, 1, 'M km²',
        'Total land area in million km²; depends on both coverage and planet size.')
    add('continent_size_ratio', 'Continent size spread', 1, 20, .1, '×',
        'Mean area of the larger half of the major continents divided by the smaller half; 1 is equal sizes.')
    add('primary_separation_deg', 'Main landmass separation', 0, 180, 1, '°',
        'Angular separation between the two main landmass centers, not the width of their nearest crossing.')
    return metrics


def catalog():
    """Ranges store native metric units; share controls display percentages."""
    from .metrics import author_rule_spec
    metrics = metric_ranges()
    features = []
    for key, label, rule, group in FEATURES:
        specs = {field: author_rule_spec({'rule': rule}, mode)
                 for field, mode in [('must_have', 'must'), ('prefer', 'prefer'), ('avoid', 'avoid')]}
        features.append(dict(id=key, label=label, rule=rule, group=group,
                             metric=specs['must_have']['metric'],
                             modes=[field for field, spec in specs.items() if spec['scored']],
                             targets={field: spec['target'] for field, spec in specs.items() if spec['scored']},
                             note=next((spec.get('unmeasured') for spec in specs.values() if spec.get('unmeasured')), '')))
    return dict(features=features, metrics=metrics,
                presets=[
                    dict(id='island-hopping', label='Island hopping', prefer=['many islands', 'broken coast', 'close continents']),
                    dict(id='mountain-frontier', label='Mountain frontier', prefer=['high mountains', 'high latitude land']),
                    dict(id='rival-lands', label='Two rival lands', must_have=['exactly 2 major continents'], prefer=['matched continents']),
                    dict(id='ocean-crossings', label='Ocean crossings', prefer=['distant continents', 'deep trench', 'long coastline']),
                    dict(id='temperate-travel', label='Midlatitude lands', prefer=['temperate world'], avoid=['too much polar land']),
                ])
