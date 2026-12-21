//! Single-currency long sizing. No leverage or fractional shares.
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
