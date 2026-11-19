"""Portable tectonic distances and elementary functions, in binary64.

The native loops and these array expressions use the same evaluation order.
The range reductions and rational coefficients follow fdlibm (Sun Microsystems,
1993, used under the permission notice in native/atlas_transport/atlas_transport.c).
"""
from __future__ import annotations

import numpy as np

from . import ground_kernel


def _acos_unit(x):
    magnitude = np.minimum(np.abs(x), 1.0)
    central = magnitude < 0.5
    z = np.where(central, x*x, (1.0-magnitude)*0.5)
    p = z*(0.166666666666666657415 + z*(-0.325565818622400915405 +
        z*(0.201212532134862925881 + z*(-0.0400555345006794114027 +
        z*(0.000791534994289814532176 + z*0.0000347933107596021167570)))))
    q = 1.0 + z*(-2.40339491173441421878 + z*(2.02094576023350569471 +
        z*(-0.688283971605453293030 + z*0.0770381505559019352791)))
    r = p/q
    s = np.sqrt(z)
    angle = 2.0*(s+s*r)
    return np.where(central, np.pi/2-(x-(6.123233995736766e-17-x*r)),
                    np.where(x < 0, np.pi-angle, angle))


def craton_distance(points, centre, radius):
    """Kilometres from one nucleus, including strided samples of the full grid."""
    xyz = np.asarray(points, dtype=np.float64)
    centre = np.require(centre, dtype=np.float64, requirements=['C', 'A'])
    if xyz.ndim != 3 or xyz.shape[2] != 3 or centre.shape != (3,):
        raise ValueError('A craton distance requires a grid of three-vectors and one centre')
    if xyz.strides[2] != 8 or any(stride % 8 for stride in xyz.strides) or not xyz.flags.aligned:
        xyz = np.require(xyz, requirements=['C', 'A'])
    result = ground_kernel.craton_distance(xyz, centre, float(radius))
    if result is not None:
        return result
    dot = (xyz[..., 0]*centre[0] + xyz[..., 1]*centre[1]) + xyz[..., 2]*centre[2]
    return _acos_unit(dot)*radius


def _exp(x):
    # Clamp before converting the power to an integer. The two tails are
    # exact binary64 overflow and underflow, including infinite input.
    reduced = np.clip(x, -745.1332191019411, 709.782712893384)
    k = np.floor(np.where(np.isnan(x), 0.0, reduced)*1.4426950408889634 + 0.5).astype(np.int32)
    hi = reduced-k*0.6931471803691238
    lo = k*1.9082149292705877e-10
    z = hi-lo
    t = z*z
    c = z-t*(0.166666666666666019037 + t*(-0.00277777777770155933842 +
        t*(0.0000661375632143793436117 + t*(-0.00000165339022054652515390 +
        t*0.0000000413813679705723846040))))
    with np.errstate(over='ignore', under='ignore'):
        y = np.ldexp(1.0-((lo-z*c/(2.0-c))-hi), k)
    return np.where(x > 709.782712893384, np.inf, np.where(x < -745.1332191019411, 0.0, y))


def _tanh(x):
    a = np.minimum(np.abs(x), 20.0)
    t = 2.0*np.minimum(a, 0.25)
    u = np.ones_like(t)
    for i in range(16, 1, -1):
        u = 1.0+t*u/i
    small = t*u
    tail = _exp(-2.0*a)
    value = np.where(a <= .25, small/(2.0+small), (1.0-tail)/(1.0+tail))
    return np.copysign(np.where(a >= 20, 1.0, value), x)


def _unary(values, operation, reference):
    source = np.asarray(values)
    x = np.require(source, dtype=np.float64, requirements=['C', 'A'])
    result = ground_kernel.elementary(x, operation)
    if result is None:
        result = reference(x)
    if source.dtype.kind == 'f' and source.dtype.itemsize < 8:
        result = result.astype(source.dtype)
    return result[()] if source.ndim == 0 else result


def exp(x):
    return _unary(x, 0, _exp)


def tanh(x):
    return _unary(x, 1, _tanh)
