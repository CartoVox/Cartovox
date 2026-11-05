"""The city worker pool (web/cartovox-city-pool.js) outlives its workers."""
from city_node import run

# A stand-in for a module Worker: answers 'echo' with what it holds, 'load' and 'update' keep a value
# (as a tile worker keeps its document), 'crash' dies the way an out-of-memory worker does.
FAKE = """
const {WorkerPool}=await import('./web/cartovox-city-pool.js');
let started=0,broken=0;
globalThis.Worker=class{
 constructor(url,options){this.held=null;this.dead=false;started++;this.broken=broken>0;if(broken>0)broken--;
  if(this.broken)setTimeout(()=>this.onerror?.({message:''}),1);}
 postMessage({id,action,payload}){
  if(this.broken)return;
  setTimeout(()=>{
   if(this.dead)return;
   if(action==='crash'&&!this.crashedOnce){this.crashedOnce=true;globalThis.crashes=(globalThis.crashes||0)+1;if(globalThis.crashes<=(payload?.times??1)){this.dead=true;this.onerror?.({message:''});return;}}
   if(action==='load'||action==='update'){this.held=payload;this.onmessage?.({data:{id,result:'ok'}});return;}
   this.onmessage?.({data:{id,result:{held:this.held,payload}}});
  },2);
 }
 terminate(){this.dead=true;}
};
"""


def test_a_terminated_pool_runs_the_next_job_on_new_workers():
    result = run(FAKE + """
const pool=new WorkerPool('w.js',{size:2,name:'city'});
const first=await pool.run('echo',1);
pool.terminate();
const second=await pool.run('echo',2);
out({first:first.payload,second:second.payload,started});
""")
    assert result == {'first': 1, 'second': 2, 'started': 2}


def test_a_dead_worker_is_replaced_and_its_job_runs_on_the_replacement_with_the_document():
    result = run(FAKE + """
const pool=new WorkerPool('w.js',{size:1,name:'city-tiles'});
await pool.broadcast('load',{doc:'A'});
await pool.broadcast('update',{districtId:'d1',v:1});
await pool.broadcast('update',{districtId:'d1',v:2});
const answer=await pool.run('crash',{times:1});
out({held:answer.held,replay:pool.replay.map(m=>m.action+':'+(m.payload.v??m.payload.doc)),workers:pool.all.length,started});
""")
    # The replacement got the document, then the last update of d1, before the retried job.
    assert result['held'] == {'districtId': 'd1', 'v': 2}
    assert result['replay'] == ['load:A', 'update:2']
    assert result['workers'] == 1 and result['started'] == 2


def test_workers_that_cannot_start_refuse_their_jobs_instead_of_hanging():
    result = run(FAKE + """
broken=10;
const pool=new WorkerPool('w.js',{size:1,name:'city'});
let message='';
try{await pool.run('echo',1);}catch(error){message=error.message;}
broken=0;
const after=await pool.run('echo',3);
out({message,after:after.payload});
""")
    assert result['message'] == 'A city worker stopped.'
    assert result['after'] == 3
