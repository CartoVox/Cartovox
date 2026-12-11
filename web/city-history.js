/* SPDX-License-Identifier: MIT
 * CartoVox city builder history (Delta V15): undo and redo over city commands.
 *
 * This is the city's one history. The engine (web/cartovox-city-commands.js) defines
 * how long it is and how many replaced chunks it may hold: its HISTORY_LIMIT steps, as
 * Settlement Studio kept, and its byte budget, counted the way its own history counts an
 * inverse. The page keeps the labels the history panel shows, so it keeps the entries.
 *
 * An entry is {label, command, inverse, redo?}. Undo applies `inverse`; redo applies the
 * inverse that undo answered with (`redo`), so a redo puts back the very chunks the edit
 * made rather than planning them again. Whoever applies them (city-editor.js) hands back
 * the fresh inverse each time, because a structural command's inverse carries the chunks
 * it replaced and those are only known once it has run. Past the limit or the budget the
 * oldest step falls off.
 */
import {HISTORY_LIMIT,CityHistory as EngineHistory} from './cartovox-city-commands.js';

export {HISTORY_LIMIT};
/** Replaced chunks the history may hold, bytes (the engine history's own budget). */
export const HISTORY_BYTES=new EngineHistory().maxBytes;
/** Whole-document Generate snapshots kept on the undo side: the last few only. */
export const SNAPSHOT_LIMIT=3;

/** Bytes of chunks an inverse holds: an engine restore's, or a batch's parts. */
export function inverseBytes(inverse){
 if(!inverse||typeof inverse!=='object')return 0;
 if(inverse.type==='engine.restore')return EngineHistory.size(inverse.restore);
 if(inverse.type==='restore')return EngineHistory.size(inverse);
 if(inverse.type==='city.restore'){let n=0;for(const bytes of inverse.doc?.chunks?.values?.()||[])n+=bytes.byteLength||0;return n;}
 if(inverse.type==='batch')return (inverse.commands||[]).reduce((n,part)=>n+inverseBytes(part),0);
 return 0;
}

export class CityHistory{
 constructor({limit=globalThis.AtlasUndoDepth?.steps?.(HISTORY_LIMIT)??HISTORY_LIMIT,maxBytes=HISTORY_BYTES,onChange=()=>{}}={}){
  this.limit=limit;this.maxBytes=maxBytes;this.onChange=onChange;
  this.done=[];this.undone=[];
 }
 get canUndo(){return this.done.length>0;}
 get canRedo(){return this.undone.length>0;}
 /** The next entry undo would take back, or null. */
 get last(){return this.done[this.done.length-1]||null;}
 /** The next entry redo would put back, or null. */
 get next(){return this.undone[this.undone.length-1]||null;}
 /** Bytes of replaced chunks the undo side holds. */
 get bytes(){return this.done.reduce((n,entry)=>n+inverseBytes(entry.inverse),0);}

 _trim(){
  let bytes=this.bytes;
  while(this.done.length>this.limit||(bytes>this.maxBytes&&this.done.length>1)){
   bytes-=inverseBytes(this.done[0].inverse);
   this.done.shift();
  }
  // A Generate holds a whole document, not one district's chunks: keep only the last
  // few snapshots, so re-planning a city cannot grow the history without bound.
  const snapshots=this.done.filter(entry=>entry.snapshot);
  while(snapshots.length>SNAPSHOT_LIMIT){this.done.splice(this.done.indexOf(snapshots.shift()),1);}
 }
 /** A new edit: it clears the redo side, as every editor does. */
 push(entry){
  this.done.push(entry);
  this.undone=[];
  this._trim();
  this.onChange();
 }
 /** Take the last entry off for undoing; give it back through undid() once applied. */
 takeUndo(){return this.done.pop()||null;}
 /** An undo ran: `redo` is the inverse it answered with, which puts the edit back exactly. */
 undid(entry,redo){this.undone.push({...entry,redo:redo??null});this.onChange();}
 takeRedo(){return this.undone.pop()||null;}
 /** A redo ran: `inverse` is what undoes it now. */
 redid(entry,inverse){
  const {redo:_used,...kept}=entry;
  this.done.push({...kept,inverse:inverse??entry.inverse});
  this._trim();
  this.onChange();
 }
 /** An undo or redo that failed puts its entry back where it was. */
 restore(entry,side){(side==='redo'?this.undone:this.done).push(entry);this.onChange();}
 clear(){this.done=[];this.undone=[];this.onChange();}
 /** Labels, oldest first, for the history panel: [{label, state: 'done'|'undone'}]. */
 list(){
  return [...this.done.map(e=>({label:e.label,state:'done'})),...[...this.undone].reverse().map(e=>({label:e.label,state:'undone'}))];
 }
}
