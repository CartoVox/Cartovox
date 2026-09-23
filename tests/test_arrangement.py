"""Alignment preserves complete groups and author-unit geometry."""
import pytest
from test_render_transforms import run
from test_map_objects import item

@pytest.mark.parametrize('height',[500,1500])
@pytest.mark.parametrize('action',['left','cx','right','top','cy','bottom'])
def test_selection_and_active_alignment(height,action):
    run(f"""
      const h={height},key='{action}',before=api.bounds(items,h);
      const values=api.arrange(items,h,key);
      for(const value of values)close(api.bounds([value],h)[key],before[key]);
      const anchored=api.arrange(items,h,key,'active','two');
      assert.deepEqual(anchored[1],items[1]);
      for(const value of anchored)close(api.bounds([value],h)[key],api.bounds([items[1]],h)[key]);
      values.forEach((v,i)=>{{assert.equal(v.size,items[i].size);assert.equal(v.angle,items[i].angle);assert.equal(v.aspect,items[i].aspect);assert.equal(v.group,items[i].group);}});
    """,[item(id='one',x=30,y=30,size=5,aspect=1.5,angle=25),item(id='two',x=65,y=65,size=8)])

@pytest.mark.parametrize('height',[500,1500])
def test_canvas_alignment_translates_whole_groups_without_collapsing(height):
    run(f"""
      const h={height},result=api.arrange(items,h,'cx','canvas');
      close(api.bounds(result,h).cx,500);
      close(result[1].x-result[0].x,items[1].x-items[0].x);
      close(result[2].x-result[1].x,items[2].x-items[1].x);
      const top=api.arrange(items,h,'top','canvas');close(api.bounds(top,h).top,0);
      close(top[1].y-top[0].y,items[1].y-items[0].y);
      const groups=api.units(items,h);assert.equal(groups.length,2);
      const active=api.arrange(items,h,'top','active','two');
      assert.deepEqual(active.slice(0,2),items.slice(0,2));
      close(api.bounds([active[2]],h).top,api.bounds(items.slice(0,2),h).top);
    """,[item(id='one',group='room',x=20,y=30),item(id='two',group='room',x=30,y=35),item(id='three',x=65,y=55)])

@pytest.mark.parametrize('height',[500,1500])
@pytest.mark.parametrize('action',['space-x','space-y'])
def test_equal_gaps_keep_endpoints_and_group_spacing(height,action):
    run(f"""
      const h={height},axis='{action}',lo=axis==='space-x'?'left':'top',hi=axis==='space-x'?'right':'bottom';
      const result=api.arrange(items,h,axis),parts=api.units(result,h);
      close(parts[1][lo]-parts[0][hi],parts[2][lo]-parts[1][hi]);
      assert.deepEqual(result[0],items[0]);assert.deepEqual(result[3],items[3]);
      close(result[2].x-result[1].x,items[2].x-items[1].x);
      close(result[2].y-result[1].y,items[2].y-items[1].y);
      assert.deepEqual(api.arrange(result,h,axis),result);
    """,[item(id='a',x=15,y=15,size=5),item(id='b',group='room',x=30,y=30,size=4),item(id='c',group='room',x=35,y=35,size=4),item(id='d',x=85,y=85,size=8)])

def test_rejected_arrangement_is_atomic():
    run("""
      const original=JSON.stringify(items);
      assert.throws(()=>api.arrange(items,1000,'space-x'),/Not enough space/);
      assert.throws(()=>api.arrange(items.slice(0,2),1000,'space-x'),/at least three/);
      assert.throws(()=>api.arrange(items,1000,'left','active','missing'),/active object/);
      assert.throws(()=>api.arrange(items,1000,'bad'),/Unknown/);
      assert.throws(()=>api.arrange([{...items[0],size:100,aspect:4}],1000,'left','canvas'),/outside/);
      assert.equal(JSON.stringify(items),original);
    """,[item(id='a',x=40,y=50,size=20),item(id='b',x=50,y=50,size=20),item(id='c',x=60,y=50,size=20)])

@pytest.mark.parametrize('height',[500,1500])
@pytest.mark.parametrize('axis',['x','y'])
def test_equal_center_spacing_keeps_the_outer_items_and_groups_whole(height,axis):
    run(f"""
      const h={height},key='{axis}',mid=key==='x'?'cx':'cy';
      const result=api.arrange(items,h,'centers-'+key),parts=api.units(result,h).sort((a,b)=>a[mid]-b[mid]);
      close(parts[1][mid]-parts[0][mid],parts[2][mid]-parts[1][mid]);
      assert.deepEqual(result[0],items[0]);assert.deepEqual(result[3],items[3]);
      close(result[2].x-result[1].x,items[2].x-items[1].x);
      assert.deepEqual(api.arrange(result,h,'centers-'+key),result);
    """,[item(id='a',x=15,y=15,size=5),item(id='b',group='room',x=30,y=40,size=4),item(id='c',group='room',x=36,y=44,size=4),item(id='d',x=85,y=85,size=12)])

@pytest.mark.parametrize('height',[500,1500])
@pytest.mark.parametrize('axis',['x','y'])
def test_a_fixed_gap_lines_items_up_after_the_first(height,axis):
    run(f"""
      const h={height},key='{axis}',lo=key==='x'?'left':'top',hi=key==='x'?'right':'bottom';
      const result=api.arrange(items,h,'gap-'+key,'selection','',0,30),parts=api.units(result,h).sort((a,b)=>a[lo]-b[lo]);
      close(parts[1][lo]-parts[0][hi],30);close(parts[2][lo]-parts[1][hi],30);
      assert.deepEqual(result[0],items[0]);
      const other=key==='x'?'y':'x';result.forEach((v,i)=>assert.equal(v[other],items[i][other]));
    """,[item(id='a',x=20,y=20,size=5),item(id='b',x=40,y=45,size=8),item(id='c',x=70,y=70,size=4)])

def test_fixed_gap_and_center_spacing_refuse_what_they_cannot_do():
    run("""
      const original=JSON.stringify(items);
      assert.throws(()=>api.arrange(items.slice(0,2),1000,'centers-x'),/at least three/);
      assert.throws(()=>api.arrange(items.slice(0,1),1000,'gap-x','selection','',0,20),/at least two/);
      assert.throws(()=>api.arrange(items,1000,'gap-x','selection','',0,-5),/0 to 50%/);
      assert.throws(()=>api.arrange(items,1000,'gap-x','selection','',0,NaN),/0 to 50%/);
      assert.throws(()=>api.arrange(items,1000,'gap-x','selection','',0,450),/outside/);
      assert.equal(JSON.stringify(items),original);
    """,[item(id='a',x=10,y=50,size=5),item(id='b',x=50,y=50,size=5),item(id='c',x=60,y=50,size=5)])


@pytest.mark.parametrize('height',[500,1500])
def test_spread_moves_only_what_overlaps_until_each_pair_clears_the_gap(height):
    run(f"""
      const h={height},result=api.arrange(items,h,'spread','selection','',0,10);
      const boxes=result.map(v=>api.bounds([v],h));
      for(let i=0;i<boxes.length;i++)for(let j=i+1;j<boxes.length;j++){{
        const a=boxes[i],b=boxes[j];
        const ox=Math.min(a.right,b.right)-Math.max(a.left,b.left),oy=Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top);
        assert.ok(ox<=-10+1e-4||oy<=-10+1e-4,`items ${{i}} and ${{j}} still within 10 units`);
      }}
      // The lone item far from the cluster does not move.
      assert.deepEqual(result[3],items[3]);
      // Sizes, angles and groups are untouched; only positions change.
      result.forEach((v,i)=>{{assert.equal(v.size,items[i].size);assert.equal(v.angle,items[i].angle);assert.equal(v.group,items[i].group);}});
      // Nothing overlapping: nothing moves.
      assert.deepEqual(api.arrange([items[0],items[3]],h,'spread','selection','',0,10),[items[0],items[3]]);
    """,[item(id='a',x=40,y=40,size=6),item(id='b',x=42,y=41,size=6),item(id='c',x=41,y=43,size=5),item(id='far',x=90,y=90,size=3)])


def test_spread_refuses_when_the_sheet_has_no_room():
    run("""
      assert.throws(()=>api.arrange(items,500,'spread','selection','',0,0),/not room on the sheet/);
      assert.throws(()=>api.arrange(items.slice(0,1),500,'spread','selection','',0,0),/at least two/);
    """,[item(id=f'big{i}',x=50,y=50,size=60) for i in range(4)])
