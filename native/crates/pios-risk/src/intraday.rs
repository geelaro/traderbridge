//! Intraday attribution only. The caller groups fills by currency, symbol and day.
use pios_types::Money;
use std::collections::{HashMap, HashSet};

const SCALE: i128 = 1_000_000;
const OVERFLOW: &str = "做 T 金额超出范围";
pub type Fill = (i64, bool, String, String, String);
pub type Selection = (i64, i64, String);
pub type Group = (Vec<Fill>, Option<Vec<Selection>>);
// buy id, sell id, shares, buy fee, sell fee, gross, net, net return (%)
type Pair = (i64, i64, String, String, String, String, String, String);
type Summary = (usize, usize, String, String, String);
type Day = (Vec<Pair>, Vec<(i64, String)>, Option<String>);
pub type Report = (Vec<Day>, Summary);

fn units(s: &str) -> Result<i128, &'static str> {
    let value = s.parse::<Money>()?.units() as i128;
    // Manual entry fields have at most 15 digits, including six fractional places.
    if value >= 1_000_000_000_000_000 {
        return Err(OVERFLOW);
    }
    Ok(value)
}

fn fixed(n: i128, digits: usize) -> String {
    let scale = 10_u128.pow(digits as u32);
    let v = n.unsigned_abs();
    let sign = if n < 0 { "-" } else { "" };
    let mut s = format!("{sign}{}.{:0digits$}", v / scale, v % scale);
    let min = s.len() - digits + 2;
    while s.len() > min && s.ends_with('0') {
        s.pop();
    }
    s
}

struct Lot {
    buy: bool,
    quantity: i128,
    left: i128,
    price: i128,
    fee: i128,
}

impl Lot {
    // Difference of rounded cumulative allocations. A fully matched lot pays
    // exactly its fee, including the residual micro-unit on the last slice.
    fn consume(&mut self, q: i128) -> Result<i128, &'static str> {
        if q <= 0 || q > self.left {
            return Err("配对数量须为正且不能超过任一流水的剩余数量");
        }
        let used = self.quantity - self.left;
        let alloc = |n: i128| (self.fee * n + self.quantity / 2) / self.quantity;
        self.left -= q;
        Ok(alloc(used + q) - alloc(used))
    }
}

#[derive(Default)]
struct Stats {
    count: usize,
    wins: usize,
    gross: i128,
    fees: i128,
}
impl Stats {
    fn merge(&mut self, other: &Self) -> Result<(), &'static str> {
        self.count += other.count;
        self.wins += other.wins;
        self.gross = self.gross.checked_add(other.gross).ok_or(OVERFLOW)?;
        self.fees = self.fees.checked_add(other.fees).ok_or(OVERFLOW)?;
        Ok(())
    }
}

fn one_day((fills, manual): Group) -> Result<(Day, Stats), &'static str> {
    let mut lots = HashMap::new();
    let mut ids = vec![];
    for (id, buy, qty, price, fee) in fills {
        let quantity = units(&qty)?;
        let price = units(&price)?;
        if id <= 0 || ids.last().is_some_and(|prev| *prev >= id) || quantity == 0 || price == 0 {
            return Err("流水顺序、数量或价格无效");
        }
        ids.push(id);
        lots.insert(
            id,
            Lot {
                buy,
                quantity,
                left: quantity,
                price,
                fee: units(&fee)?,
            },
        );
    }
    let mut pairs = Vec::new();
    let mut stats = Stats::default();
    let mut pair =
        |lots: &mut HashMap<i64, Lot>, b: i64, s: i64, q: i128| -> Result<(), &'static str> {
            let invalid = "买卖流水不匹配，可能已被修改或撤销";
            let buy = lots.get_mut(&b).filter(|l| l.buy).ok_or(invalid)?;
            let buy_fee = buy.consume(q)?;
            let cost = buy.price * q;
            let sell = lots.get_mut(&s).filter(|l| !l.buy).ok_or(invalid)?;
            let sell_fee = sell.consume(q)?;
            let gross = sell.price * q - cost;
            let fees = (buy_fee + sell_fee) * SCALE;
            let net = gross - fees;
            let paid = cost + buy_fee * SCALE;
            let bp = (net.abs() * 10_000 + paid / 2) / paid * net.signum();
            stats.merge(&Stats {
                count: 1,
                wins: usize::from(net > 0),
                gross,
                fees,
            })?;
            pairs.push((
                b,
                s,
                fixed(q, 6),
                fixed(buy_fee, 6),
                fixed(sell_fee, 6),
                fixed(gross, 12),
                fixed(net, 12),
                fixed(bp, 2),
            ));
            Ok(())
        };
    if let Some(selections) = manual {
        let mut seen = HashSet::new();
        for (b, s, q) in selections {
            if !seen.insert((b, s)) {
                return Err("同一买卖组合请合并数量后填写");
            }
            pair(&mut lots, b, s, units(&q)?)?;
        }
    } else {
        let mut pending: Vec<i64> = vec![];
        for &id in &ids {
            while let Some(&prev) = pending.last() {
                if lots[&id].buy == lots[&prev].buy {
                    break;
                }
                let q = lots[&id].left.min(lots[&prev].left);
                let (b, s) = if lots[&id].buy {
                    (id, prev)
                } else {
                    (prev, id)
                };
                pair(&mut lots, b, s, q)?;
                if lots[&prev].left == 0 {
                    pending.pop();
                }
                if lots[&id].left == 0 {
                    break;
                }
            }
            if lots[&id].left > 0 {
                pending.push(id);
            }
        }
    }
    let unmatched = ids
        .into_iter()
        .filter(|id| lots[id].left > 0)
        .map(|id| (id, fixed(lots[&id].left, 6)))
        .collect();
    Ok(((pairs, unmatched, None), stats))
}

pub fn report(groups: Vec<Group>) -> Result<Report, &'static str> {
    let mut total = Stats::default();
    let mut days = Vec::with_capacity(groups.len());
    for group in groups {
        match one_day(group) {
            Ok((day, stats)) => {
                total.merge(&stats)?;
                days.push(day);
            }
            // Never silently substitute automatic matches for invalid manual choices.
            Err(reason) => days.push((vec![], vec![], Some(reason.into()))),
        }
    }
    let net = total.gross.checked_sub(total.fees).ok_or(OVERFLOW)?;
    Ok((
        days,
        (
            total.count,
            total.wins,
            fixed(total.gross, 12),
            fixed(total.fees, 12),
            fixed(net, 12),
        ),
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    fn fill(id: i64, buy: bool, q: &str, p: &str, f: &str) -> Fill {
        (id, buy, q.into(), p.into(), f.into())
    }
    #[test]
    fn nearest_and_override() {
        let rows = vec![
            fill(1, true, "10", "60", "1"),
            fill(2, true, "10", "50", "1"),
            fill(3, false, "10", "51", "2"),
        ];
        let (days, sum) = report(vec![(rows.clone(), None)]).unwrap();
        assert_eq!(days[0].0[0].0, 2);
        assert_eq!(sum, (1, 1, "10.00".into(), "3.00".into(), "7.00".into()));
        let (_, sum) = report(vec![(rows, Some(vec![(1, 3, "10".into())]))]).unwrap();
        assert_eq!(sum.4, "-93.00");
    }
    #[test]
    fn sell_first_partial_conserves_fees() {
        let rows = vec![
            fill(1, false, "3", "10", "1"),
            fill(2, true, "1", "9", "0"),
            fill(3, true, "1", "9", "0"),
            fill(4, true, "1", "9", "0"),
        ];
        let (days, sum) = report(vec![(rows, None)]).unwrap();
        assert_eq!(days[0].0[1].4, "0.333334");
        assert_eq!(sum.3, "1.00");
        assert_eq!(sum.4, "2.00");
    }
    #[test]
    fn invalid_group_never_counted() {
        let rows = vec![
            fill(1, true, "1", "5", "0"),
            fill(2, false, "1", "5", "0"),
            fill(3, false, "1", "5", "0"),
        ];
        for pairs in [
            vec![(1, 2, "1".into()), (1, 3, "1".into())],
            vec![(1, 2, "0".into())],
            vec![(2, 1, "1".into())],
            vec![(1, 5, "1".into())],
        ] {
            let (days, sum) = report(vec![(rows.clone(), Some(pairs))]).unwrap();
            assert!(days[0].2.is_some());
            assert_eq!(sum.0, 0);
        }
    }
}
