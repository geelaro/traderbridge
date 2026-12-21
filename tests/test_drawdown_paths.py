"""Compare every path against the original CLI and API arithmetic."""
import numpy as np
import pytest

from analysis import drawdown_paths


def reference(trades, n, seed, cli):
    rng = np.random.default_rng(seed)
    losses, endings = [], []
    for _ in range(n):
        shuffled = rng.permutation(trades)
        if cli:
            equity = peak = 100.
            loss = 0.
            for pnl in shuffled:
                equity *= 1 + pnl / 100
                if equity > peak:
                    peak = equity
                dd = (peak - equity) / peak * 100
                if dd > loss:
                    loss = dd
            losses.append(loss)
            endings.append(equity)
        else:
            path = np.r_[100., 100. * np.cumprod(1 + shuffled / 100)]
            peak = np.maximum.accumulate(path)
            losses.append(np.max((peak - path) / peak * 100))
            endings.append(path[-1])
    return np.array(losses), np.array(endings)


@pytest.mark.parametrize("cli", [True, False])
@pytest.mark.parametrize("trades", [[2.], [0, 5, 15], [-25, -15], [-100, 8, -3, 0],
                                    np.random.default_rng(7).normal(0, 3, 101)])
def test_seeded_paths_preserve_rounding_and_order(monkeypatch, cli, trades):
    trades = np.array(trades, dtype=float)
    original = trades.copy()
    expected = reference(trades, 37, 17, cli)
    for limit in (1, 7 * (len(trades) + 1), 65536):
        monkeypatch.setattr(drawdown_paths, "_BATCH_CELLS", limit)
        result = drawdown_paths.shuffled_drawdowns(trades, 37, 17, compound_from_capital=cli)
        np.testing.assert_array_equal(result, expected)
    np.testing.assert_array_equal(trades, original)
