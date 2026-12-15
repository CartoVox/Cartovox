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


# Part 2: the author chooses what the Places key lists.
KEYED = TOWN + """
const base=viewOf(made.header);
const all=places.placeCandidates(base);
const church=all.find(p=>p.kind==='church'),gate=all.find(p=>p.kind==='gate');
const withKey=(keyPlaces,extra={})=>viewOf({...made.header,...extra,author:{...(made.header.author||{}),keyPlaces}});
const ids=view=>places.cityPlaces(view).map(p=>p.id);
const entry=p=>({id:p.id,kind:p.kind,at:[p.x,p.y]});
"""


def test_the_key_leaves_out_adds_and_keeps_only_the_authors_landmarks():
    result = run(KEYED + """
const mark={id:'tower1',kind:'tower',at:[church.x+30,church.y+30]};
const marked={intent:{...made.header.intent,landmarks:[mark]}};
const churches=all.filter(p=>p.kind==='church');
out({before:ids(base),
 omitted:ids(withKey({omit:[entry(church)]})),
 mine:ids(withKey({only:'mine'},marked)),
 mineAdded:ids(withKey({only:'mine',add:[entry(gate)]},marked)),
 addedAll:ids(withKey({add:churches.map(entry)})),
 churches:churches.map(p=>p.id),church:church.id,gate:gate.id});
""")
    assert result['church'] in result['before']
    assert result['omitted'] == [i for i in result['before'] if i != result['church']]
    # Only my landmarks: the author's own tower, none of the generated sights.
    assert result['mine'] == ['tower1']
    assert sorted(result['mineAdded']) == sorted(['tower1', result['gate']])
    # An added place is listed even past its kind's share of the key.
    assert set(result['churches']) <= set(result['addedAll'])


def test_the_key_choice_is_one_undoable_setting_that_none_saved_removes():
    result = run(KEYED + """
const set=editor.applyIntent(made.header,{type:'key.places',keyPlaces:{only:'mine',omit:[],add:[entry(gate)]}});
const back=editor.applyIntent(set.header,set.inverse);
const cleared=editor.applyIntent(set.header,{type:'key.places',keyPlaces:{only:'all',omit:[],add:[]}});
const bad=[];
for(const keyPlaces of [{only:'some'},{omit:'x'},{add:[{id:'a',kind:'church'}]},{add:Array.from({length:201},(_,i)=>({id:'p'+i,kind:'church',at:[0,0]}))}]){
 try{doc.validateHeader({...made.header,author:{keyPlaces}});bad.push(false);}catch{bad.push(true);}
}
doc.validateHeader(set.header);
out({saved:set.header.author.keyPlaces,back:back.header.author?.keyPlaces??null,cleared:cleared.header.author?.keyPlaces??null,bad,
 header:set.header});
""")
    assert result['saved']['only'] == 'mine' and 'omit' not in result['saved'] and len(result['saved']['add']) == 1
    assert result['back'] is None and result['cleared'] is None
    assert result['bad'] == [True, True, True, True]
    from world.city_document import validate_header
    validate_header(result['header'])
    for key_places in ({'only': 'some'}, {'omit': 'x'}, {'add': [{'id': 'a', 'kind': 'church'}]}):
        header = {**result['header'], 'author': {'keyPlaces': key_places}}
        try:
            validate_header(header)
        except ValueError:
            continue
        raise AssertionError(key_places)


def test_a_replan_keeps_the_key_choice_on_its_place():
    result = run(KEYED + """
const moved=places.rebindKeyPlaces(withKey({omit:[{id:'gone',kind:'church',at:[church.x+5,church.y]}],add:[entry(gate)]}));
const far=places.rebindKeyPlaces(withKey({omit:[{id:'gone',kind:'church',at:[church.x+5000,church.y]}]}));
out({moved,far,church:church.id,gate:gate.id});
""")
    assert result['moved']['omit'][0]['id'] == result['church']
    assert result['moved']['add'][0]['id'] == result['gate']
    assert result['far'] is None
