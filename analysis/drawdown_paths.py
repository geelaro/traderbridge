"""Bounded-memory trade permutation paths for offline and web research."""

import numpy as np

# Two float64 work arrays, about 1 MiB total (or one very long path).
_BATCH_CELLS = 65536


def shuffled_drawdowns(pnl_pct, simulations, seed, *, compound_from_capital):
    """Return drawdowns and final equities in seeded permutation order.

    Preserve the original floating-point multiplication order of each caller:
    the CLI compounds from 100, the API scales unit returns after compounding.
    """
    factors = 1 + np.asarray(pnl_pct, dtype=np.float64) / 100
    width = len(factors) + 1
    size = max(1, min(simulations, _BATCH_CELLS // width))
    equity = np.empty((size, width))
    peak = np.empty_like(equity)
    drawdowns = np.empty(simulations)
    endings = np.empty(simulations)
    rng = np.random.default_rng(seed)
    for start in range(0, simulations, size):
        stop = min(start + size, simulations)
        paths = equity[:stop - start]
        highs = peak[:stop - start]
        paths[:, 0] = 100 if compound_from_capital else 1
        # Independent row permutations consume the same random sequence as
        # repeated rng.permutation calls, including across a partial last batch.
        rng.permuted(np.broadcast_to(factors, paths[:, 1:].shape), axis=1, out=paths[:, 1:])
        np.cumprod(paths, axis=1, out=paths)
        if not compound_from_capital:
            paths *= 100
        endings[start:stop] = paths[:, -1]
        np.maximum.accumulate(paths, axis=1, out=highs)
        np.subtract(highs, paths, out=paths)
        paths /= highs
        if compound_from_capital:
            # Like the scalar CLI, ignore non-comparable losses.
            np.fmax.reduce(paths, axis=1, out=drawdowns[start:stop])
        else:
            np.max(paths, axis=1, out=drawdowns[start:stop])
    drawdowns *= 100
    return drawdowns, endings
