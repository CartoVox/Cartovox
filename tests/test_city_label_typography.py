"""Town lettering (TT-6): names follow a bend, a bundled face, and a millimetre size.

Street capitals print from type.sizes_mm. A sheet that fills A4 or A1 holds them
between 3 and 4 mm. An edit is kept by its anchor when the names are placed again.
"""
import json

import pytest

from city_node import run

pypdf = pytest.importorskip('pypdf')


def test_a_bend_is_lettered_in_svg_and_pdf(tmp_path):
    result = run(f"""
const fs=await import('node:fs');
const labels=await import('./web/cartovox-city-labels.js');
const svg=await import('./web/cartovox-city-art-svg.js');
const pdf=await import('./web/cartovox-city-art-pdf.js');
const png=await import('./web/cartovox-city-art-png.js');
const bend=[[0,0],[120,0],[120,120]];
const glyphs=labels.glyphsAlong('BEND',bend,{{size:8,along:.5}});
const angles=[...new Set(glyphs.map(g=>Math.round(g.angle*10)/10))];
const left=labels.glyphsAlong('ROAD',[[200,0],[0,0]],{{size:6,along:.5}});
const road=Object.fromEntries(left.map(g=>[g.ch,g.x]));
const upright=left.every(g=>Math.abs(g.angle)<=Math.PI/2+1e-6);
const box=[-20,-20,160,160];
const family="'CartoVox Serif', Georgia, serif";
const curved={{text:'BEND',x:60,y:60,size:8,along:.5,curve:true,path:bend,fill:'#24180f',family,weight:400}};
const straight={{text:'STRAIGHT',x:40,y:140,size:8,fill:'#24180f',family,weight:400}};
const op={{layer:1,kind:'text',items:[curved,straight],source:{{rings:[]}}}};
const picture=await svg.opsToSvg([op],{{box,width:360,height:360,style:'plan'}});
fs.writeFileSync({json.dumps(str(tmp_path / 'curve.svg'))},picture);
const bytes=Buffer.from(png.joinBytes(await pdf.opsToPdf([{{
 size:[595.28,841.89],map:[28,28,500,500],box,ops:[op],paper:'#ffffff',pageOps:[]
}}],{{}})));
fs.writeFileSync({json.dumps(str(tmp_path / 'curve.pdf'))},bytes);
out({{glyphs:glyphs.length,angles:angles.length,upright,roadR:road.R,roadD:road.D,
 textPath:picture.includes('<textPath'),straightText:picture.includes('>STRAIGHT<')}});
""")
    assert result['glyphs'] == 4 and result['angles'] >= 2
    assert result['upright'] is True and result['roadR'] < result['roadD']
    assert result['textPath'] is True and result['straightText'] is True
    svg = (tmp_path / 'curve.svg').read_text()
    assert svg.count('<textPath') == 1
    assert 'startOffset=' in svg and 'text-anchor="middle"' in svg
    [stream] = [page.get_contents().get_data().decode('latin-1')
                for page in pypdf.PdfReader(str(tmp_path / 'curve.pdf'), strict=False).pages]
    assert stream.count('(STRAIGHT)') == 1
    assert stream.count(' Tm') >= 5
    assert all(f'({ch})' in stream for ch in 'BEND')


def test_an_edit_keeps_its_anchor_and_a_sheet_holds_three_millimetres():
    result = run("""
const tiles=await import('./web/cartovox-city-tiles.js');
const labels=await import('./web/cartovox-city-labels.js');
const art=await import('./web/cartovox-city-art-styles.js');
const exp=await import('./web/city-export.js');
const pdf=await import('./web/cartovox-city-art-pdf.js');
const cityDoc=await import('./web/cartovox-city-doc.js');
const made=await city.generateCity(inputFor(4000,{seed:11}));
const view=tiles.loadDocView(made.header,{terrain:made.terrainFiles,chunks:Object.fromEntries(made.chunks)});
const [x,y,w,h]=made.header.frame.extent,area=[x,y,x+w,y+h];
const roleCap=art.roleCapMm('plan','street');
const sheetFill={};
for(const paper of ['A4','A1']){
 const print={paper,landscape:true},width=6000,height=4000;
 const scale=exp.exportText(width,height,print,'plan'),ppp=exp.printPointsPerPixel(width,height,print);
 sheetFill[paper]=exp.streetCapMm('plan',scale,ppp);
}
const posters={};
for(const paper of ['A4','A1']){
 const size=pdf.PAGE_SIZES[paper],sheet=[Math.max(...size),Math.min(...size)];
 const {k}=tiles.posterLayout(area,{sheet,margin:28}),mpp=pdf.PX_PT/k,scale=art.letterBoost('plan');
 const {ops}=tiles.opsForBox(view,area,mpp,'plan',{labelMpp:mpp,textScale:scale});
 const items=ops.filter(op=>op.kind==='text').flatMap(op=>op.items);
 const of=kind=>items.filter(item=>item.kind===kind).map(item=>item.size*k*exp.CAP_EM*25.4/72);
 const streets=of('street'),arterials=of('arterial');
 posters[paper]={street:streets.length?{min:Math.min(...streets),max:Math.max(...streets),n:streets.length}:null,
  arterial:arterials.length?{min:Math.min(...arterials),max:Math.max(...arterials),n:arterials.length}:null,mpp};
}
const placed=labels.placeLabels(view,.4,'plan');
const street=placed.find(l=>l.role==='street'&&l.path&&l.path.length>=2&&l.anchor);
if(!street)throw Error('no street name');
const cap=art.roleCapMm('plan',street.role),slide=(street.along??.5)<.5?.92:.08;
view.header={...view.header,author:{labels:{[street.anchor]:{at:[street.x,street.y],kind:street.kind,role:street.role,text:'Salt Lane',sizeMm:cap*1.5,face:'sans',along:slide}}}};
view.labelCache={};
const edited=labels.placeLabels(view,.4,'plan');
const hit=edited.find(l=>l.anchor===street.anchor);
if(!hit)throw Error('the edited name was not placed '+JSON.stringify({named:edited.length,texts:edited.filter(l=>l.kind==='street').slice(0,6).map(l=>l.text)}));
view.header={...view.header,author:{labels:{[street.anchor]:{at:[street.x,street.y],kind:'street',hide:true}}}};
view.labelCache={};
const hidden=labels.placeLabels(view,.4,'plan').some(l=>l.anchor===street.anchor);
view.header={...view.header,author:{lettering:{face:'capitals',halo:false,shadow:true,tracking:.08}}};
view.labelCache={};
const sample=labels.placeLabels(view,.4,'plan').find(l=>l.role==='street');
view.header={...view.header,author:{labels:{[street.anchor]:{at:[street.x+12,street.y-8],kind:'street',text:'Salt Lane'}}}};
const kept=labels.rebindLabelEdits(view).header.author.labels[street.anchor];
const good={...made.header,author:{lettering:{face:'serif',tracking:.1},labels:{[street.anchor]:{at:[street.x,street.y],kind:'street',text:'Salt Lane',sizeMm:3.4,along:.4}}}};
cityDoc.validateHeader(good);
let badFace=false;
try{cityDoc.validateHeader({...made.header,author:{lettering:{face:'comic'}}});}catch(error){badFace=/bundled/.test(error.message);}
out({roleCap,boost:art.letterBoost('plan'),fill:sheetFill,posters,
 edit:{text:hit.text,ratio:hit.size/street.size,curve:!!hit.curve,moved:Math.hypot(hit.x-street.x,hit.y-street.y),family:hit.family,along:hit.along},
 hidden,lettering:sample?{family:sample.family,halo:sample.halo,shadow:sample.shadow||null,tracking:sample.tracking}:null,
 rebind:kept?{text:kept.text,dx:kept.at[0]-street.x,dy:kept.at[1]-street.y}:null,badFace,
 paths:placed.filter(l=>l.kind==='street'&&l.path).length,curved:placed.filter(l=>l.curve).length});
""")
    assert 3 <= result['roleCap'] <= 4
    assert result['boost'] == pytest.approx(4.8 / (11 * 25.4 / 96), rel=1e-3)
    for paper in ('A4', 'A1'):
        assert 3 <= result['fill'][paper] <= 4, (paper, result['fill'][paper])
        streets = result['posters'][paper]['street']
        assert streets and streets['n'] >= 1
        assert 3 <= streets['min'] and streets['max'] <= 4, (paper, streets)
        arterials = result['posters'][paper]['arterial']
        if arterials:
            assert 3 <= arterials['min'] and arterials['max'] <= 4, (paper, arterials)
    edit = result['edit']
    assert edit['text'] == 'Salt Lane' and edit['curve'] is True
    assert edit['ratio'] == pytest.approx(1.5, rel=0.02)
    assert edit['moved'] > 1 and 'CartoVox Sans' in edit['family']
    assert result['hidden'] is False
    assert result['lettering']['halo'] is None
    assert result['lettering']['shadow'] == '#5a4636'
    assert 'CartoVox Capitals' in result['lettering']['family']
    assert result['lettering']['tracking'] == pytest.approx(0.08, abs=1e-6)
    assert result['rebind']['text'] == 'Salt Lane'
    assert abs(result['rebind']['dx']) < 30 and abs(result['rebind']['dy']) < 30
    assert result['badFace'] is True
    assert result['paths'] >= 1
