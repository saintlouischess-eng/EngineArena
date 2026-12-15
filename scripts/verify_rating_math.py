"""Independent SciPy check on the effective observations in a workspace.

Run in the optional requirements-statistics environment. Checks the production
fit, active component, sample-size correction, intervals and LOS given the same
paired and unpaired histograms. It does not independently adjudicate the games.
Only aggregate error statistics are printed.
"""
import argparse
from contextlib import closing
import json
import math
import os
from pathlib import Path
import sys

os.environ['OPENBLAS_NUM_THREADS']='1'
os.environ['OMP_NUM_THREADS']='1'
import numpy as np
from scipy import sparse, optimize
from scipy.sparse.csgraph import connected_components
from scipy.special import expit,ndtr,ndtri

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from arena import rating_center_report as rc


def independent(values):
    observations=values['observations']
    n=len(values['ordered']);anchor=values['index'][values['anchor']['entry']]
    # Directed identifiability, independent of the worker's graph traversal.
    a,b,w,s,q=[],[],[],[],[]
    for i,j,hist in observations:
        if i==j or sum(hist)==0:continue
        grades=np.linspace(0.,1.,len(hist))
        a.append(i);b.append(j);w.append(sum(hist));s.append(grades@hist);q.append((grades**2)@hist)
    a,b=np.asarray(a,dtype=np.int64),np.asarray(b,dtype=np.int64)
    w,s,q=np.array(w),np.array(s),np.array(q)
    left=np.r_[a[s>0],b[s<w]]
    right=np.r_[b[s>0],a[s<w]]
    adjacency=sparse.csr_matrix((np.ones(len(left)),(left,right)),shape=(n,n))
    _,components=connected_components(adjacency,directed=True,connection='strong')
    keep=components==components[anchor]
    idx=np.flatnonzero(keep)
    assert len(idx)>=2,'Need a measurable reference component'
    visible=keep[a]&keep[b]
    a,b,w,s,q=(x[visible] for x in (a,b,w,s,q))
    rows=np.tile(np.arange(len(a)),2)
    incidence=sparse.csr_matrix((np.r_[np.ones(len(a)),-np.ones(len(a))],
                                (rows,np.r_[a,b])),shape=(len(a),n))
    free=idx[idx!=anchor]
    x=incidence[:,free]
    def equations(beta):
        probability=expit(x@beta)
        return x.T@(w*probability-s)
    def laplacian(weights):
        return (x.T@x.multiply(weights[:,None])).toarray()
    def derivative(beta):
        probability=expit(x@beta)
        return laplacian(w*probability*(1-probability))
    # Hybrid nonlinear equation solver, independent of Newton line search.
    solved=optimize.root(equations,np.zeros(len(free)),jac=derivative,method='hybr',options={'xtol':1e-11})
    error=np.max(np.abs(equations(solved.x)))
    if error>1e-6:raise ArithmeticError('Independent nonlinear solver residual exceeded tolerance')
    p=expit(x@solved.x)
    bread=np.linalg.inv(derivative(solved.x))
    meat=laplacian(q-2*p*s+w*p**2)
    if sum(w)<=len(free):raise ValueError('Insufficient comparisons for an uncertainty check')
    cov=bread@meat@bread.T*sum(w)/(sum(w)-len(free))
    scale=400/math.log(10)
    return free,solved.x*scale,np.sqrt(np.maximum(0.,cov.diagonal()))*scale,error


def run(path,pool,category):
    with closing(rc.connection(path)) as db:
        db.execute('BEGIN')
        values=rc.data(db,{'pool':pool},category)
    free,delta,se,residual=independent(values)
    rc.fitted(values)
    err={'rating_elo':0.,'standard_error_elo':0.,'ci_endpoints_elo':0.,'los_percentage_points':0.}
    ref=values['anchor']['rating']
    if len(free)+1!=len(values['fit']['members']):raise AssertionError('Different finite component')
    checked=0
    for slot,d,sigma in zip(free,delta,se,strict=True):
        actual=rc.rating(values,values['ordered'][slot],95)
        if actual['rating'] is None:raise AssertionError('Missing finite estimate')
        err['rating_elo']=max(err['rating_elo'],abs(actual['rating']-ref-d))
        if sigma<=1e-9:continue
        if not actual['ci']:raise AssertionError('Missing estimable interval')
        checked+=1
        lower,upper=actual['ci']
        quantile=ndtri(.975)
        err['standard_error_elo']=max(err['standard_error_elo'],abs((upper-lower)/(2*quantile)-sigma))
        err['ci_endpoints_elo']=max(err['ci_endpoints_elo'],abs(lower-ref-d+quantile*sigma),abs(upper-ref-d-quantile*sigma))
        err['los_percentage_points']=max(err['los_percentage_points'],abs(actual['los']-100*ndtr(d/sigma)))
    result=dict(configurations=len(values['ordered']),finite_including_anchor=len(free)+1,compared_intervals=checked,
                paired_samples=values['pairs'],individual_samples=values['unpaired'],
                native_variance=values['fit'].get('_variance_diagonal') is not None,
                independent_max_gradient=residual,max_errors=err)
    print(json.dumps(result,indent=2,default=float))
    if max(err.values())>=1e-4:raise AssertionError('Numerical discrepancy exceeds acceptance threshold')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database',type=Path)
    parser.add_argument('--pool',default='main')
    parser.add_argument('--category',default='blitz')
    args=parser.parse_args()
    run(args.database.resolve(strict=True),args.pool,args.category)
