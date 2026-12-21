use pyo3::prelude::*;

#[pymodule]
fn pios_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("API_VERSION", 1)?;
    module.add("__version__", env!("CARGO_PKG_VERSION"))?;
    Ok(())
}
