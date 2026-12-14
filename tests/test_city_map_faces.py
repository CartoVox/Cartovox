"""Every map style letters in the app's own bundled faces (Delta V16), so one plan letters
alike on every system: the old map in Newsreader's italic, the others in Newsreader,
Cinzel, Archivo or Atkinson Hyperlegible, where they lettered in system faces (Georgia,
Palatino, Helvetica, a chancery hand) that Linux does not have. A face is loaded into the
context that draws (a tile worker has no stylesheet) when a style needs it, and an SVG
export carries the faces its names use, and only those."""
from city_node import run


def test_every_style_letters_in_bundled_faces_loaded_as_needed_and_an_svg_carries_them():
    result = run("""
import {readFileSync} from 'node:fs';
const styles=await import('./web/cartovox-city-art-styles.js');
const svg=await import('./web/cartovox-city-art-svg.js');
const old=styles.styleFor('old-map').type;
const before=styles.mapFaces(["'CartoVox Script'"]);
const families=Object.fromEntries(Object.keys(styles.STYLES).filter(id=>!id.includes('@')).map(id=>[id,styles.mapFamilies(id)]));
const firsts=Object.fromEntries(Object.keys(styles.STYLES).map(id=>{const t=styles.styleFor(id).type;return [id,[t.family,t.district.family||t.family,t.title.family||t.family].map(f=>f.split(',')[0])];}));
// A drawing context's fonts, as a page's or a worker's are.
const added=[],fetched=[];
globalThis.fonts={add:face=>added.push(face.family+'/'+face.style)};
globalThis.FontFace=class{constructor(family,bytes,{style}){this.family=family;this.bytes=bytes;this.style=style;}async load(){return this;}};
globalThis.fetch=async url=>{fetched.push(String(url).split('/').pop());return {ok:true,arrayBuffer:async()=>{const b=readFileSync(new URL(url));return b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength);}};};
const ready=await styles.loadMapFaces('old-map');
const oldAdded=[...added];
await styles.loadMapFaces('engraved');await styles.loadMapFaces('engraved');
const item={text:'Bakers Street',x:0,y:0,size:11,family:old.family,fill:'#000'};
const page=items=>svg.opsToSvg([{layer:0,kind:'text',items,source:{rings:[]}}],{box:[-50,-50,50,50],width:100,height:100});
const lettered=await page([item]);
const engraved=await page([{...item,family:styles.styleFor('engraved').type.family},{...item,family:styles.styleFor('engraved').type.district.family}]);
const plain=await page([{...item,family:'Georgia, serif'}]);
const faces=text=>[...text.matchAll(/@font-face\\{font-family:'([^']+)';font-style:(\\w+)/g)].map(m=>m[1]+'/'+m[2]);
out({italic:[old.street.italic,old.water.italic,old.landmark.italic],plan:styles.styleFor('plan').type.water.italic,families,firsts,before:before.length,ready,oldAdded,added,fetched,
 lettered:faces(lettered),engraved:faces(engraved),plain:faces(plain)});
""")
    # Every style's names, quarters and title letter first in a bundled face.
    for style, first in result['firsts'].items():
        assert all(f.startswith("'CartoVox ") for f in first), (style, first)
    families = result['families']
    assert families['old-map'] == ['CartoVox Script', 'CartoVox Fallback Serif'], families
    assert families['engraved'] == ['CartoVox Serif', 'CartoVox Capitals', 'CartoVox Fallback Serif'], families
    assert families['survey'] == ['CartoVox Sans', 'CartoVox Fallback Sans'] and families['tabletop'] == ['CartoVox Legible', 'CartoVox Fallback Sans'], families
    assert families['plan'] == ['CartoVox Serif', 'CartoVox Fallback Serif'] and families['night'] == ['CartoVox Serif', 'CartoVox Fallback Serif'], families
    # The old map's face is the italic: nothing of it is slanted again.
    assert result['italic'] == [False, False, False] and result['plan'] is True, result
    # Nothing loaded where no context draws (Node); a style's own faces where one does,
    # each file once.
    assert result['before'] == 0 and result['ready'] is True, result
    assert result['oldAdded'] == ['CartoVox Script/normal', 'CartoVox Fallback Serif/normal'], result
    assert sorted(result['added']) == ['CartoVox Capitals/normal', 'CartoVox Fallback Serif/normal', 'CartoVox Script/normal', 'CartoVox Serif/italic', 'CartoVox Serif/normal'], result
    assert len(result['fetched']) == 5, result
    # An SVG carries the faces its names use, and only those.
    assert result['lettered'] == ['CartoVox Script/normal'], result
    assert sorted(result['engraved']) == ['CartoVox Capitals/normal', 'CartoVox Serif/italic', 'CartoVox Serif/normal'], result
    assert result['plain'] == [], result


def test_an_extended_name_carries_the_fallback_face_in_svg():
    result = run("""
import {readFileSync} from 'node:fs';
const styles=await import('./web/cartovox-city-art-styles.js');
const svg=await import('./web/cartovox-city-art-svg.js');
globalThis.fonts={add(){}};
globalThis.FontFace=class{constructor(family,bytes,{style}){this.family=family;this.bytes=bytes;this.style=style;}async load(){return this;}};
globalThis.fetch=async url=>{const b=readFileSync(new URL(url));return {ok:true,arrayBuffer:async()=>b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength)};};
await styles.loadMapFaces('plan');
const item={text:'Poɔm Ṫordum',x:0,y:0,size:11,family:styles.styleFor('plan').type.family,fill:'#000'};
const text=await svg.opsToSvg([{layer:0,kind:'text',items:[item],source:{rings:[]}}],{box:[-50,-50,50,50],width:100,height:100});
out({face:text.includes("CartoVox Fallback Serif"),family:(text.match(/font-family="([^"]+)/)||[])[1]||''});
""")
    assert result['face'] and 'CartoVox Fallback Serif' in result['family']
