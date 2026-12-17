"""Regression for rejected final Newton steps on a sparse paired field."""
import csv
import math
from pathlib import Path
import random

import pytest

from arena.ratings import fit_pool


@pytest.mark.parametrize('extra', [False, True])
@pytest.mark.parametrize('seed', [0, 1, 2])
def test_tiny_rating_step_on_uneven_live_field(extra, seed):
    # Only the mutually reachable group affects these estimates. In the
    # original 1,225- and 1,231-pair snapshots that group had 104 players.
    with (Path(__file__).parent/'fixtures'/'rating_near_optimum.csv').open() as f:
        rows = [tuple(map(int, row)) for row in list(csv.reader(f))[1:]]
    assert len(rows) == 254
    if extra:
        rows = sorted(rows + [(28, 61, 3), (46, 94, 0)])
    order = list(range(104))
    if seed:
        rng = random.Random(seed)
        rng.shuffle(order)
        rng.shuffle(rows)
    data = [(order[a], order[b], [int(j == k) for j in range(5)]) for a, b, k in rows]
    anchor = order[53]
    fit = fit_pool(104, data, anchor)
    assert fit['status'] == 'ok'
    assert len(fit['members']) == 104
    assert fit['iterations'] < 15
    theta = [fit['theta'][fit['index'][i]] for i in order]
    assert theta[53] == 0
    # Verify all free score equations independently of the status flag.
    residuals = [[] for _ in order]
    for a, b, k in rows:
        error = k / 4 - 1 / (1 + math.exp(theta[b] - theta[a]))
        residuals[a].append(error)
        residuals[b].append(-error)
    for i, values in enumerate(residuals):
        if i != 53:
            assert abs(math.fsum(values)) / len(values) < 1e-10
