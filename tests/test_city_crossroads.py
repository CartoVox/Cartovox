"""Highways raising town populations: a town where the world's trunk roads meet, or where
one crosses its river, grows for it when the world is built (CartoVox 1.0; the city
builder alone grew it in Delta V16), and is built up the more at its crossing."""
from city_node import run
from world.settlement_population import crossroads_growth, crossroads_basis


def roads(*rows):
    return [{'bearing_deg': bearing, 'kind': kind} for bearing, kind in rows]


def test_a_junction_or_a_crossing_grows_a_town_and_a_through_road_does_not():
    through = crossroads_growth(roads((0, 'trunk'), (180, 'trunk')), 'none', None)
    assert through['growth'] == 0
    cross = crossroads_growth(roads((0, 'trunk'), (90, 'trunk'), (180, 'trunk'), (270, 'trunk')), 'none', None)
    assert cross['growth'] == .16 and cross['roads'] == 4
    # A spur road counts half; a track nothing; two roads leaving together are one.
    assert crossroads_growth(roads((0, 'trunk'), (180, 'trunk'), (90, 'spur'), (100, 'trunk'), (270, 'track')), 'none', None)['growth'] == .04
    # A road leaving across the river on each bank: the town is its bridge.
    river = {'flow_bearing_deg': 90}
    bridge = crossroads_growth(roads((0, 'trunk'), (180, 'trunk')), 'river', river)
    assert bridge['river_crossing'] and bridge['growth'] == .1
    # Roads along the valley on one bank only are no crossing.
    assert not crossroads_growth(roads((80, 'trunk'), (270, 'trunk'), (20, 'spur')), 'river', river)['river_crossing']
    # Never more than 30%.
    many = roads(*[(k * 45, 'royal') for k in range(8)])
    assert crossroads_growth(many, 'river', river)['growth'] == .3
    assert crossroads_basis(bridge) == '; grown 10% for its river crossing'


def test_a_crossroads_town_is_built_up_the_more():
    rows = run("""
const town=await import('./web/cartovox-settlement-town.js');
const rows=[];
for(const growth of [0,.2]){
 let lots=0,people=0;
 for(const seed of [11,15,21,27]){
  const recipe=recipeFor(2500,{seed,worldContext:{version:1,design:{forest_fraction:.2,farm_fraction:.5},crossroads:{growth}}});
  const plan=town.planTown(recipe,fill.townOptions(recipe));
  lots+=plan.lots.length;people+=2500;
 }
 rows.push({perLot:people/lots});
}
out(rows);
""", timeout=300)
    plain, grown = rows
    # The same people, more of them to a plot.
    assert grown['perLot'] > plain['perLot'] * 1.04, rows
