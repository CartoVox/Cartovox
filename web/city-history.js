/* SPDX-License-Identifier: MIT
 * CartoVox city builder history (Delta V15): undo and redo over city commands.
 *
 * An entry is {label, command, inverse}. Undo applies `inverse`; redo applies `command`
 * again. Whoever applies them (city-editor.js) hands back the fresh inverse each time,
 * because a structural command's inverse carries the chunks it replaced and those are
 * only known once it has run. Sixty steps, as Settlement Studio keeps; past that the
 * oldest falls off. Nothing here knows what a command means.
 */

export const HISTORY_LIMIT=60;

export class CityHistory{
 constructor({limit=HISTORY_LIMIT,onChange=()=>{}}={}){
  this.limit=limit;this.onChange=onChange;
  this.done=[];this.undone=[];
 }
 get canUndo(){return this.done.length>0;}
 get canRedo(){return this.undone.length>0;}
 /** The next entry undo would take back, or null. */
 get last(){return this.done[this.done.length-1]||null;}
 /** The next entry redo would put back, or null. */
 get next(){return this.undone[this.undone.length-1]||null;}

 /** A new edit: it clears the redo side, as every editor does. */
 push(entry){
  this.done.push(entry);
  if(this.done.length>this.limit)this.done.splice(0,this.done.length-this.limit);
  this.undone=[];
  this.onChange();
 }
 /** Take the last entry off for undoing; give it back through undid() once applied. */
 takeUndo(){return this.done.pop()||null;}
 /** An undo ran: `inverse` is what the redo must undo again. */
 undid(entry,inverse){this.undone.push({...entry,inverse:inverse??entry.inverse});this.onChange();}
 takeRedo(){return this.undone.pop()||null;}
 redid(entry,inverse){this.done.push({...entry,inverse:inverse??entry.inverse});this.onChange();}
 /** An undo or redo that failed puts its entry back where it was. */
 restore(entry,side){(side==='redo'?this.undone:this.done).push(entry);this.onChange();}
 clear(){this.done=[];this.undone=[];this.onChange();}
 /** Labels, oldest first, for the history panel: [{label, state: 'done'|'undone'}]. */
 list(){
  return [...this.done.map(e=>({label:e.label,state:'done'})),...[...this.undone].reverse().map(e=>({label:e.label,state:'undone'}))];
 }
}
