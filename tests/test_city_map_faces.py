"""The old map letters in the app's own bundled face (Delta V16), Newsreader's italic, so
one plan letters alike on every system: it lettered in whichever chancery hand the system
carried. The face is loaded into the context that draws (a tile worker has no
stylesheet), and an SVG export carries it."""
from city_node import run


def test_the_old_map_letters_in_the_bundled_script_face_and_an_svg_carries_it():
    result = run("""
import {readFileSync} from 'node:fs';
const styles=await import('./web/cartovox-city-art-styles.js');
const svg=await import('./web/cartovox-city-art-svg.js');
const old=styles.styleFor('old-map').type;
const before=styles.scriptFace();
// A drawing context's fonts, as a page's or a worker's are.
const added=[];
globalThis.fonts={add:face=>added.push(face.family)};
globalThis.FontFace=class{constructor(family,bytes){this.family=family;this.bytes=bytes;}async load(){return this;}};
globalThis.fetch=async url=>({ok:true,arrayBuffer:async()=>{const b=readFileSync(new URL(url));return b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength);}});
const ready=await styles.loadMapFaces();
const item={text:'Bakers Street',x:0,y:0,size:11,family:old.family,fill:'#000'};
const lettered=await svg.opsToSvg([{layer:0,kind:'text',items:[item],source:{rings:[]}}],{box:[-50,-50,50,50],width:100,height:100});
const plain=await svg.opsToSvg([{layer:0,kind:'text',items:[{...item,family:'Georgia, serif'}],source:{rings:[]}}],{box:[-50,-50,50,50],width:100,height:100});
out({family:old.family,italic:[old.street.italic,old.water.italic,old.landmark.italic],before,ready,added,
 embedded:lettered.includes("@font-face{font-family:'CartoVox Script';src:url(data:font/woff2;base64,"),plainEmbedded:plain.includes('@font-face'),
 plan:styles.styleFor('plan').type.water.italic});
""")
    assert result['family'].startswith("'CartoVox Script'"), result
    # The face is the italic: nothing of it is slanted again.
    assert result['italic'] == [False, False, False] and result['plan'] is True, result
    # Nothing to load where no context draws (Node); loaded where one does.
    assert result['before'] is None and result['ready'] is True and result['added'] == ['CartoVox Script'], result
    assert result['embedded'] and not result['plainEmbedded'], result
