"""Analysis package — risk + performance + reports.

Organised into logical sub-domains for navigation.  Physical layout is
still flat (one ``.py`` per concern) to keep imports stable; this
``__init__.py`` provides categorised re-exports as the canonical map.

Sub-domains
-----------
Risk measurement (Ex-ante)
    var / evt / stress / concentration / correlation_analysis /
    risk_decomposition / what_if / monte_carlo

Risk measurement (Ex-post / performance attribution)
    risk_metrics / drawdown / factor_attribution / factor_returns /
    brinson / rolling_alpha / forward_return / pnl_breakdown

Risk monitoring + reports
    risk_monitor / risk_report

Strategy research
    cost_sensitivity / param_robustness

Public re-exports resolve on first access so offline tools can import
individual submodules without loading plotting or market dependencies.
"""
from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .var import (
        historical_var, parametric_var, conditional_var,
        portfolio_returns, var_summary,
    )
    from .garch import (
        ewma_volatility, fit_gjr_garch, forecast_volatility,
        forward_var, forward_var_summary,
    )
    from .var_coverage import coverage_backtest
    from .evt import fit_gpd, evt_var, evt_es, evt_summary
    from .stress import SCENARIOS, replay_scenario, replay_custom, run_scenarios
    from .concentration import (
        hhi, hhi_label, effective_n, top_n_weight,
        sector_exposure, sector_hhi, correlation_hhi,
        concentration_summary,
    )
    from .correlation_analysis import (
        correlation_matrix, max_pairwise_correlation,
        effective_bets, correlation_clusters, correlation_summary,
    )
    from .risk_decomposition import (
        parametric_portfolio_var, marginal_var, component_var,
        risk_contribution_pct, risk_parity_weights,
        inverse_volatility_weights, risk_decomposition_summary,
    )
    from .what_if import apply_rebalance, compare_portfolios
    from .monte_carlo import run as monte_carlo_run
    from .risk_metrics import (
        sortino_ratio, calmar_ratio, mar_ratio, omega_ratio,
        information_ratio, pain_index, pain_ratio, risk_adjusted_summary,
    )
    from .drawdown import (
        underwater_curve, drawdown_episodes,
        time_to_recover_stats, drawdown_summary,
    )
    from .drawdown_attribution import (
        attribute_drawdown, attribute_active_drawdown,
        trade_overlap_attribution, historical_drawdown_attribution,
    )
    from .factor_attribution import FactorAttribution
    from .factor_returns import FactorReturns
    from .brinson import (
        SECTOR_ETF, brinson_attribution,
        portfolio_sector_breakdown, compute_period_returns,
    )
    from .rolling_alpha import run as rolling_alpha_run
    from .forward_return import compute_forward_returns
    from .pnl_breakdown import (
        resolve_period, realized_pnl_summary,
        unrealized_pnl_summary, pnl_summary,
    )
    from .decision_attribution import (
        join_decision_pnl, hit_rate_by_group, decision_attribution_summary,
    )
    from .hypothetical_positions import compute_hypothetical_positions
    from .proximity import (
        proximity_warnings, proximity_summary, proximity_summary_by_symbol,
    )
    from .risk_monitor import RiskLevel, RiskState, compute_risk_state
    from .risk_report import RiskReport, Section
    from .cost_sensitivity import run as cost_sensitivity_run
    from .param_robustness import run as param_robustness_run

_EXPORTS = {
    "historical_var": "var",
    "parametric_var": "var",
    "conditional_var": "var",
    "portfolio_returns": "var",
    "var_summary": "var",
    "ewma_volatility": "garch",
    "fit_gjr_garch": "garch",
    "forecast_volatility": "garch",
    "forward_var": "garch",
    "forward_var_summary": "garch",
    "coverage_backtest": "var_coverage",
    "fit_gpd": "evt",
    "evt_var": "evt",
    "evt_es": "evt",
    "evt_summary": "evt",
    "SCENARIOS": "stress",
    "replay_scenario": "stress",
    "replay_custom": "stress",
    "run_scenarios": "stress",
    "hhi": "concentration",
    "hhi_label": "concentration",
    "effective_n": "concentration",
    "top_n_weight": "concentration",
    "sector_exposure": "concentration",
    "sector_hhi": "concentration",
    "correlation_hhi": "concentration",
    "concentration_summary": "concentration",
    "correlation_matrix": "correlation_analysis",
    "max_pairwise_correlation": "correlation_analysis",
    "effective_bets": "correlation_analysis",
    "correlation_clusters": "correlation_analysis",
    "correlation_summary": "correlation_analysis",
    "parametric_portfolio_var": "risk_decomposition",
    "marginal_var": "risk_decomposition",
    "component_var": "risk_decomposition",
    "risk_contribution_pct": "risk_decomposition",
    "risk_parity_weights": "risk_decomposition",
    "inverse_volatility_weights": "risk_decomposition",
    "risk_decomposition_summary": "risk_decomposition",
    "apply_rebalance": "what_if",
    "compare_portfolios": "what_if",
    "monte_carlo_run": "monte_carlo",
    "sortino_ratio": "risk_metrics",
    "calmar_ratio": "risk_metrics",
    "mar_ratio": "risk_metrics",
    "omega_ratio": "risk_metrics",
    "information_ratio": "risk_metrics",
    "pain_index": "risk_metrics",
    "pain_ratio": "risk_metrics",
    "risk_adjusted_summary": "risk_metrics",
    "underwater_curve": "drawdown",
    "drawdown_episodes": "drawdown",
    "time_to_recover_stats": "drawdown",
    "drawdown_summary": "drawdown",
    "attribute_drawdown": "drawdown_attribution",
    "attribute_active_drawdown": "drawdown_attribution",
    "trade_overlap_attribution": "drawdown_attribution",
    "historical_drawdown_attribution": "drawdown_attribution",
    "FactorAttribution": "factor_attribution",
    "FactorReturns": "factor_returns",
    "SECTOR_ETF": "brinson",
    "brinson_attribution": "brinson",
    "portfolio_sector_breakdown": "brinson",
    "compute_period_returns": "brinson",
    "rolling_alpha_run": "rolling_alpha",
    "compute_forward_returns": "forward_return",
    "resolve_period": "pnl_breakdown",
    "realized_pnl_summary": "pnl_breakdown",
    "unrealized_pnl_summary": "pnl_breakdown",
    "pnl_summary": "pnl_breakdown",
    "join_decision_pnl": "decision_attribution",
    "hit_rate_by_group": "decision_attribution",
    "decision_attribution_summary": "decision_attribution",
    "compute_hypothetical_positions": "hypothetical_positions",
    "proximity_warnings": "proximity",
    "proximity_summary": "proximity",
    "proximity_summary_by_symbol": "proximity",
    "RiskLevel": "risk_monitor",
    "RiskState": "risk_monitor",
    "compute_risk_state": "risk_monitor",
    "RiskReport": "risk_report",
    "Section": "risk_report",
    "cost_sensitivity_run": "cost_sensitivity",
    "param_robustness_run": "param_robustness",
}
_ALIASES = {
    "monte_carlo_run": "run",
    "rolling_alpha_run": "run",
    "cost_sensitivity_run": "run",
    "param_robustness_run": "run",
}
__all__ = list(_EXPORTS)


def __getattr__(name):
    if name in _EXPORTS:
        module = import_module(f".{_EXPORTS[name]}", __name__)
        value = getattr(module, _ALIASES.get(name, name))
    elif name in _EXPORTS.values():
        value = import_module(f".{name}", __name__)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()).union(__all__, _EXPORTS.values()))
