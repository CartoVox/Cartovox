"""CN-1: a renamed label is the place's own name, and the author chooses what the key lists.

Part 1: every drawn name carries the id its name is kept under (names.json), so "Edit
this name" renames the place: the key, the gazetteer and the world read the same name.
A sea that runs off the sheet is named at all. Part 2: header.author.keyPlaces chooses
the Places key's places; with none saved the key is what it was.
"""
from city_node import run

# A walled coast town of 8,000 with a drawn lake: a sea, a lake, gates and churches.
TOWN = """
const editor=await import('./web/city-editor.js');
const {siteEditsFor}=await import('./web/city-tools-sites.js');
const labels=await import('./web/cartovox-city-labels.js');
const places=await import('./web/cartovox-city-places.js');
const gaz=await import('./web/cartovox-city-gazetteer.js');
const {indexChunk}=await import('./web/cartovox-city-index.js');
const recipe={version:1,engine:'auto',seed:42,settlement:{name:'Saltby',population:8000,temple:true,plaza:true,port:true}};
const sheet=editor.blankGround(8000);
const first=await city.generateCity({version:1,recipe,terrain:{meta:sheet.meta,height:sheet.height,water:sheet.water},
 intent:{...plan.emptyIntent(),terrainEdits:[...siteEditsFor(recipe,'coast'),{id:'lake1',op:'water',kind:'lake',polygon:[[-250,-700],[250,-700],[250,-560],[-250,-560]]}]}});
const made=(await editor.applyCommand(first,{type:'intent.add',collection:'walls',item:{id:'w1',era:null,circuit:'auto',gates:'auto',towers_m:60,ringRoad:true,demolished:false}})).doc;
const viewOf=(header,names={})=>({header,chunks:new Map([...made.chunks].map(([id,b])=>[id,indexChunk(doc.decodeChunk(b))])),field:made.terrain,names,labelCache:{}});
"""


def test_every_drawn_name_carries_the_id_its_name_is_kept_under():
    result = run(TOWN + """
const view=viewOf(made.header);
const close=labels.placeLabels(view,.6,'plan'),far=labels.placeLabels(viewOf(made.header),3,'plan');
const all=[...close,...far];
const keyed=places.placeCandidates(view);
out({water:far.filter(l=>l.kind==='water').map(l=>l.feature).sort(),
 gates:close.filter(l=>l.kind==='gate').map(l=>l.feature),
 unnamed:all.filter(l=>['water','gate','district','street'].includes(l.kind)&&!l.feature).map(l=>[l.kind,l.text]),
 gateIds:keyed.filter(p=>p.kind==='gate').map(p=>p.id),
 churchIds:keyed.filter(p=>p.kind==='church').map(p=>p.id),
 landmarks:close.filter(l=>l.kind==='landmark'&&l.feature).map(l=>l.feature)});
""")
    # The sea runs off the sheet: before, it was deepest at the sheet's edge, its name did
    # not fit there, and it had no name to read or click.
    assert result['water'] == ['lake1', 'site.coast.0']
    assert result['gates'] and set(result['gates']) <= set(result['gateIds'])
    assert not result['unnamed'], result['unnamed']
    # A church's drawn name and its line in the key are one id.
    assert set(result['landmarks']) & set(result['churchIds'])


def test_renaming_a_label_renames_the_place_in_one_undo_step_everywhere():
    result = run(TOWN + """
const view=viewOf(made.header);
const gate=places.placeCandidates(view).find(p=>p.kind==='gate');
const lettering={at:[0,0],kind:'gate',role:'landmark',text:'Old Text',face:'script'};
let header={...made.header,author:{labels:{'0000abcd':lettering}}},names={version:1,names:{},locked:[]};
const batch={type:'batch',commands:[{type:'feature.name',id:gate.id,name:'Kingsgate'},
 {type:'label.edit',id:'0000abcd',edit:{at:[0,0],kind:'gate',role:'landmark',face:'script'}}]};
const done=editor.applyIntent(header,batch,names);
const after=viewOf(done.header,done.names.names);
const key=places.cityPlaces(after).find(p=>p.id===gate.id)?.name;
const gz=gaz.cityGazetteer(after).entries;
const undone=editor.applyIntent(done.header,done.inverse,done.names);
out({name:done.names.names[gate.id],locked:done.names.locked.includes(gate.id),edit:done.header.author.labels['0000abcd'],
 key,gazetteer:gz.find(e=>e.id===gate.id)?.name,water:gz.filter(e=>e.kind==='water').map(e=>e.id).sort(),
 undoneName:undone.names.names[gate.id]??null,undoneEdit:undone.header.author.labels['0000abcd']});
""")
    assert result['name'] == 'Kingsgate' and result['locked']
    # The lettering stays a label edit; the text left it for the place's own name.
    assert result['edit'] == {'at': [0, 0], 'kind': 'gate', 'role': 'landmark', 'face': 'script'}
    assert result['key'] == 'Kingsgate' and result['gazetteer'] == 'Kingsgate'
    assert result['water'] == ['lake1', 'site.coast.0']
    assert result['undoneName'] is None and result['undoneEdit']['text'] == 'Old Text'
