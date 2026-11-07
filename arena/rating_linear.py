"""Bounded reuse of the fixed uncertainty matrix; no change to the rating model."""
import math


def factor(n, edges, anchor):
    """Lower Cholesky factor of the anchored Laplacian, at most 512 rows."""
    lower = [[0.] * (i + 1) for i in range(n)]
    for a, b, weight in edges:
        if a != anchor:
            lower[a][a] += weight
        if b != anchor:
            lower[b][b] += weight
        if a != anchor and b != anchor:
            lower[max(a, b)][min(a, b)] -= weight
    lower[anchor][anchor] = 1.
    for i, row in enumerate(lower):
        for j in range(i):
            other = lower[j]
            row[j] = (row[j] - sum(row[k] * other[k] for k in range(j))) / other[j]
        pivot = row[i] - sum(x * x for x in row[:i])
        if not math.isfinite(pivot) or pivot <= 0:
            raise ArithmeticError('Uncertainty factor is not positive definite')
        row[i] = math.sqrt(pivot)
    return lower


def column(fit, index, fallback):
    n = len(fit['members'])
    anchor, edges = fit['anchor'], fit['hessian']
    rhs = [0.] * n
    rhs[index] = 1.
    # Small/sparse or very large pools keep the original sparse solver.
    # Cap storage to 131,328 numbers per cached fit (about 4 MiB).
    if 128 <= n <= 512 and len(edges) >= 4 * n:
        if '_uncertainty_factor' not in fit:
            try:
                fit['_uncertainty_factor'] = factor(n, edges, anchor)
            except (ArithmeticError, ValueError):
                fit['_uncertainty_factor'] = None
        lower = fit['_uncertainty_factor']
        if lower is not None:
            result = []
            for i, row in enumerate(lower):
                result.append((rhs[i] - sum(row[k] * result[k] for k in range(i))) / row[i])
            for i in range(n - 1, -1, -1):
                result[i] /= lower[i][i]
                for k in range(i):
                    result[k] -= lower[i][k] * result[i]
            result[anchor] = 0.
            # Require the same residual tolerance as the original CG solver.
            residual = [-v for v in rhs]
            for a, b, weight in edges:
                z = weight * (result[a] - result[b])
                residual[a] += z
                residual[b] -= z
            residual[anchor] = 0.
            if all(math.isfinite(v) for v in result) and sum(v * v for v in residual) <= 1e-20:
                return result
            fit['_uncertainty_factor'] = None
    return fallback(n, edges, rhs, anchor)
