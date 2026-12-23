"""City exports that print (CS-1, audit 13 Dec 2026): a whole-town PDF shows its
buildings, and a picture's lettering is sized for the paper it will print on.

The PDF picked its level of detail by the page's points: a town on A3 at about 2 m
a point was drawn at the blocks' detail, so the sheet had no buildings, though a
300 dpi print shows a house as a dozen dots. And a PNG or SVG lettered its names
in screen pixels whatever its size, so a 6,172 pixel city printed on A1 had street
names about a millimetre tall.
"""
import json
import re
import zlib

import pytest

pypdf = pytest.importorskip("pypdf")

from city_node import run

def _town(**recipe):
    return f"const site = {json.dumps(recipe)};" + """
const tiles=await import('./web/cartovox-city-tiles.js');
const paint=await import('./web/cartovox-city-paint.js');
const png=await import('./web/cartovox-city-art-png.js');
const exp=await import('./web/city-export.js');
const {PX_PT,PAGE_SIZES}=await import('./web/cartovox-city-art-pdf.js');
const generated=await city.generateCity(inputFor(15000,{seed:7,...site}));
const view=tiles.loadDocView(generated.header,{terrain:{height:generated.terrainFiles.height,water:generated.terrainFiles.water},chunks:Object.fromEntries(generated.chunks)});
const [x,y,w,h]=generated.header.frame.extent,area=[x,y,x+w,y+h];
const f=v=>{const r=Math.round(v*1000)/1000;return Object.is(r,-0)?'0':String(r);};
const rg=hex=>{const n=parseInt(hex.slice(1),16);return `${f((n>>16&255)/255)} ${f((n>>8&255)/255)} ${f((n&255)/255)} rg`;};
"""


def _content(path):
    """Every page's decompressed content stream."""
    pypdf = pytest.importorskip('pypdf')
    reader = pypdf.PdfReader(str(path), strict=True)
    return [page.get_contents().get_data().decode('latin-1') for page in reader.pages]


def _filled_paths(stream, colours):
    """Closed paths (`... h`) filled in one of `colours` (PDF `r g b rg` strings)."""
    count = 0
    for block in stream.split('\nQ'):
        lines = block.split('\n')
        if any(line.strip().endswith(colour) or (colour + ' ') in line for line in lines for colour in colours):
            count += sum(1 for line in lines if re.match(r'^-?[\d.]+ -?[\d.]+ m ', line) and line.endswith(' h'))
    return count


def test_a_whole_town_on_a3_prints_its_buildings(tmp_path):
    result = run(_town() + f"""
const fs=await import('node:fs');
const sheet=[PAGE_SIZES.A3[1],PAGE_SIZES.A3[0]],{{k}}=tiles.posterLayout(area,{{sheet,margin:28}});
const pdf=png.joinBytes(await tiles.areaPdf(view,{{area,sheet,style:'plan',furniture:[],title:'Saltmere'}}));
fs.writeFileSync({json.dumps(str(tmp_path / 'town.pdf'))},pdf);
const detail=tiles.printDetailMpp(view,area,k);
const {{ops}}=tiles.opsForBox(view,area,PX_PT/k,'plan',{{labels:false,lodMpp:detail}});
const buildings=ops.filter(op=>op.layer===paint.LAYERS.buildings&&op.kind==='polygons'&&/^#/.test(op.fill||''));
let count=0;for(const d of generated.header.plan.districts){{const c=view.chunks.get(d.id);if(c)count+=c.chunk.buildings.count;}}
out({{pointMpp:PX_PT/k,oldLod:paint.lodFor(PX_PT/k),lod:paint.lodFor(detail),dotMpp:72/300/k,colours:[...new Set(buildings.map(op=>rg(op.fill)))],count,bytes:pdf.length}});
""")
    # The page's points would have picked the blocks' detail: no buildings.
    assert result['oldLod'] == 'blocks' and result['pointMpp'] >= 1
    # 300 dpi picks the buildings' detail.
    assert result['lod'] == 'buildings' and result['dotMpp'] < 1
    [stream] = _content(tmp_path / 'town.pdf')
    drawn = _filled_paths(stream, result['colours'])
    assert result['count'] > 1000
    assert drawn >= .9 * result['count'], (drawn, result['count'])
    assert result['bytes'] < 4_000_000


def test_a_poster_sheet_carries_its_own_part_of_the_town_not_all_of_it(tmp_path):
    result = run(_town() + f"""
const fs=await import('node:fs');
const sheet=[...PAGE_SIZES.A4];
for(const [name,n] of [['one',1],['poster',2]]){{
 const pdf=png.joinBytes(await tiles.areaPdf(view,{{area,sheet,cols:n,rows:n,style:'plan',furniture:[],title:'Saltmere'}}));
 fs.writeFileSync({json.dumps(str(tmp_path))}+'/'+name+'.pdf',pdf);
}}
out({{}});
""")
    assert result == {}
    [whole] = _content(tmp_path / 'one.pdf')
    sheets = _content(tmp_path / 'poster.pdf')
    assert len(sheets) == 4
    # Each quarter draws about a quarter of what the poster draws, never the whole town
    # clipped (which made a 4 x 4 A0 poster of a city of a million a 1 GB file).
    total = sum(len(zlib.compress(page.encode('latin-1'))) for page in sheets)
    assert max(len(page) for page in sheets) < .8 * sum(len(page) for page in sheets)
    assert total < 4 * len(zlib.compress(whole.encode('latin-1')))


def test_a_picture_letters_its_street_names_for_its_paper(tmp_path):
    result = run(_town() + f"""
const fs=await import('node:fs');
const mpp=.25,{{width,height}}=exp.pngSize(area,mpp);
const out_={{width,height,rows:[]}};
for(const paper of ['A3','A1','A0']){{
 const print={{paper,landscape:true}},scale=exp.exportText(width,height,print),ppp=exp.printPointsPerPixel(width,height,print);
 const {{ops}}=tiles.opsForBox(view,area,mpp,'plan',{{textScale:scale}});
 const streets=ops.filter(op=>op.kind==='text').flatMap(op=>op.items).filter(item=>item.kind==='street');
 // A street name's capitals on paper: its size in pixels, times points a pixel, in mm.
 const caps=streets.map(item=>item.size/mpp*exp.CAP_EM*ppp*25.4/72);
 out_.rows.push({{paper,scale,named:streets.length,smallest:Math.min(...caps),screen:exp.streetCapMm('plan',1,ppp)}});
}}
const print={{paper:'A1',landscape:true}};
const svg=await tiles.areaSvg(view,{{area,width,height,style:'plan',furniture:[],textScale:exp.exportText(width,height,print)}});
fs.writeFileSync({json.dumps(str(tmp_path / 'town.svg'))},svg);
const plain=await tiles.areaSvg(view,{{area,width,height,style:'plan',furniture:[]}});
fs.writeFileSync({json.dumps(str(tmp_path / 'plain.svg'))},plain);
// The PDF letters in points: a screen pixel of type is three quarters of a point.
const sheet=[PAGE_SIZES.A3[1],PAGE_SIZES.A3[0]],{{k}}=tiles.posterLayout(area,{{sheet,margin:28}});
const {{ops}}=tiles.opsForBox(view,area,PX_PT/k,'plan',{{labelMpp:PX_PT/k}});
const pdfCaps=ops.filter(op=>op.kind==='text').flatMap(op=>op.items).filter(item=>item.kind==='street').map(item=>item.size*k*exp.CAP_EM*25.4/72);
out_.pdf={{named:pdfCaps.length,smallest:Math.min(...pdfCaps)}};
out_.svgScale=exp.exportText(width,height,print);
out(out_);
""")
    for row in result['rows']:
        # The screen's lettering would print about a millimetre tall on a big sheet.
        if row['paper'] in ('A1', 'A0'):
            assert row['screen'] < 1.6
        assert row['named'] > 3 and row['smallest'] >= 1.6, row
    assert result['pdf']['named'] >= 1 and result['pdf']['smallest'] >= 1.6
    # The SVG's names are drawn at the grown size: font sizes in its own pixels.
    def sizes(name):
        text = (tmp_path / name).read_text()
        return sorted(float(v) for v in re.findall(r'font-size="([\d.]+)"', text))
    grown, plain = sizes('town.svg'), sizes('plain.svg')
    assert grown and plain and grown[0] >= plain[0] * result['svgScale'] * .99


def test_a_small_picture_keeps_the_screens_lettering():
    result = run("""
const exp=await import('./web/city-export.js');
const art=await import('./web/cartovox-city-art-styles.js');
const boost=art.letterBoost('plan');
out({small:exp.exportText(800,600,{paper:'A4',landscape:true}),large:exp.exportText(12000,8000,{paper:'A4',landscape:true}),
 screen:exp.exportText(12000,8000,{paper:'screen'}),boost});
""")
    # A picture too small to need the paper's pixel size still holds the street's
    # millimetre capitals (the boost), and is never shrunk below them.
    assert result['small'] == pytest.approx(result['boost'])
    assert result['boost'] > 1 and result['large'] > 5
    # A picture for a screen or a virtual tabletop keeps the map's own lettering.
    assert result['screen'] == 1


def test_an_extended_city_name_keeps_its_letters_in_the_pdf(tmp_path):
    result = run(f"""
const fs=await import('node:fs');
const pdf=await import('./web/cartovox-city-art-pdf.js');
const png=await import('./web/cartovox-city-art-png.js');
const item={{text:'Poɔm Ṫordum',x:0,y:0,size:12,family:"'CartoVox Serif', Georgia, serif",fill:'#000'}};
const bytes=Buffer.from(png.joinBytes(await pdf.opsToPdf([{{size:[595.28,841.89],map:[28,28,539,785],box:[-100,-100,100,100],ops:[{{layer:1,kind:'text',items:[item],source:{{rings:[]}}}}],paper:'#ffffff',pageOps:[]}}],{{}})));
fs.writeFileSync({json.dumps(str(tmp_path / 'glyph.pdf'))},bytes);
out({{bytes:bytes.length}});
""")
    reader = pypdf.PdfReader(str(tmp_path / 'glyph.pdf'), strict=False)
    fonts = reader.pages[0]['/Resources']['/Font']
    assert any(fonts[key].get_object().get('/Subtype') == '/Type0' for key in fonts)
    stream = reader.pages[0].get_contents().get_data()
    assert b'/F7' in stream and b'<0214>' in stream and b'<0361>' in stream


def test_a3_coastal_town_with_buildings_stays_within_the_adventure_audit_budget():
    town = _town(waterSystem=dict(version=1, basis='authored', surface='coast', bearingDeg=30))
    sizes = run(town + """
const sheet=[PAGE_SIZES.A3[1],PAGE_SIZES.A3[0]],sizes={};
for(const style of ['adventure','engraved','old-map','ink-and-wash']){
 const parts=await tiles.areaPdf(view,{area,sheet,style,furniture:[],title:'Saltmere'});
 sizes[style]=png.joinBytes(parts).length;
}
out(sizes);
""")
    assert max(sizes.values()) <= 194_215 * 1.30, sizes


def test_a_picture_past_32768_pixels_is_one_png_and_not_watermarked():
    result = run("""
const exp=await import('./web/city-export.js');
const png=await import('./web/cartovox-city-art-png.js');
const wide=exp.pngSize([0,0,40000,40000],1);
const past=exp.pngSize([0,0,32769,100],1);
const sheet={style:'plan',header:{name:'Metropolis',author:{}},furnitureSpec(){return {};},
 pool:{run:async()=>[],submit(_action,body){const part=body.part;return {cancel(){},promise:Promise.resolve({pixels:new Uint8Array(part[2]*part[3]*4)})};}}};
const made=await exp.exportPng(sheet,{area:[0,0,40000,128],mpp:1,show:{}});
const bytes=png.joinBytes(made.parts);
const data=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
const types=[];
for(let i=8;i+8<=bytes.length;){
 const n=data.getUint32(i);
 types.push(String.fromCharCode(bytes[i+4],bytes[i+5],bytes[i+6],bytes[i+7]));
 i+=12+n;
}
out({side:exp.PNG_MAX_SIDE,width:wide.width,height:wide.height,tiled:wide.tiled,pastTiled:past.tiled,
 type:made.type,ext:made.ext,tiles:made.tiles||0,pngWidth:made.width,pngHeight:made.height,
 sig:[...bytes.subarray(0,8)],ihdrW:data.getUint32(16),ihdrH:data.getUint32(20),bytes:bytes.length,types});
""")
    assert result['side'] >= 40000
    assert result['width'] == 40000 and result['height'] == 40000 and result['tiled'] is False
    assert result['pastTiled'] is False
    assert result['type'] == 'image/png' and result['ext'] == 'png' and result['tiles'] == 0
    assert result['pngWidth'] == 40000 and result['pngHeight'] == 128
    assert result['sig'] == [137, 80, 78, 71, 13, 10, 26, 10]
    assert result['ihdrW'] == 40000 and result['ihdrH'] == 128
    assert result['types'][0] == 'IHDR' and result['types'][-1] == 'IEND'
    assert set(result['types']) <= {'IHDR', 'IDAT', 'IEND'}
    assert result['bytes'] < 40000 * 128


def _pdf_key_layout(population):
    """Lay a whole city's PDF furniture out the way the export does, and say
    where the map key sits against the buildings and the empty page margin."""
    return _town() + f"""
const furniture=await import('./web/cartovox-city-furniture.js');
const styles=await import('./web/cartovox-city-art-styles.js');
const generatedCity=await city.generateCity(inputFor({population},{{seed:7}}));
const cityView=tiles.loadDocView(generatedCity.header,{{terrain:{{height:generatedCity.terrainFiles.height,water:generatedCity.terrainFiles.water}},chunks:Object.fromEntries(generatedCity.chunks)}});
cityView.style='plan';
cityView.furnitureSpec=({{unit,show}})=>({{show,title:generatedCity.header.name||'City',subtitle:'',legend:[],legendHeading:'Map key',north:'N',unit}});
const [cx,cy,cw,ch]=generatedCity.header.frame.extent,cityArea=[cx,cy,cx+cw,cy+ch];
function buildingBoxes(view,area,mpp){{
 const boxes=[];
 for(const chunk of view.chunks.values()){{
  const c=chunk.chunk,[ox,oy]=c.origin;
  for(let i=0;i<c.buildings.count;i++){{
   let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
   for(let v=c.buildings.offsets[i];v<c.buildings.offsets[i+1];v++){{
    const px=(c.buildings.coords[2*v]+ox-area[0])/mpp,py=(c.buildings.coords[2*v+1]+oy-area[1])/mpp;
    if(px<x0)x0=px;if(py<y0)y0=py;if(px>x1)x1=px;if(py>y1)y1=py;
   }}
   boxes.push([x0,y0,x1,y1]);
  }}
 }}
 return boxes;
}}
function overlapCount(box,buildings){{
 return buildings.filter(b=>b[0]<=box[2]&&b[2]>=box[0]&&b[1]<=box[3]&&b[3]>=box[1]).length;
}}
const rows=[];
for(const paper of Object.keys(PAGE_SIZES)){{
 for(const landscape of [true,false]){{
  const sheet=landscape?[Math.max(...PAGE_SIZES[paper]),Math.min(...PAGE_SIZES[paper])]:[Math.min(...PAGE_SIZES[paper]),Math.max(...PAGE_SIZES[paper])];
  const margin=28,{{map,inner}}=tiles.posterLayout(cityArea,{{sheet,margin}});
  const [left,top,mw,mh]=map,mppPt=(cityArea[2]-cityArea[0])/mw;
  const unit=Math.max(PX_PT,Math.min(mw,mh)/1100);
  const keys=tiles.legendFor(cityView,cityArea,Math.max(mppPt,.25),'plan');
  const {{legendEntries}}=await import('./web/city-view.js');
  const laid=typeof exp.layoutPdfFurniture==='function'
   ?await exp.layoutPdfFurniture(cityView,{{area:cityArea,paper,landscape,show:{{title:true,legend:true,scale:true,compass:true}}}})
   :null;
  let ops,keyBox,mapBox;
  if(laid){{
   ops=laid.furniture;keyBox=laid.keyBox;mapBox=laid.mapBox;
  }}else{{
   const spec={{show:{{title:true,legend:true,scale:true,compass:true}},title:generatedCity.header.name||'City',
    legend:legendEntries(keys),legendHeading:'Map key',north:'N',unit}};
   ops=furniture.furnitureOps(spec,'plan',mw,mh,mppPt).map(op=>exp.shift(op,left,top));
   const boxes=furniture.furnitureBoxes(ops);
   keyBox=boxes.find(b=>(b[2]-b[0])>60&&(b[3]-b[1])>80)||boxes[0];
   mapBox=[left,top,left+mw,top+mh];
  }}
  const buildings=buildingBoxes(cityView,cityArea,mppPt).map(([x0,y0,x1,y1])=>[x0+left,y0+top,x1+left,y1+top]);
  const keyW=keyBox[2]-keyBox[0],keyH=keyBox[3]-keyBox[1];
  const edge=margin-14;  // A printer stops about 5 mm from the paper's edge.
  const marginFits=left+edge>=keyW||inner[0]-(left+mw)+edge>=keyW||top+edge>=keyH||inner[1]-(top+mh)+edge>=keyH;
  const printable=keyBox[0]>=-edge-.01&&keyBox[1]>=-edge-.01&&keyBox[2]<=inner[0]+edge+.01&&keyBox[3]<=inner[1]+edge+.01;
  const inMargin=keyBox[2]<=mapBox[0]+1||keyBox[0]>=mapBox[2]-1||keyBox[3]<=mapBox[1]+1||keyBox[1]>=mapBox[3]-1;
  rows.push({{paper,landscape,hit:overlapCount(keyBox,buildings),marginFits,inMargin,printable,keyBox,mapBox,inner}});
 }}
}}
out({{rows,buildings:cityView.buildingCounts}});
"""


def test_a_whole_city_pdf_puts_the_map_key_off_every_building():
    """A whole city on A3: the map key sat on the town while the page margins
    were empty. The key goes in a margin that holds it, else the emptiest
    corner, and covers no building, for every page size and both orientations."""
    small = run(_pdf_key_layout(15000), timeout=180)
    large = run(_pdf_key_layout(80000), timeout=300)
    for label, result in (('town', small), ('city', large)):
        assert result['rows'], label
        for row in result['rows']:
            assert row['hit'] == 0, (label, row)
            assert row['printable'], (label, row)
            if row['marginFits']:
                assert row['inMargin'], (label, row)
