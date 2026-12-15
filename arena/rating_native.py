"""Optional single-thread numerical kernel. Missing or unsuitable -> Python."""
from __future__ import annotations

from array import array
import ctypes
from functools import lru_cache
import os
from pathlib import Path
import sys

_U=ctypes.c_uint32
_D=ctypes.c_double
_UP=ctypes.POINTER(_U)
_DP=ctypes.POINTER(_D)
MAX_EDGES=4000000


@lru_cache(maxsize=1)
def library():
    if sys.platform!='win32' or os.environ.get('ARENA_PYTHON_RATINGS')=='1':
        return None
    if ctypes.sizeof(_U)!=array('I').itemsize or ctypes.sizeof(_D)!=array('d').itemsize:
        return None
    # Resolve only an app-owned file. Never search the user's engine or data
    # folder, working directory, or PATH.
    folder=(Path(sys._MEIPASS) if getattr(sys,'frozen',False)
            else Path(__file__).resolve().parents[1]/'build'/'numeric')
    try:
        path=folder/'ArenaNumeric.dll'
        if not path.is_file() or path.is_symlink():
            return None
        lib=ctypes.CDLL(str(path.resolve(strict=True)))
        lib.ea_numeric_abi.argtypes=[]
        lib.ea_numeric_abi.restype=_U
        if lib.ea_numeric_abi()!=1:return None
        lib.ea_solve.argtypes=[_U,_U,_U,_UP,_DP,_DP,_D,_DP]
        lib.ea_solve.restype=ctypes.c_int
        lib.ea_sandwich.argtypes=[_U,_U,_U,_UP,_DP,_DP,_DP]
        lib.ea_sandwich.restype=ctypes.c_int
        return lib
    except (OSError,AttributeError):
        return None


def packed(edges):
    ends=array('I')
    weights=array('d')
    for a,b,w in edges:
        ends.append(a)
        ends.append(b)
        weights.append(w)
    return (_U*len(ends)).from_buffer(ends),(_D*len(weights)).from_buffer(weights)


def solve(n,edges,rhs,anchor,tolerance):
    if (n<32 or n>16384 or not 0<=anchor<n or len(rhs)!=n or
            not 1500<=len(edges)<=MAX_EDGES):return None
    lib=library()
    if lib is None:return None
    try:
        ends,weights=packed(edges)
        count=len(weights)
        if count!=len(edges) or len(ends)!=2*count:return None
        answer=(_D*n)()
        inputs=(_D*n)(*rhs)
        if lib.ea_solve(n,count,anchor,ends,weights,inputs,tolerance,answer):
            return list(answer)
    except (TypeError,ValueError,OverflowError,MemoryError,ctypes.ArgumentError):
        pass
    return None


def variances(fit):
    n=len(fit['members'])
    anchor=fit['anchor']
    hessian=fit['hessian'];meat=fit['meat']
    count=len(hessian)
    if not (32<=n<=1024 and 0<=anchor<n and 4*n<=count<=MAX_EDGES and len(meat)==count):
        return None
    lib=library()
    if lib is None:return None
    try:
        ends,weights=packed(hessian)
        if len(ends)!=2*count or len(weights)!=count:return None
        raw=array('d')
        for i,(a,b,w) in enumerate(meat):
            if a!=ends[i*2] or b!=ends[i*2+1]:return None
            raw.append(w)
        if len(raw)!=count:return None
        observed=(_D*count).from_buffer(raw)
        answer=(_D*n)()
        if lib.ea_sandwich(n,count,anchor,ends,weights,observed,answer):
            return list(answer)
    except (TypeError,ValueError,OverflowError,MemoryError,ctypes.ArgumentError):
        pass
    return None
