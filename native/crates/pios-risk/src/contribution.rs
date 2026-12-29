//! Long-only holdings at fixed snapshot weights. Residual cash has zero price return.
use pios_types::Money;

pub struct Risk {
    pub weights: Vec<f64>,
    pub variance: f64,
    pub volatilities: Vec<f64>,
    pub correlations: Vec<Vec<Option<f64>>>,
    pub shares: Vec<f64>,
}

fn dot(a: &[f64], b: &[f64]) -> f64 {
    a.iter().zip(b).map(|(x, y)| x * y).sum()
}

fn decompose(weights: Vec<f64>, centered: &[Vec<f64>]) -> Result<Risk, &'static str> {
    let mut portfolio = vec![0.; centered[0].len()];
    for (w, row) in weights.iter().zip(centered) {
        for (p, r) in portfolio.iter_mut().zip(row) {
            *p += w * r;
        }
    }
    let annual = 252. / (portfolio.len() - 1) as f64;
    let norms: Vec<_> = centered.iter().map(|r| dot(r, r).sqrt()).collect();
    let scale: f64 = weights.iter().zip(&norms).map(|(w, n)| w * n).sum();
    let total = dot(&portfolio, &portfolio);
    if !total.is_finite() || total.sqrt() <= scale * 1e-12 {
        return Err("组合方差为零或数值不稳定");
    }
    let shares: Vec<_> = weights
        .iter()
        .zip(centered)
        .map(|(w, r)| w * dot(r, &portfolio) / total)
        .collect();
    if (shares.iter().sum::<f64>() - 1.).abs() > 1e-8 {
        return Err("风险贡献合计异常");
    }
    let correlations = centered
        .iter()
        .zip(&norms)
        .map(|(a, x)| {
            centered
                .iter()
                .zip(&norms)
                .map(|(b, y)| {
                    let denom = x * y;
                    (denom > 0.).then(|| (dot(a, b) / denom).clamp(-1., 1.))
                })
                .collect()
        })
        .collect();
    Ok(Risk {
        weights,
        variance: total * annual,
        shares,
        correlations,
        volatilities: norms.iter().map(|n| n * annual.sqrt()).collect(),
    })
}

pub fn calculate(
    capital: &str,
    values: &[String],
    prices: &[Vec<String>],
    window: usize,
) -> Result<Risk, &'static str> {
    let nav = capital.parse::<Money>()?.units();
    if nav == 0
        || values.is_empty()
        || values.len() > 256
        || values.len() != prices.len()
        || !matches!(window, 20 | 60)
    {
        return Err("请核对净资产、窗口和标的数量（1 至 256）");
    }
    let mut weights = Vec::new();
    let mut centered = Vec::new();
    for (amount, row) in values.iter().zip(prices) {
        let value = amount.parse::<Money>()?.units();
        if value == 0 || row.len() != window + 1 {
            return Err("持仓市值为零或行情样本不足");
        }
        weights.push(value as f64 / nav as f64);
        let marks = row
            .iter()
            .map(|s| s.parse::<Money>().map(|m| m.units()))
            .collect::<Result<Vec<_>, _>>()?;
        if marks.contains(&0) {
            return Err("收盘价必须为正");
        }
        let mut returns: Vec<_> = marks
            .windows(2)
            .map(|p| (p[1] as i128 - p[0] as i128) as f64 / p[0] as f64)
            .collect();
        let mean = returns.iter().sum::<f64>() / window as f64;
        let constant = returns.iter().all(|r| *r == returns[0]);
        for r in &mut returns {
            *r = if constant { 0. } else { *r - mean };
        }
        centered.push(returns);
    }
    decompose(weights, &centered)
}

pub struct CandidateRisk {
    pub volatility: f64,
    pub headroom: Option<f64>,
    pub contribution: Option<f64>,
}

pub fn candidate_risk(
    capital: &str,
    values: &[String],
    prices: &[Vec<String>],
    window: usize,
    candidate: Option<usize>,
    limit: Option<&str>,
) -> Result<CandidateRisk, &'static str> {
    let cap = limit
        .map(str::parse::<pios_types::RiskPercent>)
        .transpose()?
        .map(|p| p.ppm() as f64 / 1_000_000.);
    let risk = calculate(capital, values, prices, window)?;
    let volatility = risk.variance.sqrt();
    let contribution = candidate
        .map(|i| risk.shares.get(i).copied().ok_or("候选标的索引无效"))
        .transpose()?;
    Ok(CandidateRisk {
        volatility,
        headroom: cap.map(|c| c - volatility),
        contribution,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn plan_example_and_hedge() {
        let scale = (2.0_f64 / 252.).sqrt();
        let a = vec![0.3 * scale, 0., 0.];
        let b = vec![0.36 * scale, 0.48 * scale, 0.];
        let r = decompose(vec![0.5, 0.5], &[a, b]).unwrap();
        assert!((r.variance - 0.1665).abs() < 1e-12);
        assert!((r.shares[0] - 11. / 37.).abs() < 1e-12);
        assert!((r.correlations[0][1].unwrap() - 0.6).abs() < 1e-12);
        let hedge = decompose(vec![0.5, 0.5], &[vec![1., -1.], vec![-2., 2.]]).unwrap();
        assert_eq!(hedge.shares, vec![-1., 2.]);
    }
    #[test]
    fn candidate_budget() {
        let marks = vec![(0..=20).map(|i| (100 + i % 2).to_string()).collect()];
        let run = |amount: &str| {
            candidate_risk("1000", &[amount.into()], &marks, 20, Some(0), Some("10")).unwrap()
        };
        let before = run("500");
        let after = run("700");
        assert!(before.headroom.unwrap() > 0. && after.headroom.unwrap() < 0.);
        assert!((after.volatility / before.volatility - 1.4).abs() < 1e-10);
        assert!((after.contribution.unwrap() - 1.).abs() < 1e-12);
        assert!(candidate_risk("1000", &["500".into()], &marks, 20, Some(1), None).is_err());
    }
    #[test]
    fn no_variance_or_invalid_window() {
        for n in [19, 20, 60] {
            assert!(calculate("100", &["50".into()], &[vec!["10".into(); n + 1]], n).is_err());
        }
    }
}
