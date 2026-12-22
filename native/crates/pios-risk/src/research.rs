//! Read-only research metrics. No ledger, calendar or market data access.
use pios_types::Money;

fn signed(value: &str) -> Result<i128, &'static str> {
    let units = value
        .strip_prefix('-')
        .unwrap_or(value)
        .parse::<Money>()?
        .units() as i128;
    Ok(if value.starts_with('-') {
        -units
    } else {
        units
    })
}

pub fn gap(actual: &str, expected: &str) -> Result<String, &'static str> {
    let diff = signed(actual)? - signed(expected)?;
    let amount = Money::from_units(diff.unsigned_abs())?;
    Ok(if diff < 0 {
        format!("-{amount}")
    } else {
        amount.to_string()
    })
}

fn pct(num: i128, den: i128) -> Result<String, &'static str> {
    if den <= 0 {
        return Err("分母必须为正");
    }
    let scaled = num
        .unsigned_abs()
        .checked_mul(1_000_000)
        .and_then(|n| n.checked_add(den as u128 / 2))
        .ok_or("比例超过计算范围")?
        / den as u128;
    let sign = if num < 0 && scaled > 0 { "-" } else { "" };
    Ok(format!("{sign}{}.{:04}", scaled / 10000, scaled % 10000))
}

pub fn rank(current: Money, prior: Vec<Money>) -> Result<String, &'static str> {
    if prior.is_empty() || current.units() == 0 || prior.iter().any(|p| p.units() == 0) {
        return Err("至少需要两期正市盈率");
    }
    pct(
        1 + prior.iter().filter(|&&p| p <= current).count() as i128,
        1 + prior.len() as i128,
    )
}

pub fn returns(prices: [Money; 4]) -> Result<[String; 3], &'static str> {
    // The cross products of two positive i128 values <= 10^18 fit i128.
    let [a, b, c, d] = prices.map(|p| p.units() as i128);
    if [a, b, c, d].iter().any(|&v| v <= 0 || v > 10_i128.pow(18)) {
        return Err("收盘价超出范围");
    }
    Ok([pct(b - a, a)?, pct(d - c, c)?, pct(b * c - d * a, a * c)?])
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn gaps_and_rank() {
        assert_eq!(gap("-0.02", "0.13").unwrap(), "-0.150000");
        assert!(gap("1e3", "2").is_err());
        assert_eq!(
            rank(
                "25".parse().unwrap(),
                vec!["25".parse().unwrap(), "30".parse().unwrap()]
            )
            .unwrap(),
            "66.6667"
        );
    }
    #[test]
    fn relative_prices() {
        let run = |a: [&str; 4]| returns(a.map(|n| n.parse().unwrap()));
        assert_eq!(
            run(["100", "110", "200", "210"]).unwrap(),
            ["10.0000", "5.0000", "5.0000"]
        );
        assert_eq!(run(["3", "2", "6", "5"]).unwrap()[2], "-16.6667");
        assert!(run(["0", "1", "2", "3"]).is_err());
    }
}
