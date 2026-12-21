use pyo3::prelude::*;

#[pymodule]
fn pios_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("API_VERSION", 1)?;
    module.add_function(wrap_pyfunction!(size_long, module)?)?;
    module.add_function(wrap_pyfunction!(check_long_band, module)?)?;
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
