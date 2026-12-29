//! Advisory long sizing. The existing allocation engine owns commitment limits.
use super::{allocation::Commitment, LongPlan};
use pios_types::{Money, RiskPercent};

pub struct Review {
    pub status: &'static str,
    pub signal: Money,
    pub target_pct: Money,
    pub target: Money,
    pub existing: Money,
    pub difference: Money,
    pub constrained: Money,
    pub threshold: Money,
    pub cost: Money,
    pub loss: Money,
    pub quantity: u64,
    pub limited: bool,
}

pub fn review(
    mut plan: LongPlan,
    prior: &[Commitment],
    scores: [String; 4],
    maximum: RiskPercent,
    buffer: Money,
    slippage: Money,
    held: Money,
    pending: Money,
    available: Money,
    sellable: Money,
) -> Result<Review, &'static str> {
    let mut weighted = 0;
    for (s, w) in scores.iter().zip([30, 25, 25, 20]) {
        let score = s.parse::<Money>()?.units();
        if score > 1_000_000 {
            return Err("证据评分必须在 0 至 1 之间");
        }
        weighted += score * w;
    }
    let signal = weighted / 100;
    let nav = plan.capital.units();
    let price = plan.entry.units();
    let lot = u128::from(plan.lot);
    if nav == 0 || lot == 0 || plan.exit_price.units() == 0 || price <= plan.exit_price.units() {
        return Err("报价触及止损或参数无效，请先复核风险");
    }
    if buffer.units() > 100_000_000 {
        return Err("缓冲宽度超出范围");
    }
    plan.cost = Money::from_units(plan.cost.units() + slippage.units())?;
    plan.amount = plan.amount.min(available);
    let mut existing = held.units() + pending.units();
    for p in prior {
        let count = u128::from(p.filled) + u128::from(p.remaining);
        let value = count.checked_mul(price).ok_or("在途金额溢出")?;
        existing = existing.checked_add(value).ok_or("在途金额溢出")?;
    }
    let existing = Money::from_units(existing)?;
    // NAV < 1e26, ppm <= 1e6, so the product is below 1e38.
    let target = nav * maximum.ppm() * signal / 1_000_000_000_000;
    let diff = target.abs_diff(existing.units());
    let mut out = Review {
        status: "hold",
        signal: Money::from_units(signal)?,
        target_pct: Money::from_units(maximum.ppm() * signal / 10_000)?,
        target: Money::from_units(target)?,
        existing,
        difference: Money::from_units(diff)?,
        constrained: existing,
        threshold: Money::from_units(nav * buffer.units() / 100_000_000)?,
        cost: Money::from_units(0)?,
        loss: Money::from_units(0)?,
        quantity: 0,
        limited: false,
    };
    if existing.units() > maximum.budget(plan.capital).units() {
        out.status = "over_limit";
        return Ok(out);
    }
    if diff == 0 {
        return Ok(out);
    }
    let units = diff / price / lot * lot;
    let adding = target > existing.units();
    let quantity = if adding {
        let capacity = match plan.allocate(None, prior) {
            Ok(size) => size,
            Err("投入或风险预算不足一手") => {
                out.status = "budget";
                out.limited = true;
                return Ok(out);
            }
            Err(error) => return Err(error),
        };
        out.limited = units > capacity.quantity as u128;
        units.min(capacity.quantity as u128)
    } else {
        // Never suggest selling simulated exposure or releasing outstanding commitments.
        units
            .min(held.units() / price / lot * lot)
            .min(sellable.units() / 1_000_000 / lot * lot)
    };
    if quantity == 0 {
        out.status = if !adding && units > 0 {
            "pending"
        } else {
            "lot"
        };
        return Ok(out);
    }
    if quantity > 9_007_199_254_740_991 {
        return Err("股数超过安全范围");
    }
    let costs = plan.cost.units().checked_mul(quantity).ok_or("费用溢出")?;
    out.cost = Money::from_units(costs)?;
    out.threshold = Money::from_units(out.threshold.units() + costs)?;
    let trade = price * quantity;
    if trade <= out.threshold.units() {
        out.status = "buffer";
        return Ok(out);
    }
    out.quantity = quantity as u64;
    if adding {
        out.status = "add";
        out.constrained = Money::from_units(existing.units() + trade)?;
        out.loss = Money::from_units((price - plan.exit_price.units()) * quantity + costs)?;
    } else {
        out.status = "reduce_review";
        out.constrained = Money::from_units(existing.units() - trade)?;
        out.loss = Money::from_units(
            ((price - plan.exit_price.units()) * quantity).saturating_sub(costs),
        )?;
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn run(score: &str, held: &str, buffer: &str, loss: &str) -> Review {
        let m = |v: &str| v.parse().unwrap();
        let plan = LongPlan {
            capital: m("10000"),
            amount: m("1000"),
            loss: m(loss),
            entry: m("10"),
            exit_price: m("9"),
            risk_pct: "10".parse().unwrap(),
            cost: m("0.02"),
            lot: 1,
        };
        review(
            plan,
            &[],
            [score; 4].map(String::from),
            "10".parse().unwrap(),
            m(buffer),
            m("0.03"),
            m(held),
            m("0"),
            m("10000"),
            m(if held == "500" { "50" } else { "0" }),
        )
        .unwrap()
    }
    #[test]
    fn golden_limits() {
        for (s, q) in [("0.4", 40), ("0.8", 80)] {
            let r = run(s, "0", "0", "1000");
            assert_eq!(r.quantity, q);
            assert_eq!(r.target_pct.units(), q as u128 * 100_000);
        }
        let r = run("1", "0", "0", "21");
        assert!(r.limited);
        assert_eq!(r.quantity, 20);
        assert_eq!(r.loss.to_string(), "21.000000");
    }
    #[test]
    fn costs_and_limits_precede_buffer() {
        assert_eq!(run("0.4", "390", "0.0995", "100").status, "buffer");
        assert_eq!(run("0.4", "390", "0.0994", "100").status, "add");
        assert_eq!(run("0.4", "1100", "100", "100").status, "over_limit");
        assert_eq!(run("0", "500", "0", "100").status, "reduce_review");
    }
}
