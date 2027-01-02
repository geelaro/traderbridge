use pyo3::prelude::*;
mod replay;
use replay::{close_replay, scan_daily};

#[pymodule]
fn pios_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("API_VERSION", 1)?;
    module.add_function(wrap_pyfunction!(close_replay, module)?)?;
    module.add_function(wrap_pyfunction!(scan_daily, module)?)?;
    module.add_function(wrap_pyfunction!(pit_select, module)?)?;
    module.add_function(wrap_pyfunction!(vix_market, module)?)?;
    module.add_function(wrap_pyfunction!(vix_simulation, module)?)?;
    module.add_function(wrap_pyfunction!(candidate_risk, module)?)?;
    module.add_function(wrap_pyfunction!(risk_contribution, module)?)?;
    module.add_function(wrap_pyfunction!(broker_portfolio, module)?)?;
    module.add_function(wrap_pyfunction!(account_assets, module)?)?;
    module.add_function(wrap_pyfunction!(currency_assets, module)?)?;
    module.add_function(wrap_pyfunction!(holding_summary, module)?)?;
    module.add_function(wrap_pyfunction!(current_holdings, module)?)?;
    module.add_function(wrap_pyfunction!(holding_cycles, module)?)?;
    module.add_function(wrap_pyfunction!(intraday_report, module)?)?;
    module.add_function(wrap_pyfunction!(holding_totals, module)?)?;
    module.add_function(wrap_pyfunction!(holding_breakdown, module)?)?;
    module.add_function(wrap_pyfunction!(reconcile_fills, module)?)?;
    module.add_function(wrap_pyfunction!(position_after_fill, module)?)?;
    module.add_function(wrap_pyfunction!(compare_positions, module)?)?;
    module.add_function(wrap_pyfunction!(compare_fills, module)?)?;
    module.add_function(wrap_pyfunction!(evidence_notices, module)?)?;
    module.add_function(wrap_pyfunction!(sim_notice_runs, module)?)?;
    module.add_function(wrap_pyfunction!(scenario_calibration, module)?)?;
    module.add_function(wrap_pyfunction!(sum_amounts, module)?)?;
    module.add_function(wrap_pyfunction!(return_attribution, module)?)?;
    module.add_function(wrap_pyfunction!(portfolio_returns, module)?)?;
    module.add_function(wrap_pyfunction!(r18_buffer, module)?)?;
    module.add_function(wrap_pyfunction!(r18_replay, module)?)?;
    module.add_function(wrap_pyfunction!(r18_metrics, module)?)?;
    module.add_function(wrap_pyfunction!(r18_bootstrap, module)?)?;
    module.add_function(wrap_pyfunction!(continuous_review, module)?)?;
    module.add_function(wrap_pyfunction!(allocate_long, module)?)?;
    module.add_function(wrap_pyfunction!(execution_delta, module)?)?;
    module.add_function(wrap_pyfunction!(look_through, module)?)?;
    module.add_function(wrap_pyfunction!(earnings_gap, module)?)?;
    module.add_function(wrap_pyfunction!(pe_rank, module)?)?;
    module.add_function(wrap_pyfunction!(event_returns, module)?)?;
    module.add_function(wrap_pyfunction!(reward_risk, module)?)?;
    module.add_function(wrap_pyfunction!(stress_balance, module)?)?;
    module.add_function(wrap_pyfunction!(original_value, module)?)?;
    module.add_function(wrap_pyfunction!(usd_value, module)?)?;
    module.add_function(wrap_pyfunction!(size_long, module)?)?;
    module.add_function(wrap_pyfunction!(check_long_band, module)?)?;
    module.add_function(wrap_pyfunction!(replay_long_order, module)?)?;
    module.add("__version__", env!("CARGO_PKG_VERSION"))?;
    Ok(())
}

use pios_risk::LongPlan;
use pyo3::{exceptions::PyValueError, types::PyDict};

#[pyfunction]
#[pyo3(signature = (*, capital, risk_pct, amount, loss, entry, exit_price, cost, lot))]
#[allow(clippy::too_many_arguments)]
fn size_long(
    py: Python<'_>,
    capital: &str,
    risk_pct: &str,
    amount: &str,
    loss: &str,
    entry: &str,
    exit_price: &str,
    cost: &str,
    lot: u32,
) -> PyResult<Py<PyDict>> {
    allocate_long(
        py,
        capital,
        risk_pct,
        amount,
        loss,
        entry,
        exit_price,
        cost,
        lot,
        None,
        vec![],
    )
}

type Prior = (String, String, String, u64, u64, String);
#[pyfunction]
#[pyo3(signature = (*, capital, risk_pct, amount, loss, entry, exit_price, cost, lot, requested, prior))]
#[allow(clippy::too_many_arguments)]
fn allocate_long(
    py: Python<'_>,
    capital: &str,
    risk_pct: &str,
    amount: &str,
    loss: &str,
    entry: &str,
    exit_price: &str,
    cost: &str,
    lot: u32,
    requested: Option<u64>,
    prior: Vec<Prior>,
) -> PyResult<Py<PyDict>> {
    let existing = parse_prior(prior)?;
    let plan = LongPlan {
        capital: capital.parse().map_err(PyValueError::new_err)?,
        risk_pct: risk_pct.parse().map_err(PyValueError::new_err)?,
        amount: amount.parse().map_err(PyValueError::new_err)?,
        loss: loss.parse().map_err(PyValueError::new_err)?,
        entry: entry.parse().map_err(PyValueError::new_err)?,
        exit_price: exit_price.parse().map_err(PyValueError::new_err)?,
        cost: cost.parse().map_err(PyValueError::new_err)?,
        lot,
    };
    let size = plan
        .allocate(requested, &existing)
        .map_err(PyValueError::new_err)?;
    let out = PyDict::new(py);
    out.set_item("quantity", size.quantity)?;
    out.set_item("risk_budget", size.risk_budget.to_string())?;
    out.set_item("cash_required", size.cash_required.to_string())?;
    out.set_item("planned_loss", size.planned_loss.to_string())?;
    Ok(out.unbind())
}

#[pyfunction]
#[pyo3(signature = (*, exit_price, support, lower, entry, resistance, quote))]
fn check_long_band(
    exit_price: &str,
    support: &str,
    lower: &str,
    entry: &str,
    resistance: &str,
    quote: &str,
) -> PyResult<bool> {
    pios_risk::check_long_band(
        exit_price.parse().map_err(PyValueError::new_err)?,
        support.parse().map_err(PyValueError::new_err)?,
        lower.parse().map_err(PyValueError::new_err)?,
        entry.parse().map_err(PyValueError::new_err)?,
        resistance.parse().map_err(PyValueError::new_err)?,
        quote.parse().map_err(PyValueError::new_err)?,
    )
    .map_err(PyValueError::new_err)
}

/// Each receipt is (external id, kind, quantity, price, fee). Cancellation has three None values.
type Receipt = (String, String, Option<u64>, Option<String>, Option<String>);

#[pyfunction]
#[pyo3(signature = (*, quantity, lower, entry, cost, receipts))]
fn replay_long_order(
    py: Python<'_>,
    quantity: u64,
    lower: &str,
    entry: &str,
    cost: &str,
    receipts: Vec<Receipt>,
) -> PyResult<Py<PyDict>> {
    use pios_execution::{Event, Order, Status};
    let order = Order {
        quantity,
        lower: lower.parse().map_err(PyValueError::new_err)?,
        entry: entry.parse().map_err(PyValueError::new_err)?,
        cost: cost.parse().map_err(PyValueError::new_err)?,
    };
    let mut events = Vec::with_capacity(receipts.len());
    for (id, kind, qty, price, fee) in receipts {
        let event = match (kind.as_str(), qty, price, fee) {
            ("cancel", None, None, None) => Event::Cancel,
            ("fill", Some(quantity), Some(price), Some(fee)) => Event::Fill {
                quantity,
                price: price.parse().map_err(PyValueError::new_err)?,
                fee: fee.parse().map_err(PyValueError::new_err)?,
            },
            _ => {
                return Err(PyValueError::new_err(
                    "回执类型或字段不匹配，成交须提供数量、成交价和费用",
                ))
            }
        };
        events.push((id, event));
    }
    let report = order.replay(&events).map_err(PyValueError::new_err)?;
    let out = PyDict::new(py);
    out.set_item(
        "status",
        match report.status {
            Status::Open => "open",
            Status::Partial => "partial",
            Status::Filled => "filled",
            Status::Cancelled => "cancelled",
        },
    )?;
    out.set_item("filled", report.filled)?;
    out.set_item("remaining", report.remaining)?;
    out.set_item("cancelled", report.cancelled)?;
    out.set_item("unique_events", report.unique_events)?;
    out.set_item("outside_band", report.outside_band)?;
    out.set_item("over_budget", report.over_budget)?;
    for (name, amount) in [
        ("gross", report.gross),
        ("fees", report.fees),
        ("spent", report.spent),
        ("reserved", report.reserved),
        ("released", report.released),
    ] {
        out.set_item(name, amount.to_string())?;
    }
    Ok(out.unbind())
}

use pios_risk::exposure::{calculate, percent, Tags, DIMENSIONS};
use std::collections::BTreeMap;
type Disclosures = BTreeMap<String, Vec<(String, Option<String>)>>;

#[pyfunction]
#[pyo3(signature = (*, net, positions, funds, tags, drop_pct=None))]
fn look_through(
    py: Python<'_>,
    net: Option<&str>,
    positions: Vec<(String, String)>,
    funds: Disclosures,
    tags: Tags,
    drop_pct: Option<&str>,
) -> PyResult<Py<PyDict>> {
    use pios_types::Money as Amount;
    let shock = drop_pct
        .map(str::parse::<pios_types::RiskPercent>)
        .transpose()
        .map_err(PyValueError::new_err)?;
    let money = |n| {
        Amount::from_units(n)
            .map(|m| m.to_string())
            .map_err(PyValueError::new_err)
    };
    let base = net
        .map(str::parse::<Amount>)
        .transpose()
        .map_err(PyValueError::new_err)?
        .map_or(0, Amount::units);
    let mut values = Vec::new();
    for (symbol, value) in positions {
        values.push((symbol, value.parse().map_err(PyValueError::new_err)?));
    }
    let mut weights = BTreeMap::new();
    for (fund, components) in funds {
        let mut rows = Vec::new();
        for (symbol, pct) in components {
            rows.push((
                symbol,
                pct.map(|s| s.parse())
                    .transpose()
                    .map_err(PyValueError::new_err)?,
            ));
        }
        weights.insert(fund, rows);
    }
    let result = py
        .detach(move || calculate(values, weights, tags))
        .map_err(PyValueError::new_err)?;
    let out = PyDict::new(py);
    let unknown = result.residuals.values().sum::<u128>();
    out.set_item("securities", money(result.securities)?)?;
    out.set_item("fund_value", money(result.funds)?)?;
    out.set_item("unknown", money(unknown)?)?;
    out.set_item(
        "coverage_pct",
        percent(result.funds - unknown, result.funds),
    )?;
    let residuals = PyDict::new(py);
    for (fund, amount) in result.residuals {
        residuals.set_item(fund, money(amount)?)?;
    }
    out.set_item("residuals", residuals)?;
    let groups = PyDict::new(py);
    for (dimension, group) in DIMENSIONS.into_iter().zip(result.groups) {
        let mut rows = Vec::new();
        for (label, split) in group {
            let row = PyDict::new(py);
            if let (Some(drop), Some(_)) = (shock, &label) {
                let amount = Amount::from_units(split.total()).map_err(PyValueError::new_err)?;
                let loss = drop.budget(amount);
                row.set_item("loss", loss.to_string())?;
                row.set_item("loss_pct", percent(loss.units(), base))?;
            }
            row.set_item("label", label)?;
            row.set_item("direct", money(split.direct)?)?;
            row.set_item("indirect", money(split.indirect)?)?;
            row.set_item("total", money(split.total())?)?;
            row.set_item("pct", percent(split.total(), base))?;
            rows.push(row);
        }
        groups.set_item(dimension, rows)?;
    }
    out.set_item("groups", groups)?;
    Ok(out.unbind())
}

#[pyfunction]
fn usd_value(currency: &str, amount: &str, rate: &str) -> PyResult<String> {
    pios_types::usd_value(currency, amount, rate).map_err(PyValueError::new_err)
}

#[pyfunction]
fn original_value(quantity: &str, price: &str) -> PyResult<String> {
    pios_types::original_value(quantity, price).map_err(PyValueError::new_err)
}

#[pyfunction]
#[pyo3(signature=(*, net, cash, adjustable, target, manual, shocks))]
fn stress_balance(
    py: Python<'_>,
    net: &str,
    cash: &str,
    adjustable: Vec<String>,
    target: &str,
    manual: Option<&str>,
    shocks: [(String, String, bool); 5],
) -> PyResult<Vec<Py<PyDict>>> {
    use pios_risk::stress::{Plan, Shock};
    let parse = || -> Result<_, &'static str> {
        let mut inputs = Vec::new();
        for (base, drop, affected) in shocks {
            inputs.push(Shock {
                base: base.parse()?,
                drop: drop.parse()?,
                affected,
            });
        }
        Plan {
            net: net.parse()?,
            cash: cash.parse()?,
            adjustable: pios_risk::stress::eligible(adjustable)?,
            target: if target == "0" {
                None
            } else {
                Some(target.parse()?)
            },
            manual: manual.map(str::parse).transpose()?,
            shocks: inputs.try_into().map_err(|_| "需要五项冲击")?,
        }
        .compare()
    };
    let mut output = Vec::new();
    for c in parse().map_err(PyValueError::new_err)? {
        let row = PyDict::new(py);
        row.set_item("holding", c.holding.to_string())?;
        row.set_item("cash", c.cash.to_string())?;
        row.set_item("weight_pct", c.weight_pct)?;
        row.set_item("gap", c.gap.to_string())?;
        row.set_item("direction", c.direction)?;
        let losses = PyDict::new(py);
        for (key, (base, loss, pct)) in ["stock", "market", "rates", "tech", "liquidity"]
            .into_iter()
            .zip(c.losses)
        {
            let item = PyDict::new(py);
            item.set_item("base", base.to_string())?;
            item.set_item("loss", loss.to_string())?;
            item.set_item("pct", pct)?;
            losses.set_item(key, item)?;
        }
        row.set_item("losses", losses)?;
        output.push(row.unbind());
    }
    Ok(output)
}

#[pyfunction]
fn reward_risk(prices: [String; 3]) -> PyResult<String> {
    let [a, b, c] = prices.map(|v| v.parse().map_err(PyValueError::new_err));
    pios_risk::research::reward_risk([a?, b?, c?]).map_err(PyValueError::new_err)
}

#[pyfunction]
fn earnings_gap(actual: &str, expected: &str) -> PyResult<String> {
    pios_risk::research::gap(actual, expected).map_err(PyValueError::new_err)
}

#[pyfunction]
fn pe_rank(current: &str, prior: Vec<String>) -> PyResult<String> {
    let history = prior
        .iter()
        .map(|v| v.parse())
        .collect::<Result<Vec<_>, _>>()
        .map_err(PyValueError::new_err)?;
    pios_risk::research::rank(current.parse().map_err(PyValueError::new_err)?, history)
        .map_err(PyValueError::new_err)
}

#[pyfunction]
fn event_returns(prices: [String; 4]) -> PyResult<Vec<String>> {
    let [a, b, c, d] = prices.map(|v| v.parse().map_err(PyValueError::new_err));
    pios_risk::research::returns([a?, b?, c?, d?])
        .map(|v| v.to_vec())
        .map_err(PyValueError::new_err)
}

#[pyfunction]
fn execution_delta(
    py: Python<'_>,
    entry: &str,
    cost: &str,
    filled: u64,
    gross: &str,
    fees: &str,
    sales: Vec<(u64, String, String)>,
) -> PyResult<Py<PyDict>> {
    let mut rows = vec![];
    for (q, p, f) in sales {
        rows.push((
            q,
            p.parse().map_err(PyValueError::new_err)?,
            f.parse().map_err(PyValueError::new_err)?,
        ));
    }
    let r = pios_execution::delta::compare(
        entry.parse().map_err(PyValueError::new_err)?,
        cost.parse().map_err(PyValueError::new_err)?,
        filled,
        gross.parse().map_err(PyValueError::new_err)?,
        fees.parse().map_err(PyValueError::new_err)?,
        rows,
    )
    .map_err(PyValueError::new_err)?;
    let out = PyDict::new(py);
    out.set_item("held", r.held)?;
    out.set_item("proceeds", r.proceeds.to_string())?;
    out.set_item("sell_fees", r.sell_fees.to_string())?;
    out.set_item("price_delta", r.price_delta)?;
    out.set_item("fee_delta", r.fee_delta)?;
    Ok(out.unbind())
}

type Observation = (u32, Option<String>, String, Option<String>);

#[pyfunction]
fn portfolio_returns(py: Python<'_>, rows: Vec<Observation>) -> PyResult<Py<PyDict>> {
    use pios_risk::performance::{evaluate, units, Point};
    let points = rows
        .into_iter()
        .map(|(day, nav, flow, price)| {
            Ok(Point {
                day,
                nav: nav.as_deref().map(units).transpose()?,
                flow: units(&flow)?,
                benchmark: price.map(|v| v.parse()).transpose()?,
            })
        })
        .collect::<Result<Vec<_>, &'static str>>()
        .map_err(PyValueError::new_err)?;
    let s = evaluate(&points).map_err(PyValueError::new_err)?;
    let result = PyDict::new(py);
    result.set_item("net_flow", s.net_flow)?;
    result.set_item("profit", s.profit)?;
    result.set_item("twr", s.twr)?;
    result.set_item("annual_mwr", s.annual_mwr)?;
    result.set_item("benchmark", s.benchmark)?;
    result.set_item("excess", s.excess)?;
    result.set_item("drawdown", s.drawdown)?;
    result.set_item("volatility", s.volatility)?;
    result.set_item("sharpe", s.sharpe)?;
    result.set_item("curve", s.curve)?;
    Ok(result.unbind())
}

#[pyfunction]
fn holding_breakdown(
    rows: Vec<pios_risk::holdings::Position>,
) -> PyResult<pios_risk::holdings::Breakdown> {
    pios_risk::holdings::breakdown(rows).map_err(PyValueError::new_err)
}

#[pyfunction]
fn holding_totals(
    rows: Vec<pios_risk::holdings::Position>,
) -> PyResult<pios_risk::holdings::Report> {
    pios_risk::holdings::totals(rows).map_err(PyValueError::new_err)
}

#[pyfunction]
#[pyo3(signature = (capital, values, prices, window, candidate, limit))]
fn candidate_risk(
    capital: &str,
    values: Vec<String>,
    prices: Vec<Vec<String>>,
    window: usize,
    candidate: Option<usize>,
    limit: Option<&str>,
) -> PyResult<(f64, Option<f64>, Option<f64>, bool)> {
    let r = pios_risk::contribution::candidate_risk(
        capital, &values, &prices, window, candidate, limit,
    ).map_err(PyValueError::new_err)?;
    Ok((r.volatility, r.headroom, r.contribution, r.headroom.is_some_and(|v| v < 0.0)))
}

#[pyfunction]
fn risk_contribution(py: Python<'_>, capital: &str, values: Vec<String>,
                     prices: Vec<Vec<String>>, window: usize) -> PyResult<Py<PyDict>> {
    let risk = pios_risk::contribution::calculate(capital, &values, &prices, window)
        .map_err(PyValueError::new_err)?;
    let result = PyDict::new(py);
    result.set_item("weights", risk.weights)?;
    result.set_item("annual_variance", risk.variance)?;
    result.set_item("annual_volatility", risk.variance.sqrt())?;
    result.set_item("volatilities", risk.volatilities)?;
    result.set_item("correlations", risk.correlations)?;
    result.set_item("contributions", risk.shares)?;
    Ok(result.unbind())
}

#[pyfunction]
fn sum_amounts(parts: Vec<String>) -> PyResult<String> {
    use pios_risk::performance::{signed, sum};
    sum(&parts).and_then(signed).map_err(PyValueError::new_err)
}

#[pyfunction]
fn return_attribution(
    py: Python<'_>,
    profit: &str,
    contributions: Vec<String>,
    fees: Vec<String>,
    sales: Vec<String>,
    notionals: Vec<String>,
    nav: Vec<String>,
) -> PyResult<Py<PyDict>> {
    let a = pios_risk::performance::attribution(
        profit,
        &contributions,
        &fees,
        &sales,
        &notionals,
        &nav,
    )
    .map_err(PyValueError::new_err)?;
    let result = PyDict::new(py);
    result.set_item("wins", a.wins)?;
    result.set_item("losses", a.losses)?;
    result.set_item("sales", a.count)?;
    result.set_item("avg_win", a.avg_win)?;
    result.set_item("avg_loss", a.avg_loss)?;
    result.set_item("expectancy", a.expectancy)?;
    result.set_item("turnover", a.turnover)?;
    result.set_item("residual", a.residual)?;
    result.set_item("costs", a.costs)?;
    Ok(result.unbind())
}

#[pyfunction]
fn scenario_calibration(samples: Vec<([String; 3], usize)>) -> PyResult<Vec<(f64, f64, f64, f64)>> {
    let rows = samples
        .into_iter()
        .map(|([a, b, c], i)| Ok(([a.parse()?, b.parse()?, c.parse()?], i)))
        .collect::<Result<Vec<_>, &'static str>>()
        .map_err(PyValueError::new_err)?;
    pios_risk::performance::calibration(rows).map_err(PyValueError::new_err)
}

type RawFill = (String, u32, String, u64, String, String, String, String);
type MatchResult = (Vec<usize>, usize, Vec<(String, String, String)>);

#[pyfunction]
fn reconcile_fills(
    opening: Vec<(String, String)>,
    snapshot: Vec<(String, String)>,
    history: Vec<RawFill>,
    batch: Vec<RawFill>,
    since: u64,
    as_of: u64,
) -> PyResult<MatchResult> {
    use pios_execution::reconcile::reconcile;
    let result = reconcile(
        marks(opening)?,
        marks(snapshot)?,
        &parse(history)?,
        &parse(batch)?,
        since,
        as_of,
    )
    .map_err(PyValueError::new_err)?;
    Ok((result.accepted, result.duplicates, result.gaps))
}

use pios_execution::reconcile::{Fill, FillGap, PositionGap};
use pios_types::Money;
fn marks(rows: Vec<(String, String)>) -> PyResult<Vec<(String, Money)>> {
    rows.into_iter()
        .map(|(symbol, value)| Ok((symbol, value.parse::<Money>()?)))
        .collect::<Result<Vec<_>, &'static str>>()
        .map_err(PyValueError::new_err)
}
fn parse(rows: Vec<RawFill>) -> PyResult<Vec<Fill>> {
    rows.into_iter()
        .map(|(reference, version, symbol, at, side, q, p, f)| {
            let buy = match side.as_str() {
                "buy" => true,
                "sell" => false,
                _ => return Err("成交方向无效"),
            };
            Ok(Fill {
                reference,
                version,
                symbol,
                at,
                buy,
                quantity: q.parse()?,
                price: p.parse()?,
                fee: f.parse()?,
            })
        })
        .collect::<Result<Vec<_>, &'static str>>()
        .map_err(PyValueError::new_err)
}

#[pyfunction]
fn compare_positions(
    source: Vec<(String, String)>,
    ledger: Vec<(String, String)>,
) -> PyResult<Vec<PositionGap>> {
    pios_execution::reconcile::compare_positions(marks(source)?, marks(ledger)?)
        .map_err(PyValueError::new_err)
}

#[pyfunction]
fn compare_fills(source: Vec<RawFill>, ledger: Vec<RawFill>) -> PyResult<Vec<FillGap>> {
    pios_execution::reconcile::compare_fills(&parse(source)?, &parse(ledger)?)
        .map_err(PyValueError::new_err)
}

#[pyfunction]
fn evidence_notices(
    rows: Vec<pios_risk::evidence::Revision>,
) -> PyResult<Vec<pios_risk::evidence::Notice>> {
    pios_risk::evidence::notices(&rows).map_err(PyValueError::new_err)
}

#[pyfunction]
fn sim_notice_runs(
    checks: Vec<pios_risk::sim_notices::Check>,
) -> PyResult<Vec<pios_risk::sim_notices::Run>> {
    pios_risk::sim_notices::runs(&checks).map_err(PyValueError::new_err)
}

#[pyfunction]
fn intraday_report(
    groups: Vec<pios_risk::intraday::Group>,
) -> PyResult<pios_risk::intraday::Report> {
    pios_risk::intraday::report(groups).map_err(PyValueError::new_err)
}

#[pyfunction]
fn holding_cycles<'py>(
    py: Python<'py>,
    entries: Vec<pios_risk::holding_cycles::Entry>,
    closes: std::collections::HashMap<String, String>,
) -> PyResult<Vec<Bound<'py, PyDict>>> {
    let cycles = pios_risk::holding_cycles::replay(entries).map_err(PyValueError::new_err)?;
    cycle_rows(py, cycles, &closes)
}

#[pyfunction]
fn current_holdings<'py>(
    py: Python<'py>,
    entries: Vec<pios_risk::holding_cycles::Entry>,
    closes: std::collections::HashMap<String, String>,
) -> PyResult<Bound<'py, PyDict>> {
    let (cycles, mark) =
        pios_risk::holding_cycles::current(entries, &closes).map_err(PyValueError::new_err)?;
    let output = PyDict::new(py);
    let totals = PyDict::new(py);
    set_amounts(&totals, mark)?;
    output.set_item("totals", totals)?;
    output.set_item("cycles", cycle_rows(py, cycles, &closes)?)?;
    Ok(output)
}

fn cycle_rows<'py>(
    py: Python<'py>,
    cycles: Vec<pios_risk::holding_cycles::Cycle>,
    closes: &std::collections::HashMap<String, String>,
) -> PyResult<Vec<Bound<'py, PyDict>>> {
    let mut rows = Vec::with_capacity(cycles.len());
    for cycle in cycles {
        let mark = cycle
            .mark(closes.get(&cycle.symbol).map(String::as_str))
            .map_err(PyValueError::new_err)?;
        let row = PyDict::new(py);
        row.set_item("cycle_id", cycle.ids[0])?;
        row.set_item("entry_ids", cycle.ids)?;
        row.set_item("symbol", cycle.symbol)?;
        row.set_item("opened", cycle.opened)?;
        row.set_item("last", cycle.last)?;
        row.set_item("closed", cycle.quantity == 0)?;
        row.set_item(
            "quantity",
            format!(
                "{}.{:06}",
                cycle.quantity / 1_000_000,
                cycle.quantity % 1_000_000
            ),
        )?;
        row.set_item("sales", cycle.sales)?;
        row.set_item("average", &mark.average)?;
        row.set_item("adjusted", &mark.adjusted)?;
        row.set_item("breakeven", &mark.breakeven)?;
        set_amounts(&row, mark)?;
        rows.push(row);
    }
    Ok(rows)
}

fn set_amounts(row: &Bound<'_, PyDict>, mark: pios_risk::holding_cycles::Mark) -> PyResult<()> {
    row.set_item("basis", mark.basis)?;
    row.set_item("fees", mark.fees)?;
    row.set_item("realized", mark.realized)?;
    row.set_item("value", mark.value)?;
    row.set_item("floating", mark.floating)?;
    row.set_item("cumulative", mark.cumulative)?;
    Ok(())
}

#[pyfunction]
fn holding_summary<'py>(
    py: Python<'py>,
    entries: Vec<pios_risk::holding_cycles::Entry>,
    closes: std::collections::HashMap<String, String>,
) -> PyResult<Bound<'py, PyDict>> {
    let (cycles, marks) =
        pios_risk::holding_cycles::summary(entries, &closes).map_err(PyValueError::new_err)?;
    let result = PyDict::new(py);
    for (key, mark) in ["historical", "current", "combined"].into_iter().zip(marks) {
        let row = PyDict::new(py);
        set_amounts(&row, mark)?;
        result.set_item(key, row)?;
    }
    result.set_item("cycles", cycle_rows(py, cycles, &closes)?)?;
    Ok(result)
}

#[pyfunction]
fn broker_portfolio<'py>(
    py: Python<'py>,
    books: Vec<Vec<pios_risk::holding_cycles::Entry>>,
    closes: std::collections::HashMap<String, String>,
) -> PyResult<Bound<'py, PyDict>> {
    let (total, symbols) = py
        .detach(move || pios_risk::holding_cycles::portfolio(books, &closes))
        .map_err(PyValueError::new_err)?;
    let output = PyDict::new(py);
    let totals = PyDict::new(py);
    set_amounts(&totals, total)?;
    output.set_item("totals", totals)?;
    let rows = PyDict::new(py);
    for (symbol, mark) in symbols {
        let amounts = PyDict::new(py);
        set_amounts(&amounts, mark)?;
        rows.set_item(symbol, amounts)?;
    }
    output.set_item("symbols", rows)?;
    Ok(output)
}

#[pyfunction]
fn account_assets(
    py: Python<'_>,
    entries: Vec<pios_risk::holding_cycles::Entry>,
    closes: std::collections::HashMap<String, String>,
    balance: Option<(String, String)>,
) -> PyResult<pios_risk::holding_cycles::AccountAssets> {
    py.detach(move || pios_risk::holding_cycles::account_assets(entries, &closes, balance))
        .map_err(PyValueError::new_err)
}

#[pyfunction]
fn currency_assets(
    py: Python<'_>,
    books: Vec<pios_risk::holding_cycles::AssetBook>,
) -> PyResult<(Vec<pios_risk::holding_cycles::AccountAssets>, pios_risk::holding_cycles::AccountAssets)> {
    py.detach(move || pios_risk::holding_cycles::currency_assets(books))
        .map_err(PyValueError::new_err)
}

#[pyfunction]
fn vix_market(vix: Vec<Option<String>>, spy: Vec<Option<String>>) -> PyResult<pios_risk::vix::Market> {
    pios_risk::vix::market(&vix, &spy).map_err(PyValueError::new_err)
}

#[pyfunction]
fn vix_simulation(fields: Vec<String>, stress_pct: &str) -> PyResult<Vec<Vec<String>>> {
    pios_risk::vix::simulate(&fields, stress_pct).map_err(PyValueError::new_err)
}

fn parse_prior(prior: Vec<Prior>) -> PyResult<Vec<pios_risk::allocation::Commitment>> {
    let mut existing = Vec::new();
    for (price, exit, fee, filled, remaining, spent) in prior {
        existing.push(pios_risk::allocation::Commitment {
            entry: price.parse().map_err(PyValueError::new_err)?,
            exit: exit.parse().map_err(PyValueError::new_err)?,
            cost: fee.parse().map_err(PyValueError::new_err)?,
            filled,
            remaining,
            spent: spent.parse().map_err(PyValueError::new_err)?,
        });
    }
    Ok(existing)
}

#[pyfunction]
#[pyo3(signature = (*, capital, risk_pct, amount, loss, entry, exit_price, cost, lot, prior,
                   scores, maximum, buffer, slippage, held, pending, available, sellable))]
#[allow(clippy::too_many_arguments)]
fn continuous_review(
    py: Python<'_>, capital: &str, risk_pct: &str, amount: &str, loss: &str,
    entry: &str, exit_price: &str, cost: &str, lot: u32, prior: Vec<Prior>,
    scores: [String; 4], maximum: &str, buffer: &str, slippage: &str,
    held: &str, pending: &str, available: &str, sellable: &str,
) -> PyResult<Py<PyDict>> {
    let m = |s: &str| s.parse::<Money>().map_err(PyValueError::new_err);
    let plan = LongPlan {
        capital: m(capital)?, risk_pct: risk_pct.parse().map_err(PyValueError::new_err)?,
        amount: m(amount)?, loss: m(loss)?, entry: m(entry)?, exit_price: m(exit_price)?,
        cost: m(cost)?, lot,
    };
    let review = pios_risk::continuous::review(
        plan, &parse_prior(prior)?, scores, maximum.parse().map_err(PyValueError::new_err)?,
        m(buffer)?, m(slippage)?, m(held)?, m(pending)?, m(available)?, m(sellable)?,
    ).map_err(PyValueError::new_err)?;
    let out = PyDict::new(py);
    out.set_item("status", review.status)?;
    out.set_item("quantity", review.quantity)?;
    out.set_item("limited", review.limited)?;
    for (key, value) in [
        ("signal", review.signal), ("target_pct", review.target_pct), ("target", review.target),
        ("existing", review.existing), ("difference", review.difference), ("constrained", review.constrained),
        ("threshold", review.threshold), ("cost", review.cost), ("loss", review.loss),
    ] {
        out.set_item(key, value.to_string())?;
    }
    Ok(out.unbind())
}
use pios_risk::r18;

#[pyfunction]
#[pyo3(signature=(bars,start,arm,lever,cost,params,initial,tr))]
fn r18_replay(bars:Vec<r18::Bar>,start:usize,arm:&str,lever:bool,cost:[i128;5],
              params:[i128;9],initial:Option<r18::Initial>,tr:bool)->PyResult<Vec<r18::Row>>{
    r18::replay(bars,start,arm,lever,cost,params,initial,tr).map_err(PyValueError::new_err)
}

#[pyfunction]
fn r18_metrics(x:Vec<f64>,rf:Vec<f64>,y:Vec<f64>)->PyResult<r18::Stats>{
    r18::metrics(x,rf,y).map_err(PyValueError::new_err)
}

#[pyfunction]
fn r18_bootstrap(series:Vec<Vec<f64>>,rf:Vec<f64>,starts:Vec<Vec<usize>>,block:usize)->PyResult<Vec<Vec<Option<f64>>>>{
    r18::bootstrap(series,rf,starts,block).map_err(PyValueError::new_err)
}

#[pyfunction]
fn r18_buffer(n:i128,b:i128,fee:i128,blocked:bool)->bool{
    r18::buffer(n,b,fee,blocked)
}

#[pyfunction]
fn pit_select(
    windows: Vec<pios_risk::pit::Window>,
    events: Vec<pios_risk::pit::Observation>,
    cutoff: i64,
) -> PyResult<Vec<pios_risk::pit::Coverage>> {
    pios_risk::pit::select(&windows, &events, cutoff).map_err(PyValueError::new_err)
}

#[pyfunction]
fn position_after_fill(before: i64, side: &str, filled: i64) -> PyResult<i64> {
    pios_execution::reconcile::position_after_fill(before, side, filled).map_err(PyValueError::new_err)
}
