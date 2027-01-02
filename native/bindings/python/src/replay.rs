use pios_replay::indicators::{scan, Columns, Prices, Request, Strategy};
use pios_replay::{replay, Bars, Rule};
use pyo3::{exceptions::PyValueError, prelude::*};

type Action = (Option<&'static str>, &'static str, i8, i8, Option<usize>);
type Trail = (usize, f64, f64, f64);

type ScanSpec = (String, Vec<usize>, bool, usize, usize, f64);
type ScanResult = (Columns, Vec<i64>, Vec<Action>);

#[pyfunction]
#[pyo3(signature = (*, close, high, low, requests, full=false))]
pub fn scan_daily(
    close: Vec<f64>,
    high: Vec<f64>,
    low: Vec<f64>,
    requests: Vec<ScanSpec>,
    full: bool,
) -> PyResult<Vec<ScanResult>> {
    let mut rules = Vec::with_capacity(requests.len());
    for (name, periods, enabled, atr_period, minimum, multiple) in requests {
        let strategy = match (name.as_str(), periods.as_slice()) {
            ("daily_macd_kdj", &[fast, slow, signal, n, k, d]) => Strategy::Daily {
                fast,
                slow,
                signal,
                n,
                k,
                d,
                stop: enabled,
            },
            ("turtle_trading", &[short, long, channel, lag]) => Strategy::Turtle {
                short,
                long,
                channel,
                filter: enabled.then_some(lag),
            },
            _ => {
                return Err(PyValueError::new_err(
                    "unsupported daily scan specification",
                ))
            }
        };
        rules.push(Request {
            strategy,
            atr_period,
            minimum,
            multiple,
        });
    }
    let prices = Prices {
        close: &close,
        high: &high,
        low: &low,
    };
    let outputs = scan(prices, &rules, full).map_err(PyValueError::new_err)?;
    Ok(outputs
        .into_iter()
        .map(|out| {
            let rows = out
                .actions
                .into_iter()
                .map(|r| (r.action, r.reason, r.before, r.after, r.entry))
                .collect();
            (out.indicators, out.signals, rows)
        })
        .collect())
}

#[pyfunction]
#[pyo3(signature = (*, strategy, minimum, multiple, close, signal, atr, full, high=None, low=None, use_stop=true))]
#[allow(clippy::too_many_arguments)]
pub fn close_replay(
    strategy: &str,
    minimum: usize,
    multiple: f64,
    close: Vec<f64>,
    signal: Vec<i64>,
    atr: Vec<f64>,
    full: bool,
    high: Option<Vec<f64>>,
    low: Option<Vec<f64>>,
    use_stop: bool,
) -> PyResult<(Vec<Action>, Option<Trail>)> {
    let rule = match (strategy, high.as_deref(), low.as_deref()) {
        ("daily_macd_kdj", None, None) => Rule::Daily { use_stop },
        ("turtle_trading", Some(high), Some(low)) if use_stop => Rule::Turtle { high, low },
        _ => return Err(PyValueError::new_err("unsupported close replay inputs")),
    };
    let bars = Bars {
        close: &close,
        signal: &signal,
        atr: &atr,
    };
    let (rows, trail) =
        replay(bars, rule, minimum, multiple, full).map_err(PyValueError::new_err)?;
    Ok((
        rows.into_iter()
            .map(|r| (r.action, r.reason, r.before, r.after, r.entry))
            .collect(),
        trail.map(|t| (t.entry, t.atr, t.high, t.low)),
    ))
}
