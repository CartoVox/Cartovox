/* SPDX-License-Identifier: MIT
 * CartoVox settlement randomness: named streams and position-keyed draws.
 *
 * Two rules make the generator reproducible and refactor-proof:
 *
 * 1. Every stage draws from a stream named after itself, so adding a decoration
 *    pass can never shift a building. The old engine intended this and derived
 *    streams by XORing the seed, which leaves the streams visibly correlated.
 * 2. Nothing draws from a shared stream while iterating geometry. Draws are keyed
 *    on a quantised coordinate, so randomness is a pure function of position. A
 *    stage can then be re-run, re-ordered, or applied to a subset without moving
 *    anything that was already placed.
 */
import * as Det from './cartovox-settlement-math.js';

// Integer avalanche (Murmur-style finaliser). Used to decorrelate stream seeds.
export function hash32(x){
 x=(x|0)^(x>>>16);x=Math.imul(x,0x7feb352d);
 x^=x>>>15;x=Math.imul(x,0x846ca68b);
 x^=x>>>16;return x>>>0;
}

export function fnv1a(text){
 let h=0x811c9dc5;
 for(let i=0;i<text.length;i++){h^=text.charCodeAt(i);h=Math.imul(h,0x01000193);}
 return h>>>0;
}

// sfc32. Chosen over the previous LCG because a power-of-two-modulus LCG has
// period 2, 4, 8 ... in its low bits, which is exactly where the mantissa comes from.
export function sfc32(a,b,c,d){
 a>>>=0;b>>>=0;c>>>=0;d>>>=0;
 return function(){
  const t=(a+b|0)+d|0;d=d+1|0;a=b^b>>>9;b=c+(c<<3)|0;c=c<<21|c>>>11;c=c+t|0;
  return (t>>>0)/4294967296;
 };
}

function seeded(word){
 const a=hash32(word),b=hash32(a^0x9e3779b9),c=hash32(b^0x85ebca6b),d=hash32(c^0xc2b2ae35);
 const rng=sfc32(a,b,c,d);
 for(let i=0;i<8;i++)rng();// discard the correlated head
 return rng;
}

/**
 * Build the stream factory for one settlement seed.
 * `stream(name)` is for whole-settlement decisions made once, in a fixed order.
 * `streamFor(name, id)` is for anything decided per feature; pass a stable id.
 */
export function streams(seed){
 const base=hash32(seed>>>0);
 return {
  seed,
  stream:name=>seeded(base^fnv1a(name)),
  streamFor:(name,id)=>seeded(base^fnv1a(name)^hash32(id>>>0)),
 };
}

// Stable ids from position. Quantising to 0.25 m keeps the id stable against the
// float noise of an inset or a snap, while staying finer than any real feature.
export const qid=(x,y)=>hash32((Math.round(x*4)|0)^Math.imul(Math.round(y*4)|0,0x9e3779b1));
// A lot is keyed on its block and its own centroid. A lot that fills its block has the
// block's centroid, so the two keys are equal and would XOR to zero, giving every such
// lot in a town one id and so one set of draws. It is keyed on its block alone.
export const lotId=(blockId,x,y)=>{const key=qid(x,y);return hash32(key===blockId?blockId:blockId^key);};

/**
 * Monotone substitute for atan2, for use in ordering keys only.
 *
 * The face structure of the street graph is a sort by angle at each node. Math.atan2
 * is not specified to be bit-identical across engines or versions, so sorting by it
 * is a cross-engine determinism hazard. This uses only abs, add, subtract and divide,
 * so it is exactly reproducible, and it is strictly increasing in atan2.
 *
 * Range [-2, 2), matching atan2's [-PI, PI) scaled: east 0, north 1, west 2, south -1.
 * The `dy < 0` split rather than `dy > 0` is deliberate. Axis-aligned streets are
 * common and give dy === +0, where a `dy > 0` split would send due west to the bottom
 * of the order instead of the top. That is a harmless rotation for a cyclic walk, but
 * it makes the ordering disagree with atan2 for no reason. Negative zero, which only
 * arises from explicit negation, is the one input that still differs.
 */
export function pseudoAngle(dx,dy){
 const p=dx/(Math.abs(dx)+Math.abs(dy));
 return dy<0?p-1:1-p;
}

// Normal deviate by the polar method, drawn from the supplied stream.
export function gauss(rng){
 let u=0,v=0,s=0;
 do{u=rng()*2-1;v=rng()*2-1;s=u*u+v*v;}while(s>=1||s===0);
 return u*Math.sqrt(-2*Det.log(s)/s);
}

// Log-normal jitter about a target, clamped. The everyday "vary this size" helper.
export function vary(rng,target,sigma,low=.4,high=3){
 return target*Math.min(high,Math.max(low,Det.exp(sigma*gauss(rng))));
}

export const pick=(rng,items)=>items[Math.min(items.length-1,Math.floor(rng()*items.length))];
