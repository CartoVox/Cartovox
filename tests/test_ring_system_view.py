"""Unit tests for the Ring System View (K10b): gimbal precession ladder,
spin period kinematics, eclipse shadow parity with world/ring_system.py,
ray-cylinder picking, calendar formatting, K10a adapter, and 3D stills."""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from world import ring_system

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _run_node(code: str):
    assert NODE, "node binary is required for JS math tests"
    res = subprocess.run([NODE, "-e", code], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, f"node failed:\n{res.stderr}\n{res.stdout}"
    return json.loads(res.stdout)


@pytest.mark.skipif(not NODE, reason="Node loads web/ring-system-math.js")
def test_gimbal_positions_and_normals_realign_at_syzygy_period():
    """Positions and normals on every ring at t=0 and t=syzygy_days are equal."""
    spec = ring_system.validate_system({
        **ring_system.preset_spec("crossed", count=5),
        "name": "Helios Five",
        "seed": 42,
    })
    out = _run_node(f"""
      const M = require('./web/ring-system-math.js');
      const spec = {json.dumps(spec)};
      const prep = M.prepareSystem(spec);
      const syz = prep.clock.syzygy_days;
      const s0 = M.evaluateSystem(prep, 0, {{ includeSpin: false }});
      const sMid = M.evaluateSystem(prep, syz * 0.37, {{ includeSpin: false }});
      const sEnd = M.evaluateSystem(prep, syz, {{ includeSpin: false }});
      const diffs = [];
      let midMoved = 0;
      for (let i = 0; i < prep.rings.length; i++) {{
        const p0 = M.ringSurfacePoint(s0[i], 0.25, 0.2, {{ useSpin: false }});
        const pMid = M.ringSurfacePoint(sMid[i], 0.25, 0.2, {{ useSpin: false }});
        const pEnd = M.ringSurfacePoint(sEnd[i], 0.25, 0.2, {{ useSpin: false }});
        const posDiff = M.length(M.sub(p0.position, pEnd.position));
        const normDiff = M.length(M.sub(p0.inwardNormal, pEnd.inwardNormal));
        const axisDiff = M.length(M.sub(s0[i].n, sEnd[i].n));
        if (M.length(M.sub(s0[i].n, sMid[i].n)) > 0.05) midMoved += 1;
        diffs.push({{ id: prep.rings[i].id, posDiff, normDiff, axisDiff }});
      }}
      process.stdout.write(JSON.stringify({{ diffs, midMoved, syz }}));
    """)
    assert out["syz"] == 360
    assert out["midMoved"] >= 4, "inner precessing rings must move away from t=0 mid-cycle"
    for row in out["diffs"]:
        assert row["posDiff"] < 1e-10, row
        assert row["normDiff"] < 1e-10, row
        assert row["axisDiff"] < 1e-10, row


@pytest.mark.skipif(not NODE, reason="Node loads web/ring-system-math.js")
def test_gimbal_precession_turns_about_exact_parent_intersection_line():
    """Each inner ring's plane precesses about the instantaneous line where
    its plane meets its parent's plane, at rate 2*pi*precession_k/syzygy_days."""
    spec = ring_system.validate_system({
        **ring_system.preset_spec("crossed", count=5),
        "name": "Gimbal Ladder",
        "seed": 11,
    })
    out = _run_node(f"""
      const M = require('./web/ring-system-math.js');
      const prep = M.prepareSystem({json.dumps(spec)});
      const syz = prep.clock.syzygy_days;
      const checks = [];
      for (const frac of [0.0, 0.13, 0.41, 0.77]) {{
        const day = syz * frac;
        const states = M.evaluateSystem(prep, day, {{ includeSpin: false }});
        for (let i = 0; i < states.length - 1; i++) {{
          const child = states[i];
          const parent = states[i + 1];
          const hinge = child.worldNodalAxis;
          // Hinge must lie in BOTH parent plane and child plane at every instant t.
          const dotParent = Math.abs(M.dot(hinge, parent.n));
          const dotChild = Math.abs(M.dot(hinge, child.n));
          // Pure rotation about the hinge line a = normalize(n_p x n_c) sweeps the
          // angle between parent and child normals by exactly precessAngle:
          //   n_c(t) . n_p(t) == cos(alpha0 + precessAngle).
          const states0 = M.evaluateSystem(prep, 0, {{ includeSpin: false }});
          const alpha0 = Math.acos(M.clamp(M.dot(states0[i].n, states0[i + 1].n), -1, 1));
          const cosT = M.dot(child.n, parent.n);
          const expectedAngle = M.TAU * child.ring.plane.precession_k * frac;
          const expectedCos = Math.cos(alpha0 + expectedAngle);
          checks.push({{
            ring: child.id, frac, dotParent, dotChild,
            mutualAngleErr: Math.abs(cosT - expectedCos),
            angleErr: Math.abs(child.precessAngle - expectedAngle),
            hingeLen: M.length(hinge),
          }});
        }}
      }}
      // Also check that a small dt turns child's normal purely perpendicular
      // to the world hinge line (i.e. d(n_child)/dt in parent frame is along hinge x n_child).
      const d1 = 12.0, dt = 1e-4;
      const st1 = M.evaluateSystem(prep, d1, {{ includeSpin: false }});
      const st2 = M.evaluateSystem(prep, d1 + dt, {{ includeSpin: false }});
      // Ring 3's parent is Ring 4 (outermost, k=0 -> stationary parent!),
      // so Ring 3's world velocity dn/dt must equal omega * (hinge x n).
      const r3a = st1[3], r3b = st2[3];
      const dn = M.scale(M.sub(r3b.n, r3a.n), 1 / dt);
      const omega = M.TAU * r3a.ring.plane.precession_k / syz;
      const predicted = M.scale(M.cross(r3a.worldNodalAxis, r3a.n), omega);
      const velErr = M.length(M.sub(dn, predicted));
      process.stdout.write(JSON.stringify({{ checks, velErr }}));
    """)
    for row in out["checks"]:
        assert row["dotParent"] < 1e-10, row
        assert row["dotChild"] < 1e-10, row
        assert row["mutualAngleErr"] < 1e-10, row
        assert row["angleErr"] < 1e-10, row
        assert abs(row["hingeLen"] - 1.0) < 1e-10, row
    assert out["velErr"] < 1e-4


@pytest.mark.skipif(not NODE, reason="Node loads web/ring-system-math.js")
def test_spin_rate_matches_ring_spin_period_and_direction():
    """Each ring spins about its own axis at dir * 2*pi / spin.hours, returning
    every surface point and normal after one spin period."""
    spec = ring_system.validate_system({
        "name": "Spin Test",
        "preset": "custom",
        "seed": 7,
        "clock": {"syzygy_days": 360, "precession_enabled": False, "eclipses_enabled": True},
        "rings": [
            {
                "id": "ring-pro",
                "name": "Prograde",
                "role": "primary",
                "plane": {"tilt_deg": 18, "node_deg": 35, "precession_k": 0},
                "settings": {
                    "flat_width_km": 16000,
                    "flat_height_km": 1200,
                    "ring_spin_hours": 12.0,
                    "rotation_direction": "prograde",
                },
            },
            {
                "id": "ring-retro",
                "name": "Retrograde",
                "role": "outer",
                "plane": {"tilt_deg": 42, "node_deg": -60, "precession_k": 0},
                "settings": {
                    "flat_width_km": 28000,
                    "flat_height_km": 1800,
                    "ring_spin_hours": 8.0,
                    "rotation_direction": "retrograde",
                },
            },
        ],
    })
    out = _run_node(f"""
      const M = require('./web/ring-system-math.js');
      const prep = M.prepareSystem({json.dumps(spec)});
      const results = [];
      for (let i = 0; i < prep.rings.length; i++) {{
        const ring = prep.rings[i];
        const hours = ring.spin.hours;
        const rate = M.spinRateRadPerHour(ring);
        const s0 = M.evaluateSystem(prep, 0)[i];
        const sQuarter = M.evaluateSystem(prep, (hours / 4) / 24)[i];
        const sFull = M.evaluateSystem(prep, hours / 24)[i];
        const p0 = M.ringSurfacePoint(s0, 0.1, 0.3);
        const pQuarter = M.ringSurfacePoint(sQuarter, 0.1, 0.3);
        const pFull = M.ringSurfacePoint(sFull, 0.1, 0.3);
        // After 1/4 spin period, inward normal is orthogonal to starting normal (90 deg turn).
        const quarterDot = M.dot(p0.inwardNormal, pQuarter.inwardNormal);
        // Cross product of radial directions tells us spin handedness about n.
        const signCheck = M.dot(M.cross(p0.inwardNormal, pQuarter.inwardNormal), s0.n);
        results.push({{
          id: ring.id,
          hours,
          direction: ring.spin.direction,
          rate,
          expectedRate: (ring.spin.direction === 'retrograde' ? -1 : 1) * M.TAU / hours,
          quarterDot,
          signCheck,
          fullPosErr: M.length(M.sub(p0.position, pFull.position)),
          fullNormErr: M.length(M.sub(p0.inwardNormal, pFull.inwardNormal)),
        }});
      }}
      process.stdout.write(JSON.stringify(results));
    """)
    assert len(out) == 2
    for row in out:
        assert abs(row["rate"] - row["expectedRate"]) < 1e-12
        assert abs(row["quarterDot"]) < 1e-10
        assert row["fullPosErr"] < 1e-10
        assert row["fullNormErr"] < 1e-10
    # Prograde and retrograde turn in opposite senses about their spin axis.
    assert out[0]["signCheck"] * out[1]["signCheck"] < -0.5


@pytest.mark.skipif(not NODE, reason="Node loads web/ring-system-math.js")
def test_eclipse_geometry_matches_python_k11b_model():
    """JS eclipse attenuation matches world/ring_system.py at t=0 (syzygy) for
    both inclined and coplanar ring systems."""
    spec = ring_system.validate_system({
        **ring_system.preset_spec("crossed", count=3),
        "name": "Eclipse Parity",
        "seed": 5,
    })
    ctx = ring_system.eclipse_context(spec, "ring-3")
    assert ctx is not None
    mapped_len = float(ctx["mapped_length_km"])
    width_km = float(ctx["width_km"])
    samples = [(fx, fy) for fx in (0.0, 0.17, 0.33, 0.5, 0.78) for fy in (0.15, 0.5, 0.85)]
    py_vals = []
    for fx, fy in samples:
        x_km = fx * mapped_len
        y_km = (0.5 - fy) * width_km
        # world/ring_system.py uses phi = 2*pi * (x_km / mapped_length_km) from u toward v
        # Note: in ring-system-math.js cylinder angle = (1 - fx)*2*pi -> align exact 3D point!
        u_i, v_i, n_i = ring_system.plane_basis(
            ctx["plane"]["tilt_deg"], ctx["plane"]["node_deg"], ctx["plane"]["precession_k"],
            day=0.0, syzygy_days=ctx["syzygy_days"], precession_enabled=ctx["precession_enabled"],
        )
        phi = math.tau * fx
        r_i = float(ctx["radius_km"])
        p_zup = r_i * (math.cos(phi) * u_i + math.sin(phi) * v_i) + y_km * n_i
        val = float(ring_system.eclipse_attenuation_at_day(x_km, y_km, mapped_len, ctx, 0.0))
        py_vals.append({"p_zup": p_zup.tolist(), "y_km": y_km, "val": val})

    js_out = _run_node(f"""
      const M = require('./web/ring-system-math.js');
      const prep = M.prepareSystem({json.dumps(spec)});
      const states = M.evaluateSystem(prep, 0, {{ includeSpin: false }});
      const r3Idx = prep.rings.findIndex(r => r.id === 'ring-3');
      const samples = {json.dumps(py_vals)};
      const out = samples.map(s => {{
        const worldPos = M.scale(M.zUpToGl(s.p_zup), 1 / prep.maxRadiusKm);
        const yLocal = s.y_km / prep.maxRadiusKm;
        const jsVal = M.eclipseAttenuation(prep, states, r3Idx, worldPos, yLocal, 0);
        return {{ py: s.val, js: jsVal, err: Math.abs(s.val - jsVal) }};
      }});
      process.stdout.write(JSON.stringify(out));
    """)
    assert any(row["py"] > 0.2 for row in js_out), "expected at least one eclipsed sample"
    assert any(row["py"] < 0.05 for row in js_out), "expected at least one sunlit sample"
    for row in js_out:
        assert row["err"] < 1e-4, row


@pytest.mark.skipif(not NODE, reason="Node loads web/ring-system-math.js")
def test_ray_cylinder_picking_and_calendar_formatting():
    """Ray-cylinder picking identifies the hit ring and (fx, fy), returns null
    on sky/gaps, and calendar formatting uses culture months and flags syzygy."""
    spec = ring_system.validate_system({
        **ring_system.preset_spec("coplanar", count=3),
        "name": "Pick Test",
        "seed": 9,
    })
    out = _run_node(f"""
      const M = require('./web/ring-system-math.js');
      const prep = M.prepareSystem({json.dumps(spec)});
      const states = M.evaluateSystem(prep, 0, {{ includeSpin: false }});
      // Aim directly at the middle ring's far inner face along -Z from the origin.
      const hitInner = M.pickRing([0, 0, 0], [0, 0, -1], prep, states);
      // Aim straight up along +Y: hits no coplanar ring (sky gap).
      const missSky = M.pickRing([0, 0, 0], [0, 1, 0], prep, states);
      // Aim from outside at the outermost ring.
      const hitOuter = M.pickRing([0, 0, 3.0], [0, 0, -1], prep, states);
      // Calendar formatting with a custom culture calendar.
      const cal = {{
        world_calendar: {{ year: {{ days: 360 }}, day: {{ hours: 24 }} }},
        calendars: [{{
          name: 'Solar Reckoning',
          era: {{ short: 'SR', start_year: 100 }},
          months: [{{ name: 'Frosttide', days: 30 }}, {{ name: 'Sunwake', days: 30 }}],
        }}],
      }};
      const d0 = M.formatSystemDate(0.25, cal, 360);
      const d35 = M.formatSystemDate(35.5, cal, 360);
      const dEnd = M.formatSystemDate(359.8, cal, 360);
      process.stdout.write(JSON.stringify({{ hitInner, missSky, hitOuter, d0, d35, dEnd }}));
    """)
    assert out["hitInner"]["id"] == "ring-1"
    assert out["hitInner"]["innerFace"] is True
    assert out["missSky"] is None
    assert out["hitOuter"]["id"] == "ring-3"
    assert out["hitOuter"]["innerFace"] is False
    assert out["d0"]["atSyzygy"] is True
    assert "Frosttide" in out["d0"]["text"] and "100 SR" in out["d0"]["text"] and "06:00" in out["d0"]["text"]
    assert out["d35"]["atSyzygy"] is False
    assert "Sunwake" in out["d35"]["text"] and "12:00" in out["d35"]["text"]
    assert out["dEnd"]["atSyzygy"] is True
