//! Replay one manual ledger in immutable entry order. Days are calendar ordinals.
use pios_types::Money;
use std::collections::HashMap;

// Entry id, canonical symbol, day, kind, quantity, price, separately charged fee.
pub type Entry = (i64, String, u32, String, String, String, String);
const INVALID: &str = "持仓周期流水无效";
const OVERFLOW: &str = "持仓周期金额超出范围";
const SCALE: i128 = 1_000_000;

#[derive(Debug, Default)]
pub struct Cycle {
    pub symbol: String,
    pub ids: Vec<i64>,
    pub opened: u32,
    pub last: u32,
    pub quantity: i128,
}

fn units(text: &str) -> Result<i128, &'static str> {
    Ok(text.parse::<Money>()?.units() as i128)
}

pub fn replay(entries: Vec<Entry>) -> Result<Vec<Cycle>, &'static str> {
    let mut cycles: Vec<Cycle> = Vec::new();
    let mut latest: HashMap<String, usize> = HashMap::new();
    let mut previous_id = 0;
    for (id, symbol, day, kind, shares, price, fee) in entries {
        if id <= previous_id || symbol.trim().is_empty() || !(1..=3652059).contains(&day) {
            return Err(INVALID);
        }
        previous_id = id;
        let previous = latest.get(&symbol).map(|&i| &cycles[i]);
        if previous.is_some_and(|c| c.last > day) {
            return Err("流水交易日倒序");
        }
        let index = match latest.get(&symbol) {
            Some(&i) if cycles[i].quantity > 0 || cycles[i].last == day => i,
            _ => {
                let i = cycles.len();
                latest.insert(symbol.clone(), i);
                cycles.push(Cycle {
                    symbol,
                    opened: day,
                    ..Cycle::default()
                });
                i
            }
        };
        let cycle = &mut cycles[index];
        let (q, p, f) = (units(&shares)?, units(&price)?, units(&fee)?);
        if q == 0 || (kind != "split" && p == 0) {
            return Err(INVALID);
        }
        let held = cycle.quantity;
        cycle.quantity = match kind.as_str() {
            "opening" if held == 0 => q,
            "buy" => held.checked_add(q).ok_or(OVERFLOW)?,
            "sell" if held >= q => held - q,
            "split" if held > 0 && q != SCALE && p == 0 && f == 0 => {
                let adjusted = held.checked_mul(q).ok_or(OVERFLOW)?;
                if adjusted % SCALE != 0 || adjusted / SCALE >= 1_000_000_000 * SCALE {
                    return Err(INVALID);
                }
                adjusted / SCALE
            }
            _ => return Err(INVALID),
        };
        cycle.ids.push(id);
        cycle.last = day;
    }
    Ok(cycles)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn row(id: i64, s: &str, day: u32, k: &str, q: &str) -> Entry {
        (
            id,
            s.into(),
            day,
            k.into(),
            q.into(),
            if k == "split" { "0" } else { "10" }.into(),
            "0".into(),
        )
    }

    #[test]
    fn intraday_reopens_and_interleaved_symbols() {
        let rows = vec![
            row(1, "A", 1, "opening", "3"),
            row(2, "B", 7, "buy", "1"),
            row(3, "A", 2, "buy", "1"),
            row(4, "A", 2, "sell", "2"),
            row(5, "A", 2, "sell", "2"),
            row(6, "A", 2, "buy", "0.25"),
            row(7, "B", 9, "sell", "1"),
            row(8, "A", 2, "sell", "0.25"),
            row(9, "A", 2, "buy", "5"),
            row(10, "A", 2, "sell", "5"),
            row(12, "A", 3, "buy", "1"),
        ];
        let c = replay(rows.clone()).unwrap();
        assert_eq!(c.len(), 3);
        assert_eq!(c[0].ids, [1, 3, 4, 5, 6, 8, 9, 10]);
        assert_eq!((c[0].opened, c[0].last, c[0].quantity), (1, 2, 0));
        assert_eq!(c[1].ids, [2, 7]);
        assert_eq!(c[2].ids, [12]);
        assert_eq!(replay(rows[..5].to_vec()).unwrap()[0].quantity, 0);
        assert_eq!(replay(rows[..9].to_vec()).unwrap()[0].quantity, 5 * SCALE);
        let mut edited = rows;
        edited[10].2 = 2;
        assert_eq!(replay(edited).unwrap().len(), 2);
    }

    #[test]
    fn reject_invalid_order_and_inventory() {
        let a = row(1, "A", 2, "buy", "1");
        for bad in [
            row(1, "A", 2, "buy", "1"),
            row(2, "A", 1, "buy", "1"),
            row(2, "A", 2, "sell", "2"),
            row(2, "A", 2, "opening", "1"),
        ] {
            assert!(replay(vec![a.clone(), bad]).is_err());
        }
        let split = replay(vec![a, row(2, "A", 3, "split", "2")]).unwrap();
        assert_eq!(split[0].quantity, 2 * SCALE);
    }
}
