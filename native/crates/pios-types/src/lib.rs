//! Exact, non-negative single-currency amounts for PIOS planning.
use std::{fmt, str::FromStr};

const SCALE: u128 = 1_000_000;
const MAX_UNITS: u128 = 10_u128.pow(26) - 1;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct Money(u128);

impl Money {
    pub fn units(self) -> u128 {
        self.0
    }

    pub fn from_units(units: u128) -> Result<Self, &'static str> {
        if units > MAX_UNITS {
            return Err("金额超过范围");
        }
        Ok(Self(units))
    }
}

fn fixed(input: &str, digits: u32) -> Result<u128, &'static str> {
    let (whole, fraction) = match input.split_once('.') {
        Some((_, "")) => return Err("小数点后缺少数字"),
        Some(pair) => pair,
        None => (input, ""),
    };
    if whole.is_empty()
        || whole.len() > 20
        || fraction.len() > digits as usize
        || !whole
            .bytes()
            .chain(fraction.bytes())
            .all(|c| c.is_ascii_digit())
    {
        return Err("需要非负十进制数，请核对金额范围和精度");
    }
    // The digit bounds above keep the scaled value below 10^26.
    Ok(whole
        .bytes()
        .chain(fraction.bytes())
        .fold(0u128, |value, c| value * 10 + u128::from(c - b'0'))
        * 10_u128.pow(digits - fraction.len() as u32))
}

impl FromStr for Money {
    type Err = &'static str;

    fn from_str(input: &str) -> Result<Self, Self::Err> {
        Self::from_units(fixed(input, 6)?)
    }
}

impl fmt::Display for Money {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}.{:06}", self.0 / SCALE, self.0 % SCALE)
    }
}

/// Percentage points with four decimal places, stored as parts per million.
#[derive(Debug, Clone, Copy)]
pub struct RiskPercent(u128);

impl FromStr for RiskPercent {
    type Err = &'static str;

    fn from_str(input: &str) -> Result<Self, Self::Err> {
        let ppm = fixed(input, 4)?;
        if !(1..=SCALE).contains(&ppm) {
            return Err("单笔风险比例必须大于 0 且不超过 100%");
        }
        Ok(Self(ppm))
    }
}

impl RiskPercent {
    pub fn ppm(self) -> u128 {
        self.0
    }
    pub fn budget(self, capital: Money) -> Money {
        // Bound < 10^32. Always floor to avoid spending a fractional unit.
        Money(capital.units() * self.0 / SCALE)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_amount_round_trip() {
        for input in ["0.000000", "1.000001", "99999999999999999999.999999"] {
            assert_eq!(input.parse::<Money>().unwrap().to_string(), input);
        }
        assert_eq!("0.1".parse::<Money>().unwrap().units(), 100_000);
        assert!(Money::from_units(MAX_UNITS + 1).is_err());
    }

    #[test]
    fn malformed_or_lossy_input_is_rejected() {
        for s in [
            "",
            ".",
            "1.",
            "-1",
            "+2",
            "NaN",
            " 1",
            "0.0000001",
            "1e3",
            "100000000000000000000",
            "1.0.0",
        ] {
            assert!(s.parse::<Money>().is_err(), "{s}");
        }
        for s in ["0", "0.00001", "100.0001"] {
            assert!(s.parse::<RiskPercent>().is_err());
        }
    }

    #[test]
    fn percent_never_rounds_up() {
        let rate: RiskPercent = "0.0001".parse().unwrap();
        assert_eq!(rate.budget("1.999999".parse().unwrap()).units(), 1);
        let full: RiskPercent = "100".parse().unwrap();
        let max = Money::from_units(MAX_UNITS).unwrap();
        assert_eq!(full.budget(max), max);
    }
}

/// Original-currency mark before FX. Ledger quantities have six fractional
/// digits and valuation prices have ten. Do not round either input to cents.
pub fn original_value(quantity: &str, price: &str) -> Result<String, &'static str> {
    let units = fixed(quantity, 6)?
        .checked_mul(fixed(price, 10)?)
        .ok_or("原币市值超过范围")?;
    let scale = 10_u128.pow(16);
    Ok(format!("{}.{:016}", units / scale, units % scale))
}

#[test]
fn original_value_keeps_quote_precision() {
    assert_eq!(
        original_value("0.000001", "0.0000000001").unwrap(),
        "0.0000000000000001"
    );
    assert!(original_value("99999999999999999999", "99999999999999999999").is_err());
}

/// Convert a signed market amount to USD with a direct quote (USD per unit).
/// Preserve all input digits until the legacy live risk boundary.
pub fn usd_value(currency: &str, amount: &str, rate: &str) -> Result<String, &'static str> {
    if !matches!(currency, "HKD" | "CNH") {
        return Err("仅接受 HKD 或 CNH 对 USD 的直接汇率");
    }
    let factor = fixed(rate, 10)?;
    if factor == 0 {
        return Err("汇率必须大于零");
    }
    let unsigned = amount.strip_prefix('-').unwrap_or(amount);
    let units = fixed(unsigned, 16)?
        .checked_mul(factor)
        .ok_or("折算市值超过范围")?;
    let scale = 10_u128.pow(26);
    let sign = if amount != unsigned && units > 0 { "-" } else { "" };
    Ok(format!("{sign}{}.{:026}", units / scale, units % scale))
}

#[test]
fn usd_values_preserve_sign_and_precision() {
    assert_eq!(
        usd_value("HKD", "-800", "0.125").unwrap(),
        "-100.00000000000000000000000000"
    );
    assert_eq!(
        usd_value("CNH", "0.0000000000000001", "0.0000000001").unwrap(),
        "0.00000000000000000000000001"
    );
    for rate in ["0", "-1", "NaN", "0.12345678901", "1e-4"] {
        assert!(usd_value("HKD", "1", rate).is_err());
    }
    assert!(usd_value("USD", "1", "1").is_err());
    assert!(usd_value("HKD", "99999999999999999999", "1").is_err());
}
