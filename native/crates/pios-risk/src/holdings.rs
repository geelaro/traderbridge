//! One currency per call. Net outlay retains all twelve product decimals.
use pios_types::Money;

type Trade = (String, String, String, String);
pub type Position = (Option<String>, Vec<Trade>);
type Mark = (Option<String>, Option<String>);
pub type Report = (Vec<Mark>, Option<String>);
pub type Breakdown = (Vec<Mark>, Option<String>, Vec<String>, String);
const OVERFLOW: &str = "持仓金额超出范围";

fn units(text: &str) -> Result<i128, &'static str> {
    Ok(text.parse::<Money>()?.units() as i128)
}

// Round half away from zero, once at the display boundary.
pub(super) fn cents(value: i128, divisor: i128) -> String {
    let n = (value.unsigned_abs() + divisor as u128 / 2) / divisor as u128;
    let sign = if value < 0 && n > 0 { "-" } else { "" };
    format!("{sign}{}.{:02}", n / 100, n % 100)
}

pub fn totals(rows: Vec<Position>) -> Result<Report, &'static str> {
    // Preserve the fee-inclusive cost contract of the 0.14 wheel.
    let (marks, profit, _, _) = calculate(rows, true)?;
    Ok((marks, profit))
}

pub fn breakdown(rows: Vec<Position>) -> Result<Breakdown, &'static str> {
    calculate(rows, false)
}

fn calculate(rows: Vec<Position>, legacy: bool) -> Result<Breakdown, &'static str> {
    let mut total = Some(0_i128);
    let mut total_fees = 0_i128;
    let mut charges = Vec::with_capacity(rows.len());
    let mut marks = Vec::with_capacity(rows.len());
    for (close, trades) in rows {
        let (mut qty, mut net, mut fees) = (0_i128, 0_i128, 0_i128);
        for (kind, shares, price, fee) in trades {
            let (q, p) = (units(&shares)?, units(&price)?);
            if q == 0 || p == 0 {
                return Err("数量和价格须为正");
            }
            let delta = match kind.as_str() {
                "opening" if qty == 0 => q,
                "buy" => q,
                "sell" if qty >= q => -q,
                _ => return Err("手工持仓流水无效"),
            };
            qty = qty.checked_add(delta).ok_or(OVERFLOW)?;
            fees = fees.checked_add(units(&fee)?).ok_or(OVERFLOW)?;
            net = delta
                .checked_mul(p)
                .and_then(|v| net.checked_add(v))
                .ok_or(OVERFLOW)?;
        }
        total_fees = total_fees.checked_add(fees).ok_or(OVERFLOW)?;
        charges.push(cents(fees, 10_000));
        let outlay = net
            .checked_add(fees.checked_mul(1_000_000).ok_or(OVERFLOW)?)
            .ok_or(OVERFLOW)?;
        let cost = if qty == 0 {
            None
        } else {
            Some(cents(
                if legacy { outlay } else { net },
                qty.checked_mul(10_000).ok_or(OVERFLOW)?,
            ))
        };
        let value = match close {
            _ if qty == 0 => Some(0),
            Some(price) => {
                let p = units(&price)?;
                if p == 0 {
                    return Err("无效收盘价");
                }
                Some(p.checked_mul(qty).ok_or(OVERFLOW)?)
            }
            None => None,
        };
        let profit = value
            .map(|v| v.checked_sub(outlay).ok_or(OVERFLOW))
            .transpose()?;
        total = match (total, profit) {
            (Some(a), Some(b)) => Some(a.checked_add(b).ok_or(OVERFLOW)?),
            _ => None,
        };
        marks.push((cost, profit.map(|v| cents(v, 10_000_000_000))));
    }
    Ok((
        marks,
        total.map(|v| cents(v, 10_000_000_000)),
        charges,
        cents(total_fees, 10_000),
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    fn trade(kind: &str, q: &str, p: &str) -> Trade {
        (kind.into(), q.into(), p.into(), "0".into())
    }
    #[test]
    fn closed_and_unpriced() {
        let closed = vec![trade("buy", "2", "4"), trade("sell", "2", "3")];
        let (rows, sum) = totals(vec![
            (None, closed),
            (None, vec![trade("buy", "1", "1.005")]),
        ])
        .unwrap();
        assert_eq!(rows[0], (None, Some("-2.00".into())));
        assert_eq!(rows[1], (Some("1.01".into()), None));
        assert_eq!(sum, None);
    }
    #[test]
    fn fees_change_profit_only() {
        let mut buy = trade("buy", "10", "80");
        let mut sell = trade("sell", "10", "82");
        buy.3 = "1".into();
        sell.3 = "1".into();
        let rows = vec![(
            Some("90".into()),
            vec![trade("opening", "10", "100"), buy, sell],
        )];
        let legacy = totals(rows.clone()).unwrap();
        let (marks, pnl, fees, sum) = breakdown(rows).unwrap();
        assert_eq!(legacy.0[0].0.as_deref(), Some("98.20"));
        assert_eq!(marks[0], (Some("98.00".into()), Some("-82.00".into())));
        assert_eq!(legacy.1, pnl);
        assert_eq!(fees, ["2.00"]);
        assert_eq!(sum, "2.00");
    }
    #[test]
    fn negative_basis_and_invalid_trades() {
        let trades = vec![trade("opening", "0.2", "1"), trade("sell", "0.1", "3")];
        let (rows, sum) = totals(vec![(Some("1".into()), trades)]).unwrap();
        assert_eq!(rows[0].0.as_deref(), Some("-1.00"));
        assert_eq!(sum.as_deref(), Some("0.20"));
        assert!(totals(vec![(None, vec![trade("sell", "1", "1")])]).is_err());
        assert!(totals(vec![(
            None,
            vec![trade("buy", "9999999999999999", "9999999999999999")]
        )])
        .is_err());
    }
}
