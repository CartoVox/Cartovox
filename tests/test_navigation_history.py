"""Destination history coalesces repeats and never reopens a dismissed form."""
import subprocess


def test_back_trail_tracks_distinct_routes_and_forgets_dismissed_dialogs():
    subprocess.run(['node', '-e', """
      const assert = require('node:assert/strict');
      const s = require('./web/navigation-history.js').trail();
      const home = {tab:'archive'}, world = {tab:'studio',world:'a'};
      const ring = {tab:'archive',dialog:'ring',step:'size'};
      s.visit(home); s.visit({...home});
      assert.equal(s.previous(), undefined);
      s.visit(ring); s.visit({...ring,step:'light'});
      assert.deepEqual(s.previous(),ring);
      s.visit({tab:'archive',dialog:'name'}, id => id === 'ring');
      assert.equal(s.previous().step, 'light');
      s.visit({...ring,step:'light'});
      assert.deepEqual(s.previous(),ring);
      s.arrive(ring);
      assert.deepEqual(s.previous(), home);
      s.visit(home); s.visit(world); s.visit({...world,world:'b'});
      assert.deepEqual(s.previous(), world);
      s.arrive(world); assert.deepEqual(s.previous(),home);
    """], check=True)


def test_the_first_loaded_layer_finishes_the_open_and_later_layers_are_visits():
    subprocess.run(['node', '-e', """
      const assert = require('node:assert/strict');
      const s = require('./web/navigation-history.js').trail();
      const library = {tab:'archive'};
      const map = {tab:'studio',world:'a',layer:'relief'};
      s.visit(library);
      s.visit({...map,layer:null});
      s.visit(map);
      assert.deepEqual(s.previous(),library);
      s.visit({...map,layer:'biomes'});
      assert.deepEqual(s.previous(),map);
      s.visit({...map,world:'b',layer:null});
      s.visit({...map,world:'b'});
      assert.equal(s.previous().layer,'biomes');
    """], check=True)
