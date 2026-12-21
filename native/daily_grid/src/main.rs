//! Offline long-only daily MACD/KDJ grid. No provider, account or broker access.
use std::io::{self, Read, Write};

struct Bars {
    open: Vec<f64>,
    close: Vec<f64>,
    atr: Vec<f64>,
    capital: f64,
    commission: f64,
    slip: f64,
}

struct Case {
    start: usize,
    risk: f64,
    cap: f64,
    trail: f64,
    signals: Vec<u8>,
}

#[derive(Clone, Copy, Debug, PartialEq)]
#[repr(u8)]
enum Exit {
    Stop = 1,
    Cross = 2,
    End = 3,
}

#[derive(Debug)]
struct Trade {
    entry: usize,
    exit: usize,
    qty: u64,
    buy: f64,
    sell: f64,
    reason: Exit,
}

struct Position {
    entry: usize,
    price: f64,
    qty: u64,
    peak: f64,
}

fn simulate(b: &Bars, c: &Case) -> (Vec<f64>, Vec<Trade>) {
    let mut cash = b.capital;
    let mut position: Option<Position> = None;
    let mut pending_buy = 0;
    let mut pending_exit = None;
    let mut curve = Vec::with_capacity(b.close.len() - c.start);
    let mut trades = Vec::new();
    for i in c.start..b.close.len() {
        let close = b.close[i];
        let last = i + 1 == b.close.len();
        let mut exit_now = pending_exit.take();
        // A fill consumes the bar. No second decision at that close.
        if pending_buy > 0 {
            let price = b.open[i] * (1.0 + b.slip);
            let mut qty = pending_buy;
            let gross = price * qty as f64;
            if gross + gross * b.commission > cash {
                qty = qty.min((cash / (price * (1.0 + b.commission))) as u64);
            }
            if qty > 0 {
                let cost = price * qty as f64;
                cash -= cost + cost * b.commission;
                position = Some(Position {
                    entry: i,
                    price,
                    qty,
                    peak: price,
                });
            }
            pending_buy = 0;
        } else if let Some(p) = position.as_mut() {
            if exit_now.is_none() && !last {
                p.peak = p.peak.max(close);
                if close <= p.peak - c.trail * b.atr[i] {
                    pending_exit = Some(Exit::Stop);
                } else if c.signals[i] == 2 {
                    pending_exit = Some(Exit::Cross);
                }
            }
        } else if !last && c.signals[i] == 1 && b.atr[i] > 0.0 {
            let risk_qty = cash * c.risk / (b.atr[i] * c.trail);
            pending_buy = risk_qty.min(cash * c.cap / close) as u64;
        }

        if last && position.is_some() && exit_now.is_none() {
            exit_now = Some(Exit::End);
        }
        if let Some(reason) = exit_now {
            let p = position.take().expect("exit requires an open position");
            let raw = if reason == Exit::End {
                close
            } else {
                b.open[i]
            };
            let sell = raw * (1.0 - b.slip);
            let gross = sell * p.qty as f64;
            // Preserve the Python engine's distinct rounding on forced close.
            cash += if reason == Exit::End {
                gross * (1.0 - b.commission)
            } else {
                gross - gross * b.commission
            };
            trades.push(Trade {
                entry: p.entry,
                exit: i,
                qty: p.qty,
                buy: p.price,
                sell,
                reason,
            });
        }
        curve.push(cash + position.as_ref().map_or(0.0, |p| p.qty as f64 * close));
    }
    (curve, trades)
}

fn read<const N: usize>(r: &mut impl Read) -> io::Result<[u8; N]> {
    let mut bytes = [0; N];
    r.read_exact(&mut bytes)?;
    Ok(bytes)
}

fn number(r: &mut impl Read) -> io::Result<f64> {
    Ok(f64::from_le_bytes(read(r)?))
}

fn main() -> io::Result<()> {
    let mut r = io::BufReader::new(io::stdin().lock());
    let mut out = io::BufWriter::new(io::stdout().lock());
    if read::<4>(&mut r)? != *b"TBG1" {
        return Err(io::ErrorKind::InvalidData.into());
    }
    let n = u32::from_le_bytes(read(&mut r)?) as usize;
    let cases = u32::from_le_bytes(read(&mut r)?);
    let column =
        |r: &mut io::BufReader<_>| (0..n).map(|_| number(r)).collect::<io::Result<Vec<_>>>();
    let bars = Bars {
        capital: number(&mut r)?,
        commission: number(&mut r)?,
        slip: number(&mut r)?,
        open: column(&mut r)?,
        close: column(&mut r)?,
        atr: column(&mut r)?,
    };
    out.write_all(b"TBG1")?;
    for _ in 0..cases {
        let start = u32::from_le_bytes(read(&mut r)?) as usize;
        if start >= n {
            return Err(io::ErrorKind::InvalidData.into());
        }
        let mut case = Case {
            start,
            risk: number(&mut r)?,
            cap: number(&mut r)?,
            trail: number(&mut r)?,
            signals: vec![0; n],
        };
        r.read_exact(&mut case.signals)?;
        let (curve, trades) = simulate(&bars, &case);
        for value in curve {
            out.write_all(&value.to_le_bytes())?;
        }
        out.write_all(&(trades.len() as u32).to_le_bytes())?;
        for trade in trades {
            out.write_all(&(trade.entry as u32).to_le_bytes())?;
            out.write_all(&(trade.exit as u32).to_le_bytes())?;
            out.write_all(&trade.qty.to_le_bytes())?;
            out.write_all(&trade.buy.to_le_bytes())?;
            out.write_all(&trade.sell.to_le_bytes())?;
            out.write_all(&[trade.reason as u8])?;
        }
    }
    out.flush()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn bars() -> Bars {
        Bars {
            open: vec![100., 200., 190., 150.],
            close: vec![100., 201., 180., 170.],
            atr: vec![1.; 4],
            capital: 10000.,
            commission: 0.0003,
            slip: 0.0001,
        }
    }

    fn case(signals: Vec<u8>) -> Case {
        Case {
            start: 0,
            risk: 0.02,
            cap: 0.95,
            trail: 2.,
            signals,
        }
    }

    #[test]
    fn gap_caps_qty_and_stop_precedes_cross() {
        let (_, trades) = simulate(&bars(), &case(vec![1, 2, 2, 0]));
        assert_eq!(trades.len(), 1);
        let t = &trades[0];
        assert_eq!((t.entry, t.exit, t.qty, t.reason), (1, 3, 49, Exit::Stop));
        assert_eq!(t.sell, 150. * (1. - 0.0001));
    }

    #[test]
    fn buy_filled_on_last_open_closes_at_last_close() {
        let (_, trades) = simulate(&bars(), &case(vec![0, 0, 1, 0]));
        let t = &trades[0];
        assert_eq!((t.entry, t.exit, t.reason), (3, 3, Exit::End));
        assert_eq!(t.sell, 170. * (1. - 0.0001));
    }
}
