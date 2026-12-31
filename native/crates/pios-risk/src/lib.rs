//! Single-currency long sizing. No leverage or fractional shares.
pub mod allocation;
pub mod contribution;
pub mod continuous;
pub mod evidence;
pub mod exposure;
pub mod holdings;
pub mod holding_cycles;
pub mod intraday;
pub mod performance;
pub mod research;
pub mod sim_notices;
pub mod stress;
pub mod vix;
pub mod r18;
use pios_types::{Money, RiskPercent};

pub struct LongPlan {
    pub capital: Money,
    pub risk_pct: RiskPercent,
    pub amount: Money,
    pub loss: Money,
    pub entry: Money,
    pub exit_price: Money,
    /// Round-trip cost per share, reserved in full at entry.
    pub cost: Money,
    pub lot: u32,
}

#[derive(Debug)]
pub struct Size {
    pub quantity: u64,
    pub risk_budget: Money,
    pub cash_required: Money,
    pub planned_loss: Money,
}

impl LongPlan {
    pub fn size(&self) -> Result<Size, &'static str> {
        let entry = self.entry.units();
        let exit = self.exit_price.units();
        if exit == 0 || exit >= entry {
            return Err("多头退出价须大于零且低于入场价");
        }
        let lot = u128::from(self.lot);
        if lot == 0 {
            return Err("每手股数须大于零");
        }
        let risk_budget = self.risk_pct.budget(self.capital).min(self.loss);
        // Both sums are below 2 * 10^26. Products cannot exceed their budgets.
        let cash = entry + self.cost.units();
        let risk = cash - exit;
        let affordable = self.amount.min(self.capital).units() / cash;
        let quantity = affordable.min(risk_budget.units() / risk) / lot * lot;
        if quantity == 0 {
            return Err("投入或风险预算不足一手");
        }
        if quantity > 9_007_199_254_740_991 {
            return Err("股数超过客户端安全整数范围");
        }
        Ok(Size {
            quantity: quantity as u64,
            risk_budget,
            cash_required: Money::from_units(quantity * cash)?,
            planned_loss: Money::from_units(quantity * risk)?,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn plan() -> LongPlan {
        LongPlan {
            capital: "10000".parse().unwrap(),
            risk_pct: "1".parse().unwrap(),
            amount: "5000".parse().unwrap(),
            loss: "200".parse().unwrap(),
            entry: "50".parse().unwrap(),
            exit_price: "48".parse().unwrap(),
            cost: "0".parse().unwrap(),
            lot: 10,
        }
    }
    #[test]
    fn costs_and_lots() {
        let mut p = plan();
        assert_eq!(p.size().unwrap().quantity, 50);
        p.cost = "0.1".parse().unwrap();
        let s = p.size().unwrap();
        assert_eq!(s.quantity, 40);
        assert_eq!(s.cash_required.to_string(), "2004.000000");
        assert_eq!(s.planned_loss.to_string(), "84.000000");
    }
    #[test]
    fn approved_caps() {
        let mut p = plan();
        p.loss = "60".parse().unwrap();
        assert_eq!(p.size().unwrap().quantity, 30);
        p.amount = "1499.999999".parse().unwrap();
        assert_eq!(p.size().unwrap().quantity, 20);
        p.amount = "499".parse().unwrap();
        assert!(p.size().is_err());
    }
    #[test]
    fn bad_exit_or_lot() {
        let mut p = plan();
        for x in ["0", "50", "51"] {
            p.exit_price = x.parse().unwrap();
            assert!(p.size().is_err());
        }
        assert!(LongPlan { lot: 0, ..plan() }.size().is_err());
    }
    #[test]
    fn extreme_values() {
        let max = "99999999999999999999.999999".parse().unwrap();
        let mut p = LongPlan {
            capital: max,
            amount: max,
            loss: max,
            entry: max,
            cost: max,
            ..plan()
        };
        assert!(p.size().is_err());
        p.entry = "0.000002".parse().unwrap();
        p.exit_price = "0.000001".parse().unwrap();
        p.cost = "0".parse().unwrap();
        assert!(p.size().unwrap_err().contains("整数"));
    }
}

/// Entry is the worst permitted fill, so sizing at this price bounds the whole band.
pub fn check_long_band(
    stop: Money,
    support: Money,
    lower: Money,
    entry: Money,
    resistance: Money,
    quote: Money,
) -> Result<bool, &'static str> {
    if stop.units() == 0
        || !(stop < support && support <= lower && lower <= entry && entry < resistance)
    {
        return Err("多头计划须满足 0 < 止损 < 支撑 ≤ 入场下限 ≤ 入场上限 < 阻力");
    }
    if quote.units() == 0 {
        return Err("报价须大于零");
    }
    Ok((lower..=entry).contains(&quote))
}

#[test]
fn band_includes_endpoints_only_with_valid_levels() {
    let m = |v| Money::from_units(v).unwrap();
    let check = |price| check_long_band(m(1), m(2), m(2), m(4), m(5), m(price));
    for price in 1..=5 {
        assert_eq!(check(price), Ok((2..=4).contains(&price)));
    }
    assert!(check(0).is_err());
    for [stop, support, lower, entry, resistance] in [
        [0, 2, 3, 4, 5],
        [2, 2, 3, 4, 5],
        [1, 3, 2, 4, 5],
        [1, 2, 4, 3, 5],
        [1, 2, 3, 4, 4],
    ] {
        assert!(
            check_long_band(m(stop), m(support), m(lower), m(entry), m(resistance), m(3)).is_err()
        );
    }
}
pub mod pit;
