//! Causal daily indicators and close replay, sharing one OHLC input per symbol.
use super::{replay, Bars, Row, Rule};
use std::collections::{HashMap, VecDeque};

pub struct Prices<'a> {
    pub close: &'a [f64],
    pub high: &'a [f64],
    pub low: &'a [f64],
}

pub enum Strategy {
    Daily {
        fast: usize,
        slow: usize,
        signal: usize,
        n: usize,
        k: usize,
        d: usize,
        stop: bool,
    },
    Turtle {
        short: usize,
        long: usize,
        channel: usize,
        filter: Option<usize>,
    },
}

pub struct Request {
    pub strategy: Strategy,
    pub atr_period: usize,
    pub minimum: usize,
    pub multiple: f64,
}

pub type Columns = Vec<(&'static str, Vec<f64>)>;

pub struct Output {
    pub indicators: Columns,
    pub signals: Vec<i64>,
    pub actions: Vec<Row>,
}

// Match pandas adjust=False, ignore_na=False including the weight accumulated
// across gaps. Constant input must not drift into a spurious crossover.
fn ewm(values: &[f64], com: f64) -> Vec<f64> {
    let alpha = 1.0 / (1.0 + com);
    let mut weight = 1.0;
    let mut mean = f64::NAN;
    values
        .iter()
        .map(|&x| {
            if mean.is_nan() {
                if x.is_finite() {
                    mean = x;
                }
            } else {
                weight *= 1.0 - alpha;
                if x.is_finite() {
                    if mean != x {
                        mean = (weight * mean + alpha * x) / (weight + alpha);
                    }
                    weight = 1.0;
                }
            }
            mean
        })
        .collect()
}

fn wilder(values: &[f64], period: usize) -> Vec<f64> {
    let alpha = 1.0 / period as f64;
    ewm(values, (1.0 - alpha) / alpha)
}

// The Turtle SMA uses a different arithmetic order and never reseeds after a gap.
fn recursive_sma(values: &[f64], period: usize) -> Vec<f64> {
    let mut prev = None;
    values
        .iter()
        .map(|&x| {
            let value = match prev {
                None if x.is_nan() => return f64::NAN,
                None => x,
                Some(last) => (last * (period - 1) as f64 + x) / period as f64,
            };
            prev = Some(value);
            value
        })
        .collect()
}

// Monotone queue, with a full window of valid observations required.
fn rolling(values: &[f64], period: usize, max: bool) -> Vec<f64> {
    let mut queue: VecDeque<usize> = VecDeque::new();
    let mut count = 0;
    values
        .iter()
        .enumerate()
        .map(|(i, &x)| {
            if !x.is_finite() {
                count = 0;
                queue.clear();
                return f64::NAN;
            }
            count += 1;
            if i >= period && queue.front() == Some(&(i - period)) {
                queue.pop_front();
            }
            while let Some(&j) = queue.back() {
                if if max { values[j] > x } else { values[j] < x } {
                    break;
                }
                queue.pop_back();
            }
            queue.push_back(i);
            if count < period {
                f64::NAN
            } else {
                values[queue[0]]
            }
        })
        .collect()
}

fn true_range(p: &Prices<'_>) -> Vec<f64> {
    let mut prev = f64::NAN;
    (0..p.close.len())
        .map(|i| {
            let (h, l) = (p.high[i], p.low[i]);
            let tr = (h - l).max((h - prev).abs()).max((l - prev).abs());
            prev = p.close[i];
            tr
        })
        .collect()
}

fn daily(p: &Prices<'_>, periods: [usize; 6]) -> Result<(Columns, Vec<i64>), &'static str> {
    let [fast, slow, signal, n, k, d] = periods;
    if periods.contains(&0) || fast >= slow {
        return Err("invalid MACD/KDJ periods");
    }
    let ema = |span: usize| ewm(p.close, (span - 1) as f64 / 2.0);
    let macd: Vec<_> = ema(fast)
        .iter()
        .zip(ema(slow))
        .map(|(a, b)| a - b)
        .collect();
    let line = ewm(&macd, (signal - 1) as f64 / 2.0);
    let hist = macd.iter().zip(&line).map(|(a, b)| a - b).collect();
    let mut previous = 50.0;
    let rsv: Vec<_> = rolling(p.low, n, false)
        .into_iter()
        .zip(rolling(p.high, n, true))
        .zip(p.close)
        .map(|((l, h), c)| {
            let value = (c - l) / (h - l) * 100.0;
            if h != l && !value.is_nan() {
                previous = value;
            }
            previous
        })
        .collect();
    let k = wilder(&rsv, k);
    let d = wilder(&k, d);
    let j = k.iter().zip(&d).map(|(a, b)| 3.0 * a - 2.0 * b).collect();
    let mut signals = vec![0; p.close.len()];
    for i in 1..signals.len() {
        if macd[i] < line[i] && macd[i - 1] >= line[i - 1] {
            signals[i] = -1;
        } else if k[i] > d[i] && k[i - 1] <= d[i - 1] {
            signals[i] = 1;
        }
    }
    Ok((
        vec![
            ("MACD", macd),
            ("MACD_signal", line),
            ("MACD_hist", hist),
            ("K", k),
            ("D", d),
            ("J", j),
        ],
        signals,
    ))
}

fn turtle(
    p: &Prices<'_>,
    short: usize,
    long: usize,
    channel: usize,
    filter: Option<usize>,
) -> Result<(Columns, Vec<i64>), &'static str> {
    if short == 0 || short >= long || channel < 10 {
        return Err("invalid turtle periods");
    }
    let fast = recursive_sma(p.close, short);
    let slow = recursive_sma(p.close, long);
    let upper = rolling(p.close, channel, true);
    let lower = rolling(p.close, channel, false);
    let mut signals = vec![0; p.close.len()];
    for i in 1..signals.len() {
        let prior = filter
            .and_then(|lag| i.checked_sub(lag))
            .map(|j| slow[j])
            .unwrap_or(f64::NAN);
        // A missing trend comparison suppresses neither side.
        let down = slow[i] < prior;
        let up = slow[i] > prior;
        if fast[i] > slow[i] && p.close[i] >= upper[i - 1] && !down {
            signals[i] = 1;
        } else if fast[i] < slow[i] && p.close[i] <= lower[i - 1] && !up {
            signals[i] = -1;
        }
    }
    Ok((
        vec![
            ("SMA_short", fast),
            ("SMA_long", slow),
            ("Donchian_upper", upper),
            ("Donchian_lower", lower),
        ],
        signals,
    ))
}

pub fn scan(p: Prices<'_>, requests: &[Request], full: bool) -> Result<Vec<Output>, &'static str> {
    if p.close.is_empty() || p.close.len() != p.high.len() || p.close.len() != p.low.len() {
        return Err("empty or unaligned price columns");
    }
    let tr = true_range(&p);
    let mut atrs = HashMap::new();
    requests
        .iter()
        .map(|r| {
            if r.atr_period == 0 {
                return Err("invalid ATR period");
            }
            let atr = atrs
                .entry(r.atr_period)
                .or_insert_with(|| wilder(&tr, r.atr_period));
            let ((mut indicators, mut signals), rule) = match r.strategy {
                Strategy::Daily {
                    fast,
                    slow,
                    signal,
                    n,
                    k,
                    d,
                    stop,
                } => (
                    daily(&p, [fast, slow, signal, n, k, d])?,
                    Rule::Daily { use_stop: stop },
                ),
                Strategy::Turtle {
                    short,
                    long,
                    channel,
                    filter,
                } => (
                    turtle(&p, short, long, channel, filter)?,
                    Rule::Turtle {
                        high: p.high,
                        low: p.low,
                    },
                ),
            };
            let bars = Bars {
                close: p.close,
                signal: &signals,
                atr,
            };
            let (actions, _) = replay(bars, rule, r.minimum, r.multiple, full)?;
            if full {
                indicators.push(("ATR", atr.clone()));
            } else {
                let last = p.close.len() - 1;
                signals = vec![signals[last]];
                for (_, column) in &mut indicators {
                    *column = vec![column[last]];
                }
                indicators.push(("ATR", vec![atr[last]]));
            }
            Ok(Output {
                indicators,
                signals,
                actions,
            })
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rolling_requires_consecutive_finite_values() {
        let v = rolling(&[1., 3., 2., f64::NAN, 5., 1., 4.], 2, true);
        assert!(v[0].is_nan() && v[3].is_nan() && v[4].is_nan());
        assert_eq!([v[1], v[2], v[5], v[6]], [3., 3., 5., 4.]);
    }
    #[test]
    fn distinct_gap_semantics() {
        let v = [10., f64::NAN, 13.];
        assert_eq!(wilder(&v, 2), vec![10., 10., 12.]);
        assert!(recursive_sma(&v, 2)[2].is_nan());
    }
    #[test]
    fn flat_bars_seed_at_fifty_and_never_cross() {
        let x = [5.; 60];
        let p = Prices {
            close: &x,
            high: &x,
            low: &x,
        };
        let r = Request {
            strategy: Strategy::Daily {
                fast: 12,
                slow: 26,
                signal: 9,
                n: 9,
                k: 3,
                d: 3,
                stop: true,
            },
            atr_period: 14,
            minimum: 31,
            multiple: 3.,
        };
        let result = scan(p, &[r], true).unwrap();
        assert_eq!(result[0].indicators[3].1, vec![50.; 60]);
        assert!(result[0].actions.iter().all(|r| r.action == Some("hold")));
    }
}
