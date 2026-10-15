"""Delayed history publication must respect the polling controller owner."""
import pytest
from tests.test_geologic_history_module import NODE, _run


@pytest.mark.skipif(not NODE, reason="node is required")
@pytest.mark.parametrize("disposed", [False, True])
def test_late_completed_history_cannot_publish_after_poll_owner_lost(disposed):
    result = _run('''
      const state = {activeGeologicHistory:{id:'history_kept'}};
      let resolveResponse;
      const request = new Promise(resolve => {resolveResponse=resolve;});
      const controller = geologic.create({state, elements:{historyRunStatus:{},historyResult:{}},
        fetch:() => request});
      controller.init();
      let owns = true;
      const pending = controller.open('history_delayed', () => owns && controller.isInitialized());
      ''' + ('controller.dispose();' if disposed else 'owns=false;') + '''
      resolveResponse({ok:true,json:async()=>({id:'history_delayed',snapshots:[]})});
      return pending.then(history => ({history,active:state.activeGeologicHistory.id}));
    ''')
    assert result == {"history": None, "active": "history_kept"}


@pytest.mark.skipif(not NODE, reason="node is required")
@pytest.mark.parametrize("terminal", ["completed", "failed", "cancelled"])
def test_terminal_job_unlocks_even_if_published_or_older_history_unavailable(terminal):
    result = _run('''
      const controls={};
      const control = id => ({id, value:'',dataset:{},disabled:false,textContent:'',
        style:{setProperty(){}},classList:{add(){},remove(){},toggle(){}},
        setAttribute(key,value){this[key]=value;},addEventListener(){},removeEventListener(){}});
      for (const id of ['history-brush','history-outline','history-fill','history-eraser',
        'history-brush-size','history-brush-size-value','history-brush-cursor','history-undo',
        'history-redo','history-start-summary','history-land-share','history-landmasses',
        'history-mask-guidance','btn-close-history-editor','history-clear','history-generated',
        'history-seed','history-resolution','history-land-fraction']) controls[id]=control(id);
      controls['history-brush-size'].value='32';
      const canvas=control('canvas');canvas.width=1200;canvas.height=600;
      canvas.getContext=()=>({fillRect(){}});
      canvas.getBoundingClientRect=()=>({width:600,height:300});
      canvas.closest=()=>({style:{setProperty(){}},classList:{toggle(){}}});
      const elements={historyMaskCanvas:canvas,historyMaskState:control('mask'),
        btnRunHistory:control('run'),historyRunStatus:control('status'),historyResult:{}};
      let stored='history_lost';
      const controller=geologic.create({document:{getElementById:id=>controls[id]},elements,state:{},
        storage:{getItem:()=>stored,setItem:(_k,v)=>{stored=v;},removeItem:()=>{stored=null;}},
        fetch:async url=>{
          if(url.endsWith('/job'))return {ok:true,json:async()=>({status:TERMINAL,progress:100})};
          if(url==='/api/geologic-histories'){
            if(TERMINAL==='cancelled')throw new Error('transport failure listing old histories');
            return {ok:true,json:async()=>({histories:[{id:'history_old',seed:7}]})};
          }
          return {ok:false,status:404,json:async()=>({error:'missing'})};
        }});
      controller.init();
      return controller.restore().then(async()=>{
        for(let i=0;i<15;i++)await new Promise(resolve=>setImmediate(resolve));
        return {stored,busy:elements.btnRunHistory['aria-busy'],status:elements.historyRunStatus.textContent};
      });
    '''.replace('TERMINAL', repr(terminal)))
    assert result["stored"] is None
    assert result["busy"] == "false"
    assert "Cycle cancelled" in result["status"] if terminal == "cancelled" else "Cycle failed" in result["status"]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_a_reconnected_runs_extra_options_go_when_it_ends():
    result = _run('''
      const controls={};
      const control = id => ({id, value:'',dataset:{},disabled:false,textContent:'',
        style:{setProperty(){}},classList:{add(){},remove(){},toggle(){}},
        setAttribute(key,value){this[key]=value;},addEventListener(){},removeEventListener(){}});
      for (const id of ['history-brush','history-outline','history-fill','history-eraser',
        'history-brush-size','history-brush-size-value','history-brush-cursor','history-undo',
        'history-redo','history-start-summary','history-land-share','history-landmasses',
        'history-mask-guidance','btn-close-history-editor','history-clear','history-generated',
        'history-seed','history-land-fraction']) controls[id]=control(id);
      const select=control('history-resolution');select.tagName='SELECT';
      select.options=[{value:'120',defaultSelected:false},{value:'180',defaultSelected:true}];
      select.value='180';
      select.appendChild=option=>{option.remove=()=>{select.options=select.options.filter(row=>row!==option);};
        select.options.push(option);};
      controls['history-resolution']=select;
      controls['history-brush-size'].value='32';
      const canvas=control('canvas');canvas.width=1200;canvas.height=600;
      canvas.getContext=()=>({fillRect(){}});
      canvas.getBoundingClientRect=()=>({width:600,height:300});
      canvas.closest=()=>({style:{setProperty(){}},classList:{toggle(){}}});
      const elements={historyMaskCanvas:canvas,historyMaskState:control('mask'),
        btnRunHistory:control('run'),historyRunStatus:control('status'),historyResult:{}};
      let stored='history_lost';
      let during=null;
      const controller=geologic.create({document:{getElementById:id=>controls[id],
          createElement:()=>({value:'',textContent:''})},elements,state:{},
        storage:{getItem:()=>stored,setItem:(_k,v)=>{stored=v;},removeItem:()=>{stored=null;}},
        setTimeout:callback=>{during=select.options.map(row=>row.value);setImmediate(callback);return 1;},
        clearTimeout(){},
        fetch:(() => {let polls=0;return async url=>{
          if(url.endsWith('/job'))return {ok:true,json:async()=>(++polls===1
            ? {status:'running',progress:10,config:{height:240,seed:7,duration_myr:420}}
            : {status:'failed',progress:10,error:'stopped'})};
          if(url==='/api/geologic-histories')return {ok:true,json:async()=>({histories:[]})};
          return {ok:false,status:404,json:async()=>({error:'missing'})};
        };})()});
      controller.init();
      return controller.restore().then(async()=>{
        for(let i=0;i<30;i++)await new Promise(resolve=>setImmediate(resolve));
        return {during,after:select.options.map(row=>row.value),value:select.value,stored};
      });
    ''')
    assert result["during"] == ["120", "180", "240"]
    assert result["after"] == ["120", "180"] and result["value"] == "180"
    assert result["stored"] is None
