"""Numeric acceleration is optional. It must not alter the statistical model."""
import copy
import random
from unittest.mock import patch

import pytest

from arena import rating_native as native
from arena.ratings import estimate,fit_pool,prepare_intervals,solve


def observations(n):
    rng=random.Random(71023)
    return [(a,b,[rng.randrange(5) for _ in range(5 if (a+b)%3 else 3)])
            for a in range(n) for b in range(a+1,n)]


@pytest.mark.parametrize('anchor',[0,31,95])
def test_reference_matches_dense_and_partial_overlap(anchor):
    with patch('arena.rating_native.library',return_value=None):
        base=fit_pool(98,observations(96)+[(0,96,[0,0,1])],anchor)
        old=[estimate(base,slot,anchor,3500,99) for slot in range(98)]
    fit=fit_pool(98,observations(96)+[(0,96,[0,0,1])],anchor)
    assert fit['status']==base['status']=='ok'
    prepare_intervals(fit,retain_edges=False)
    if native.library() is not None:
        assert fit['_variance_diagonal'] is not None
        assert not fit['hessian'] and not fit['meat']
    for slot,x in enumerate(old):
        y=estimate(fit,slot,anchor,3500,99)
        assert (y['status'],y['samples'])==(x['status'],x['samples'])
        for k in ('delta','rating','ci95','ci','los'):
            if x[k] is None:
                assert y[k] is None
            else:
                assert y[k]==pytest.approx(x[k],rel=1e-10,abs=1e-7)


def test_uncertainty_arity_and_bad_edges_fall_back():
    sample=fit_pool(96,observations(96))
    raw=copy.deepcopy(sample)
    raw['meat'].pop()
    assert native.variances(raw) is None
    raw=copy.deepcopy(sample)
    raw['hessian'][0]=(10000000,4,.3)
    assert native.variances(raw) is None
    assert native.solve(96,[(1,998,.1)]*2000,[0]*96,0,1e-10) is None
    assert native.solve(96,[(1,2,.1)]*2000,[0]*94,0,1e-10) is None
    # Isolated components are rejected, never repaired with fictitious draws.
    assert native.solve(96,[(1,2,.1)]*2000,[1]*96,0,1e-10) is None


def test_controlled_load_can_disable_acceleration(monkeypatch):
    native.library.cache_clear()
    monkeypatch.setenv('ARENA_PYTHON_RATINGS','1')
    try:
        assert native.library() is None
        assert solve(2,[(0,1,.5)],[0,1],0)==[0,2]
    finally:
        native.library.cache_clear()


def test_cache_does_not_retain_prior_fit_versions():
    from arena.rating_center_report import _cache,trim_cache
    _cache.clear()
    try:
        v=dict(observations=range(80000),entries=range(480))
        for i in range(4):
            key=('path','workspace','pool',12,(('before',str(i)),),'blitz')
            _cache[key]=v
            trim_cache(key[:5])
        assert len(_cache)==1
        trim_cache(('path','workspace','pool',13,()))
        assert not _cache
    finally:
        _cache.clear()
