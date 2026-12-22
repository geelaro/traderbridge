//! Independent linear shocks. Each scenario has one already deduplicated base.
use crate::exposure::percent;
use pios_types::{Money, RiskPercent};

pub fn eligible(rows: Vec<String>) -> Result<Money, &'static str> {
    rows.into_iter()
        .try_fold(Money::from_units(0)?, |sum, value| {
            Money::from_units(sum.units() + value.parse::<Money>()?.units())
        })
}

pub struct Shock {
    pub base: Money,
    pub drop: RiskPercent,
    pub affected: bool,
}

pub struct Plan {
    pub net: Money,
    pub cash: Money,
    pub adjustable: Money,
    pub target: Option<RiskPercent>,
    pub manual: Option<Money>,
    // Single name, market, rates, tech valuation, liquidity.
    pub shocks: [Shock; 5],
}

#[derive(Debug, PartialEq)]
pub struct Comparison {
    pub holding: Money,
    pub cash: Money,
    pub weight_pct: String,
    pub gap: Money,
    pub direction: &'static str,
    pub losses: Vec<(Money, Money, String)>,
}

impl Plan {
    pub fn compare(&self) -> Result<[Comparison; 3], &'static str> {
        let net = self.net.units();
        if net == 0 {
            return Err("需要正净值");
        }
        let adjustable = self.adjustable.units();
        let stock = self.shocks[0].base.units();
        let market = self.shocks[1].base.units();
        if adjustable > stock || stock > market || self.shocks[4].base.units() != market {
            return Err("可调整持仓或冲击基数不一致");
        }
        for (i, s) in self.shocks.iter().enumerate() {
            if (i == 0 || i == 1 || i == 4) && !s.affected
                || s.base.units() > market
                || (s.affected && s.base.units() < stock)
                || (!s.affected && s.base.units() > market - stock)
            {
                return Err("冲击范围与个股敞口不一致");
            }
        }
        let target = self.target.map_or(0, |p| p.budget(self.net).units());
        let fixed = stock - adjustable;
        let available = adjustable + self.cash.units();
        let suggested = target.saturating_sub(fixed).min(available);
        let chosen = self.manual.map_or(suggested, Money::units);
        let scenario = |holding: u128| -> Result<Comparison, &'static str> {
            let cash = available.checked_sub(holding).ok_or("调整超过可用现金")?;
            let total = fixed + holding;
            Money::from_units(total)?;
            let mut losses = Vec::new();
            for s in &self.shocks {
                let base = if s.affected {
                    Money::from_units(s.base.units() - adjustable + holding)?
                } else {
                    s.base
                };
                let loss = s.drop.budget(base);
                losses.push((base, loss, percent(loss.units(), net).ok_or("比例溢出")?));
            }
            Ok(Comparison {
                holding: Money::from_units(holding)?,
                cash: Money::from_units(cash)?,
                weight_pct: percent(total, net).ok_or("比例溢出")?,
                gap: Money::from_units(total.abs_diff(target))?,
                direction: if total > target {
                    "above"
                } else if total < target {
                    "below"
                } else {
                    "at"
                },
                losses,
            })
        };
        Ok([
            scenario(adjustable)?,
            scenario(suggested)?,
            scenario(chosen)?,
        ])
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn sample() -> Plan {
        Plan {
            net: "10000".parse().unwrap(),
            cash: "4000".parse().unwrap(),
            adjustable: "1000".parse().unwrap(),
            target: Some("10".parse().unwrap()),
            manual: Some("800".parse().unwrap()),
            shocks: [
                ("1400", "30", true),
                ("6000", "10", true),
                ("200", "5", false),
                ("1400", "25", true),
                ("6000", "2", true),
            ]
            .map(|(base, drop, affected)| Shock {
                base: base.parse().unwrap(),
                drop: drop.parse().unwrap(),
                affected,
            }),
        }
    }
    #[test]
    fn independent_losses() {
        let p = sample();
        let rows = p.compare().unwrap();
        assert_eq!(rows, p.compare().unwrap());
        assert_eq!(rows[0].losses[0].2, "4.2000");
        assert_eq!(
            rows.each_ref().map(|r| r.losses[0].1.units()),
            [420000000, 300000000, 360000000]
        );
        assert_eq!(rows[1].losses[1].1.units(), 560000000);
        assert_eq!(rows[2].losses[2], rows[0].losses[2]);
        assert_eq!(rows[1].losses[3].1.units(), 250000000);
        assert_eq!(rows[2].losses[4].1.units(), 116000000);
    }
    #[test]
    fn constraints() {
        let mut p = sample();
        p.target = None;
        let r = &p.compare().unwrap()[1];
        assert_eq!((r.holding.units(), r.gap.units()), (0, 400000000));
        p.target = Some("100".parse().unwrap());
        assert_eq!(p.compare().unwrap()[1].cash.units(), 0);
        p.manual = Some("5000.000001".parse().unwrap());
        assert!(p.compare().is_err());
        p.manual = None;
        p.shocks[2].affected = true;
        assert!(p.compare().is_err());
    }
}
