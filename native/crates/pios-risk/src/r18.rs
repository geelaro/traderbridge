//! R18 offline, single-currency engine. Amounts in micro USD, rates in bp or percent.
use std::collections::BTreeMap;
type N = i128;
const M: N = 1_000_000;
const CAPITAL: N = 100000 * M;
pub type Bar = (N, N, Option<N>, N, Option<N>, N, N, N);
pub type Initial = (N, N, N, N, N, N);
pub type Row = BTreeMap<&'static str, N>;
pub type Stats = BTreeMap<&'static str, Option<f64>>;
type Res<T> = Result<T, &'static str>;

fn ceil(n: N, d: N) -> N {
    (n + d - 1) / d
}
fn fees(n: N, c: [N; 5]) -> [N; 3] {
    [c[0], c[1], c[2]].map(|b| ceil(n * b, 10000))
}
fn total(n: N, c: [N; 5]) -> N {
    fees(n, c).iter().sum()
}
fn afford(cash: N, p: N, c: [N; 5]) -> N {
    let mut q = cash * 10000 / (p * (10000 + c[0] + c[1] + c[2]));
    while q > 0 && q * p + total(q * p, c) > cash {
        q -= 1
    }
    q
}
pub fn buffer(n: N, b: N, fee: N, blocked: bool) -> bool {
    !blocked && b >= 0 && fee >= 0 && b.checked_add(fee).is_some_and(|t| n > t)
}
fn mean(x: &[f64]) -> f64 {
    x.iter().sum::<f64>() / x.len() as f64
}
fn sd(x: &[f64]) -> Option<f64> {
    if x.len() < 2 {
        return None;
    }
    if x.iter().all(|v| *v == x[0]) {
        return Some(0.);
    }
    let m = mean(x);
    Some((x.iter().map(|v| (v - m).powi(2)).sum::<f64>() / (x.len() - 1) as f64).sqrt())
}
fn vol(b: &[Bar]) -> Option<f64> {
    if b.len() < 21 {
        return None;
    }
    let r: Vec<_> = b[b.len() - 21..]
        .windows(2)
        .map(|w| w[1].3 as f64 * w[1].5 as f64 / w[0].3 as f64 - 1.)
        .collect();
    Some(sd(&r)? * 252f64.sqrt())
}
fn record_close(history: &mut Vec<N>, close: N, split: N) -> Res<()> {
    if split > 1 {
        for x in history.iter_mut().rev().take(500) {
            *x = (*x + split / 2) / split;
            if *x == 0 {
                return Err("split precision");
            }
        }
    }
    history.push(close);
    Ok(())
}

// Find the smallest sale whose net proceeds cover the debt. Each
// component rounds once per fill. At most three micros of rounding loss.
fn repayment_quantity(debt: N, p: N, c: [N; 5], available: N) -> N {
    let rate = 10000 - c[0] - c[1] - c[2];
    let mut q = ceil(debt * 10000, p * rate);
    while q <= available && q * p - total(q * p, c) < debt {
        q += 1
    }
    q
}

pub fn replay(
    b: Vec<Bar>,
    start: usize,
    arm: &str,
    lever: bool,
    c: [N; 5],
    params: [N; 9],
    initial: Option<Initial>,
    tr: bool,
) -> Res<Vec<Row>> {
    let [hi, lo, target, confirm, cool, bp, window, maxvol, delay] = params;
    if start >= b.len()
        || b.len() > 20000
        || !matches!(
            arm,
            "P0" | "B0" | "B1" | "B2" | "B2hold" | "B3" | "B4" | "B5p" | "B6"
        )
        || c.iter().any(|x| !(0..=500).contains(x))
        || params.iter().any(|x| !(0..=500).contains(x))
        || window == 0
        || delay > 2
        || hi <= lo
        || target > 100
    {
        return Err("invalid experiment");
    }
    for (i, &(d, mo, o, p, v, split, div, pay)) in b.iter().enumerate() {
        if !(0..4000000).contains(&d)
            || !(1..=12).contains(&mo)
            || (i > 0 && (d <= b[i - 1].0 || d - b[i - 1].0 > 30))
            || [Some(p), o, v]
                .into_iter()
                .flatten()
                .any(|x| !(1..=M * M).contains(&x))
            || !(1..=100).contains(&split)
            || !(0..=M * M).contains(&div)
            || (div > 0 && (tr || pay < d))
        {
            return Err("invalid bars or duplicate dividend");
        }
    }
    let p = b[start].3;
    let loan = if lever && !matches!(arm, "B1" | "B2" | "B2hold") {
        CAPITAL / 5
    } else {
        0
    };
    let desired = if matches!(arm, "B2" | "B2hold") {
        CAPITAL * 8 / 10
    } else {
        CAPITAL + loan
    };
    let qty = (desired / p).min(afford(CAPITAL + loan, p, c));
    let core0 = (CAPITAL * 7 / 10 / p).min(qty);
    let init_fee = if initial.is_some() {
        0
    } else {
        total(qty * p, c)
    };
    let (mut core, active, mut cash, mut debt, frozen, forced) = initial.unwrap_or((
        core0,
        qty - core0,
        CAPITAL + loan - qty * p - init_fee,
        loan,
        0,
        0,
    ));
    if [core, active, cash, debt, frozen]
        .iter()
        .any(|x| !(0..=M * M).contains(x))
        || forced.unsigned_abs() > M as u128
        || frozen > cash
    {
        return Err("initial range");
    }
    let mut shares = core + active;
    let mut prev = if initial.is_some() {
        shares * p + cash - debt
    } else {
        CAPITAL
    };
    let mut pending = std::collections::VecDeque::<(usize, N, N)>::new();
    let mut due = Vec::<(N, N)>::new();
    let mut until = [0usize; 2];
    let mut stage = 0;
    let mut streak = 0;
    // Build the indicator window in the scale known at each close. Never
    // back-adjust earlier decisions with splits announced later.
    let mut history = Vec::with_capacity(b.len());
    let w = window as usize;
    let mut trend = None;
    for bar in &b[..start] {
        record_close(&mut history, bar.3, bar.5)?;
    }
    if start >= w {
        trend = Some(history[start - 1] * window >= history[start - w..].iter().sum::<N>());
    }
    let mut cycle = 0;
    let mut rows = vec![];
    let mut last_regime = 9;
    let mut low_bull = false;
    let mut prior_vol = -1;
    let mut prior_ma = -1;
    for i in start..b.len() {
        let (day, month, open, close, v, split, div, pay) = b[i];
        if shares > M * M || cash > 10i128.pow(24) || debt > 10i128.pow(24) || prev <= 0 {
            return Err("insolvent or range");
        }
        let days = if i == start { 0 } else { day - b[i - 1].0 };
        let interest = (cash * c[3] * days + 18250) / 36500;
        let finance = ceil(debt * c[4] * days, 36500);
        cash += interest;
        debt += finance;
        if i > start {
            shares *= split;
            core *= split;
            if div > 0 {
                due.push((pay, div * shares))
            }
            due.retain(|&(t, value)| {
                if t <= day {
                    cash += value;
                    false
                } else {
                    true
                }
            });
        }
        let recv: N = due.iter().map(|x| x.1).sum();
        let px = if delay == 1 { Some(close) } else { open };
        let mut trade = 0;
        let mut paid = 0;
        let mut limited = false;
        let mut cancel = false;
        let mut held = false;
        let mut noop = false;
        let mut action = 0;
        let mut pre = 0;
        let mut overnight = 0;
        if i > start {
            if let Some(o) = open {
                overnight = shares * o - shares / split * b[i - 1].3;
                if shares * o + cash + recv <= debt {
                    return Err("insolvent open");
                }
            }
            let test = i == start + 1 && forced != 0;
            if test || pending.front().is_some_and(|x| x.0 == i) {
                let (_, goal, bits) = pending.pop_front().unwrap_or((i, 0, 0));
                action = bits;
                if let Some(price) = px {
                    pre = shares * price + cash + recv - debt;
                    if pre <= 0 {
                        return Err("insolvent");
                    }
                    let mut q = pre * goal / 100 / price - shares;
                    if bits <= 3 && bits > 0 {
                        q = q.min(0);
                        if debt > 0 {
                            q = q.min(-repayment_quantity(debt, price, c, shares - core))
                        }
                    }
                    if bits == 4 {
                        q = q.max(0)
                    }
                    if test {
                        q = forced
                    }
                    limited = q < core - shares && goal != 0;
                    q = q.max(core - shares);
                    if q > 0 {
                        q = q.min(afford(cash - frozen, price, c))
                    }
                    let n = q.abs() * price;
                    let cost = total(n, c);
                    if q == 0 {
                        noop = true
                    } else if !test && !buffer(n, ceil(pre * bp, 10000), 2 * cost, false) {
                        held = true
                    } else {
                        trade = q * price;
                        shares += q;
                        cash -= trade + cost;
                        if q < 0 {
                            paid = debt.min(-trade - cost);
                            debt -= paid;
                            cash -= paid
                        }
                        if cash < frozen || shares < core || paid < 0 {
                            return Err("budget");
                        }
                    }
                } else {
                    cancel = true
                }
            }
        }
        let nav = shares * close + cash + recv - debt;
        if nav <= 0 {
            return Err("insolvent close");
        }
        let mut row = Row::new();
        let [commission, spread, slip] = fees(trade.abs(), c);
        record_close(&mut history, close, split)?;
        let ma = if i + 1 >= w {
            Some(history[i + 1 - w..=i].iter().sum::<N>())
        } else {
            None
        };
        let sigma = vol(&b[..=i]);
        let back = i.checked_sub(1).and_then(|j| b[j].4);
        let mut signal = 0;
        let mut suppressed = 0;
        let mut restore = false;
        let mut ended = 0;
        let mut next = None;
        let mut raw = 0;
        if arm == "B2" && i + 1 < b.len() && month != b[i + 1].1 {
            next = Some((80, 8))
        }
        if arm == "B6" {
            if let Some(sum) = ma {
                let up = close * window >= sum;
                if trend.is_some_and(|previous| previous != up) {
                    next = Some((if up { 100 } else { 0 }, 16))
                }
                trend = Some(up)
            }
        }
        if matches!(arm, "P0" | "B3" | "B4" | "B5p") {
            if let (Some(a), Some(z)) = (back, v) {
                let eligible = arm != "B5p"
                    || ma
                        .zip(sigma)
                        .is_some_and(|(s, f)| close * window < s || f > 0.25);
                if eligible {
                    for (j, level) in [hi, lo].into_iter().enumerate() {
                        if (j == 0 && arm == "B4") || (j == 1 && arm == "B3") {
                            continue;
                        }
                        if crate::vix::crosses(a as u128, z as u128, (level * M) as u128) {
                            let flag = 1 << j;
                            raw |= flag;
                            if until[j] >= i && until[j] != 0 {
                                suppressed |= flag
                            } else {
                                signal |= flag;
                                until[j] = i + 1 + usize::from(delay == 2) + cool as usize
                            }
                        }
                    }
                }
            }
            if signal > 0 {
                if stage == 0 {
                    cycle = i + 1
                }
                stage = stage.max(if signal & 2 != 0 { 2 } else { 1 });
                streak = 0;
                if signal == 1 && (!lever || debt == 0) {
                    noop = true;
                    until[0] = i + cool as usize
                } else {
                    next = Some((if signal & 2 != 0 { target } else { 100 }, signal))
                }
            } else if stage > 0 {
                if v.is_some_and(|x| x >= 20 * M && x < 30 * M)
                    && ma.is_some_and(|s| close * window > s)
                    && sigma.is_some_and(|s| s * 100. <= maxvol as f64)
                {
                    streak += 1
                } else {
                    streak = 0
                }
                if streak >= confirm {
                    restore = true;
                    stage = 0;
                    streak = 0;
                    ended = cycle;
                    cycle = 0;
                    next = Some((100, 4))
                }
            }
        }
        if let Some((goal, bits)) = next {
            pending.push_back((i + 1 + usize::from(delay == 2), goal, bits))
        }
        let drift = shares * close * 100
            > nav
                * if lever && !matches!(arm, "B1" | "B2" | "B2hold") {
                    120
                } else {
                    100
                };
        for (key, val) in [
            ("base", prev),
            ("nav", nav),
            ("cash", cash),
            ("debt", debt),
            ("shares", shares),
            ("core", core),
            ("receivable", recv),
            ("initial_fee", if i == start { init_fee } else { 0 }),
            (
                "initial_notional",
                if i == start { shares * close } else { 0 },
            ),
            ("fee", commission + spread + slip),
            ("commission", commission),
            ("spread", spread),
            ("slippage", slip),
            ("interest", interest),
            ("finance", finance),
            ("repaid", paid),
            ("overnight", overnight),
            ("days", days),
            ("trade", trade),
            ("pre", pre),
            ("market", shares * close),
            ("liquidation", nav - total(shares * close, c)),
            ("cancel", cancel as N),
            ("limited", limited as N),
            ("buffer", held as N),
            ("noop", noop as N),
            ("risk_checked", 1),
            ("drift", drift as N),
            ("missing", (v.is_none() || back.is_none()) as N),
            ("signal", signal),
            ("raw", raw),
            ("suppressed", suppressed),
            ("restore", restore as N),
            ("action", action),
            ("pending", pending.front().map_or(0, |x| x.2)),
            ("until1", until[0] as N),
            ("until2", until[1] as N),
            ("cycle", cycle as N),
            ("completed", ended as N),
            ("stage", stage),
            ("streak", streak),
            ("regime", last_regime),
            ("low_bull", low_bull as N),
            ("ma", prior_ma),
            ("vol_ppm", prior_vol),
        ] {
            row.insert(key, val);
        }
        if i >= 60 {
            let base = history[i - 60];
            last_regime = if close * 100 > 105 * base {
                1
            } else if close * 100 < 95 * base {
                -1
            } else {
                0
            }
        }
        prior_ma = ma.map_or(-1, |s| s / window);
        prior_vol = sigma.map_or(-1, |s| (s * 1e6).round() as N);
        low_bull = last_regime == 1 && sigma.is_some_and(|s| s <= 0.25);
        rows.push(row);
        if i != start {
            prev = nav
        }
    }
    Ok(rows)
}
fn paired(x: &[f64], y: &[f64]) -> (Option<f64>, Option<f64>) {
    if x.len() < 2 {
        return (None, None);
    }
    let (a, b) = (mean(x), mean(y));
    let cov = x.iter().zip(y).map(|(i, j)| (i - a) * (j - b)).sum::<f64>() / (x.len() - 1) as f64;
    let sx = sd(x).unwrap();
    let sy = sd(y).unwrap();
    (
        (sx * sy > 0.).then(|| cov / sx / sy),
        (sy > 0.).then(|| cov / sy / sy),
    )
}
fn excess(x: &[f64], y: &[f64]) -> Vec<f64> {
    x.iter().zip(y).map(|(i, j)| i - j).collect()
}
fn sharpe(x: &[f64]) -> Option<f64> {
    sd(x)
        .filter(|s| *s > 0.)
        .map(|s| 252f64.sqrt() * mean(x) / s)
}
fn path(x: &[f64]) -> (f64, f64, usize, usize, Option<usize>, f64) {
    let (mut high, mut wealth, mut dd, mut h, mut p, mut t, mut recovery) =
        (1., 1., 0., 0, 0, 0, None);
    for (i, r) in x.iter().enumerate() {
        wealth *= 1. + r;
        // Equal peaks may differ by a few ulps after compounding simple returns.
        if wealth >= high || (high - wealth).abs() <= 4.0 * f64::EPSILON * high {
            if t > 0 && recovery.is_none() {
                recovery = Some(i + 1)
            }
            high = high.max(wealth);
            h = i + 1;
        }
        if 1. - wealth / high > dd {
            dd = 1. - wealth / high;
            p = h;
            t = i + 1;
            recovery = None
        }
    }
    (
        wealth.powf(252. / x.len() as f64) - 1.,
        dd,
        p,
        t,
        recovery,
        wealth - 1.,
    )
}
fn valid(x: &[f64]) -> bool {
    !x.is_empty() && x.iter().all(|r| r.is_finite() && *r > -1. && *r < 100.)
}
pub fn metrics(x: Vec<f64>, rf: Vec<f64>, y: Vec<f64>) -> Res<Stats> {
    if !valid(&x) || !valid(&rf) || !valid(&y) || x.len() != rf.len() || x.len() != y.len() {
        return Err("invalid returns");
    }
    let (g, d, p, t, r, cum) = path(&x);
    let e = excess(&x, &rf);
    let z = excess(&x, &y);
    let (cor, _) = paired(&x, &y);
    let (_, beta) = paired(&e, &excess(&y, &rf));
    let (a, b): (Vec<_>, Vec<_>) = x
        .iter()
        .copied()
        .zip(y)
        .filter(|(i, j)| *i < 0. && *j < 0.)
        .unzip();
    let mut sorted = x.clone();
    sorted.sort_by(f64::total_cmp);
    let n = (x.len() + 19) / 20;
    let mut out = Stats::from([
        ("n", Some(x.len() as f64)),
        ("cagr", Some(g)),
        ("cumulative", Some(cum)),
        ("mdd", Some(d)),
        ("peak", Some(p as f64)),
        ("trough", Some(t as f64)),
        ("recovery", r.map(|v| v as f64)),
        (
            "duration",
            Some(if t == 0 {
                0.
            } else {
                (r.unwrap_or(x.len()) - p) as f64
            }),
        ),
        ("vol", sd(&x).map(|v| v * 252f64.sqrt())),
        ("sharpe", sharpe(&e)),
        ("calmar", (d > 0.).then(|| g / d)),
        ("tracking_error", sd(&z).map(|v| v * 252f64.sqrt())),
        ("ir", sharpe(&z)),
        ("beta", beta),
        ("cor", cor),
        ("down_cor", paired(&a, &b).0),
        ("down_n", Some(a.len() as f64)),
        ("es95", Some(mean(&sorted[..n]))),
        ("tail_n", Some(n as f64)),
    ]);
    for (name, k) in [("worst", 1), ("worst5", 5), ("worst20", 20)] {
        out.insert(
            name,
            x.windows(k)
                .map(|w| w.iter().map(|r| 1. + r).product::<f64>() - 1.)
                .reduce(f64::min),
        );
    }
    if out.values().flatten().any(|v| !v.is_finite()) {
        return Err("statistical overflow");
    }
    Ok(out)
}
pub fn bootstrap(
    series: Vec<Vec<f64>>,
    rf: Vec<f64>,
    starts: Vec<Vec<usize>>,
    block: usize,
) -> Res<Vec<Vec<Option<f64>>>> {
    let n = rf.len();
    if !valid(&rf)
        || block == 0
        || block > n
        || series.len() < 2
        || series.iter().any(|v| v.len() != n || !valid(v))
    {
        return Err("bootstrap inputs");
    }
    let mut result = vec![];
    for s in starts {
        if s.len() != (n + block - 1) / block || s.iter().any(|i| *i > n - block) {
            return Err("invalid block");
        }
        let ids: Vec<_> = s.iter().flat_map(|&i| i..i + block).take(n).collect();
        let mut row = vec![];
        let mut base = (None, 0., 0.);
        for (k, x) in series.iter().enumerate() {
            let r: Vec<_> = ids.iter().map(|&i| x[i]).collect();
            let e: Vec<_> = ids.iter().map(|&i| x[i] - rf[i]).collect();
            let (g, d, ..) = path(&r);
            let sh = sharpe(&e);
            if k == 0 {
                base = (sh, g, d)
            } else {
                row.extend([
                    base.0.zip(sh).map(|(a, b)| a - b),
                    Some(base.1 - g),
                    Some(d - base.2),
                ]);
            }
        }
        result.push(row)
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn micro_costs() {
        assert_eq!(fees(1, [1, 1, 3, 2, 6]), [1, 1, 1]);
        assert_eq!(afford(500 * M, 100 * M, [1, 1, 3, 2, 6]), 4)
    }
    #[test]
    fn boundaries() {
        assert!(!buffer(101, 100, 1, false));
        assert!(buffer(102, 100, 1, false));
        assert!(!buffer(102, 100, 1, true))
    }
}
