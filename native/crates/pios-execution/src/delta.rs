use super::{product, Money};

pub struct Delta {
    pub held: u64,
    pub price_delta: String,
    pub fee_delta: String,
    pub proceeds: Money,
    pub sell_fees: Money,
}

fn difference(actual: Money, expected: Money) -> Result<String, &'static str> {
    let sign = if actual < expected { "-" } else { "" };
    Ok(format!(
        "{sign}{}",
        Money::from_units(actual.units().abs_diff(expected.units()))?
    ))
}

pub fn compare(
    entry: Money,
    cost: Money,
    filled: u64,
    gross: Money,
    fees: Money,
    sales: Vec<(u64, Money, Money)>,
) -> Result<Delta, &'static str> {
    let mut held = filled;
    let mut proceeds = Money::from_units(0)?;
    let mut sell_fees = proceeds;
    for (q, p, f) in sales {
        if q == 0 || p.units() == 0 {
            return Err("减仓数量和价格须为正");
        }
        held = held.checked_sub(q).ok_or("减仓不能超过模拟持仓")?;
        proceeds = Money::from_units(proceeds.units() + product(p.units(), q)?.units())?;
        sell_fees = Money::from_units(sell_fees.units() + f.units())?;
    }
    Ok(Delta {
        held,
        proceeds,
        sell_fees,
        price_delta: difference(gross, product(entry.units(), filled)?)?,
        fee_delta: difference(
            Money::from_units(fees.units() + sell_fees.units())?,
            product(cost.units(), filled)?,
        )?,
    })
}
