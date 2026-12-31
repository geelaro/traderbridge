//! Research-only VIX rules. No live trading thresholds or order side effects.
use pios_types::{Money, RiskPercent};

pub(crate) fn crosses(a:u128,b:u128,t:u128)->bool { a>=t && b<t }

fn price(v: &Option<String>) -> Result<Option<u128>, &'static str> {
    v.as_deref()
        .map(|s| {
            let n = s.parse::<Money>()?.units();
            if n == 0 {
                Err("收盘必须为正")
            } else {
                Ok(n)
            }
        })
        .transpose()
}
fn ratio(a: u128, b: u128) -> f64 {
    a as f64 / b as f64 - 1.
}
pub type Market = (
    Vec<u8>,
    Vec<Option<f64>>,
    Vec<Option<f64>>,
    Option<f64>,
    Option<f64>,
);
pub fn market(vix: &[Option<String>], spy: &[Option<String>]) -> Result<Market, &'static str> {
    if vix.len() != spy.len() || vix.len() < 2 || vix.len() > 20000 {
        return Err("交易日序列长度无效");
    }
    let v = vix.iter().map(price).collect::<Result<Vec<_>, _>>()?;
    let s = spy.iter().map(price).collect::<Result<Vec<_>, _>>()?;
    let n = v.len();
    let mut stages = vec![];
    if let (Some(a), Some(b)) = (v[n - 2], v[n - 1]) {
        for level in [20u8, 16] {
            let threshold = level as u128 * 1_000_000;
            if crosses(a,b,threshold) {
                stages.push(level);
            }
        }
    }
    let changes = [1, 5, 20].map(|k| {
        let range = &v[n.checked_sub(k + 1)?..];
        if range.contains(&None) {
            return None;
        }
        Some(ratio(v[n - 1]?, range[0]?))
    });
    let ranks = [252, 756, 1260].map(|k| {
        let range = &v[n.checked_sub(k)?..];
        if range.contains(&None) {
            return None;
        }
        Some(range.iter().filter(|x| **x <= v[n - 1]).count() as f64 / k as f64)
    });
    let ma = if n >= 200 && !s[n - 200..].contains(&None) {
        Some(ratio(
            s[n - 1].unwrap() * 200,
            s[n - 200..].iter().flatten().sum(),
        ))
    } else {
        None
    };
    let drawdown = s[n - 1]
        .zip(s.iter().flatten().max())
        .map(|(a, b)| ratio(a, *b));
    Ok((stages, changes.to_vec(), ranks.to_vec(), ma, drawdown))
}

// capital, gross exposure, financing, available cash before freezes, pending,
// frozen, stress, tactical position, account debt, sale, cost. All in one currency.
pub fn simulate(fields: &[String], stress_pct: &str) -> Result<Vec<Vec<String>>, &'static str> {
    let values = fields
        .iter()
        .map(|s| s.parse::<Money>().map(|x| x.units()))
        .collect::<Result<Vec<_>, _>>()?;
    let &[capital, gross, debt, cash, pending, frozen, loss, position, loan, sale, cost] =
        values.as_slice()
    else {
        return Err("模拟参数不完整");
    };
    if capital == 0
        || loan > debt
        || position > gross
        || sale == 0
        || sale > position
        || cost >= sale
        || cost >= capital
    {
        return Err("请核对净资产、分户融资、主动仓市值、减仓额与费用");
    }
    let cut = stress_pct
        .parse::<RiskPercent>()?
        .budget(Money::from_units(sale)?)
        .units();
    if cut > loss {
        return Err("压力损失口径不一致");
    }
    let available = cash
        .checked_sub(pending + frozen)
        .ok_or("现金不足以覆盖冻结和在途占用")?;
    let proceeds = sale - cost;
    let mut rows = vec![];
    for (sold, fee, paid, reduction) in [
        (0, 0, 0, 0),
        (sale, cost, loan.min(proceeds), cut),
        (sale, cost, 0, cut),
    ] {
        let free = available + sold - fee - paid;
        let mut row = [
            gross + pending - sold,
            debt - paid,
            free,
            loss - reduction,
            fee,
            paid,
        ]
        .map(Money::from_units)
        .into_iter()
        .collect::<Result<Vec<_>, _>>()?
        .iter()
        .map(ToString::to_string)
        .collect::<Vec<_>>();
        row.push(format!("{:.4}", free as f64 * 100. / capital as f64));
        rows.push(row);
    }
    Ok(rows)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn crossings() {
        for (a, b, expected) in [
            (21, 20, vec![]),
            (20, 19, vec![20]),
            (17, 15, vec![16]),
            (21, 15, vec![20, 16]),
            (15, 14, vec![]),
            (14, 16, vec![]),
        ] {
            let v = [Some(a.to_string()), Some(b.to_string())];
            assert_eq!(market(&v, &v).unwrap().0, expected);
        }
        let mut v = vec![Some("21".to_string()); 1260];
        v[1259] = Some("15".into());
        let r = market(&v, &v).unwrap();
        assert_eq!(r.2[2], Some(1. / 1260.));
        assert!(r.3.unwrap() < 0.);
        v[1258] = None;
        let r = market(&v, &v).unwrap();
        assert!(r.0.is_empty() && r.1[1].is_none() && r.2[0].is_none() && r.3.is_none());
    }
    #[test]
    fn allocate_once() {
        let mut f = [1000, 900, 100, 200, 40, 10, 110, 300, 60, 100, 2].map(|x| x.to_string());
        let r = simulate(&f, "10").unwrap();
        assert_eq!(
            r[1],
            [
                "840.000000",
                "40.000000",
                "188.000000",
                "100.000000",
                "2.000000",
                "60.000000",
                "18.8000"
            ]
        );
        assert_eq!(r[2][2], "248.000000");
        f[5] = "170".into();
        assert!(simulate(&f, "10").is_err());
    }
}
