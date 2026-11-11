/* SPDX-License-Identifier: MIT
 * CartoVox planner arithmetic that gives the same bits in every browser engine (Delta V16).
 *
 * JavaScript fixes + - * / and Math.sqrt to the correctly rounded IEEE result, but leaves
 * Math.sin, cos, atan2, exp, log, pow and hypot to the engine. Chromium (V8) and the
 * WebKit the desktop app runs (JavaScriptCore, which calls the system's libm) disagree in
 * their last digits, and a planner that compares a street's angle or a lot's distance
 * against a threshold turns one ulp into a different building. So the planner calls these
 * instead: the same polynomials in both engines, written with nothing but the operations
 * the language pins down.
 *
 * The kernels follow the published fdlibm algorithms (Sun Microsystems, 1993; their notice
 * permits use with the notice kept: "Permission to use, copy, modify, and distribute this
 * software is freely granted, provided that this notice is preserved."). They are
 * accurate to about one ulp, which is all a street plan needs; what matters here is that
 * the answer is the same answer everywhere.
 */

const PIO4=0.7853981633974483;
const INV_PIO2=6.36619772367581382433e-01;
const PIO2_1=1.57079632673412561417e+00,PIO2_2=6.07710050630396597660e-11,PIO2_2T=2.02226624879595063154e-21;
const PIO2_1T=6.07710050650619224932e-11;

const S1=-1.66666666666666324348e-01,S2=8.33333333332248946124e-03,S3=-1.98412698298579493134e-04,
 S4=2.75573137070700676789e-06,S5=-2.50507602534068634195e-08,S6=1.58969099521155010221e-10;
const C1=4.16666666666666019037e-02,C2=-1.38888888888741095749e-03,C3=2.48015872894767294178e-05,
 C4=-2.75573143513906633035e-07,C5=2.08757232129817482790e-09,C6=-1.13596475577881948265e-11;

/* sin on [-pi/4, pi/4] of the reduced argument x + y (y the tail). */
function kernelSin(x,y){
 const z=x*x,v=z*x,r=S2+z*(S3+z*(S4+z*(S5+z*S6)));
 return x-((z*(0.5*y-v*r)-y)-v*S1);
}

/* cos on [-pi/4, pi/4] of the reduced argument x + y. */
function kernelCos(x,y){
 const z=x*x,w=z*z,r=z*(C1+z*(C2+z*C3))+w*w*(C4+z*(C5+z*C6)),hz=0.5*z,one=1.0-hz;
 return one+(((1.0-one)-hz)+(z*r-x*y));
}

/* x as n quarter turns and a remainder y0 + y1 in [-pi/4, pi/4]. Exact for |x| under
   about 800,000, far past any angle a plan turns through. */
const reduced=[0,0];
function quarterTurns(x){
 const n=Math.floor(x*INV_PIO2+0.5);
 const t=x-n*PIO2_1,w=n*PIO2_2,r=t-w,tail=n*PIO2_2T-((t-r)-w);
 const y0=r-tail;
 reduced[0]=y0;reduced[1]=(r-y0)-tail;
 return n&3;
}

export function sin(x){
 if(!Number.isFinite(x))return NaN;
 if(Math.abs(x)<=PIO4)return kernelSin(x,0);
 const n=quarterTurns(x),y0=reduced[0],y1=reduced[1];
 return n===0?kernelSin(y0,y1):n===1?kernelCos(y0,y1):n===2?-kernelSin(y0,y1):-kernelCos(y0,y1);
}

export function cos(x){
 if(!Number.isFinite(x))return NaN;
 if(Math.abs(x)<=PIO4)return kernelCos(x,0);
 const n=quarterTurns(x),y0=reduced[0],y1=reduced[1];
 return n===0?kernelCos(y0,y1):n===1?-kernelSin(y0,y1):n===2?-kernelCos(y0,y1):kernelSin(y0,y1);
}

export function tan(x){return sin(x)/cos(x);}

const ATAN_HI=[4.63647609000806093515e-01,7.85398163397448278999e-01,9.82793723247329054082e-01,1.57079632679489655800e+00];
const ATAN_LO=[2.26987774529616870924e-17,3.06161699786838301793e-17,1.39033110312309984516e-17,6.12323399573676603587e-17];
const AT=[3.33333333333329318027e-01,-1.99999999998764832476e-01,1.42857142725034663711e-01,-1.11111104054623557880e-01,
 9.09088713343650656196e-02,-7.69187620504482999495e-02,6.66107313738753120669e-02,-5.83357013379057348645e-02,
 4.97687799461593236017e-02,-3.65315727442169155270e-02,1.62858201153657823623e-02];

export function atan(x){
 if(Number.isNaN(x))return NaN;
 const negative=x<0;
 let a=Math.abs(x),id;
 if(a>=7.378697629483821e19)return negative?-(ATAN_HI[3]+ATAN_LO[3]):ATAN_HI[3]+ATAN_LO[3];
 if(a<0.4375){
  if(a<7.450580596923828e-9)return x;
  id=-1;a=x;
 }else if(a<1.1875){
  if(a<0.6875){id=0;a=(2.0*a-1.0)/(2.0+a);}
  else{id=1;a=(a-1.0)/(a+1.0);}
 }else if(a<2.4375){id=2;a=(a-1.5)/(1.0+1.5*a);}
 else{id=3;a=-1.0/a;}
 const z=a*a,w=z*z;
 const s1=z*(AT[0]+w*(AT[2]+w*(AT[4]+w*(AT[6]+w*(AT[8]+w*AT[10])))));
 const s2=w*(AT[1]+w*(AT[3]+w*(AT[5]+w*(AT[7]+w*AT[9]))));
 if(id<0)return a-a*(s1+s2);
 const r=ATAN_HI[id]-((a*(s1+s2)-ATAN_LO[id])-a);
 return negative?-r:r;
}

const PI=3.1415926535897931160e+00,PI_LO=1.2246467991473531772e-16;
const negativeSign=v=>v<0||Object.is(v,-0);

export function atan2(y,x){
 if(Number.isNaN(x)||Number.isNaN(y))return NaN;
 // The infinite cases are exact constants, the same in every engine.
 if(!Number.isFinite(x)||!Number.isFinite(y))return Math.atan2(y,x);
 if(x===1)return atan(y);
 const m=(negativeSign(y)?1:0)|(negativeSign(x)?2:0);
 if(y===0)return m===0||m===1?y:m===2?PI:-PI;
 if(x===0)return m&1?-PI/2:PI/2;
 const z=atan(Math.abs(y/x));
 return m===0?z:m===1?-z:m===2?PI-(z-PI_LO):(z-PI_LO)-PI;
}

export function asin(x){return x>1||x<-1?NaN:atan2(x,Math.sqrt((1-x)*(1+x)));}
export function acos(x){return x>1||x<-1?NaN:atan2(Math.sqrt((1-x)*(1+x)),x);}

const bits=new DataView(new ArrayBuffer(8));
const highWord=x=>{bits.setFloat64(0,x);return bits.getUint32(0);};
const withHighWord=(x,high)=>{bits.setFloat64(0,x);bits.setUint32(0,high>>>0);return bits.getFloat64(0);};
/* 2^k as a double, exactly, for k in the normal range. */
const twoTo=k=>{bits.setUint32(0,((k+1023)<<20)>>>0);bits.setUint32(4,0);return bits.getFloat64(0);};

const LN2_HI=6.93147180369123816490e-01,LN2_LO=1.90821492927058770002e-10,INV_LN2=1.44269504088896338700e+00;
const P1=1.66666666666666019037e-01,P2=-2.77777777770155933842e-03,P3=6.61375632143793436117e-05,
 P4=-1.65339022054652515390e-06,P5=4.13813679705723846039e-08;

export function exp(x){
 if(Number.isNaN(x))return NaN;
 if(x>7.09782712893383973096e+02)return Infinity;
 if(x<-7.45133219101941108420e+02)return 0;
 let k=0,hi=x,lo=0;
 if(Math.abs(x)>0.5*0.6931471805599453){
  k=Math.floor(x*INV_LN2+0.5);
  hi=x-k*LN2_HI;lo=k*LN2_LO;x=hi-lo;
 }else if(Math.abs(x)<3.725290298461914e-9)return 1+x;
 const t=x*x,c=x-t*(P1+t*(P2+t*(P3+t*(P4+t*P5))));
 if(k===0)return 1-((x*c)/(c-2.0)-x);
 const y=1-((lo-(x*c)/(2.0-c))-hi);
 if(k>=-1021&&k<=1023)return y*twoTo(k);
 return k>0?y*twoTo(k-1)*2:y*twoTo(k+1000)*twoTo(-1000);
}

const LG1=6.666666666666735130e-01,LG2=3.999999999940941908e-01,LG3=2.857142874366239149e-01,LG4=2.222219843214978396e-01,
 LG5=1.818357216161805012e-01,LG6=1.531383769920937332e-01,LG7=1.479819860511658591e-01;

export function log(x){
 if(Number.isNaN(x)||x<0)return NaN;
 if(x===0)return -Infinity;
 if(x===Infinity)return Infinity;
 let k=0,hx=highWord(x);
 if(hx<0x00100000){k-=54;x*=1.80143985094819840000e+16;hx=highWord(x);}
 k+=(hx>>20)-1023;
 hx&=0x000fffff;
 const i=(hx+0x95f64)&0x100000;
 x=withHighWord(x,hx|(i^0x3ff00000));
 k+=i>>20;
 const f=x-1.0,dk=k;
 if((0x000fffff&(2+hx))<3){
  if(f===0)return k===0?0:dk*LN2_HI+dk*LN2_LO;
  const R=f*f*(0.5-0.33333333333333333*f);
  return k===0?f-R:dk*LN2_HI-((R-dk*LN2_LO)-f);
 }
 const s=f/(2.0+f),z=s*s,w=z*z;
 const t1=w*(LG2+w*(LG4+w*LG6)),t2=z*(LG1+w*(LG3+w*(LG5+w*LG7))),R=t2+t1;
 if(((hx-0x6147a)|(0x6b851-hx))>0){
  const hfsq=0.5*f*f;
  return k===0?f-(hfsq-s*(hfsq+R)):dk*LN2_HI-((hfsq-(s*(hfsq+R)+dk*LN2_LO))-f);
 }
 return k===0?f-s*(f-R):dk*LN2_HI-((s*(f-R)-dk*LN2_LO)-f);
}

/* Exact at powers of two (log2(8) is 3, not 2.9999999999999996), so floors of it hold. */
export function log2(x){
 if(x>0&&Number.isFinite(x)){
  const k=Math.round(log(x)*INV_LN2);
  if(k>=-1022&&k<=1023&&twoTo(k)===x)return k;
 }
 return log(x)*INV_LN2;
}

export function log10(x){
 if(x>0&&Number.isFinite(x)){
  const k=Math.round(log(x)*0.4342944819032518);
  if(k>=0&&k<=22&&10**k===x)return k;// 10^k is exact as a double up to 10^22
 }
 return log(x)*0.4342944819032518;
}

/* x^y: whole powers by repeated multiplication, square roots exactly, the rest through
   exp and log. */
export function pow(x,y){
 if(y===0)return 1;
 if(Number.isNaN(x)||Number.isNaN(y))return NaN;
 if(Number.isInteger(y)&&Math.abs(y)<=1024){
  let n=Math.abs(y),base=x,out=1;
  while(n>0){if(n&1)out*=base;base*=base;n=Math.floor(n/2);}
  return y<0?1/out:out;
 }
 if(y===0.5&&x>=0)return Math.sqrt(x);
 if(x===0)return y>0?0:Infinity;
 if(x<0)return NaN;
 if(!Number.isFinite(x)||!Number.isFinite(y))return Math.pow(x,y);
 return exp(y*log(x));
}

/* sqrt(a² + b² (+ c²)): plan coordinates are metres, never near the range where the
   squares overflow, so no scaling is needed. */
export function hypot(a,b=0,c=0){
 return Math.sqrt(a*a+b*b+c*c);
}
