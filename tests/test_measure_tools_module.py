"""Measure's instruments in the page (web/measure-tools.js): a viewshed read
at any clicked point, not only on a measurement's first point."""
from node_helpers import WEB, run_commonjs


def test_a_viewshed_at_a_clicked_point_stays_until_a_measurement_is_chosen():
    result = run_commonjs(WEB / "measure-tools.js", """
      const asked = [];
      const nodes = {'map-measure-tower': {value: '120'}, 'map-measure-refraction': {checked: true},
        'map-measure-instrument-status': {textContent: ''}};
      const document = {getElementById: id => nodes[id] || null};
      const fetch = async url => { asked.push(url); return {ok: true, json: async () => ({
        lat: 12.5, lon: -40.25, tower_m: 120, area_km2: 5300, farthest_seen_km: 41,
        wedges: [[[12.5, -40.25], [12.9, -40.1], [12.9, -40.4]]]})}; };
      let drawn = 0;
      const tools = api.create({document, fetch, worldId: () => 'w1', redraw: () => { drawn += 1; }});
      await tools.sightAt({lat: 12.5, lon: -40.25});
      const after = {status: nodes['map-measure-instrument-status'].textContent, readings: tools.hasReadings()};
      tools.select(null);  // the panel redrawn with nothing selected
      const kept = tools.hasReadings();
      const markup = tools.overlayMarkup((lat, lon) => ({x: lon, y: -lat}));
      tools.select({id: 'm1'});
      return {asked, after, kept, cleared: !tools.hasReadings(), drawn, markup};
    """)
    assert result["asked"] == ["/api/worlds/w1/viewshed?lat=12.50000&lon=-40.25000&height_m=120&refraction=1"]
    assert result["after"]["readings"] and "tower here sees" in result["after"]["status"]
    assert result["kept"] and "instrument-sight" in result["markup"] and "instrument-tower" in result["markup"]
    assert result["cleared"] and result["drawn"] >= 2
