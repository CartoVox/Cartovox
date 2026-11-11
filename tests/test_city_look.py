"""How a city looks (Delta V16): the sun and its shadows, trees in yards and along the
avenues, castles and keeps, the night style and the old map style
(web/cartovox-city-art-*.js, -paint.js, -tiles.js, -furniture.js, -labels.js)."""
from city_node import run

# A walled river city, loaded the way a tile worker holds it, and a close tile at its centre.
LOADED = """
const paint=await import('./web/cartovox-city-paint.js');
const tiles=await import('./web/cartovox-city-tiles.js');
const styles=await import('./web/cartovox-city-art-styles.js');
const generated=await city.generateCity(inputFor(20000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30}}));
const files={terrain:{height:generated.terrainFiles.height,water:generated.terrainFiles.water},chunks:Object.fromEntries(generated.chunks)};
const view=tiles.loadDocView(generated.header,files);
const zmax=tiles.maxZoom(generated.header);
const centre=z=>{const n=2**z,[sx,sy,side]=tiles.tileSquare(generated.header),size=side/n;return [Math.floor(-sx/size),Math.floor(-sy/size)];};
const closeOps=(style='plan')=>{const [x,y]=centre(zmax);return tiles.tileOps(view,zmax,x,y,style).ops;};
"""


def test_the_sun_sets_the_side_the_shadows_fall_and_can_be_turned_off():
    result = run(LOADED + """
const shadows=light=>{tiles.setLight(view,light);return closeOps().filter(o=>o.layer===styles.LAYERS.shadows&&o.offset).map(o=>o.offset);};
const nw=shadows(null),se=shadows({sun:135,shadows:true}),east=shadows({sun:90,shadows:true}),off=shadows({sun:315,shadows:false});
const same=JSON.stringify(shadows({sun:315,shadows:true}))===JSON.stringify(nw);
out({nw,se,east,off:off.length,same,light:styles.lightOf(null)});
""")
    assert result['nw'] and result['se'] and result['east']
    # From the north-west the shadows fall south-east; from the south-east, north-west;
    # from the east, west.
    assert all(dx > 0 and dy > 0 for dx, dy in result['nw'])
    assert all(dx < 0 and dy < 0 for dx, dy in result['se'])
    assert all(dx < 0 and abs(dy) < 1e-9 for dx, dy in result['east'])
    assert result['off'] == 0
    # The default sun draws exactly as before.
    assert result['same'] and result['light']['cast'] == [1, 1] and result['light']['hill'] == [-.5, -.5]
