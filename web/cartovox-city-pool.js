/* SPDX-License-Identifier: MIT
 * CartoVox city worker pool (Delta V15): a fixed set of module workers that run one job
 * each at a time. The engine (city-worker.js) and the tile renderer
 * (city-tile-worker.js) both run on pools of this kind.
 *
 * A worker posts {id, progress} while it works and {id, result} or {id, error} once.
 * Results carry their ArrayBuffers as transferables; nothing is serialised to JSON.
 */

/** min(hardwareConcurrency − 1, 8), and at least one. */
export function defaultPoolSize(){
 const cores=Number(globalThis.navigator?.hardwareConcurrency)||2;
 return Math.max(1,Math.min(cores-1,8));
}

export class WorkerPool{
 constructor(url,{size=defaultPoolSize(),name='city'}={}){
  this.url=url;this.size=size;this.name=name;
  this.idle=[];this.all=[];this.queue=[];this.jobs=new Map();this.next=1;this.closed=false;
 }
 _spawn(){
  const worker=new Worker(this.url,{type:'module',name:`${this.name}-${this.all.length+1}`});
  worker.onmessage=event=>this._message(worker,event.data);
  worker.onerror=event=>{event.preventDefault?.();this._fail(worker,Error(event.message||'A city worker stopped.'));};
  this.all.push(worker);
  return worker;
 }
 _message(worker,data){
  const job=this.jobs.get(data?.id);
  if(!job)return;
  if(data.progress){job.onProgress?.(data.progress);return;}
  this.jobs.delete(data.id);
  // A broadcast message is answered in turn by a worker that may be busy with a job.
  if(job.broadcast){if(data.error)job.reject(Error(data.error));else job.resolve(data.result);return;}
  worker.job=null;
  if(data.error)job.reject(Error(data.error));else job.resolve(data.result);
  this._release(worker);
 }
 _fail(worker,error){
  const job=worker.job&&this.jobs.get(worker.job);
  if(job){this.jobs.delete(worker.job);job.reject(error);}
  worker.job=null;
  this.all=this.all.filter(w=>w!==worker);
  this.idle=this.idle.filter(w=>w!==worker);
  worker.terminate();
  this._pump();
 }
 _release(worker){this.idle.push(worker);this._pump();}
 _pump(){
  while(this.queue.length&&!this.closed){
   const worker=this.idle.pop()||(this.all.length<this.size?this._spawn():null);
   if(!worker)return;
   const job=this.queue.shift();
   if(job.cancelled){this.idle.push(worker);continue;}
   worker.job=job.id;
   this.jobs.set(job.id,job);
   worker.postMessage({id:job.id,action:job.action,payload:job.payload},job.transfer||[]);
  }
 }
 /**
  * Run one job on the next free worker.
  * options: {transfer, onProgress, priority} — a higher priority runs sooner.
  * Returns {promise, cancel}; cancel drops a job that has not started.
  */
 submit(action,payload,{transfer=[],onProgress=null,priority=0}={}){
  if(this.closed)throw Error('The city workers have stopped.');
  let job;
  const promise=new Promise((resolve,reject)=>{job={id:this.next++,action,payload,transfer,onProgress,priority,resolve,reject,cancelled:false};});
  const at=this.queue.findIndex(other=>other.priority<priority);
  if(at<0)this.queue.push(job);else this.queue.splice(at,0,job);
  this._pump();
  return {promise,cancel:()=>{if(!this.jobs.has(job.id)&&!job.cancelled){job.cancelled=true;this.queue=this.queue.filter(j=>j!==job);job.reject(Object.assign(Error('Cancelled.'),{cancelled:true}));}}};
 }
 run(action,payload,options){return this.submit(action,payload,options).promise;}
 /** Send the same message to every worker (a document to draw, say) and wait for all. */
 async broadcast(action,payload){
  while(this.all.length<this.size)this._release(this._spawn());
  return Promise.all(this.all.map(worker=>new Promise((resolve,reject)=>{
   const id=this.next++;
   this.jobs.set(id,{resolve,reject,broadcast:true});
   worker.postMessage({id,action,payload});
  })));
 }
 /** Stop every worker; pending jobs reject. Cancelling a generation is this. */
 terminate(){
  this.closed=true;
  for(const worker of this.all)worker.terminate();
  for(const job of [...this.jobs.values(),...this.queue])job.reject?.(Object.assign(Error('Cancelled.'),{cancelled:true}));
  this.jobs.clear();this.queue=[];this.all=[];this.idle=[];
 }
}

/** A generateCity runner on a pool of city-worker.js workers (cartovox-city.js). */
export function poolRunner(pool){
 return {
  plan:input=>pool.run('plan',input),
  fill:spec=>pool.run('fill',spec),
 };
}
