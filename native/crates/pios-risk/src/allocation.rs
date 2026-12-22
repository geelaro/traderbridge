//! One approval across multiple immutable plans.
use super::{LongPlan, Size};
use pios_types::Money;

pub struct Commitment {
    pub entry: Money,
    pub exit: Money,
    pub cost: Money,
    pub filled: u64,
    pub remaining: u64,
    pub spent: Money,
}

impl LongPlan {
    pub fn allocate(
        &self,
        requested: Option<u64>,
        prior: &[Commitment],
    ) -> Result<Size, &'static str> {
        let mut cash = self.amount.min(self.capital).units();
        let risk_budget = self.risk_pct.budget(self.capital).min(self.loss);
        let mut loss = risk_budget.units();
        for item in prior {
            let unit = item.entry.units() + item.cost.units();
            let exit = item.exit.units();
            if exit == 0 || exit >= item.entry.units() {
                return Err("历史计划止损价无效");
            }
            let filled = u128::from(item.filled);
            let remaining = u128::from(item.remaining);
            let exposure = unit
                .checked_mul(filled)
                .ok_or("占用溢出")?
                .max(item.spent.units())
                .checked_add(unit.checked_mul(remaining).ok_or("占用溢出")?)
                .ok_or("占用溢出")?;
            cash = cash.checked_sub(exposure).ok_or("此前计划已超过投入上限")?;
            let risk = exposure - exit * (filled + remaining);
            loss = loss.checked_sub(risk).ok_or("此前计划已超过风险上限")?;
        }
        let available = LongPlan {
            amount: Money::from_units(cash)?,
            loss: Money::from_units(loss)?,
            ..*self
        };
        let mut size = available.size()?;
        if let Some(q) = requested {
            if q == 0 || q > size.quantity || q % u64::from(self.lot) != 0 {
                return Err("分配股数须为整手且不能超过剩余预算");
            }
            size.cash_required = Money::from_units(
                size.cash_required.units() / u128::from(size.quantity) * u128::from(q),
            )?;
            size.planned_loss = Money::from_units(
                size.planned_loss.units() / u128::from(size.quantity) * u128::from(q),
            )?;
            size.quantity = q;
        }
        size.risk_budget = risk_budget;
        Ok(size)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn respect_both_caps_and_release_only_cancelled() {
        let plan = LongPlan {
            capital: "1000".parse().unwrap(),
            amount: "100".parse().unwrap(),
            loss: "10".parse().unwrap(),
            risk_pct: "1".parse().unwrap(),
            entry: "20".parse().unwrap(),
            exit_price: "18".parse().unwrap(),
            cost: "0".parse().unwrap(),
            lot: 1,
        };
        let mut prior = [Commitment {
            entry: plan.entry,
            exit: plan.exit_price,
            cost: plan.cost,
            filled: 1,
            remaining: 1,
            spent: "20".parse().unwrap(),
        }];
        assert_eq!(plan.allocate(None, &prior).unwrap().quantity, 3);
        assert!(plan.allocate(Some(4), &prior).is_err());
        prior[0].remaining = 0;
        assert_eq!(plan.allocate(None, &prior).unwrap().quantity, 4);
        prior[0].spent = "23".parse().unwrap();
        assert_eq!(plan.allocate(None, &prior).unwrap().quantity, 2);
    }
}
