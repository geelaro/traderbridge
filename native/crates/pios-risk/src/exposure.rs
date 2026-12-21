//! One level of long ETF holdings. Input amounts are already in the portfolio currency.
use pios_types::{Money, RiskPercent};
use std::collections::{BTreeMap, BTreeSet};

pub type Holdings = BTreeMap<String, Vec<(String, Option<RiskPercent>)>>;
pub type Tags = BTreeMap<String, [Vec<String>; 5]>;
pub const DIMENSIONS: [&str; 6] = ["symbol", "industry", "region", "currency", "ai", "factor"];

#[derive(Default, Debug, PartialEq)]
pub struct Split {
    pub direct: u128,
    pub indirect: u128,
}

impl Split {
    pub fn total(&self) -> u128 {
        self.direct + self.indirect
    }
}

#[derive(Default, Debug, PartialEq)]
pub struct Report {
    pub securities: u128,
    pub funds: u128,
    pub residuals: BTreeMap<String, u128>,
    pub groups: [BTreeMap<Option<String>, Split>; 6],
}

// Ratio in percentage points with four decimal places. Money is bounded below 10^26 units.
pub fn percent(value: u128, base: u128) -> Option<String> {
    let scaled = value.checked_mul(1_000_000)?.checked_div(base)?;
    Some(format!("{}.{:04}", scaled / 10_000, scaled % 10_000))
}

pub fn calculate(
    positions: Vec<(String, Money)>,
    funds: Holdings,
    tags: Tags,
) -> Result<Report, &'static str> {
    let mut report = Report::default();
    let mut balances = BTreeMap::new();
    for (name, amount) in positions {
        report.securities += amount.units();
        Money::from_units(report.securities)?;
        *balances.entry(name).or_insert(0u128) += amount.units();
    }
    let mut stocks = BTreeMap::<String, Split>::new();
    for (name, amount) in balances {
        if !funds.contains_key(&name) {
            stocks.entry(name).or_default().direct = amount;
        } else {
            report.funds += amount;
            report.residuals.insert(name, amount);
        }
    }
    for (fund, mut components) in funds {
        let remaining = report.residuals.get(&fund).ok_or("基金不在估值中")?;
        let value = Money::from_units(*remaining)?;
        let mut cumulative = 0;
        let mut allocated = 0;
        components.sort_by(|a, b| a.0.cmp(&b.0));
        let mut previous = None;
        for (symbol, weight) in &components {
            if previous == Some(symbol) {
                return Err("基金成分重复");
            }
            if report.residuals.contains_key(symbol) {
                return Err("不支持嵌套基金或自引用");
            }
            previous = Some(symbol);
            let Some(weight) = weight else { continue };
            cumulative += weight.ppm();
            if cumulative > 1_000_000 {
                return Err("基金权重合计超过 100%");
            }
            let next = value.units() * cumulative / 1_000_000;
            stocks.entry(symbol.clone()).or_default().indirect += next - allocated;
            allocated = next;
        }
        report.residuals.insert(fund, value.units() - allocated);
    }
    let unknown: u128 = report.residuals.values().sum();
    for group in &mut report.groups {
        group.entry(None).or_default().indirect = unknown;
    }
    for (symbol, split) in stocks {
        if split.total() == 0 {
            continue;
        }
        for (index, group) in report.groups.iter_mut().enumerate().skip(1) {
            let labels = tags
                .get(&symbol)
                .map(|t| t[index - 1].as_slice())
                .unwrap_or_default();
            let mut keys = BTreeSet::new();
            for label in labels {
                if label.trim().is_empty() || !keys.insert(Some(label.clone())) {
                    return Err("分类为空或重复");
                }
            }
            if keys.is_empty() {
                keys.insert(None);
            }
            if index != 5 && keys.len() > 1 {
                return Err("仅共同因子允许多项分类");
            }
            for key in keys {
                let row = group.entry(key).or_default();
                row.direct += split.direct;
                row.indirect += split.indirect;
            }
        }
        report.groups[0].insert(Some(symbol), split);
    }
    Ok(report)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn sample(weights: &[(&str, Option<&str>)]) -> Result<Report, &'static str> {
        let mut tags = Tags::new();
        tags.insert(
            "NVDA".into(),
            [
                vec!["芯片".into()],
                vec![],
                vec![],
                vec![],
                vec!["成长".into(), "科技".into()],
            ],
        );
        calculate(
            vec![
                ("NVDA".into(), "1000".parse()?),
                ("ETF".into(), "3000".parse()?),
                ("ETF".into(), "2000".parse()?),
            ],
            BTreeMap::from([(
                "ETF".into(),
                weights
                    .iter()
                    .map(|(s, w)| (s.to_string(), w.map(|n| n.parse().unwrap())))
                    .collect(),
            )]),
            tags,
        )
    }
    #[test]
    fn overlap() {
        let r = sample(&[("NVDA", Some("8"))]).unwrap();
        let nv = &r.groups[0][&Some("NVDA".into())];
        assert_eq!((nv.direct, nv.indirect), (1_000_000_000, 400_000_000));
        assert_eq!(percent(nv.total(), 10_000_000_000).unwrap(), "14.0000");
        assert_eq!(r.residuals["ETF"], 4_600_000_000);
        for g in &r.groups[..5] {
            assert_eq!(g.values().map(Split::total).sum::<u128>(), r.securities);
        }
        assert_eq!(r.groups[5][&Some("成长".into())], *nv);
        assert_eq!(percent(1, 0), None);
    }
    #[test]
    fn missing_and_invalid() {
        assert_eq!(
            sample(&[("NVDA", None)]).unwrap().residuals["ETF"],
            5_000_000_000
        );
        for rows in [
            [("A", Some("80")), ("B", Some("21"))],
            [("A", None), ("A", Some("1"))],
            [("ETF", Some("1")), ("B", None)],
        ] {
            assert!(sample(&rows).is_err());
        }
    }
}
