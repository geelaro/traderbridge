//! Single-account, single-currency reconciliation. A snapshot is a check, never a fill.
use pios_types::Money;
use std::collections::BTreeMap;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Fill {
    pub reference: String,
    pub version: u32,
    pub symbol: String,
    pub at: u64,
    pub buy: bool,
    pub quantity: Money,
    pub price: Money,
    pub fee: Money,
}

pub struct Check {
    pub accepted: Vec<usize>,
    pub duplicates: usize,
    pub gaps: Vec<(String, String, String)>,
}

fn balances(rows: Vec<(String, Money)>) -> Result<BTreeMap<String, i128>, &'static str> {
    let mut result = BTreeMap::new();
    for (symbol, quantity) in rows {
        if symbol.is_empty() || result.insert(symbol, quantity.units() as i128).is_some() {
            return Err("快照标的为空或重复");
        }
    }
    Ok(result)
}

pub fn reconcile(
    opening: Vec<(String, Money)>,
    snapshot: Vec<(String, Money)>,
    history: &[Fill],
    batch: &[Fill],
    since: u64,
    as_of: u64,
) -> Result<Check, &'static str> {
    if since >= as_of {
        return Err("快照时间必须晚于期初");
    }
    let mut expected = balances(opening)?;
    let actual = balances(snapshot)?;
    let mut versions = BTreeMap::new();
    let mut accepted = vec![];
    for (i, fill) in history.iter().chain(batch.iter()).enumerate() {
        if fill.reference.is_empty()
            || fill.symbol.is_empty()
            || fill.version == 0
            || fill.at <= since
            || fill.at > as_of
            || fill.price.units() == 0
            || fill.quantity.units() == 0
        {
            return Err("成交编号、时间或数量价格无效");
        }
        let key = (&fill.reference, fill.version);
        if let Some(previous) = versions.insert(key, fill) {
            if previous != fill {
                return Err("同编号同版本成交内容冲突");
            }
        } else if i >= history.len() {
            accepted.push(i - history.len());
        }
    }
    // All revisions are retained. Only the most recent version affects the replay.
    let mut latest = BTreeMap::new();
    for ((reference, v), fill) in versions {
        let prior = latest.insert(reference, fill);
        if prior.map_or(0, |row| row.version) != v - 1 {
            return Err("成交版本不连续");
        }
    }
    for fill in latest.values() {
        let quantity = fill.quantity.units() as i128;
        let value = expected.entry(fill.symbol.clone()).or_default();
        *value = value
            .checked_add(if fill.buy { quantity } else { -quantity })
            .ok_or("持仓溢出")?;
    }
    Ok(Check {
        duplicates: batch.len() - accepted.len(),
        accepted,
        gaps: differences(expected, actual)?,
    })
}

pub type PositionGap = (String, String, String);

pub fn compare_positions(
    source: Vec<(String, Money)>,
    ledger: Vec<(String, Money)>,
) -> Result<Vec<PositionGap>, &'static str> {
    differences(balances(source)?, balances(ledger)?)
}

fn differences(
    mut expected: BTreeMap<String, i128>,
    actual: BTreeMap<String, i128>,
) -> Result<Vec<PositionGap>, &'static str> {
    for symbol in actual.keys() {
        expected.entry(symbol.clone()).or_default();
    }
    let mut gaps = vec![];
    for (symbol, units) in expected {
        let target = Money::from_units(units.try_into().map_err(|_| "回放后持仓为负")?)?;
        let observed = Money::from_units(*actual.get(&symbol).unwrap_or(&0) as u128)?;
        if target != observed {
            gaps.push((symbol, target.to_string(), observed.to_string()));
        }
    }
    Ok(gaps)
}

pub type FillGap = (Option<usize>, Option<usize>, Vec<&'static str>);

/// Both sides use the same local day ordinal for `at`. Never net offsetting trades.
pub fn compare_fills(source: &[Fill], ledger: &[Fill]) -> Result<Vec<FillGap>, &'static str> {
    let mut pairs: BTreeMap<&str, (Option<usize>, Option<usize>)> = BTreeMap::new();
    let mut revisions = BTreeMap::new();
    for (i, row) in source.iter().enumerate() {
        if row.version == 0 || revisions.insert((&row.reference, row.version), i).is_some() {
            return Err("来源成交版本重复或无效");
        }
    }
    for ((key, version), i) in revisions {
        let entry = pairs.entry(key).or_default();
        if entry.0.map_or(0, |index| source[index].version) != version - 1 {
            return Err("来源成交版本不连续");
        }
        entry.0 = Some(i);
    }
    for (i, row) in ledger.iter().enumerate() {
        if pairs
            .entry(&row.reference)
            .or_default()
            .1
            .replace(i)
            .is_some()
        {
            return Err("账本成交编号重复");
        }
    }
    let mut gaps = Vec::new();
    for (left, right) in pairs.into_values() {
        let mut fields = Vec::new();
        if let (Some(i), Some(j)) = (left, right) {
            let (a, b) = (&source[i], &ledger[j]);
            for (different, field) in [
                (a.symbol != b.symbol, "symbol"),
                (a.at != b.at, "day"),
                (a.buy != b.buy, "side"),
                (a.quantity != b.quantity, "quantity"),
                (a.price != b.price, "price"),
                (a.fee != b.fee, "fee"),
            ] {
                if different {
                    fields.push(field);
                }
            }
            if fields.is_empty() {
                continue;
            }
        }
        gaps.push((left, right, fields));
    }
    Ok(gaps)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn comparisons_keep_latest_revision_and_distinguish_missing_rows() {
        let a = Fill {
            reference: "x".into(),
            version: 1,
            symbol: "A".into(),
            at: 1,
            buy: true,
            quantity: "2".parse().unwrap(),
            price: "3".parse().unwrap(),
            fee: "0".parse().unwrap(),
        };
        let b = Fill {
            version: 2,
            at: 2,
            fee: "0.1".parse().unwrap(),
            ..a.clone()
        };
        let other = Fill {
            reference: "z".into(),
            ..a.clone()
        };
        let rows = [b, a.clone()];
        assert_eq!(
            compare_fills(&rows, &[a.clone(), other]).unwrap(),
            vec![
                (Some(0), Some(0), vec!["day", "fee"]),
                (None, Some(1), vec![])
            ]
        );
        assert!(compare_fills(&rows[..1], &[]).is_err());
        assert!(compare_fills(&[], &[a.clone(), a]).is_err());
    }

    #[test]
    fn corrects_instead_of_adding() {
        let fill = Fill {
            reference: "A".into(),
            version: 1,
            symbol: "GOOGL".into(),
            at: 10,
            buy: true,
            quantity: "1".parse().unwrap(),
            price: "20".parse().unwrap(),
            fee: "0".parse().unwrap(),
        };
        let corrected = Fill {
            version: 2,
            quantity: "1.5".parse().unwrap(),
            ..fill.clone()
        };
        let rows = [corrected.clone(), fill.clone(), fill.clone()];
        let result = reconcile(vec![], vec![], &[], &rows, 1, 10).unwrap();
        assert_eq!(result.duplicates, 1);
        assert_eq!(result.gaps[0].1, "1.500000");
        assert!(reconcile(vec![], vec![], &[], &[corrected], 1, 10).is_err());
        assert!(reconcile(vec![], vec![], &[], &[fill], 1, 9).is_err());
    }
}

/// Live positions are signed whole shares; partial cancellations use executed shares only.
pub fn position_after_fill(before: i64, side: &str, filled: i64) -> Result<i64, &'static str> {
    if filled <= 0 {
        return Err("成交数量必须为正");
    }
    match side {
        "BUY" => before.checked_add(filled),
        "SELL" => before.checked_sub(filled),
        _ => return Err("未知成交方向"),
    }
    .ok_or("成交后持仓数量溢出")
}

#[test]
fn live_position_handles_covers_and_partial_exits() {
    assert_eq!(position_after_fill(-12, "BUY", 7), Ok(-5));
    assert_eq!(position_after_fill(12, "SELL", 7), Ok(5));
    assert!(position_after_fill(i64::MAX, "BUY", 1).is_err());
    assert!(position_after_fill(10, "SELL", 0).is_err());
    assert!(position_after_fill(0, "UNKNOWN", 1).is_err());
}
