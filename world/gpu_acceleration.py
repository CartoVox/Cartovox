"""Opt-in measured Metal kernels; canonical CPU doubles remain the default.

The optional bridge uses float32. A shape/kernel is used only after local
finite-output, tolerance and end-to-end speed checks including conversions.
Small fields (including the Low memory grid), unsupported inputs and failures
always take the caller's unchanged CPU implementation.
"""
from __future__ import annotations
import ctypes
import math
import os
from pathlib import Path
import sys
import threading
import time

import numpy as np

from .sphere import SMOOTH_PASS_VARIANCE

ENV='CARTOVOX_GPU'
LIBRARY_ENV='CARTOVOX_METAL_LIBRARY'
MIN_CELLS=262144
MAX_CELLS=8192*4096
_lock=threading.RLock()
_library=None
_loaded=False
_decisions={}
_stats={'gpu_calls':0,'cpu_fallbacks':0,'qualification_failures':0,'last_reason':'CPU default'}


def configure(value):
    if value not in ('cpu','metal'):raise ValueError('Choose CPU or experimental Metal acceleration.')
    with _lock:_decisions.clear()


def choice():
    if ENV in os.environ:return 'metal' if os.environ[ENV]=='metal' else 'cpu'
    from .performance import read
    return read().get('gpu_backend','cpu')


def _load():
    global _loaded,_library
    with _lock:
        if _loaded:return _library
        _loaded=True
        if sys.platform!='darwin':return None
        from .paths import resource_path
        path=Path(os.environ.get(LIBRARY_ENV) or resource_path('native','atlas_metal','libcartovox_metal.dylib'))
        if not path.is_file():return None
        try:
            lib=ctypes.CDLL(str(path));pointer=np.ctypeslib.ndpointer(dtype=np.float32,flags='C_CONTIGUOUS')
            lib.cvx_gpu_ready.restype=ctypes.c_int;lib.cvx_gpu_name.restype=ctypes.c_char_p
            lib.cvx_gpu_smooth.argtypes=[pointer,pointer,ctypes.c_uint32,ctypes.c_uint32,ctypes.c_int,ctypes.c_float]
            lib.cvx_gpu_hillshade.argtypes=[pointer,pointer,pointer,ctypes.c_uint32,ctypes.c_uint32,*([ctypes.c_float]*4)]
            if not lib.cvx_gpu_ready():return None
            _library=lib
        except (OSError,AttributeError,ValueError):return None
        return _library


def status():
    supported_platform = sys.platform == 'darwin'
    lib = _load() if supported_platform else None
    return {'requested':choice(),'supported_platform':supported_platform,'available':bool(lib),'device':lib.cvx_gpu_name().decode('utf-8','replace') if lib else None,
            'precision':'experimental float32; CPU is float64','minimum_cells':MIN_CELLS,
            'environment_override':ENV in os.environ,**_stats}


def raw_smooth(field,passes,weight):
    lib=_load()
    if lib is None:raise RuntimeError('Optional Metal bridge/device is unavailable')
    source=np.ascontiguousarray(field,dtype=np.float32);output=np.empty_like(source)
    if source.ndim!=2 or not lib.cvx_gpu_smooth(source,output,source.shape[1],source.shape[0],passes,weight):raise RuntimeError('Metal smoothing failed')
    return output.astype(np.float64)


def raw_hillshade(grid,field,vert,azimuth,altitude):
    lib=_load()
    if lib is None:raise RuntimeError('Optional Metal bridge/device is unavailable')
    source=np.ascontiguousarray(field,dtype=np.float32);output=np.empty_like(source)
    if source.ndim!=2 or np.shape(grid.dlon_km)!=source.shape:raise ValueError('Unsupported shading grid')
    dlon=np.ascontiguousarray(grid.dlon_km[:,0],dtype=np.float32)
    if not lib.cvx_gpu_hillshade(source,output,dlon,source.shape[1],source.shape[0],grid.dlat_km,vert,
                               math.radians(360-azimuth+90),math.radians(altitude)):raise RuntimeError('Metal hillshade failed')
    return output.astype(np.float64)


def _attempt(kind,field,signature,cpu,gpu,requested):
    if requested!='metal':return None
    array=np.asarray(field)
    if (array.ndim!=2 or array.size<MIN_CELLS or array.size>MAX_CELLS
            or array.shape[0]>4096 or array.shape[1]>8192 or array.dtype.kind not in 'fiu'
            or not np.isfinite(array).all() or np.max(np.abs(array))>1e7 or _load() is None):
        _stats['cpu_fallbacks']+=1;_stats['last_reason']='Unsupported/small field or unavailable Metal';return None
    key=(kind,array.shape,signature)
    with _lock:
        decision=_decisions.get(key)
        if decision is False:return None
        try:
            if decision is None:
                cpu_times=[];gpu_times=[];expected=None;candidate=None
                for _ in range(3):
                    start=time.perf_counter();expected=cpu();cpu_times.append(time.perf_counter()-start)
                    start=time.perf_counter();candidate=gpu();gpu_times.append(time.perf_counter()-start)
                valid=(candidate.shape==expected.shape and np.isfinite(candidate).all()
                       and np.allclose(candidate,expected,rtol=3e-6,atol=2e-4))
                faster=min(gpu_times)*1.25<min(cpu_times)
                if len(_decisions)>=128:_decisions.clear()
                _decisions[key]=valid and faster
                if not valid or not faster:
                    _stats['qualification_failures']+=1;_stats['last_reason']='Precision check failed' if not valid else 'CPU is faster at this shape'
                    return expected
            else:candidate=gpu()
            if not np.isfinite(candidate).all():raise RuntimeError('Non-finite GPU output')
            _stats['gpu_calls']+=1;_stats['last_reason']='Locally checked Metal kernel';return candidate
        except (OSError,RuntimeError,ValueError,MemoryError,ctypes.ArgumentError,OverflowError):
            _decisions[key]=False;_stats['cpu_fallbacks']+=1;_stats['last_reason']='Metal failure; CPU fallback';return None


def smooth(grid,field,passes,weight,isotropic=True):
    if np.shape(field)!=(grid.h,grid.w):return None
    if not isinstance(passes,(int,np.integer)) or not 1<=passes<=128 or not isinstance(weight,(float,int,np.floating)) or not math.isfinite(weight) or not 0<weight<=1:return None
    # The kernel runs the stencil's passes; the east-west spread that makes
    # them isotropic in km (GR3) is the processor's, in float64, on both sides.
    variance=SMOOTH_PASS_VARIANCE*float(weight)*int(passes)*bool(isotropic)
    return _attempt('smooth',field,(passes,float(weight),bool(isotropic)),lambda:grid._smooth_cpu(field,passes,weight,isotropic),
                    lambda:grid.isotropic(raw_smooth(field,passes,weight),variance),grid.gpu_backend if hasattr(grid,'gpu_backend') else choice())


def hillshade(grid,field,vert,azimuth,altitude,cpu):
    if getattr(grid,'terrain_slopes',None) is not None:return None
    if not all(math.isfinite(v) for v in (vert,azimuth,altitude)):return None
    requested=grid.gpu_backend if hasattr(grid,'gpu_backend') else choice()
    if requested=='metal':
        metrics=np.asarray(grid.dlon_km)
        if metrics.ndim!=2 or metrics.shape!=np.shape(field) or not np.isfinite(metrics).all() or np.any(metrics<=0) or not np.all(metrics==metrics[:,0,None]):return None
    return _attempt('hillshade',field,(float(vert),float(azimuth),float(altitude)),cpu,lambda:raw_hillshade(grid,field,vert,azimuth,altitude),requested)


def world_provenance(grid):
    if getattr(grid,'gpu_backend','cpu')!='metal':return None
    info=status()
    return {'requested':'metal','available':info['available'],'device':info['device'],
            'precision':'experimental float32 accelerated kernels with float64 CPU fallback',
            'scope':'Processor request captured at grid construction; each kernel can fall back. Not a bitwise CPU-equivalence claim.'}
