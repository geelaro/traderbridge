//! Replay one manual long order in receipt order, independent of broker and storage.
pub mod delta;
pub mod reconcile;
pub use pios_types::Money;
use std::collections::HashMap;

#[derive(Debug, PartialEq, Eq)]
pub enum Event {
    Fill {
        quantity: u64,
        price: Money,
        fee: Money,
    },
    Cancel,
}

pub struct Order {
    pub quantity: u64,
    pub lower: Money,
    pub entry: Money,
    pub cost: Money,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Status {
    Open,
    Partial,
    Filled,
    Cancelled,
}

#[derive(Debug)]
pub struct Report {
    pub status: Status,
    pub filled: u64,
    pub remaining: u64,
    pub cancelled: u64,
    pub gross: Money,
    pub fees: Money,
    pub spent: Money,
    pub reserved: Money,
    pub released: Money,
    pub outside_band: Vec<String>,
    pub over_budget: bool,
    pub unique_events: usize,
}

fn product(price: u128, quantity: u64) -> Result<Money, &'static str> {
    Money::from_units(
        price
            .checked_mul(u128::from(quantity))
            .ok_or("模拟金额溢出")?,
    )
}

impl Order {
    pub fn replay(&self, receipts: &[(String, Event)]) -> Result<Report, &'static str> {
        if !(1..=9_007_199_254_740_991).contains(&self.quantity)
            || self.lower.units() == 0
            || self.lower > self.entry
        {
            return Err("模拟委托数量或区间无效");
        }
        let unit = self.entry.units() + self.cost.units();
        product(unit, self.quantity)?;
        let mut seen = HashMap::new();
        let mut outside_band = Vec::new();
        let mut filled = 0;
        let mut cancelled = 0;
        let mut gross = Money::from_units(0)?;
        let mut fees = gross;
        for (id, event) in receipts {
            if id.trim().is_empty() || id.trim() != id || id.len() > 128 {
                return Err("回执编号无效");
            }
            if let Some(previous) = seen.insert(id, event) {
                if previous != event {
                    return Err("同一回执编号内容冲突");
                }
                continue;
            }
            if filled == self.quantity || cancelled != 0 {
                return Err("模拟委托已结束，请核对回执");
            }
            match *event {
                Event::Cancel => cancelled = self.quantity - filled,
                Event::Fill {
                    quantity,
                    price,
                    fee,
                } => {
                    if quantity == 0 || quantity > self.quantity - filled || price.units() == 0 {
                        return Err("成交价格或数量无效，不能超过剩余股数");
                    }
                    if !(self.lower..=self.entry).contains(&price) {
                        outside_band.push(id.clone());
                    }
                    let value = product(price.units(), quantity)?;
                    gross = Money::from_units(gross.units() + value.units())?;
                    fees = Money::from_units(fees.units() + fee.units())?;
                    filled += quantity;
                }
            }
        }
        let remaining = self.quantity - filled - cancelled;
        let spent = Money::from_units(gross.units() + fees.units())?;
        let status = if cancelled > 0 {
            Status::Cancelled
        } else if remaining == 0 {
            Status::Filled
        } else if filled > 0 {
            Status::Partial
        } else {
            Status::Open
        };
        Ok(Report {
            status,
            filled,
            remaining,
            cancelled,
            gross,
            fees,
            spent,
            reserved: product(unit, remaining)?,
            released: product(unit, cancelled)?,
            outside_band,
            over_budget: spent > product(unit, filled)?,
            unique_events: seen.len(),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn money(n: &str) -> Money {
        n.parse().unwrap()
    }
    fn order() -> Order {
        Order {
            quantity: 5,
            lower: money("19.5"),
            entry: money("20"),
            cost: money("0.1"),
        }
    }
    fn fill(id: &str, quantity: u64, price: &str) -> (String, Event) {
        (
            id.into(),
            Event::Fill {
                quantity,
                price: money(price),
                fee: money("0.12"),
            },
        )
    }
    fn cancel() -> (String, Event) {
        ("c".into(), Event::Cancel)
    }
    #[test]
    fn open_partial_and_cancel_only_unfilled() {
        let r = order().replay(&[]).unwrap();
        assert_eq!(
            (r.status, r.filled, r.spent, r.reserved),
            (Status::Open, 0, money("0"), money("100.5"))
        );
        let r = order().replay(&[fill("a", 2, "19.5")]).unwrap();
        assert_eq!(
            (r.status, r.remaining, r.reserved),
            (Status::Partial, 3, money("60.3"))
        );
        let r = order()
            .replay(&[
                fill("a", 2, "19.5"),
                cancel(),
                fill("a", 2, "19.50"),
                cancel(),
            ])
            .unwrap();
        assert_eq!(
            (
                r.status,
                r.filled,
                r.cancelled,
                r.remaining,
                r.unique_events
            ),
            (Status::Cancelled, 2, 3, 0, 2)
        );
        assert_eq!(
            (r.spent, r.reserved, r.released),
            (money("39.12"), money("0"), money("60.3"))
        );
        assert!(!r.over_budget);
    }
    #[test]
    fn retain_and_flag_deviations() {
        let r = order()
            .replay(&[fill("a", 1, "20"), fill("b", 4, "21")])
            .unwrap();
        assert_eq!(r.status, Status::Filled);
        assert_eq!(r.outside_band, ["b"]);
        assert!(r.over_budget);
        assert_eq!(r.spent, money("104.24"));
    }
    #[test]
    fn reject_conflicts_and_illegal_transitions() {
        for events in [
            vec![fill("a", 1, "20"), fill("a", 1, "19")],
            vec![cancel(), fill("b", 1, "20")],
            vec![fill("a", 5, "20"), cancel()],
            vec![fill("a", 4, "20"), fill("b", 2, "20")],
            vec![fill("", 1, "20")],
            vec![fill("a", 0, "20")],
            vec![fill("a", 1, "0")],
        ] {
            assert!(order().replay(&events).is_err());
        }
    }
    #[test]
    fn reject_extremes_without_wrapping() {
        let max = "99999999999999999999.999999";
        assert!(order().replay(&[fill("a", 2, max)]).is_err());
        assert!(Order {
            quantity: 9_007_199_254_740_991,
            entry: money(max),
            ..order()
        }
        .replay(&[])
        .is_err());
    }
}
