//! End-of-day external flows. Money is signed millionths, only rates use f64.
use pios_types::Money;

pub fn signed(value: i128) -> Result<String, &'static str> {
    let sign = if value < 0 { "-" } else { "" };
    Ok(format!(
        "{sign}{}",
        Money::from_units(value.unsigned_abs())?
    ))
}

pub fn units(raw: &str) -> Result<i128, &'static str> {
    let magnitude = raw
        .strip_prefix('-')
        .unwrap_or(raw)
        .parse::<Money>()?
        .units() as i128;
    Ok(if raw.starts_with('-') {
        -magnitude
    } else {
        magnitude
    })
}

pub struct Point {
    pub day: u32,
    pub nav: Option<i128>,
    pub flow: i128,
    pub benchmark: Option<Money>,
}

#[derive(Default)]
pub struct Summary {
    pub profit: String,
    pub net_flow: String,
    pub twr: Option<f64>,
    pub annual_mwr: Option<f64>,
    pub benchmark: Option<f64>,
    pub excess: Option<f64>,
    pub drawdown: Option<f64>,
    pub volatility: Option<f64>,
    pub sharpe: Option<f64>,
    pub curve: Vec<(u32, Option<f64>, Option<f64>)>,
}

// Seek a constant annual return with nonnegative capital after every withdrawal.
// On this domain terminal wealth is monotone. Reject payout paths with no such root.
fn irr(points: &[Point], start: i128, end: i128) -> Option<f64> {
    let terminal = |log_rate: f64| {
        let mut balance = start as f64;
        for pair in points.windows(2) {
            let years = (pair[1].day - pair[0].day) as f64 / 365.;
            balance = balance * (log_rate * years).exp() + pair[1].flow as f64;
            if balance < 0. {
                return f64::NEG_INFINITY;
            }
        }
        balance
    };
    let (mut lo, mut hi) = (-25., 25.);
    let target = end as f64;
    if terminal(lo) > target || terminal(hi) < target {
        return None;
    }
    for _ in 0..96 {
        let mid = (lo + hi) / 2.;
        if terminal(mid) < target {
            lo = mid
        } else {
            hi = mid
        }
    }
    ((terminal(hi) - target).abs() <= (target * 1e-10).max(0.5)).then(|| hi.exp_m1())
}

pub fn evaluate(points: &[Point]) -> Result<Summary, &'static str> {
    if points.len() < 2 || points.windows(2).any(|p| p[1].day <= p[0].day) || points[0].flow != 0 {
        return Err("至少需要两个不同估值日，期初不得重复计入现金流");
    }
    let first = &points[0];
    let last = points.last().unwrap();
    let start = first.nav.filter(|n| *n > 0).ok_or("期初净值须为正")?;
    let end = last.nav.ok_or("缺少期末净值")?;
    let total = points
        .iter()
        .try_fold(0i128, |s, p| s.checked_add(p.flow))
        .ok_or("现金流溢出")?;
    let mut out = Summary {
        profit: signed(end - start - total)?,
        net_flow: signed(total)?,
        annual_mwr: if end > 0 {
            irr(points, start, end)
        } else {
            None
        },
        ..Default::default()
    };
    let mut growth = Some(1.);
    let mut peak: f64 = 1.;
    let mut worst: f64 = 0.;
    let mut returns = Vec::new();
    for (i, point) in points.iter().enumerate() {
        if i > 0 {
            growth = match (growth, points[i - 1].nav, point.nav) {
                (Some(g), Some(prev), Some(now)) if prev > 0 && now >= point.flow => {
                    let factor = (now - point.flow) as f64 / prev as f64;
                    let value: f64 = g * factor;
                    if !value.is_finite() {
                        return Err("收益超出范围");
                    }
                    peak = peak.max(value);
                    worst = worst.min(value / peak - 1.);
                    returns.push(factor - 1.);
                    Some(value)
                }
                _ => None,
            };
        }
        let relative = match (first.benchmark, point.benchmark) {
            (Some(a), Some(b)) if a.units() > 0 && b.units() > 0 => {
                Some(b.units() as f64 / a.units() as f64 - 1.)
            }
            _ => None,
        };
        out.curve
            .push((point.day, growth.map(|x| x - 1.), relative));
    }
    out.benchmark = out.curve.last().unwrap().2;
    out.twr = growth.map(|x| x - 1.);
    out.excess = out.twr.zip(out.benchmark).map(|(t, b)| t - b);
    out.drawdown = growth.map(|_| worst);
    let step = points[1].day - first.day;
    if growth.is_some()
        && returns.len() >= 2
        && points.windows(2).all(|p| p[1].day - p[0].day == step)
    {
        let n = returns.len() as f64;
        let mean = returns.iter().sum::<f64>() / n;
        let sigma = (returns.iter().map(|r| (r - mean).powi(2)).sum::<f64>() / (n - 1.)).sqrt();
        let scale = (365. / step as f64).sqrt();
        out.volatility = Some(sigma * scale);
        if sigma > 1e-14 {
            out.sharpe = Some(mean / sigma * scale);
        }
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn point(day: u32, nav: Option<i128>, flow: i128) -> Point {
        Point {
            day,
            nav,
            flow,
            benchmark: None,
        }
    }
    #[test]
    fn constant_return_with_deposit_and_withdrawal() {
        let mut rows = [
            point(0, Some(100), 0),
            point(365, Some(160), 50),
            point(730, Some(156), -20),
        ];
        let s = evaluate(&rows).unwrap();
        assert_eq!(s.profit, "0.000026");
        assert!((s.annual_mwr.unwrap() - 0.10).abs() < 1e-12);
        assert!((s.twr.unwrap() - 0.21).abs() < 1e-12);
        assert_eq!(s.sharpe, None);
        rows[1].nav = None;
        let s = evaluate(&rows).unwrap();
        assert!(s.twr.is_none() && s.drawdown.is_none() && s.annual_mwr.is_some());
    }
    #[test]
    fn invalid_dates_and_impossible_yield() {
        assert!(evaluate(&[point(1, Some(10), 0), point(1, Some(20), 0)]).is_err());
        let s = evaluate(&[point(1, Some(10), 0), point(366, Some(1), 5)]).unwrap();
        assert_eq!(s.annual_mwr, None);
        assert_eq!(s.twr, None);
    }
}

pub fn sum(parts: &[String]) -> Result<i128, &'static str> {
    parts.iter().try_fold(0i128, |s, part| {
        s.checked_add(units(part)?).ok_or("金额合计溢出")
    })
}

pub struct Attribution {
    pub wins: usize,
    pub losses: usize,
    pub count: usize,
    pub avg_win: Option<String>,
    pub avg_loss: Option<String>,
    pub expectancy: Option<String>,
    pub turnover: Option<f64>,
    pub residual: String,
    pub costs: String,
}

fn average(total: i128, count: usize) -> Result<Option<String>, &'static str> {
    if count == 0 {
        return Ok(None);
    }
    let count = count as i128;
    signed((total + total.signum() * (count / 2)) / count).map(Some)
}

pub fn attribution(
    profit: &str,
    contributions: &[String],
    fees: &[String],
    sales: &[String],
    notionals: &[String],
    nav: &[String],
) -> Result<Attribution, &'static str> {
    let realized = sales
        .iter()
        .map(|s| units(s))
        .collect::<Result<Vec<_>, _>>()?;
    let wins = realized.iter().filter(|v| **v > 0).count();
    let losses = realized.iter().filter(|v| **v < 0).count();
    let positive = realized.iter().copied().filter(|v| *v > 0).sum::<i128>();
    let negative = realized.iter().copied().filter(|v| *v < 0).sum::<i128>();
    let value = sum(nav)?;
    let traded = sum(notionals)?;
    Ok(Attribution {
        wins,
        losses,
        count: sales.len(),
        avg_win: average(positive, wins)?,
        avg_loss: average(negative, losses)?,
        expectancy: average(positive + negative, sales.len())?,
        turnover: if value > 0 {
            Some(traded as f64 * nav.len() as f64 / (2. * value as f64))
        } else {
            None
        },
        residual: signed(units(profit)? - sum(contributions)?)?,
        costs: signed(sum(fees)?)?,
    })
}

/// Mean stated probability, realized frequency and Wilson 95% interval per scenario.
pub fn calibration(
    samples: Vec<([Money; 3], usize)>,
) -> Result<Vec<(f64, f64, f64, f64)>, &'static str> {
    if samples.is_empty() {
        return Ok(vec![]);
    }
    let n = samples.len() as f64;
    let mut totals = [0u128; 3];
    let mut actual = [0u64; 3];
    for (probabilities, index) in samples {
        if index >= 3 || probabilities.iter().map(|p| p.units()).sum::<u128>() != 100_000_000 {
            return Err("情景概率或实际分类无效");
        }
        actual[index] += 1;
        for (i, p) in probabilities.iter().enumerate() {
            totals[i] += p.units();
        }
    }
    let z = 1.959963984540054;
    let adj = z * z / n;
    Ok((0..3)
        .map(|i| {
            let rate = actual[i] as f64 / n;
            let center = (rate + adj / 2.) / (1. + adj);
            let half = z * ((rate * (1. - rate) + adj / 4.) / n).sqrt() / (1. + adj);
            (
                totals[i] as f64 / (1e8 * n),
                rate,
                (center - half).max(0.),
                (center + half).min(1.),
            )
        })
        .collect())
}
