//! Times are UTC microseconds. Selection certifies local receipt only.
pub type Window = (i64, i64);
pub type Observation = (usize, usize, i64, i64, i64, i64);
pub type Coverage = (Option<usize>, Option<usize>, bool, [&'static str; 2]);

/// Input order breaks equal timestamp ties. Missing days remain in the grid.
pub fn select(
    windows: &[Window],
    events: &[Observation],
    cutoff: i64,
) -> Result<Vec<Coverage>, &'static str> {
    let mut previous_open = 0;
    for &(close, next) in windows {
        if close <= previous_open || next <= close {
            return Err("invalid PIT calendar");
        }
        previous_open = next;
    }
    let mut selected = vec![[None::<usize>; 2]; windows.len()];
    let mut status: Vec<_> = windows
        .iter()
        .map(|&(_, next)| [if cutoff < next { "PENDING" } else { "MISSING" }; 2])
        .collect();
    for (id, &(day, symbol, start, received, checked, stored)) in events.iter().enumerate() {
        if day >= windows.len()
            || symbol > 1
            || start <= 0
            || start > received
            || received > checked
            || checked > stored
        {
            return Err("invalid PIT observation");
        }
        let (close, next) = windows[day];
        if stored > cutoff {
            continue;
        }
        if start <= close || stored >= next {
            if selected[day][symbol].is_none() {
                status[day][symbol] = if stored >= next { "LATE" } else { "EARLY" };
            }
            continue;
        }
        status[day][symbol] = "TIMELY";
        let slot = &mut selected[day][symbol];
        if slot.is_none_or(|old| events[old].5 <= stored) {
            *slot = Some(id);
        }
    }
    let mut previous = false;
    Ok(selected
        .into_iter()
        .zip(status)
        .map(|([vix, spy], state)| {
            let complete = vix.is_some() && spy.is_some();
            let pair = previous && complete;
            previous = complete;
            (vix, spy, pair, state)
        })
        .collect())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn boundaries_and_revisions() {
        let rows = [
            (0, 0, 10, 11, 12, 13),
            (0, 0, 11, 12, 13, 14),
            (0, 0, 12, 13, 14, 16),
            (0, 0, 15, 16, 17, 20),
            (0, 1, 11, 12, 13, 21),
        ];
        let at = |t| select(&[(10, 20)], &rows, t).unwrap()[0];
        assert_eq!(at(13), (None, None, false, ["EARLY", "PENDING"]));
        assert_eq!(at(14).0, Some(1));
        assert_eq!(at(25), (Some(2), None, false, ["TIMELY", "LATE"]));
    }
    #[test]
    fn gap_breaks_pair() {
        let days = [(10, 20), (30, 40), (50, 60), (70, 80)];
        let mut rows = vec![];
        for i in [0, 2, 3] {
            let time = days[i].0 + 1;
            for s in 0..2 {
                rows.push((i, s, time, time, time, time));
            }
        }
        let result = select(&days, &rows, 100).unwrap();
        assert_eq!(result[1].3, ["MISSING"; 2]);
        assert!(!result[2].2);
        assert!(result[3].2);
    }
    #[test]
    fn malformed_input() {
        assert!(select(&[(10, 20), (15, 30)], &[], 50).is_err());
        assert!(select(&[(10, 20)], &[(0, 0, 12, 11, 13, 14)], 50).is_err());
    }
}
