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
