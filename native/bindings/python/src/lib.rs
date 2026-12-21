use pyo3::prelude::*;

#[pymodule]
fn pios_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("API_VERSION", 1)?;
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
    let size = plan.size().map_err(PyValueError::new_err)?;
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
