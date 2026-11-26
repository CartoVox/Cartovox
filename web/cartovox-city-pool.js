/* SPDX-License-Identifier: MIT
 * CartoVox city worker pool (Delta V15): a fixed set of module workers that run one job
 * each at a time. The engine (city-worker.js) and the tile renderer
 * (city-tile-worker.js) both run on pools of this kind.
 *
 * A worker posts {id, progress} while it works and {id, result} or {id, error} once.
 * Results carry their ArrayBuffers as transferables; nothing is serialised to JSON.
 *
 * A pool outlives its workers. terminate() stops them (cancelling a generation); the
 * next job starts fresh ones, so a page can plan a second city on the same pool. A
 * worker that dies (out of memory, say) is replaced: the job it was running is tried
 * once more on the replacement, and the replacement is first sent every broadcast the
 * others hold (the document a tile worker draws), so it answers as they do.
 */

/** min(hardwareConcurrency − 1, 8), and at least one. */
export function defaultPoolSize(){
 const cores=Number(globalThis.navigator?.hardwareConcurrency)||2;
 return Math.max(1,Math.min(cores-1,8));
}

/** Workers that die this many times in a row, without one answer between, stop the pool's
    queue: their jobs are refused rather than retried for ever. */
export const MAX_FAILURES=3;
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

const cancelled=()=>Object.assign(Error(t('Cancelled.')),{cancelled:true});

export class WorkerPool{
 constructor(url,{size=defaultPoolSize(),name='city',idleMs=0}={}){
  this.url=url;this.size=size;this.name=name;this.idleMs=idleMs;this.idleTimer=null;
  this.idle=[];this.all=[];this.queue=[];this.jobs=new Map();this.next=1;this.closed=false;
  // Broadcasts a new worker must be sent before its first job: the last of each kind
  // (one per district for 'update'); a 'load' starts the record afresh.
  this.replay=[];
  this.failures=0;this.spawned=0;
 }
 _spawn(){
  const worker=new Worker(this.url,{type:'module',name:`${this.name}-${++this.spawned}`});
  worker.pending=new Set();
  worker.onmessage=event=>this._message(worker,event.data);
  worker.onerror=event=>{event.preventDefault?.();this._fail(worker,Error(event.message||t('A {name} worker stopped.',{name:this.name})));};
  worker.onmessageerror=()=>this._fail(worker,Error(t('A {name} worker sent a message that could not be read.',{name:this.name})));
  this.all.push(worker);
  for(const {action,payload} of this.replay)this._post(worker,action,payload,()=>{},()=>{});
  return worker;
 }
 /* A broadcast-style message to one worker, answered whatever it is busy with. */
 _post(worker,action,payload,resolve,reject){
  const id=this.next++;
  this.jobs.set(id,{resolve,reject,broadcast:true,worker});
  worker.pending.add(id);
  worker.postMessage({id,action,payload});
 }
 _message(worker,data){
  const job=this.jobs.get(data?.id);
  if(!job)return;
  if(data.progress){job.onProgress?.(data.progress);return;}
  this.jobs.delete(data.id);
  this.failures=0;
  // A broadcast message is answered in turn by a worker that may be busy with a job.
  if(job.broadcast){worker.pending.delete(data.id);if(data.error)job.reject(Error(t(data.error)));else job.resolve(data.result);return;}
  worker.job=null;
  if(data.error)job.reject(Error(t(data.error)));else job.resolve(data.result);
  this._release(worker);
 }
 _fail(worker,error){
  if(!this.all.includes(worker))return;
  this.all=this.all.filter(w=>w!==worker);
  this.idle=this.idle.filter(w=>w!==worker);
  worker.terminate();
  this.failures++;
  // What the dead worker held for a broadcast is replayed to its replacement.
  for(const id of worker.pending){const job=this.jobs.get(id);this.jobs.delete(id);job?.resolve(null);}
  const job=worker.job&&this.jobs.get(worker.job);
  worker.job=null;
  if(job){
   this.jobs.delete(job.id);
   if(!job.retried&&this.failures<MAX_FAILURES){job.retried=true;this.queue.unshift(job);}
   else job.reject(error);
  }
  if(this.failures>=MAX_FAILURES){
   for(const queued of this.queue)queued.reject(error);
   this.queue=[];
   return;
  }
  this._pump();
 }
 _release(worker){this.idle.push(worker);this._pump();this._idleSoon();}
 /* With idleMs, the workers still idle that long after the last job are stopped (trim). */
 _idleSoon(){
  if(!this.idleMs)return;
  clearTimeout(this.idleTimer);
  this.idleTimer=setTimeout(()=>{this.idleTimer=null;if(!this.queue.length)this.trim();},this.idleMs);
 }
 /**
  * Stop the workers with nothing to do. A worker keeps what its last job left behind
  * until its own heap is collected, which an idle one may not do for a long time: a
  * metropolis's plan left some 600 MB in the engine's eight. The next job starts new
  * workers, sent the broadcasts on record as any new worker is.
  */
 trim(){
  const stopped=this.idle.filter(worker=>!worker.pending.size);
  for(const worker of stopped)worker.terminate();
  this.idle=this.idle.filter(worker=>!stopped.includes(worker));
  this.all=this.all.filter(worker=>!stopped.includes(worker));
  return stopped.length;
 }
 _pump(){
  while(this.queue.length&&!this.closed){
   const worker=this.idle.pop()||(this.all.length<this.size?this._spawn():null);
   if(!worker)return;
   const job=this.queue.shift();
   if(job.cancelled){this.idle.push(worker);continue;}
   worker.job=job.id;
   this.jobs.set(job.id,job);
   try{worker.postMessage({id:job.id,action:job.action,payload:job.payload},job.retried?[]:job.transfer||[]);}
   catch(error){
    // A retried job whose buffers went with the first try cannot be sent again.
    worker.job=null;this.jobs.delete(job.id);this.idle.push(worker);job.reject(error);
   }
  }
 }
 /* After terminate(), or after its workers kept dying, the next job opens the pool again. */
 _open(){
  if(this.closed){this.closed=false;this.replay=[];}
  this.failures=0;
 }
 /**
  * Run one job on the next free worker.
  * options: {transfer, onProgress, priority} — a higher priority runs sooner.
  * Returns {promise, cancel}; cancel drops a job that has not started.
  */
 submit(action,payload,{transfer=[],onProgress=null,priority=0}={}){
  this._open();
  let job;
  const promise=new Promise((resolve,reject)=>{job={id:this.next++,action,payload,transfer,onProgress,priority,resolve,reject,cancelled:false};});
  const at=this.queue.findIndex(other=>other.priority<priority);
  if(at<0)this.queue.push(job);else this.queue.splice(at,0,job);
  this._pump();
  return {promise,cancel:()=>{if(!this.jobs.has(job.id)&&!job.cancelled){job.cancelled=true;this.queue=this.queue.filter(j=>j!==job);job.reject(cancelled());}}};
 }
 run(action,payload,options){return this.submit(action,payload,options).promise;}
 /**
  * Send the same message to every worker (a document to draw, say) and wait for all.
  * The pool keeps it for any worker it starts later.
  */
 async broadcast(action,payload){
  this._open();
  if(action==='load')this.replay=[];
  // Workers started now are sent what came before; this message goes to every one below.
  while(this.all.length<this.size)this.idle.push(this._spawn());
  const key=m=>`${m.action}|${m.payload?.districtId??''}`,mine=key({action,payload});
  this.replay=this.replay.filter(m=>key(m)!==mine);
  this.replay.push({action,payload});
  const answers=await Promise.all(this.all.map(worker=>new Promise((resolve,reject)=>this._post(worker,action,payload,resolve,reject))));
  this._pump();
  return answers;
 }
 /** Stop every worker; pending jobs reject. Cancelling a generation is this. The next
     job starts new workers. */
 terminate(){
  this.closed=true;
  clearTimeout(this.idleTimer);this.idleTimer=null;
  for(const worker of this.all)worker.terminate();
  for(const job of [...this.jobs.values(),...this.queue])job.reject?.(cancelled());
  this.jobs.clear();this.queue=[];this.all=[];this.idle=[];this.replay=[];
 }
}

/** A generateCity runner on a pool of city-worker.js workers (cartovox-city.js). */
export function poolRunner(pool){
 return {
  plan:input=>pool.run('plan',input),
  fill:spec=>pool.run('fill',spec),
 };
}
