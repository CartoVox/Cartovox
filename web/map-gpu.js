/* Relief, classes and thematic fields, in native world cells. One GL context for the lifetime of
   the tile layer. One draw per settled batch. Between draws the map's normal
   transform moves the canvas and the SVG rivers together. */
(function attach(root) {
  'use strict';

  const vertex = `#version 300 es
  out vec2 corner;
  void main() {
    vec2 p = vec2(gl_VertexID == 1 ? 2. : 0., gl_VertexID == 2 ? 2. : 0.);
    corner = vec2(p.x, 1.-p.y);
    gl_Position = vec4(p*2.-1., 0., 1.);
  }`;

  // Shared by the whole globe and already projected closer-map blocks.
  const palette = `
  uniform vec4 land[10], sea[8], warm[4];
  uniform vec3 hollow;
  uniform float bands, seaLight, minDepth;
  uniform int look;
  const int CLASSIC=1, GRAPHICAL=2, SATELLITE=3, ATLAS=4, BIOMES=5, NATURAL=6, MEASURE=7;

  vec3 tint(float z, bool dry) {
    if (dry && z<0.) return hollow;
    vec3 rgb=dry?land[0].rgb:sea[0].rgb;
    for(int i=1;i<10;++i) {
      if (!dry && i>=8) break;
      vec4 a=dry?land[i-1]:sea[min(7,i-1)], b=dry?land[i]:sea[min(7,i)];
      if(z>=b.w) { rgb=b.rgb; continue; }
      float t=clamp((z-a.w)/(b.w-a.w),0.,1.);
      if (bands>0.) t=(floor(t*bands)+.5)/bands;
      if (dry && look==ATLAS) t-=.7*sin(6.2831853*t)/6.2831853;
      return mix(a.rgb,b.rgb,t);
    }
    return rgb;
  }

  float depthColour(float depth) {
    if (bands>0.) return max(.001,depth);
    if (seaLight==0.) return minDepth;
    if (minDepth>0.) return max(minDepth,depth);
    float shelf=mix(105.,205.,min(depth/100.,1.));
    return mix(shelf,max(750.,depth),smoothstep(100.,260.,depth));
  }

  vec3 photograph(vec4 cover, float z, bool dry, bool lake, float light) {
    vec3 rgb=cover.rgb*255.;
    if(!dry) {
      vec3 sandbar=warm[0].rgb;
      for(int i=1;i<4;i++) {
        vec4 a=warm[i-1], b=warm[i];
        sandbar=mix(sandbar,b.rgb,clamp((z-a.w)/(b.w-a.w),0.,1.));
      }
      rgb=mix(tint(z,false),sandbar,clamp(1.+z/80.,0.,1.)*cover.a);
    }
    rgb*=1.+(dry?.62:.30)*clamp(light-.6691306,-.7,.4);
    if(lake) rgb=vec3(28,58,72)*(.92+.12*light);
    return mix(rgb,vec3(168,186,210),.035);
  }

  // Shaded atlas: indigo valleys, warm sun, bare rock and cliff, the
  // sea floor's own light. aux = valley, deep light, rock, cliff.
  vec3 atlasLight(vec3 rgb, bool dry, float z, float lit, vec4 aux, vec2 shore) {
    if(dry) {
      vec3 indigo=vec3(30,40,78);
      rgb*=clamp(1.+1.3*lit,.45,1.4);
      rgb+=vec3(24,17,3)*clamp(lit,0.,.45);
      rgb=mix(rgb,indigo,.46*pow(clamp((-lit-.03)/.5,0.,1.),1.1));
      rgb=mix(rgb,indigo,aux.x*.32*smoothstep(300.,1200.,z));
      float b=clamp(1.+1.2*lit,.45,1.35);
      rgb=mix(rgb,vec3(104,96,90)*b,aux.z);
      rgb=mix(rgb,vec3(78,72,72)*b,.68*aux.w);
      return mix(rgb,vec3(22,56,74),shore.y*(.55+.24*aux.w));
    }
    rgb*=1.+.22*seaLight*clamp(lit,-1.,1.);
    rgb*=clamp(1.+.34*aux.y,.78,1.18);
    rgb=mix(rgb,vec3(18,44,78),clamp(-aux.y*.65,0.,.3));
    return mix(rgb,min(sea[7].rgb*1.1,vec3(248)),seaLight==0.?0.:shore.x);
  }`;

  function colours(gl, location, meta) {
    const modes = { classic:1, graphical:2, satellite:3, shaded_atlas:4, biomes:5, natural_colour:6, measure:7 };
    gl.uniform1i(location('look'), modes[meta.style] || 0);
    gl.uniform1f(location('bands'), meta.bands || 0);
    gl.uniform1f(location('seaLight'), meta.seaLight);
    gl.uniform1f(location('minDepth'), meta.floor);
    gl.uniform3fv(location('hollow'), meta.hollow);
    for (const name of ['land', 'sea', 'warm']) {
      if (meta[name]) gl.uniform4fv(location(name), meta[name].flat());
    }
  }

  const fragment = `#version 300 es
  precision highp float;
  precision highp int;
  precision highp sampler2D;
  in vec2 corner;
  out vec4 pixel;
  ${palette}
  uniform sampler2D heights, signs, wash, coverField, legend;
  uniform vec2 extent, cells;
  uniform int materials[64], domain, knownSide;
  uniform bool planet, paper, rain, biomeCoast;
  uniform vec3 targets[4], water[4];
  uniform float deep, logRange, bounds[15];

  // planet_palette.tint: retain luminance and reduce chroma uniformly
  // near black or white. Ice (material 3) keeps its own colour.
  vec3 recolour(vec3 rgb, int kind) {
    if(!planet || kind==3) return rgb;
    vec3 luma=vec3(.2126,.7152,.0722);
    rgb=clamp(rgb,0.,255.);
    float tone=dot(rgb,luma);
    vec3 target=targets[kind==4?3:kind];
    vec3 c=(rgb-tone)*.46+(target-dot(target,luma))*.76;
    float lo=max(.000001,-min(c.r,min(c.g,c.b)));
    float hi=max(.000001,max(c.r,max(c.g,c.b)));
    return tone+c*min(1.,min(tone/lo,(255.-tone)/hi));
  }

  float valueOf(vec4 field) { return dot(field.rg,vec2(256.,1.))/257.; }
  float logValue(vec2 cell) {
    // Interpolate drainage in physical units, then take the logarithm.
    vec2 base=floor(cell), t=fract(cell);
    vec4 values;
    for(int i=0;i<4;i++) {
      vec2 uv=(base+vec2(i%2,i/2)+.5)/cells;
      values[i]=pow(10.,valueOf(texture(coverField,uv))*logRange);
    }
    return log(mix(mix(values.x,values.y,t.x),mix(values.z,values.w,t.x),t.y))/(log(10.)*logRange);
  }
  uniform vec4 frame, suns[4], ice, built;
  uniform vec3 sand[7];

  uniform float scale, exaggeration, radius;
  uniform bool curved;
  const float PI = 3.14159265359;

  // world/presentation.inverse_fraction. Longitudes beyond the limb stay
  // unwrapped until validity has been evaluated.
  vec2 project(vec2 p) {
    if (!curved) return p;
    float y = (1.-2.*p.y)*extent.y;
    float a = y / 1.340264;
    float poly = 1.;
    for(int i=0; i<4; ++i) {
      float b=a*a, c=b*b*b;
      float f=a*(1.340264-.081106*b+c*(.000893+.003796*b));
      poly=1.340264-3.*.081106*b+c*(7.*.000893+9.*.003796*b);
      a-=(f-y)/poly;
    }
    float lon=(p.x-.5)*extent.x*3.*poly/(2.*sqrt(3.)*cos(a));
    return vec2(lon/PI+.5, .5-asin(clamp(2.*sin(a)/sqrt(3.),-1.,1.))/PI);
  }

  // coastline._lattice_hash uses both halves of a 64-bit product. ES 3
  // exposes only 32-bit integers. Keep the high word through 16-bit limbs.
  uvec2 product(uvec2 a, uvec2 b) {
    uint x=a.x&65535u, y=a.x>>16, u=b.x&65535u, v=b.x>>16;
    uint carry=((x*u>>16)+(y*u&65535u)+(x*v&65535u))>>16;
    return uvec2(a.x*b.x,a.y*b.x+a.x*b.y+y*v+(y*u>>16)+(x*v>>16)+carry);
  }
  float lattice(ivec2 p,int w,uint key) {
    uint x=uint((p.x%w+w)%w);
    uvec2 h=product(uvec2(x,0),uvec2(0x7f4a7c15u,0x9e3779b9u))
           ^product(uvec2(p.y,p.y>>31),uvec2(0x27d4eb4fu,0xc2b2ae3du))
           ^product(uvec2(key,0),uvec2(0x9e3779f9u,0x165667b1u));
    h.x^=h.y>>1;
    h=product(h,uvec2(0xed558ccdu,0xff51afd7u));
    return float(h.y>>8)/8388608.-1.;
  }
  float noiseAt(vec2 p, int w, uint key) {
    ivec2 q=ivec2(floor(p));
    vec2 f=fract(p);
    f=f*f*f*(f*(f*6.-15.)+10.);
    return mix(mix(lattice(q,w,key),lattice(q+ivec2(1,0),w,key),f.x),
               mix(lattice(q+ivec2(0,1),w,key),lattice(q+ivec2(1),w,key),f.x),f.y);
  }
  // world/coastline.fractal_warp, anchored at saved cell centres.
  vec2 warp(vec2 cell, uint salt) {
    vec2 n=vec2(0.);
    float weight=1., freq=.5;
    for (int i=0;i<5;++i) {
      float fade=clamp((scale/freq-3.)/3.,0.,1.);
      if (fade==0.) break;
      int w=int(roundEven(cells.x*freq));
      vec2 p=cell*vec2(float(w)/cells.x,freq);
      uint key=62u*(0x5eau+salt)+uint(i);
      n+=weight*fade*vec2(noiseAt(p,w,key),noiseAt(p,w,key+31u));
      weight*=.72; freq*=2.;
    }
    vec2 c=cos(PI*cell);
    return .45*(1.-c.x*c.x*c.y*c.y)*clamp(n*(2.2/2.88038656),-1.,1.);
  }
  // Keys cubic interpolation of the two sign fields near a shoreline.
  vec4 weights(float t) {
    float a=t*t, b=a*t;
    return vec4(-.5*b+a-.5*t, 1.5*b-2.5*a+1., -1.5*b+2.*a+.5*t, .5*b-.5*a);
  }
  vec2 edges(vec2 cell) {
    vec4 x=weights(fract(cell.x)), y=weights(fract(cell.y));
    vec2 value=vec2(0.);
    for(int j=0;j<4;j++) for(int i=0;i<4;i++) {
      vec2 uv=(floor(cell)+vec2(i,j)-.5)/cells;
      value+=textureLod(signs,uv,0.).rg*x[i]*y[j];
    }
    return value*255.-128.;
  }
  // world/relief_detail._land_octave: three radial gradient contributions
  // per triangle, with the same phases, octave fade and ridged texture.
  float contribution(ivec2 q, vec2 d, int w, uint key) {
    float angle=PI*lattice(ivec2(q.x+(q.y>>1),q.y),w,key);
    vec2 v=vec2(d.x+.5*d.y,.8660254*d.y);
    float a=max(0.,.75-dot(v,v)); a*=a;
    return a*a*dot(v,vec2(cos(angle),sin(angle)));
  }
  float detail(vec2 cell) {
    float f=1., weight=1., n=0., variance=0.;
    for(int i=0;i<6;++i) {
      float a=weight*clamp((scale/f-2.)/3.,0.,1.);
      if(a==0.) break;
      uint key=0x7e11u*31u+uint(i);
      int w=int(roundEven(cells.x*f*.93060486));
      vec2 phases=.5+.5*vec2(lattice(ivec2(0,1),w,key),lattice(ivec2(1,0),w,key));
      float v=cell.y*float(w)/cells.x*1.15470054+phases.y;
      vec2 p=vec2(cell.x*float(w)/cells.x-.5*v+phases.x,v);
      ivec2 q=ivec2(floor(p)); vec2 d=fract(p);
      int side=d.x+d.y>1.?1:0;
      n+=a*5.8*(contribution(q+ivec2(1,0),d-vec2(1,0),w,key)
           +contribution(q+ivec2(0,1),d-vec2(0,1),w,key)
           +contribution(q+ivec2(side),d-float(side),w,key));
      variance+=a*a; f*=2.; weight*=.5;
    }
    return clamp((.6*(.25*sqrt(variance)-abs(n)/.7)+.4*n/.7)*(3./1.96875),-1.,1.);
  }
  vec2 altitude(vec2 uv) {
    vec4 h=texture(heights,uv)*255.;
    return h.xz*256.+h.yw-32768.;
  }
  // Class votes, not interpolated RGB. The winning class must come
  // from this side of the drawn shore, including across longitude zero.
  vec4 category(vec2 cell, bool dry) {
    vec2 p=floor(cell), f=fract(cell);
    vec4 weight=vec4((1.-f.x)*(1.-f.y),f.x*(1.-f.y),(1.-f.x)*f.y,f.x*f.y);
    vec4 ids;
    vec2 at[4];
    for(int i=0;i<4;i++) {
      at[i]=(p+vec2(i%2,i/2)+.5)/cells;
      ids[i]=round(texture(wash,at[i]).b*255.);
      if((texture(signs,at[i]).r*255.>128.)!=dry) weight[i]=0.;
    }
    vec2 sampleAt=(floor(cell+.5)+.5)/cells;
    float best=0.;
    for(int i=0;i<4;i++) {
      if(weight[i]<=0.) continue;
      float votes=dot(weight,vec4(equal(ids,vec4(ids[i]))));
      if(votes>best) { best=votes; sampleAt=at[i]; }
    }
    return texture(coverField,sampleAt);
  }
  void main() {
    vec2 uv=project(frame.xy+corner*frame.zw);
    vec2 cell=uv*cells-.5;
    vec4 ink=texture(signs,uv)*255.-128.;
    float coast=ink.r, lake=ink.g;
    if(scale>1.5 && abs(coast)<106.) coast=edges(cell+warp(cell,0u)).r;
    if(scale>1.5 && abs(lake)<106.) lake=edges(cell+warp(cell,1u)).g;
    vec2 z=altitude(uv);
    vec2 slopes;
    // A single continuous surface across every server block. Keep new
    // crests within the local relief, even when zoomed past the last cell.
    vec2 stepX=vec2(1./cells.x,0.), stepY=vec2(0.,1./cells.y);
    vec2 a=altitude(uv-stepX), b=altitude(uv+stepX);
    vec2 c=altitude(uv-stepY), d=altitude(uv+stepY);
    vec2 hi=max(max(a,b),max(c,d)), lo=min(min(a,b),min(c,d));
    vec2 grain=(z-(a+b+c+d)*.25)/max(1.,scale*scale);
    float n=scale>2.?detail(cell):0.;
    vec2 dz=n*max(vec2(0.),min(vec2(.4,.12)*(hi-lo),n>0.?hi-z:z-lo));
    float baseSea=z.y;
    z+=dz;
    bool dry=coast>0.;
    vec2 km=vec2(max(.01,sin(uv.y*PI))*2.,1.)*PI*radius/cells;
    if(curved) {
      // Same five-cell drawing gradient as relief_light, on the smooth
      // height of each side. Do not ship a pair of derived slope fields.
      vec2 dx=vec2(1./cells.x,0.), dy=vec2(0.,1./cells.y);
      vec2 east=32.*(b-a)-4.*(altitude(uv+2.*dx)-altitude(uv-2.*dx));
      vec2 south=32.*(d-c)-4.*(altitude(uv+2.*dy)-altitude(uv-2.*dy));
      for(int i=1;i<=2;i++) {
        float r=float(i), gain=i==1?8.:-1.;
        vec2 nw=altitude(uv-r*(dx+dy)), se=altitude(uv+r*(dx+dy));
        vec2 ne=altitude(uv+r*(dx-dy)), sw=altitude(uv-r*(dx-dy));
        east+=gain*(ne+se-nw-sw);
        south+=gain*(se+sw-ne-nw);
      }
      slopes=(dry?vec2(east.x,south.x):vec2(east.y,south.y))/(72000.*km);
    } else {
      vec2 h=vec2(dry?z.x:z.y,dry?z.x:z.y);
      slopes=vec2(dFdx(h.x),-dFdy(h.y))*scale/(km*1000.);
    }
    // Shelf glow: keep the abrupt chart break in world/map_appearance.
    float depth=max(0.,-z.y);
    float shelf=mix(105.,205.,min(depth/100.,1.));
    float halfWidth=max(1.,fwidth(baseSea));
    float seaDepth=mix(max(750.,depth),shelf,clamp(.5+(baseSea+180.)/halfWidth,0.,1.));
    if (bands>0. || minDepth>0.) seaDepth=depthColour(depth);
    vec4 mask=texture(wash,uv);
    vec2 ids=texelFetch(wash,ivec2(clamp(floor(vec2(fract(uv.x),uv.y)*cells),vec2(0.),cells-1.)),0).ba;
    int flags=int(round(ids.y*255.)), material=flags&63;
    vec3 rgb=tint(dry?max(z.x,0.):-seaDepth,dry);
    if(dry && (flags&128)!=0) rgb=hollow;
    if(bands==0. && dry && material>0 && material<=7) rgb=mix(rgb,sand[material-1],.72);
    if(dry && round(ids.x*255.)==built.w) rgb=built.rgb;
    rgb=mix(rgb,ice.rgb,ice.w*(dry?smoothstep(0.,1.,mask.g):mask.g));

    // world/relief_light.hillshade and apply, including the sky/valley term.
    vec3 normal=normalize(vec3(vec2(-1.,1.)*slopes*exaggeration,1.));
    float shade=-suns[0].z-mask.r;
    for(int i=0;i<4;++i) shade+=suns[i].w*max(0.,dot(normal,suns[i].xyz));
    float shore=abs(coast)/max(.001,length(vec2(dFdx(coast),dFdy(coast))));
    float rim=abs(lake)/max(.001,length(vec2(dFdx(lake),dFdy(lake))));
    vec4 cover=texture(coverField,uv);
    if(look==CLASSIC) {
      rgb*=dry?.942:.8+.30*mix(.7,.66913,seaLight);
      if(!dry && minDepth==0. && depth<260.) rgb=mix(rgb,vec3(110,168,190),.15);
    }
    if(look==GRAPHICAL && dry) {
      float high=clamp((z.x-850.)/3600.,0.,1.);
      float rough=clamp(abs(z.x-(a.x+b.x+c.x+d.x)*.25)/1400.,0.,1.);
      rgb=mix(rgb,category(cell,dry).rgb*255.,clamp(.72-.34*high-.3*rough,.18,.72));
      rgb=mix(rgb,vec3(19,64,37),.24*cover.a*(1.-.55*high));
    }
    if(look==BIOMES || look==MEASURE) {
      bool allowed=(domain==0 || dry==(domain>0)) && (knownSide==0 || dry==(knownSide>0));
      rgb=dry?(paper?vec3(244,241,232):vec3(151,150,139)*.961)
             :recolour(tint(-seaDepth,false)*.987,4);
      shade=-mask.r;
      if(look==BIOMES) {
        vec4 paint=category(cell,dry);
        if(allowed && paint.a>.5) rgb=paint.rgb*(255.*.968);
      } else if(allowed && cover.b>=.5) {
        float v=logRange>0.?logValue(cell):valueOf(cover);
        int k=int(clamp(floor(v*255.+.5),0.,255.));
        if(rain) {
          k=0;
          for(int j=1;j<15;j++) if(v>=bounds[j]) k=j;
        }
        vec4 paint=texelFetch(legend,ivec2(k,0),0);
        rgb=paint.rgb*255.+rgb*(1.-paint.a);
      }
    }
    if(look==NATURAL) {
      vec3 seaRgb=mix(water[0],water[1],clamp(-baseSea/deep,0.,1.));
      rgb=dry?cover.rgb*255.:mix(seaRgb,water[3],cover.a);
    }
    if(look==SATELLITE) {
      rgb=photograph(cover,dry?z.x:z.y,dry,lake>0.,.66913+shade);
      if(!dry) rgb=mix(rgb,vec3(222,230,235),mask.g);
      if(dry) rgb*=1.+.028*n;
    }
    if(look==ATLAS) {
      vec2 slope=(cover.zw*255.-128.)/512.;
      vec3 norm=normalize(vec3(vec2(-1.,1.)*slope*exaggeration,1.));
      float lit=dot(norm-vec3(0,0,1),vec3(-.3897,.5513,.6227));
      float rock=smoothstep(.25,.9,length(slope)*exaggeration);
      rgb=atlasLight(rgb,dry,z.x,lit,vec4(cover.x,2.*cover.y-1.,rock,rock*max(0.,1.-shore/3.)),
                     vec2(.75*max(0.,1.-shore/3.),0.));
    }
    if(planet && look<BIOMES) {
      int host=materials[min(63,int(round(ids.x*255.)))];
      rgb=recolour(rgb,(!dry || lake>0.)?4:host);
    }
    if(look!=ATLAS && look!=SATELLITE) {
      if(bands==0. && look!=CLASSIC && look<BIOMES)
        rgb*=1.+.035*tanh((dry?grain.x:seaLight*.3*grain.y)/250.);
      float k=dry?.8:.24*seaLight;
      rgb*=1.+shade*k;
      rgb+=k/.8*(vec3(-10,0,12)*clamp(-shade,0.,.6)+vec3(15,10,2)*clamp(shade,0.,.4));
    }
    if(look<BIOMES && dry && (flags&64)!=0) rgb=vec3(226,222,208);
    if(look!=SATELLITE) {
      if(lake>0.) {
        rgb=tint(bands>0.?-100.:(look==GRAPHICAL?-600.:-200.),false);
        if(look==CLASSIC) rgb=vec3(66,122,182);
        if(look>=BIOMES) rgb=vec3(65,120,176);
        rgb=look==NATURAL?water[2]:recolour(rgb,4);
      }
      vec3 edge=look==ATLAS?vec3(22,56,74):vec3(54,74,57);
      if(look>=BIOMES) edge=biomeCoast?vec3(179,189,178):vec3(52,77,81);
      if(look==NATURAL) edge=vec3(121,154,137);
      float thickness=look==NATURAL?1.25:(look>=BIOMES?1.15:.7);
      rgb=mix(rgb,edge,clamp(.5+.5*thickness-shore,0.,min(thickness,1.)));
      rgb=mix(rgb,vec3(71,122,136),clamp(.825-rim,0.,.65));
    }
    float alpha=curved?clamp(.5+(.5-abs(uv.x-.5))/max(fwidth(uv.x),1e-7),0.,1.):1.;
    pixel=vec4(rgb/255.,alpha);
  }`;

  // Projected fields already contain light sampled with their geometry's
  // halo. Point reads here keep tiles and their picture stand-ins aligned.
  const localFragment = `#version 300 es
  precision highp float;
  precision highp int;
  precision highp sampler2D;
  in vec2 corner;
  out vec4 pixel;
  uniform sampler2D ground, extra, edges;
  uniform vec3 strip[2], edgeColour[5], lakeColour;
  uniform vec4 disc;
  uniform int edgeKind;

  vec3 discEdge(vec3 rgb) {
    // Geometry is in band widths, with the origin at pixel (0,0)'s centre.
    vec2 xy=disc.xy+disc.z*(gl_FragCoord.xy-vec2(.5,511.5));
    float d=length(xy)-disc.w;
    if(edgeKind==2) {
      if(d<-.5) return rgb;
      return d>.5?edgeColour[0]:mix(edgeColour[3],edgeColour[4],d+.5);
    }
    if(d<=0.) return mix(rgb,edgeColour[1],.75*max(0.,d+1.));
    if(d<=1.) return mix(edgeColour[1],edgeColour[2],d);
    return mix(edgeColour[0],edgeColour[2],.35*max(0.,2.-d));
  }
  ${palette}
  void main() {
    vec4 v=texture(ground,corner);
    int flags=int(round(v.a*255.));
    bool dry=(flags&1)!=0;
    float z=round(v.r*255.)*256.+round(v.g*255.)-32768.;
    float shade=v.b;
    vec3 rgb=tint(dry?z:-depthColour(max(0.,-z)),dry);
    if(look==SATELLITE) {
      rgb=photograph(texture(extra,corner),z,dry,(flags&4)!=0,shade);
    } else if(look==ATLAS) {
      vec4 aux=texture(extra,corner);
      aux.y=2.*aux.y-1.;
      rgb=atlasLight(rgb,dry,z,2.*shade-1.,aux,texture(edges,corner).rg);
    } else {
      rgb*=dry?.62+.5*shade:.85+.25*mix(.75,shade,seaLight);
    }
    if(look!=SATELLITE && (flags&4)!=0) rgb=lakeColour;
    if((flags&8)!=0) rgb=strip[dry?0:1]*(.62+.5*shade);
    // Still water, as the exports draw it (world/continent_views.py draw_lakes).
    if((flags&4)!=0 && look!=SATELLITE) rgb=vec3(122,168,196)*(.88+.16*shade);
    if(edgeKind!=0) rgb=discEdge(rgb);
    pixel=vec4(rgb/255.,(flags&2)==0?1.:0.);
  }`;

  // A closer map owns one context. Snapshot the rendered tile into its
  // regular bitmap cache so panning, comparison, overdraw and eviction
  // keep using the same compositor as the PNG renderer.
  function local(doc) {
    let gl, canvas, program, slow, software, samples = 0;
    const textures = [];
    const location = name => gl.getUniformLocation(program, name);

    function start() {
      if (gl) return;
      canvas = doc.createElement('canvas');
      canvas.width = canvas.height = 512;
      gl = canvas.getContext('webgl2', options);
      if (!gl) throw Error('WebGL2');
      software = softwareRenderer(gl);
      if (software && preference() === 'auto') throw Error('Software renderer');
      program = compile(gl, localFragment);
      gl.disable(gl.DITHER);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    }

    function enabled() {
      if (slow || preference() === 'off' || typeof DecompressionStream !== 'function'
          || typeof root.createImageBitmap !== 'function') return false;
      try { start(); return true; }
      catch (error) { reject(error); return false; }
    }

    function paint({ meta, bytes }) {
      if (slow || !meta.sampled || meta.w !== 512 || meta.h !== 512) throw Error('Projected field dimensions');
      start();
      const startMs = performance.now();
      colours(gl, location, meta);
      if (meta.lake) gl.uniform3fv(location('lakeColour'), meta.lake);
      if (meta.strip) gl.uniform3fv(location('strip'), meta.strip.flat());
      gl.uniform1i(location('edgeKind'), meta.rim ? (meta.rim.ice ? 2 : 1) : 0);
      if (meta.rim) {
        gl.uniform4fv(location('disc'), meta.rim.geometry);
        gl.uniform3fv(location('edgeColour'), meta.rim.colours.flat());
      }
      let offset = 0;
      for (const [i, name] of ['ground', 'extra', 'edges'].entries()) {
        if (offset >= bytes.length) break;
        gl.activeTexture(gl.TEXTURE0+i);
        if (!textures[i]) {
          textures[i] = gl.createTexture();
          gl.bindTexture(gl.TEXTURE_2D, textures[i]);
          gl.texStorage2D(gl.TEXTURE_2D, 1, i === 2 ? gl.RG8 : gl.RGBA8, 512, 512);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
          gl.uniform1i(location(name), i);
        }
        offset = uploadPlane(gl, bytes, offset, 0, 0, 512, 512, i === 2 ? 2 : 4);
      }
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      if (samples++ < 3) {
        gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
        if (samples > 1 && performance.now() - startMs > (software ? 20 : 40)) throw Error('Slow WebGL drawing');
      }
      if (gl.isContextLost() || gl.getError() !== gl.NO_ERROR) throw Error('Unavailable WebGL');
      return root.createImageBitmap(canvas);
    }

    function dispose() {
      gl?.getExtension('WEBGL_lose_context')?.loseContext();
      gl = canvas = program = null;
      textures.length = 0;
    }
    function reject(error) {
      slow = reason(error);
      dispose();
    }
    return {enabled, paint, reject, dispose, reason: () => slow};
  }

  const options = { antialias:false, depth:false, stencil:false,
    preserveDrawingBuffer:true, premultipliedAlpha:false };

  function softwareRenderer(gl) {
    const debug = gl.getExtension('WEBGL_debug_renderer_info');
    const renderer = gl.getParameter(debug ? debug.UNMASKED_RENDERER_WEBGL : gl.RENDERER);
    return /swiftshader|llvmpipe|softpipe|software|basic render|lavapipe/i.test(renderer);
  }

  function uploadPlane(gl, bytes, offset, x, y, w, h, channels) {
    const size = w*h, pixels = new Uint8Array(size*channels);
    for (let channel = 0; channel < channels; channel++) {
      for (let i = 0; i < size; ++i) pixels[channels*i+channel] = bytes[offset+i];
      offset += size;
    }
    gl.texSubImage2D(gl.TEXTURE_2D, 0, x, y, w, h, channels === 2 ? gl.RG : gl.RGBA, gl.UNSIGNED_BYTE, pixels);
    return offset;
  }

  function reason(error) {
    if (error?.message === 'Software renderer') return 'software';
    if (error?.message?.startsWith('Slow ')) return 'slow';
    if (error?.message === 'Unavailable field tile') return 'view';
    return 'unavailable';
  }

  const status = { world:null, closer:null };
  function report(target, value) {
    if (status[target] === value) return;
    status[target] = value;
    root.dispatchEvent(new CustomEvent('atlas:map-renderer'));
  }
  const active = () => status.closer || status.world || 'idle';

  function compile(gl, sourceCode = fragment) {
    const program = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, sourceCode]]) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
      gl.deleteShader(shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      throw Error(gl.getAttachedShaders(program).map(s => gl.getShaderInfoLog(s)).join(' ') || gl.getProgramInfoLog(program));
    }
    gl.useProgram(program);
    return program;
  }

  async function read(response, x, y, revision) {
    const moved = new URL(response.url).searchParams.get('rev');
    if (revision && moved && moved !== revision) throw Object.assign(Error(), { revision: moved });
    if (!response.ok || response.status === 204) throw Error('Unavailable field tile');
    const blob = await response.blob();
    const end = 4 + new DataView(await blob.slice(0, 4).arrayBuffer()).getUint32(0);
    if (end >= blob.size || end > 16384) throw Error('Field header');
    const meta = JSON.parse(await blob.slice(4, end).text());
    const { w, h } = meta;
    if (meta.version !== 5 || (x != null && meta.x !== x) || (y != null && meta.y !== y)
        || !(meta.sampled ? [4, 8, 10] : [10, 14]).includes(meta.planes) || !(w > 0 && w <= 512 && h > 0 && h <= 512)) {
      throw Error('Field dimensions');
    }
    const stream = blob.slice(end).stream().pipeThrough(new DecompressionStream('deflate'));
    const bytes = new Uint8Array(await new Response(stream).arrayBuffer());
    if (bytes.length !== meta.planes * w * h) throw Error('Incomplete field block');
    return { meta, bytes };
  }

  const preference = () => root.atlasAppSettings?.get()?.workspace?.gpuMap || 'auto';

  // Roughly the original 80 ms allowance at five megapixels. Measure the
  // actual backing, which varies with zoom, DPR and the visible tile bounds.
  const VIEW_MS_PER_MEGAPIXEL = 16;
  const VIEW_RETRY_MS = 60_000;

  function create(context, refresh) {
    const doc = context.document;
    let mode = preference(), gl, canvas, program, failure, software, measured = false;
    let retryAt = 0, retried = false;
    let pending, failed = false, loaded = '', last, textures = [], locations = {};
    const location = key => locations[key] || (locations[key] = gl.getUniformLocation(program, key));

    function enabled(view, projection, key) {
      // Reconsider on the next map request, never while the author is
      // reading a stationary map or while publishing the fallback batch.
      if (retryAt && performance.now() >= retryAt) {
        retryAt = 0;
        retried = true;
        failed = false;
        rejected = '';
        failure = null;
      }
      return !failed && mode !== 'off' && typeof DecompressionStream === 'function'
        && !view.flat && (view.id === 'relief' ? view.resolution.tiles.bundle :
          view.id === 'biomes' || view.resolution.tiles.fields)
        && (projection === 'equal-earth' || projection === 'equirectangular')
        && key !== rejected;
    }

    let rejected = '', checkView = false;
    function init() {
      if (gl) return;
      canvas = doc.createElement('canvas');
      canvas.className = 'map-gpu-ground';
      gl = canvas.getContext('webgl2', options);
      if (!gl) throw Error('No WebGL2 context');
      canvas.addEventListener('webglcontextlost', lost);
      software = softwareRenderer(gl);
      if (software && mode === 'auto') throw Error('Software renderer');
      program = compile(gl);
      gl.disable(gl.DITHER);
    }

    function allocate(meta) {
      const { width, height } = meta;
      if (meta.block !== 512 || !(width > 0 && width <= 4096 && height > 0 && height <= 2048)
          || Math.max(width, height) > gl.getParameter(gl.MAX_TEXTURE_SIZE)) throw Error('Texture size');
      for (const texture of textures) gl.deleteTexture(texture);
      const names = ['heights', 'signs', 'wash'];
      if (meta.planes === 14) names.push('coverField');
      else gl.uniform1i(location('coverField'), 0);
      textures = names.map((name, unit) => {
        const texture = gl.createTexture();
        gl.activeTexture(gl.TEXTURE0 + unit);
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.texStorage2D(gl.TEXTURE_2D, 1, unit === 1 ? gl.RG8 : gl.RGBA8, width, height);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        gl.uniform1i(location(name), unit);
        return texture;
      });
      gl.uniform1i(location('legend'), 0);
      if (meta.legend) {
        const texture = gl.createTexture();
        gl.activeTexture(gl.TEXTURE0 + textures.length);
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, 256, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(meta.legend));
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
        gl.uniform1i(location('legend'), textures.length);
        textures.push(texture);
      }
      colours(gl, location, meta);
      gl.uniform1i(location('planet'), !!meta.planet);
      if (meta.planet) {
        gl.uniform3fv(location('targets'), meta.planet.flat());
        gl.uniform1iv(location('materials'), meta.materials);
      }
      gl.uniform1i(location('biomeCoast'), meta.edge === 'biomes');
      gl.uniform1i(location('domain'), meta.domain || 0);
      gl.uniform1i(location('knownSide'), meta.where || 0);
      gl.uniform1i(location('rain'), !!meta.rain);
      gl.uniform1i(location('paper'), !!meta.paper);
      gl.uniform1f(location('logRange'), meta.logRange || 0);
      if (meta.rain) gl.uniform1fv(location('bounds'), meta.rain);
      if (meta.water) {
        gl.uniform3fv(location('water'), meta.water.flat());
        gl.uniform1f(location('deep'), meta.deep);
      }
      for (const name of ['suns', 'ice', 'built']) gl.uniform4fv(location(name), meta[name].flat());
      gl.uniform3fv(location('sand'), meta.sand.flat());
      gl.uniform2fv(location('extent'), meta.extent);
      gl.uniform2f(location('cells'), width, height);
      gl.uniform1f(location('exaggeration'), meta.exaggeration);
      gl.uniform1f(location('radius'), meta.radius);
    }

    function upload({ meta, bytes }) {
      const { x, y, w, h } = meta;
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      let offset = 0;
      for (let plane = 0; plane < Math.min(4, textures.length); plane++) {
        gl.activeTexture(gl.TEXTURE0 + plane);
        offset = uploadPlane(gl, bytes, offset, x*512, y*512, w, h, plane === 1 ? 2 : 4);
      }
    }

    function paint({ width, height, frame, scale, curved }) {
      if (canvas.width !== width) canvas.width = width;
      if (canvas.height !== height) canvas.height = height;
      gl.viewport(0, 0, width, height);
      gl.uniform4fv(location('frame'), frame);
      gl.uniform1f(location('scale'), scale);
      gl.uniform1i(location('curved'), curved);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    }

    // Fence just the first small frames. Timing drawArrays alone measures
    // command submission, even on a very slow software rasterizer.
    function calibrate() {
      const pixel = new Uint8Array(4), times = [];
      for (let i = 0; i < 3; i++) {
        const start = performance.now();
        paint({ width: 512, height: 512, scale: 4, curved: true, frame: [.35, .25, .25, .5] });
        gl.readPixels(255, 255, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
        if (i) times.push(performance.now() - start);
      }
      if (gl.getError() !== gl.NO_ERROR || pixel[3] !== 255) throw Error('WebGL drawing failed');
      const ms = Math.min(...times);
      canvas.dataset.sampleMs = ms.toFixed(2);
      measured = true;
      // WebKit can mask a software renderer as "Apple GPU". If the
      // tile cost could add up to a slow full view, fence the first
      // large batch as well. Fast devices never pay that extra readback.
      checkView = retried || ms >= 3;
      if (ms > (software ? 20 : 40)) throw Error('Slow WebGL drawing');
    }

    // Keep the two most recent small grids, at most 24 MiB in all.
    const grids = new Map();
    async function load(endpoint, revision, signal, view, choices) {
      const held = grids.get(view);
      const retained = [];
      const get = async (x, y) => {
        if (held?.endpoint === endpoint && held.revision === revision && held.choices === choices) {
          return held.blocks.get(`${x},${y}`);
        }
        const url = endpoint + '?' + new URLSearchParams({ view, rev: revision, kind: 'fields', format: 4, x, y }) + choices;
        const tile = await read(await context.fetch(url, { signal }), x, y, revision);
        if (signal.aborted) throw Error('Replaced');
        return tile;
      };
      const first = await get(0, 0);
      allocate(first.meta);
      const { width, height, planes } = first.meta;
      function send(tile) {
        if (tile.meta.planes !== planes) throw Error('Inconsistent field block');
        if (width*height*planes <= 12*1024*1024) retained.push([`${tile.meta.x},${tile.meta.y}`, tile]);
        upload(tile);
      }
      send(first);
      const blocks = [];
      for (let y = 0; y*512 < height; y++) {
        for (let x = 0; x*512 < width; x++) if (x || y) blocks.push([x, y]);
      }
      async function worker() {
        while (blocks.length && !signal.aborted) {
          const tile = await get(...blocks.pop());
          // Let a pending input/layout run between uploads on a large
          // world. A blocked idle queue must never stall the opening.
          if (root.requestIdleCallback && width > 2048) {
            await new Promise(done => root.requestIdleCallback(done, {timeout: 24}));
          }
          if (!signal.aborted) send(tile);
        }
      }
      await Promise.all(Array.from({ length: Math.min(4, blocks.length) }, worker));
      if (signal.aborted) throw Error('Replaced');
      if (!measured) {
        try { calibrate(); }
        catch (error) { failed = true; throw error; }
      }
      if (gl.getError() !== gl.NO_ERROR) throw Error('Texture upload failed');
      grids.delete(view);
      if (retained.length) grids.set(view, {endpoint, revision, choices, blocks:new Map(retained)});
      if (grids.size > 2) grids.delete(grids.keys().next().value);
      return {width, ink: first.meta.ink, classEdges: first.meta.style === 'biomes'};
    }

    function prepare(endpoint, revision, view, choices = '') {
      const key = endpoint + ':' + view + ':' + revision + choices;
      if (pending?.key === key) return pending.promise;
      cancel();
      loaded = '';
      try { init(); }
      catch (error) { failed = true; throw error; }
      const controller = new AbortController();
      pending = { key, controller, promise: load(endpoint, revision, controller.signal, view, choices)
        .then(ground => {
          if (!controller.signal.aborted) loaded = key;
          return ground;
        }) };
      return pending.promise;
    }

    function draw(batch, projection, columns, fitted, dpr) {
      const first = batch.tiles[0], end = batch.tiles[batch.tiles.length-1];
      const width = end.left + end.width - first.left, height = end.top + end.height - first.top;
      const ratio = Math.min(1, Math.max(.5, dpr*fitted.width/batch.width));
      const w = Math.ceil(width*batch.width*ratio), h = Math.ceil(height*batch.height*ratio);
      if (w*h > 16*1024*1024 || Math.max(w,h) > gl.getParameter(gl.MAX_RENDERBUFFER_SIZE)) throw Error('Canvas size');
      last = { width:w, height:h, frame:[first.left+batch.offset, first.top, width, height],
        scale:batch.width/columns, curved:projection === 'equal-earth' };
      if (checkView && w*h >= 1024*1024) {
        checkView = false;
        // Resize, first-use compilation and the first readback can stall
        // Metal. Drain that work before timing the same backing a second time.
        const pixel = new Uint8Array(4);
        const fencedPaint = () => {
          paint(last);
          gl.readPixels(w >> 1, h >> 1, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
        };
        fencedPaint();
        const start = performance.now();
        fencedPaint();
        const cost = (performance.now() - start) * 1e6 / (w * h);
        canvas.dataset.viewMsPerMegapixel = cost.toFixed(2);
        if (cost > VIEW_MS_PER_MEGAPIXEL) throw Error('Slow full view');
      } else {
        paint(last);
      }
      if (gl.isContextLost() || gl.drawingBufferWidth !== w || gl.drawingBufferHeight !== h) throw Error('Lost drawing');
      Object.assign(canvas.style, { position:'absolute', left:first.left*100+'%', top:first.top*100+'%',
        width:width*100+'%', height:height*100+'%' });
      return canvas;
    }

    function cancel() {
      if (pending && loaded !== pending.key) {
        pending.controller.abort();
        pending = null;
      }
      last = null;
    }
    function reset() {
      loaded = '';
      cancel();
      if (canvas) canvas.removeEventListener('webglcontextlost', lost);
      gl?.getExtension('WEBGL_lose_context')?.loseContext();
      gl = canvas = program = null;
      grids.clear();
      textures = []; locations = {}; measured = false;
    }
    function reject(key, error) {
      failure = reason(error);
      if (gl?.isContextLost()) failed = true;
      else if (error?.message === 'Slow full view') {
        failed = true;
        failure = 'slow-view';
        if (!software && !retried) {
          retryAt = performance.now() + VIEW_RETRY_MS;
          failure = 'retry-view';
        }
      }
      rejected = key;
      reset();
    }
    function lost() {
      failure = 'unavailable';
      failed = true;
      reset();
      refresh();
    }
    function visibility() {
      if (last && !doc.hidden && canvas?.isConnected) paint(last);
    }
    function changed() {
      // A closer map handles its own preference. Starting a second full
      // drawing underneath it can occupy all HTTP slots on the first zoom.
      if (preference() === mode || root.AtlasContinentMaps?.instance?.isOpen()) return;
      mode = preference();
      retryAt = 0; retried = false;
      failed = false; rejected = ''; failure = null;
      reset();
      refresh();
    }
    doc.addEventListener('cartovox:own-map', changed);
    doc.addEventListener('visibilitychange', visibility);
    root.addEventListener('atlas:preferences-changed', changed);
    function dispose() {
      doc.removeEventListener('cartovox:own-map', changed);
      doc.removeEventListener('visibilitychange', visibility);
      root.removeEventListener('atlas:preferences-changed', changed);
      reset();
    }
    function outcome(key) {
      if (mode === 'off') return 'off';
      if (failed || key === rejected) return failure;
      return 'view';
    }
    return { enabled, prepare, draw, reject, cancel, dispose, outcome };
  }

  root.AtlasMapGpu = Object.freeze({ create, local, read, active, report, preference });
}(globalThis));
