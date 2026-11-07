"""Bounded uncertainty acceleration must agree with the original sparse solver."""
import copy
from unittest.mock import patch
import pytest
from arena.rating_linear import column, factor
from arena.ratings import solve, fit_pool, estimate


def edges(n):
    return [(a, (a + step) % n, 1. + (a % 7) * .1)
            for a in range(n) for step in range(1, 13)]


@pytest.mark.parametrize('anchor', [0, 63, 127])
def test_cached_columns_match_sparse_solve_for_multiple_references(anchor):
    n=128;weights=edges(n);fit={'members':list(range(n)),'anchor':anchor,'hessian':weights}
    with patch('arena.rating_linear.factor', wraps=factor) as make:
        for index in (i for i in (1, 63, 126) if i != anchor):
            rhs=[0.]*n;rhs[index]=1.
            assert column(fit,index,solve)==pytest.approx(solve(n,weights,rhs,anchor),rel=1e-9,abs=1e-10)
        assert make.call_count==1


def test_point_ratings_ci_and_los_agree_without_changing_fit_evidence():
    observations=[(a,b,[1,2,3,2,1+(a%2)]) for a,b,_ in edges(128)]
    fit=fit_pool(128,observations,63);assert fit['status']=='ok'
    original=copy.deepcopy(fit);sparse=copy.deepcopy(fit);sparse['_uncertainty_factor']=None
    for confidence in (90,95,99):
        for index in (0,10,63,127):
            fast=estimate(fit,index,63,3000,confidence)
            slow=estimate(sparse,index,63,3000,confidence)
            for field in ('rating','delta','ci','ci95','los'):
                if slow[field] is None:assert fast[field] is None
                else:assert fast[field]==pytest.approx(slow[field],rel=1e-9,abs=1e-7)
            assert fast['status']==slow['status'] and fast['samples']==slow['samples']
    assert {k:v for k,v in fit.items() if not k.startswith('_')}==original


@pytest.mark.parametrize('n,dense', [(20,True),(128,False),(513,True),(10000,False)])
def test_small_sparse_and_large_pools_never_allocate_factor(n,dense):
    fit={'members':list(range(n)),'anchor':0,'hessian':edges(n) if dense else [(i,i+1,1.) for i in range(n-1)]}
    with patch('arena.rating_linear.factor',side_effect=AssertionError('Must remain sparse')):
        def fallback(size,weights,rhs,anchor):
            assert size==n and weights is fit['hessian'] and rhs[1]==1 and anchor==0
            return 'sparse'
        assert column(fit,1,fallback)=='sparse'


@pytest.mark.parametrize('bad_factor', ['exception','bad_residual'])
def test_unreliable_factor_falls_back_without_reporting_false_precision(bad_factor):
    n=128;fit={'members':list(range(n)),'anchor':0,'hessian':edges(n)}
    kwargs={'side_effect':ArithmeticError('Unstable factor')} if bad_factor=='exception' else {'return_value':[[0.]*i+[1.] for i in range(n)]}
    with patch('arena.rating_linear.factor',**kwargs) as make,patch('arena.ratings.solve',wraps=solve) as fallback:
        for index in (1,2):
            rhs=[0.]*n;rhs[index]=1.
            assert column(fit,index,fallback)==solve(n,fit['hessian'],rhs,0)
        assert make.call_count==1 and fallback.call_count==2
        assert fit['_uncertainty_factor'] is None
