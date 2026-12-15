/*
 * Engine Arena optional numerical accelerator, ABI 1.
 *
 * Pure arithmetic: no files, threads, callbacks, state or external libraries.
 * Match the anchored graph, convergence criteria and observed score sandwich
 * estimator in arena/ratings.py. Never substitute a regularizer for an
 * unidentifiable result. A zero return requests the reference implementation.
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#if defined(_WIN32)
# define API __declspec(dllexport)
#else
# define API __attribute__((visibility("default")))
#endif

API uint32_t ea_numeric_abi(void) { return 1; }

static int valid(uint32_t n, uint32_t m, uint32_t anchor,
                 const uint32_t *ends, const double *weights) {
    if (!n || n > 16384 || !m || m > 4000000 || anchor >= n || !ends || !weights)
        return 0;
    for (uint32_t i=0; i<m; ++i) {
        if (ends[i*2] >= n || ends[i*2+1] >= n || ends[i*2] == ends[i*2+1] ||
            !isfinite(weights[i]) || weights[i] < 0.) return 0;
    }
    return 1;
}

static double dot(uint32_t n, const double *x, const double *y) {
    double total = 0.;
    for (uint32_t i=0; i<n; ++i) total += x[i]*y[i];
    return total;
}

API int ea_solve(uint32_t n, uint32_t m, uint32_t anchor, const uint32_t *ends,
                 const double *weights, const double *rhs, double tolerance, double *x) {
    if (!valid(n,m,anchor,ends,weights) || !rhs || !x ||
        !isfinite(tolerance) || tolerance <= 0.) return 0;
    double *block = calloc((size_t)n*5,sizeof(double));
    if (!block) return 0;
    double *diagonal=block, *r=diagonal+n, *z=r+n, *p=z+n, *ap=p+n;
    int ok=0;
    memset(x,0,n*sizeof(double));
    for (uint32_t i=0; i<m; ++i) {
        diagonal[ends[2*i]]+=weights[i];
        diagonal[ends[2*i+1]]+=weights[i];
    }
    diagonal[anchor]=1.;
    for (uint32_t i=0; i<n; ++i) {
        if (diagonal[i]<=0. || !isfinite(diagonal[i]) || !isfinite(rhs[i])) goto done;
        r[i]=(i==anchor)?0.:rhs[i];
        p[i]=z[i]=r[i]/diagonal[i];
    }
    double rz=dot(n,r,z), starting=dot(n,r,r);
    if (!isfinite(starting) || !isfinite(rz)) goto done;
    double stop=tolerance*tolerance*fmax(starting,1e-30);
    if (starting <= stop) {ok=1;goto done;}
    for (uint32_t step=0;step<4*n+20;++step) {
        memset(ap,0,n*sizeof(double));
        for (uint32_t i=0; i<m; ++i) {
            uint32_t a=ends[2*i], b=ends[2*i+1];
            double delta=weights[i]*(p[a]-p[b]);
            ap[a]+=delta;ap[b]-=delta;
        }
        ap[anchor]=p[anchor];
        double denom=dot(n,p,ap);
        if (denom<=0. || !isfinite(denom) || rz<=0.) goto done;
        double alpha=rz/denom;
        for (uint32_t i=0; i<n; ++i) {
            x[i]+=alpha*p[i]; r[i]-=alpha*ap[i];
        }
        if (dot(n,r,r)<=stop) {
            for (uint32_t i=0; i<n; ++i) if (!isfinite(x[i])) goto done;
            ok=1;goto done;
        }
        for (uint32_t i=0; i<n; ++i) z[i]=r[i]/diagonal[i];
        double next=dot(n,r,z), beta=next/rz;
        if (!isfinite(beta)) goto done;
        for (uint32_t i=0; i<n; ++i) p[i]=z[i]+beta*p[i];
        rz=next;
    }
done:
    free(block);
    return ok;
}

/*
 * Compute diag(H^-1 B H^-1), in the subspace of a fixed reference. H and B
 * have the same incidence graph. Factor once, solve each basis vector, then
 * accumulate the uncorrected variance from the original edge weights.
 * The sample-size correction and normal quantile are applied by Python.
 */
API int ea_sandwich(uint32_t n, uint32_t m, uint32_t anchor, const uint32_t *ends,
                    const double *weights, const double *meat, double *variances) {
    if (n>1024 || !variances || !meat || !valid(n,m,anchor,ends,weights)) return 0;
    int ok=0;
    /* Up to 8 MiB. Heap allocation keeps small worker thread stacks safe. */
    double *lower=calloc((size_t)n*n+2*n,sizeof(double));
    if (!lower) return 0;
    double *col=lower+n*n, *err=col+n;
    for (uint32_t i=0;i<m;++i) {
        uint32_t a=ends[2*i], b=ends[2*i+1];
        double w=weights[i];
        if (meat[i]<0. || !isfinite(meat[i])) goto done;
        if (a!=anchor) lower[a*n+a]+=w;
        if (b!=anchor) lower[b*n+b]+=w;
        if (a!=anchor && b!=anchor) lower[a>b?a*n+b:b*n+a]-=w;
    }
    lower[anchor*n+anchor]=1.;
    for (uint32_t i=0;i<n;++i) {
        double *row=lower+n*i;
        for (uint32_t j=0;j<i;++j) {
            double *prior=lower+n*j;
            row[j]=(row[j]-dot(j,row,prior))/prior[j];
        }
        double pivot=row[i]-dot(i,row,row);
        if (!isfinite(pivot) || pivot<=0.) goto done;
        row[i]=sqrt(pivot);
    }
    for (uint32_t k=0;k<n;++k) {
        if (k==anchor) {variances[k]=0.;continue;}
        memset(err,0,n*sizeof(double));
        err[k]=-1.;
        for (uint32_t i=0;i<n;++i) {
            double *row=lower+n*i;
            col[i]=((i==k?1.:0.)-dot(i,row,col))/row[i];
        }
        for (uint32_t end=n;end>0;--end) {
            uint32_t i=end-1;
            double *row=lower+n*i;
            col[i]/=row[i];
            for (uint32_t j=0;j<i;++j) col[j]-=row[j]*col[i];
        }
        col[anchor]=0.;
        double variance=0.;
        for (uint32_t i=0;i<m;++i) {
            uint32_t a=ends[2*i],b=ends[2*i+1];
            double diff=col[a]-col[b], z=weights[i]*diff;
            err[a]+=z;err[b]-=z;
            variance+=meat[i]*(diff*diff);
        }
        err[anchor]=0.;
        double residual=dot(n,err,err);
        if (!isfinite(residual) || residual>1e-20 || !isfinite(variance)) goto done;
        variances[k]=variance;
    }
    ok=1;
done:
    free(lower);
    return ok;
}
