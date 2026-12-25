//! Replay one manual ledger in immutable entry order. Days are calendar ordinals.
use super::holdings::cents;
use pios_types::Money;
use std::collections::HashMap;

// Entry id, canonical symbol, day, kind, quantity, price, separately charged fee.
pub type Entry = (i64, String, u32, String, String, String, String);
const INVALID: &str = "持仓周期流水无效";
const OVERFLOW: &str = "持仓周期金额超出范围";
const SCALE: i128 = 1_000_000;

#[derive(Debug, Default)]
pub struct Cycle {
    pub symbol: String,
    pub ids: Vec<i64>,
    pub opened: u32,
    pub last: u32,
    pub quantity: i128,
    // Products retain twelve decimal places, fees retain six.
    basis: i128,
    net: i128,
    fees: i128,
    pub sales: Vec<(i64, String)>,
}

fn units(text: &str) -> Result<i128, &'static str> {
    Ok(text.parse::<Money>()?.units() as i128)
}

pub fn replay(entries: Vec<Entry>) -> Result<Vec<Cycle>, &'static str> {
    let mut cycles: Vec<Cycle> = Vec::new();
    let mut latest: HashMap<String, usize> = HashMap::new();
    let mut previous_id = 0;
    for (id, symbol, day, kind, shares, price, fee) in entries {
        if id <= previous_id || symbol.trim().is_empty() || !(1..=3652059).contains(&day) {
            return Err(INVALID);
        }
        previous_id = id;
        let previous = latest.get(&symbol).map(|&i| &cycles[i]);
        if previous.is_some_and(|c| c.last > day) {
            return Err("流水交易日倒序");
        }
        let index = match latest.get(&symbol) {
            Some(&i) if cycles[i].quantity > 0 || cycles[i].last == day => i,
            _ => {
                let i = cycles.len();
                latest.insert(symbol.clone(), i);
                cycles.push(Cycle {
                    symbol,
                    opened: day,
                    ..Cycle::default()
                });
                i
            }
        };
        let cycle = &mut cycles[index];
        let (q, p, f) = (units(&shares)?, units(&price)?, units(&fee)?);
        if q == 0 || (kind != "split" && p == 0) {
            return Err(INVALID);
        }
        let held = cycle.quantity;
        cycle.quantity = match kind.as_str() {
            "opening" if held == 0 => q,
            "buy" => held.checked_add(q).ok_or(OVERFLOW)?,
            "sell" if held >= q => held - q,
            "split" if held > 0 && q != SCALE && p == 0 && f == 0 => {
                let adjusted = held.checked_mul(q).ok_or(OVERFLOW)?;
                if adjusted % SCALE != 0 || adjusted / SCALE >= 1_000_000_000 * SCALE {
                    return Err(INVALID);
                }
                adjusted / SCALE
            }
            _ => return Err(INVALID),
        };
        if kind != "split" {
            let amount = q.checked_mul(p).ok_or(OVERFLOW)?;
            cycle.fees = cycle.fees.checked_add(f).ok_or(OVERFLOW)?;
            if kind == "sell" {
                // Split quotient and remainder before multiplying to avoid overflow
                // for large lots. A final sale always consumes all remaining basis.
                let removed = if held == q {
                    cycle.basis
                } else {
                    let remainder = (cycle.basis % held)
                        .checked_mul(q)
                        .and_then(|v| v.checked_add(held / 2))
                        .ok_or(OVERFLOW)?;
                    cycle.basis / held * q + remainder / held
                };
                cycle.basis -= removed;
                cycle.net = cycle.net.checked_sub(amount).ok_or(OVERFLOW)?;
                cycle.sales.push((id, money(amount - removed)));
            } else {
                cycle.basis = cycle.basis.checked_add(amount).ok_or(OVERFLOW)?;
                cycle.net = cycle.net.checked_add(amount).ok_or(OVERFLOW)?;
            }
        }
        cycle.ids.push(id);
        cycle.last = day;
    }
    Ok(cycles)
}

fn money(value: i128) -> String {
    cents(value, 10_000_000_000)
}

#[derive(Debug)]
pub struct Mark {
    pub basis: String,
    pub average: Option<String>,
    pub adjusted: Option<String>,
    pub breakeven: Option<String>,
    pub realized: String,
    pub fees: String,
    pub value: Option<String>,
    pub floating: Option<String>,
    pub cumulative: Option<String>,
}

impl Cycle {
    pub fn mark(&self, close: Option<&str>) -> Result<Mark, &'static str> {
        self.mark_value(self.market_value(close)?)
    }

    fn market_value(&self, close: Option<&str>) -> Result<Option<i128>, &'static str> {
        Ok(match close {
            _ if self.quantity == 0 => Some(0),
            Some(price) => {
                let p = units(price)?;
                if p == 0 {
                    return Err("无效收盘价");
                }
                Some(self.quantity.checked_mul(p).ok_or(OVERFLOW)?)
            }
            None => None,
        })
    }

    fn mark_value(&self, value: Option<i128>) -> Result<Mark, &'static str> {
        let divisor = self.quantity.checked_mul(10_000).ok_or(OVERFLOW)?;
        let per_share = |amount| (divisor > 0).then(|| cents(amount, divisor));
        let outlay = self
            .net
            .checked_add(self.fees.checked_mul(SCALE).ok_or(OVERFLOW)?)
            .ok_or(OVERFLOW)?;
        Ok(Mark {
            basis: money(self.basis),
            average: per_share(self.basis),
            adjusted: per_share(self.net),
            breakeven: per_share(outlay),
            realized: money(self.basis.checked_sub(self.net).ok_or(OVERFLOW)?),
            fees: cents(self.fees, 10_000),
            value: value.map(money),
            floating: value.map(|v| money(v - self.basis)),
            cumulative: value
                .map(|v| v.checked_sub(outlay).map(money).ok_or(OVERFLOW))
                .transpose()?,
        })
    }
}

/// One currency per invocation. Sum unrounded products, not displayed marks.
pub fn current(
    entries: Vec<Entry>,
    closes: &HashMap<String, String>,
) -> Result<(Vec<Cycle>, Mark), &'static str> {
    let mut cycles = replay(entries)?;
    cycles.retain(|c| c.quantity > 0);
    let totals = aggregate(cycles.iter(), closes)?;
    Ok((cycles, totals))
}

/// Caller groups trades by symbol (and thus currency) before replay.
pub fn summary(
    entries: Vec<Entry>,
    closes: &HashMap<String, String>,
) -> Result<(Vec<Cycle>, [Mark; 3]), &'static str> {
    let cycles = replay(entries)?;
    if cycles.iter().any(|c| c.symbol != cycles[0].symbol) {
        return Err("标的汇总不允许混合标的");
    }
    let marks = [
        aggregate(cycles.iter().filter(|c| c.quantity == 0), closes)?,
        aggregate(cycles.iter().filter(|c| c.quantity > 0), closes)?,
        aggregate(cycles.iter(), closes)?,
    ];
    Ok((cycles, marks))
}

/// One currency per call. Each account keeps its own cost basis and exit boundaries.
/// Include closed cycles in lifetime P&L, but only require prices for open lots.
pub fn portfolio(
    books: Vec<Vec<Entry>>,
    closes: &HashMap<String, String>,
) -> Result<(Mark, HashMap<String, Mark>), &'static str> {
    let mut groups: HashMap<String, Vec<Cycle>> = HashMap::new();
    for entries in books {
        for cycle in replay(entries)? {
            groups.entry(cycle.symbol.clone()).or_default().push(cycle);
        }
    }
    let total = aggregate(groups.values().flatten(), closes)?;
    let mut symbols = HashMap::with_capacity(groups.len());
    for (symbol, cycles) in groups {
        symbols.insert(symbol, aggregate(cycles.iter(), closes)?);
    }
    Ok((total, symbols))
}

fn aggregate<'a>(
    cycles: impl Iterator<Item = &'a Cycle>,
    closes: &HashMap<String, String>,
) -> Result<Mark, &'static str> {
    let (totals, value) = aggregate_raw(cycles, closes)?;
    totals.mark_value(value)
}

fn aggregate_raw<'a>(
    cycles: impl Iterator<Item = &'a Cycle>,
    closes: &HashMap<String, String>,
) -> Result<(Cycle, Option<i128>), &'static str> {
    let mut totals = Cycle::default();
    let mut value = Some(0_i128);
    for c in cycles {
        add_position(&mut totals, c)?;
        value = add_known(
            value,
            c.market_value(closes.get(&c.symbol).map(String::as_str))?,
        )?;
    }
    Ok((totals, value))
}

// Trade proceeds can carry twelve decimals (fractional shares times price).
fn cash_units(raw: &str) -> Result<i128, &'static str> {
    let unsigned = raw.strip_prefix('-').unwrap_or(raw);
    let (whole, fraction) = unsigned.split_once('.').unwrap_or((unsigned, ""));
    if whole.is_empty()
        || fraction.len() > 12
        || unsigned.ends_with('.')
        || !whole
            .bytes()
            .chain(fraction.bytes())
            .all(|c| c.is_ascii_digit())
    {
        return Err("现金精度或格式无效");
    }
    let n = format!("{whole}{fraction:0<12}")
        .parse::<i128>()
        .map_err(|_| OVERFLOW)?;
    Ok(if raw.starts_with('-') { -n } else { n })
}

pub type AccountAssets = (
    Option<String>,
    Option<String>,
    Option<String>,
    Option<String>,
);

fn add_position(total: &mut Cycle, part: &Cycle) -> Result<(), &'static str> {
    total.basis = total.basis.checked_add(part.basis).ok_or(OVERFLOW)?;
    total.net = total.net.checked_add(part.net).ok_or(OVERFLOW)?;
    total.fees = total.fees.checked_add(part.fees).ok_or(OVERFLOW)?;
    Ok(())
}

fn add_known(a: Option<i128>, b: Option<i128>) -> Result<Option<i128>, &'static str> {
    a.zip(b)
        .map(|(x, y)| x.checked_add(y).ok_or(OVERFLOW))
        .transpose()
}

struct Assets {
    positions: Cycle,
    value: Option<i128>,
    cash: Option<i128>,
}

impl Assets {
    fn replay_account(
        entries: Vec<Entry>,
        closes: &HashMap<String, String>,
        balance: Option<(String, String)>,
    ) -> Result<Self, &'static str> {
        let cycles = replay(entries)?;
        let (positions, value) = aggregate_raw(cycles.iter().filter(|c| c.quantity > 0), closes)?;
        let cash = match balance {
            Some((cash, debt)) => {
                let debt = units(&debt)?.checked_mul(SCALE).ok_or(OVERFLOW)?;
                Some(cash_units(&cash)?.checked_sub(debt).ok_or(OVERFLOW)?)
            }
            None => None,
        };
        Ok(Self {
            positions,
            value,
            cash,
        })
    }

    fn display(&self) -> Result<AccountAssets, &'static str> {
        let mark = self.positions.mark_value(self.value)?;
        Ok((
            add_known(self.value, self.cash)?.map(money),
            mark.value,
            mark.cumulative,
            self.cash.map(money),
        ))
    }
}

pub fn account_assets(
    entries: Vec<Entry>,
    closes: &HashMap<String, String>,
    balance: Option<(String, String)>,
) -> Result<AccountAssets, &'static str> {
    Assets::replay_account(entries, closes, balance)?.display()
}

pub type AssetBook = (
    Vec<Entry>,
    HashMap<String, String>,
    Option<(String, String)>,
);

/// Call once per currency. Each account has independent cycle boundaries and quote cutoffs.
pub fn currency_assets(
    books: Vec<AssetBook>,
) -> Result<(Vec<AccountAssets>, AccountAssets), &'static str> {
    let mut combined = Assets {
        positions: Cycle::default(),
        value: Some(0),
        cash: Some(0),
    };
    let mut rows = Vec::with_capacity(books.len());
    for (entries, closes, balance) in books {
        let account = Assets::replay_account(entries, &closes, balance)?;
        add_position(&mut combined.positions, &account.positions)?;
        combined.value = add_known(combined.value, account.value)?;
        combined.cash = add_known(combined.cash, account.cash)?;
        rows.push(account.display()?);
    }
    Ok((rows, combined.display()?))
}

#[cfg(test)]
mod tests {
    use super::*;
    fn row(id: i64, s: &str, day: u32, k: &str, q: &str) -> Entry {
        (
            id,
            s.into(),
            day,
            k.into(),
            q.into(),
            if k == "split" { "0" } else { "10" }.into(),
            "0".into(),
        )
    }

    #[test]
    fn currency_rounds_after_netting_and_propagates_missing_fields() {
        let a = (
            vec![row(1, "A", 1, "buy", "0.0004")],
            HashMap::from([("A".into(), "11".into())]),
            Some(("1.004".into(), "0".into())),
        );
        let b = (
            a.0.clone(),
            a.1.clone(),
            Some(("-0.996".into(), "0".into())),
        );
        let (rows, combined) = currency_assets(vec![a.clone(), b.clone()]).unwrap();
        assert_eq!(rows[0].1.as_deref(), Some("0.00"));
        assert_eq!(combined.1.as_deref(), Some("0.01"));
        assert_eq!(combined.3.as_deref(), Some("0.01"));
        assert_eq!(combined.0.as_deref(), Some("0.02"));
        let (_, missing) =
            currency_assets(vec![a.clone(), (b.0.clone(), HashMap::new(), b.2)]).unwrap();
        assert_eq!(missing, (None, None, None, Some("0.01".into())));
        let (_, unknown) = currency_assets(vec![a, (b.0, b.1, None)]).unwrap();
        assert_eq!(
            unknown,
            (None, Some("0.01".into()), Some("0.00".into()), None)
        );
    }

    #[test]
    fn signed_cash_and_open_assets() {
        let rows = vec![
            row(1, "X", 1, "buy", "1"),
            row(2, "X", 2, "sell", "1"),
            row(3, "X", 3, "buy", "2"),
        ];
        let quotes = HashMap::from([("X".into(), "12".into())]);
        let result = account_assets(rows.clone(), &quotes, Some(("5".into(), "8".into()))).unwrap();
        assert_eq!(
            result,
            (
                Some("21.00".into()),
                Some("24.00".into()),
                Some("4.00".into()),
                Some("-3.00".into())
            )
        );
        let missing = account_assets(
            rows.clone(),
            &HashMap::new(),
            Some(("-3".into(), "0".into())),
        )
        .unwrap();
        assert_eq!(missing, (None, None, None, Some("-3.00".into())));
        assert_eq!(account_assets(rows, &quotes, None).unwrap().0, None);
        let small = account_assets(
            vec![row(1, "X", 1, "buy", "0.0004")],
            &quotes,
            Some(("0.000200000001".into(), "0".into())),
        )
        .unwrap();
        assert_eq!(small.0.as_deref(), Some("0.01"));
        assert_eq!(small.1.as_deref(), Some("0.00"));
        for raw in [
            "1.0000000000001",
            "1e3",
            "--2",
            "NaN",
            "1.",
            "999999999999999999999999999999",
        ] {
            assert!(cash_units(raw).is_err());
        }
    }

    #[test]
    fn portfolio_keeps_account_basis_and_closed_profits() {
        let mut exit = row(2, "A", 2, "sell", "2");
        exit.5 = "12".into();
        exit.6 = "1".into();
        let mut second = row(1, "A", 1, "opening", "1");
        second.5 = "20".into();
        let books = vec![vec![row(1, "A", 1, "buy", "2"), exit], vec![second]];
        let (total, symbols) =
            portfolio(books, &HashMap::from([("A".into(), "17".into())])).unwrap();
        assert_eq!(total.realized, "4.00");
        assert_eq!(total.floating.as_deref(), Some("-3.00"));
        assert_eq!(symbols["A"].cumulative.as_deref(), Some("0.00"));
        assert!(portfolio(
            vec![
                vec![row(1, "A", 1, "buy", "2")],
                vec![row(2, "A", 2, "sell", "1")]
            ],
            &HashMap::new()
        )
        .is_err());
    }

    #[test]
    fn portfolio_rounds_once_and_keeps_priced_symbols_visible() {
        let mut books = vec![
            vec![row(1, "A", 1, "buy", "0.0004")],
            vec![row(1, "B", 1, "buy", "0.0004")],
        ];
        let prices = HashMap::from([("A".into(), "10".into()), ("B".into(), "10".into())]);
        let (total, symbols) = portfolio(books.clone(), &prices).unwrap();
        assert_eq!(total.value.as_deref(), Some("0.01"));
        assert_eq!(symbols["A"].value.as_deref(), Some("0.00"));
        books.push(vec![row(1, "C", 1, "buy", "1")]);
        let (total, symbols) = portfolio(books, &prices).unwrap();
        assert!(total.value.is_none() && total.cumulative.is_none());
        assert!(symbols["B"].value.is_some() && symbols["C"].value.is_none());
    }

    #[test]
    fn intraday_reopens_and_interleaved_symbols() {
        let rows = vec![
            row(1, "A", 1, "opening", "3"),
            row(2, "B", 7, "buy", "1"),
            row(3, "A", 2, "buy", "1"),
            row(4, "A", 2, "sell", "2"),
            row(5, "A", 2, "sell", "2"),
            row(6, "A", 2, "buy", "0.25"),
            row(7, "B", 9, "sell", "1"),
            row(8, "A", 2, "sell", "0.25"),
            row(9, "A", 2, "buy", "5"),
            row(10, "A", 2, "sell", "5"),
            row(12, "A", 3, "buy", "1"),
        ];
        let c = replay(rows.clone()).unwrap();
        assert_eq!(c.len(), 3);
        assert_eq!(c[0].ids, [1, 3, 4, 5, 6, 8, 9, 10]);
        assert_eq!((c[0].opened, c[0].last, c[0].quantity), (1, 2, 0));
        assert_eq!(c[1].ids, [2, 7]);
        assert_eq!(c[2].ids, [12]);
        assert_eq!(replay(rows[..5].to_vec()).unwrap()[0].quantity, 0);
        assert_eq!(replay(rows[..9].to_vec()).unwrap()[0].quantity, 5 * SCALE);
        let mut edited = rows;
        edited[10].2 = 2;
        assert_eq!(replay(edited).unwrap().len(), 2);
    }

    #[test]
    fn reject_invalid_order_and_inventory() {
        let a = row(1, "A", 2, "buy", "1");
        for bad in [
            row(1, "A", 2, "buy", "1"),
            row(2, "A", 1, "buy", "1"),
            row(2, "A", 2, "sell", "2"),
            row(2, "A", 2, "opening", "1"),
        ] {
            assert!(replay(vec![a.clone(), bad]).is_err());
        }
        let split = replay(vec![a, row(2, "A", 3, "split", "2")]).unwrap();
        assert_eq!(split[0].quantity, 2 * SCALE);
    }

    #[test]
    fn fee_and_profit_reconcile_across_cycles() {
        let mut trades: Vec<Entry> = [
            ("opening", "10", "100", "2"),
            ("sell", "10", "90", "3"),
            ("buy", "10", "100", "2"),
            ("sell", "5", "104", "1"),
        ]
        .iter()
        .enumerate()
        .map(|(i, &(kind, q, p, f))| {
            let mut trade = row(i as i64 + 1, "A", 1 + (i >= 2) as u32, kind, q);
            trade.5 = p.into();
            trade.6 = f.into();
            trade
        })
        .collect();
        let cycles = replay(trades.clone()).unwrap();
        let closed = cycles[0].mark(None).unwrap();
        assert_eq!(
            (closed.average, closed.adjusted, closed.breakeven),
            (None, None, None)
        );
        assert_eq!(closed.floating.as_deref(), Some("0.00"));
        assert_eq!(closed.realized, "-100.00");
        assert_eq!(closed.fees, "5.00");
        assert_eq!(closed.cumulative.as_deref(), Some("-105.00"));
        let active = &cycles[1];
        let missing = active.mark(None).unwrap();
        assert_eq!(
            (missing.floating, missing.cumulative, missing.value),
            (None, None, None)
        );
        let mark = active.mark(Some("110")).unwrap();
        assert_eq!(mark.realized, "20.00");
        assert_eq!(mark.fees, "3.00");
        assert_eq!(mark.adjusted.as_deref(), Some("96.00"));
        assert_eq!(mark.breakeven.as_deref(), Some("96.60"));
        assert_eq!(mark.floating.as_deref(), Some("50.00"));
        assert_eq!(mark.cumulative.as_deref(), Some("67.00"));
        let (_, [history, open, total]) =
            summary(trades.clone(), &HashMap::from([("A".into(), "110".into())])).unwrap();
        assert_eq!(history.cumulative, closed.cumulative);
        assert_eq!(open.cumulative, mark.cumulative);
        assert_eq!(total.cumulative.as_deref(), Some("-38.00"));
        assert_eq!(total.fees, "8.00");
        let (_, [history, _, total]) = summary(trades.clone(), &HashMap::new()).unwrap();
        assert_eq!(history.cumulative.as_deref(), Some("-105.00"));
        assert!(total.cumulative.is_none());
        trades[2].2 = 1;
        let same = replay(trades).unwrap();
        assert_eq!(same.len(), 1);
        let combined = same[0].mark(Some("110")).unwrap();
        assert_eq!(combined.fees, "8.00");
        assert_eq!(combined.cumulative.as_deref(), Some("-38.00"));
    }

    #[test]
    fn weighted_basis_split_and_final_sale() {
        let mut add = row(2, "A", 2, "buy", "1");
        add.5 = "11".into();
        let mut trades = vec![
            row(1, "A", 1, "buy", "2"),
            add,
            row(3, "A", 2, "split", "2"),
            row(4, "A", 2, "sell", "1"),
        ];
        let c = replay(trades.clone()).unwrap();
        let m = c[0].mark(Some("10")).unwrap();
        assert_eq!(m.basis, "25.83");
        assert_eq!(m.average.as_deref(), Some("5.17"));
        assert_eq!(m.realized, "4.83");
        assert_eq!(m.cumulative.as_deref(), Some("29.00"));
        trades.push(row(5, "A", 3, "sell", "5"));
        let closed = replay(trades).unwrap()[0].mark(None).unwrap();
        assert_eq!(closed.basis, "0.00");
        assert_eq!(closed.realized, "29.00");
    }

    #[test]
    fn current_excludes_closed_and_sums_before_rounding() {
        let mut a = row(3, "A", 2, "buy", "1");
        a.6 = "0.004".into();
        let mut b = row(4, "B", 1, "buy", "1");
        b.6 = "0.004".into();
        let rows = vec![
            row(1, "A", 1, "buy", "1"),
            row(2, "A", 1, "sell", "1"),
            a,
            b,
        ];
        let mut prices = HashMap::from([("A".into(), "10.004".into())]);
        let (cycles, m) = current(rows.clone(), &prices).unwrap();
        assert_eq!(cycles[0].ids, [3]);
        assert_eq!(m.fees, "0.01");
        assert_eq!(m.basis, "20.00");
        assert!(m.cumulative.is_none() && m.floating.is_none() && m.value.is_none());
        prices.insert("B".into(), "10.004".into());
        let (_, m) = current(rows, &prices).unwrap();
        assert_eq!(m.value.as_deref(), Some("20.01"));
        assert_eq!(m.cumulative.as_deref(), Some("0.00"));
    }
}
