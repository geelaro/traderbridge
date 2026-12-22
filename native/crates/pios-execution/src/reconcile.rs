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
    Ok(Check {
        duplicates: batch.len() - accepted.len(),
        accepted,
        gaps,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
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
