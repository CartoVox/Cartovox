"""Names on the finished city (CB1 Phase H): one placement, no overlaps, no wall crossings."""
from city_node import run

STYLES = ['as-grown', 'star-fort', 'walled-medina', 'castle-town', 'roman-castrum', 'grid-capital']
SEEDS = [3, 17, 42, 991, 20260914]


def test_no_label_overlaps_or_crosses_a_wall_at_blocks_or_close():
    result = run("""
const styles=__STYLES__,seeds=__SEEDS__,rows=[];
const {loadDocView}=await import('./web/cartovox-city-tiles.js');
const labels=await import('./web/cartovox-city-labels.js');
const works=await import('./web/cartovox-city-art-works.js');
const cross=(a,b,c,d)=>{const r=[b[0]-a[0],b[1]-a[1]],s=[d[0]-c[0],d[1]-c[1]],den=r[0]*s[1]-r[1]*s[0];
 if(Math.abs(den)<1e-9)return false;
 const t=((c[0]-a[0])*s[1]-(c[1]-a[1])*s[0])/den,u=((c[0]-a[0])*r[1]-(c[1]-a[1])*r[0])/den;
 return t>0&&t<1&&u>0&&u<1;};
for(const style of styles)for(const seed of seeds){
 const recipe=recipeFor(3000,style==='as-grown'?{seed}:{cityStyle:style,seed});
 const made=await city.generateCity({version:1,recipe});
 const view=loadDocView(made.header,{terrain:made.terrainFiles,chunks:Object.fromEntries(made.chunks)});
 const names={};
 for(const x of made.header.intent.plazas||[])names[x.id]='Square '+x.id.slice(-4);
 for(const x of made.header.intent.landmarks||[])names[x.id]='Landmark '+x.id.slice(-4);
 view.names=names;
 const walls=works.wallLines(made.header);
 for(const mpp of [1.76,.2]){
  const placed=labels.placeLabels(view,mpp,'plan');
  let overlaps=0,onWall=0;
  for(let i=0;i<placed.length;i++)for(let j=i+1;j<placed.length;j++)
   if(labels.boxesOverlap(placed[i].corners,placed[j].corners))overlaps++;
  for(const label of placed){
   const cs=label.corners;
   for(let i=0;i<4;i++){
    const a=cs[i],b=cs[(i+1)%4];
    for(const wall of walls){
     const pts=wall.closed?[...wall.points,wall.points[0]]:wall.points;
     for(let k=1;k<pts.length;k++)if(cross(a,b,pts[k-1],pts[k])){onWall++;break;}
    }
   }
  }
  rows.push({style,seed,mpp,labels:placed.length,overlaps,onWall});
 }
}
out(rows);
""".replace('__STYLES__', repr(STYLES)).replace('__SEEDS__', repr(SEEDS)))
    assert result
    for row in result:
        assert row['overlaps'] == 0, row
        assert row['onWall'] == 0, row


def test_no_name_sits_on_a_landmark_or_square_marker_but_its_own():
    """QA116S round 7: the castle town's city-name label sat across a square's marker."""
    result = run("""
const styles=__STYLES__,seeds=__SEEDS__,rows=[];
const {loadDocView}=await import('./web/cartovox-city-tiles.js');
const labels=await import('./web/cartovox-city-labels.js');
for(const style of styles)for(const seed of seeds){
 const recipe=recipeFor(3000,style==='as-grown'?{seed}:{cityStyle:style,seed});
 const made=await city.generateCity({version:1,recipe});
 const view=loadDocView(made.header,{terrain:made.terrainFiles,chunks:Object.fromEntries(made.chunks)});
 const names={},marks=[];
 for(const x of made.header.intent.plazas||[]){names[x.id]='Square '+x.id.slice(-4);marks.push({own:names[x.id],at:x.point||x.at});}
 for(const x of made.header.intent.landmarks||[]){names[x.id]='Landmark '+x.id.slice(-4);marks.push({own:names[x.id],at:x.point});}
 view.names=names;
 for(const mpp of [3,1.76,.5]){
  const placed=labels.placeLabels({...view,labelCache:{}},mpp,'plan'),r=Math.max(6,11*mpp);
  for(const label of placed)for(const mark of marks){
   if(!Array.isArray(mark.at)||label.text===mark.own||label.text===mark.own.toUpperCase())continue;
   const p=mark.at,box=[[p[0]-r,p[1]-r],[p[0]+r,p[1]-r],[p[0]+r,p[1]+r],[p[0]-r,p[1]+r]];
   if(labels.boxesOverlap(label.corners,box))rows.push({style,seed,mpp,label:label.text,kind:label.kind,marker:mark.own});
  }
 }
}
out(rows);
""".replace('__STYLES__', repr(STYLES)).replace('__SEEDS__', repr(SEEDS)), timeout=600)
    assert result == [], result[:12]
