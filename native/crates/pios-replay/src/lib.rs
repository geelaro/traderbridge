//! Hypothetical close-price actions only. No order execution or accounting.

pub mod indicators;

pub enum Rule<'a> {
    Daily { use_stop: bool },
    Turtle { high: &'a [f64], low: &'a [f64] },
}

pub struct Bars<'a> {
    pub close: &'a [f64],
    pub signal: &'a [i64],
    pub atr: &'a [f64],
}

#[derive(Debug, PartialEq)]
pub struct Trail {
    pub entry: usize,
    pub atr: f64,
    pub high: f64,
    pub low: f64,
}

#[derive(Debug, PartialEq)]
pub struct Row {
    pub action: Option<&'static str>,
    pub reason: &'static str,
    pub before: i8,
    pub after: i8,
    pub entry: Option<usize>,
}

pub fn replay(
    bars: Bars<'_>,
    rule: Rule<'_>,
    minimum: usize,
    multiple: f64,
    full: bool,
) -> Result<(Vec<Row>, Option<Trail>), &'static str> {
    let n = bars.close.len();
    if bars.signal.len() != n || bars.atr.len() != n {
        return Err("unaligned replay columns");
    }
    if !multiple.is_finite() || bars.signal.iter().any(|s| !(-1..=1).contains(s)) {
        return Err("invalid replay multiplier or signal");
    }
    if let Rule::Turtle { high, low } = rule {
        if high.len() != n || low.len() != n || multiple <= 0.0 {
            return Err("invalid turtle columns or multiplier");
        }
    }

    let mut rows = Vec::with_capacity(if full { n } else { 1 });
    let mut trail: Option<Trail> = None;
    let mut position = 0;
    let mut entry = None;
    let mut highest = 0.0_f64;

    for (i, &price) in bars.close.iter().enumerate() {
        let before = position;
        let mut action = Some("hold");
        let mut reason = "";
        if !price.is_finite() || price <= 0.0 {
            action = None;
            reason = "invalid_price";
        } else if i >= minimum {
            if let Some(start) = entry {
                let stop = match rule {
                    Rule::Daily { use_stop } => {
                        highest = highest.max(price);
                        use_stop && price <= highest - multiple * bars.atr[i]
                    }
                    Rule::Turtle { high, low } => {
                        // check_exit initializes the trail on the first valid bar
                        // AFTER entry. Invalid closes must not advance extremes.
                        if trail.as_ref().map(|t| t.entry) != entry {
                            trail = Some(Trail {
                                entry: start,
                                atr: bars.atr[start.saturating_sub(1)],
                                high: high[start],
                                low: low[start],
                            });
                        }
                        let t = trail.as_mut().unwrap();
                        // Explicit comparisons preserve NaN behavior of Python.
                        if high[i] > t.high {
                            t.high = high[i];
                        }
                        if low[i] < t.low {
                            t.low = low[i];
                        }
                        if position > 0 {
                            price <= t.high - t.atr * multiple
                        } else {
                            price >= t.low + t.atr * multiple
                        }
                    }
                };
                if stop {
                    reason = if position > 0 {
                        "移动止损"
                    } else {
                        "移动止损(空)"
                    };
                } else if let Rule::Daily { use_stop } = rule {
                    if bars.signal[i] == -1 {
                        reason = if use_stop {
                            "MACD死叉"
                        } else {
                            "卖出信号"
                        };
                    }
                }
                if !reason.is_empty() {
                    action = Some(if position > 0 {
                        "close_long"
                    } else {
                        "close_short"
                    });
                    position = 0;
                    entry = None;
                }
            } else if bars.signal[i] == 1
                || (bars.signal[i] == -1 && matches!(rule, Rule::Turtle { .. }))
            {
                position = bars.signal[i] as i8;
                entry = Some(i);
                highest = price;
                action = Some(if position > 0 {
                    "open_long"
                } else {
                    "open_short"
                });
                reason = "entry_signal";
            }
        }
        if full || i + 1 == n {
            rows.push(Row {
                action,
                reason,
                before,
                after: position,
                entry,
            });
        }
    }
    Ok((rows, trail))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stop_precedes_death_cross_and_repeated_entries_do_not_reset() {
        let bars = Bars {
            close: &[8., 9., 11., 9.],
            signal: &[1, 1, 1, -1],
            atr: &[3., 3., 2., 1.],
        };
        let (rows, _) = replay(bars, Rule::Daily { use_stop: true }, 1, 2., true).unwrap();
        assert_eq!(rows[0].action, Some("hold"));
        assert_eq!(rows[2].entry, Some(1));
        assert_eq!(rows[3].reason, "移动止损");
        assert_eq!(rows[3].entry, None);
    }

    #[test]
    fn short_freezes_pre_entry_atr_and_ignores_invalid_extremes() {
        let bars = Bars {
            close: &[10., 9., f64::NAN, 9., 10.],
            signal: &[0, -1, 1, 1, 1],
            atr: &[1., 5., 5., 5., 5.],
        };
        let rule = Rule::Turtle {
            high: &[10., 10., 99., 10., 11.],
            low: &[9., 8., 0., 9., 9.],
        };
        let (rows, trail) = replay(bars, rule, 1, 2., false).unwrap();
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0].action, Some("close_short"));
        assert_eq!(rows[0].after, 0);
        assert_eq!(
            trail.unwrap(),
            Trail {
                entry: 1,
                atr: 1.,
                high: 11.,
                low: 8.
            }
        );
    }

    #[test]
    fn invalid_inputs_are_rejected() {
        for signals in [&[1_i64, 0][..], &[2][..]] {
            let bars = Bars {
                close: &[5.],
                signal: signals,
                atr: &[0.],
            };
            assert!(replay(bars, Rule::Daily { use_stop: false }, 0, 1., false).is_err());
        }
    }
}
