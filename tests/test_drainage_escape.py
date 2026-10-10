"""Independent exhaustive paths qualify the bounded escape search."""
import numpy as np
from world.drainage_escape import alternate_escape


def adjacency(edges, n):
    rows = [[] for _ in range(n)]
    for a, b in edges:
        rows[a].append(b); rows[b].append(a)
    width = max(map(len, rows))
    return np.array([r + [i]*(width-len(r)) for i, r in enumerate(rows)]).T


def exhaustive(ground, potential, forbidden, adjacent, land, steps, depth, sea):
    # Enumerate every simple path, independently of the search's dominance rule.
    stack = [([0], float(ground[0]))]
    shortest = None
    while stack:
        path, head = stack.pop()
        if len(path)-1 >= steps:
            continue
        for nxt in set(adjacent[:, path[-1]]):
            if nxt in path:
                continue
            if not land[nxt]:
                exit_ok = head >= sea
                next_head = head
            else:
                next_head = min(head, ground[nxt])
                if ground[nxt] > next_head and (forbidden[nxt] or ground[nxt]-next_head > depth):
                    continue
                exit_ok = potential[nxt] <= next_head
            if exit_ok:
                shortest = min(shortest or steps+1, len(path))
            elif land[nxt]:
                stack.append((path+[int(nxt)], next_head))
    return shortest


def test_search_matches_all_simple_paths_with_depth_length_and_protection():
    rng = np.random.default_rng(42137)
    for _ in range(250):
        n = 7
        edges = [(a,b) for a in range(n) for b in range(a+1,n) if rng.random() < .4]
        graph = adjacency(edges or [(0,1)], n)
        ground = rng.integers(-2, 10, n).astype(float)
        potential = ground + rng.integers(0, 8, n)
        potential[0] = ground[0]+10
        forbidden = rng.random(n) < .3
        land = rng.random(n) > .15; land[0] = True
        steps, depth = int(rng.integers(1,6)), int(rng.integers(0,9))
        expected = exhaustive(ground,potential,forbidden,graph,land,steps,depth,0.)
        originals = [a.copy() for a in (ground,potential,forbidden,graph,land)]
        result = alternate_escape(0,ground,ground,potential,forbidden,graph,
            max_steps=steps,max_cut=depth,land=land,sea_level=0.)
        assert (result is None) == (expected is None)
        if result is not None:
            path, heights = result
            assert len(path)-1 == expected
            assert len(set(path)) == len(path)
            if land[path[-1]]:
                assert potential[path[-1]] <= heights[-1]
            assert np.all(np.diff(heights[land[path]]) <= 0)
            assert np.all(ground[path][land[path]]-heights[land[path]] <= depth)
            assert np.array_equal(heights[forbidden[path]],ground[path][forbidden[path]])
            again = alternate_escape(0,ground,ground,potential,forbidden,graph,
                max_steps=steps,max_cut=depth,land=land,sea_level=0.)
            np.testing.assert_array_equal(path,again[0])
            np.testing.assert_array_equal(heights,again[1])
        for actual, before in zip((ground,potential,forbidden,graph,land),originals):
            np.testing.assert_array_equal(actual,before)


def test_later_higher_head_at_a_cell_keeps_a_valid_detour():
    # Fast low pocket 0->1->3 cannot breach4; slower0->2->5->3 can.
    graph = adjacency([(0,1),(1,3),(0,2),(2,5),(5,3),(3,4),(4,6)],7)
    z = np.array([10.,1.,10.,12.,15.,10.,0.])
    potential = np.full(7,20.); potential[6] = 0.
    path, heights = alternate_escape(0,z,z,potential,np.zeros(7,bool),graph,
        max_steps=5,max_cut=5.,land=np.ones(7,bool),sea_level=0.)
    np.testing.assert_array_equal(path,[0,2,5,3,4,6])
    np.testing.assert_array_equal(heights,[10,10,10,10,10,0])


def test_ocean_uses_surface_head_not_bathymetry():
    graph = adjacency([(0,1),(1,2)],3)
    z = np.array([10.,-1.,-1000.]); potential = np.full(3,20.)
    result = alternate_escape(0,z,z,potential,np.zeros(3,bool),graph,
        max_steps=2,max_cut=50.,land=np.array([True,True,False]),sea_level=0.)
    assert result is None


def test_search_honours_active_generation_cancellation_without_mutation():
    from world.progress import cancel_scope
    import pytest
    graph = adjacency([(0,1),(1,2)],3)
    z = np.array([10.,20.,0.]); potential = np.array([20.,20.,0.])
    def cancelled():
        raise RuntimeError('cancelled run')
    with cancel_scope(cancelled), pytest.raises(RuntimeError,match='cancelled run'):
        alternate_escape(0,z,z,potential,np.zeros(3,bool),graph,
            max_steps=2,max_cut=50.,land=np.ones(3,bool),sea_level=0.)
    np.testing.assert_array_equal(z,[10.,20.,0.])


def test_bound_is_against_original_ground_even_after_an_earlier_cut():
    graph = adjacency([(0,1),(1,2)],3)
    ground = np.array([5.,7.,0.]); original = np.array([5.,12.,0.])
    potential = np.array([20.,20.,0.])
    assert alternate_escape(0,ground,original,potential,np.zeros(3,bool),graph,
        max_steps=2,max_cut=6.,land=np.ones(3,bool),sea_level=0.) is None


def test_protected_unchanged_ground_can_be_traversed():
    graph = adjacency([(0,1),(1,2)],3)
    z = np.array([10.,8.,0.]); potential = np.array([20.,20.,0.])
    path,heights = alternate_escape(0,z,z,potential,np.array([False,True,False]),graph,
        max_steps=2,max_cut=0.,land=np.ones(3,bool),sea_level=0.)
    np.testing.assert_array_equal(path,[0,1,2])
    np.testing.assert_array_equal(heights,z)


def test_lower_depressed_pocket_is_not_an_outlet_at_its_incoming_head():
    graph = adjacency([(0,1),(1,2),(2,3)],4)
    z = np.array([100.,40.,60.,30.]); potential = np.array([120.,60.,60.,30.])
    assert alternate_escape(0,z,z,potential,np.zeros(4,bool),graph,
        max_steps=2,max_cut=25.,land=np.ones(4,bool),sea_level=0.) is None
    path,heights = alternate_escape(0,z,z,potential,np.zeros(4,bool),graph,
        max_steps=3,max_cut=25.,land=np.ones(4,bool),sea_level=0.)
    np.testing.assert_array_equal(path,[0,1,2,3])
    np.testing.assert_array_equal(heights,[100.,40.,40.,30.])
