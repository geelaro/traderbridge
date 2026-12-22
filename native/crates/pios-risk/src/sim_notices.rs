//! Historical checks of ONE simulated plan in ledger ID order. No price evaluation.

// Check ID, archived state, block code, reason.
pub type Check = (u64, String, Option<u16>, String);
// First and last row indices (inclusive), then the row ending this run if known.
pub type Run = (usize, usize, Option<usize>);

pub fn runs(checks: &[Check]) -> Result<Vec<Run>, &'static str> {
    let mut result = Vec::new();
    let mut start: Option<usize> = None;
    let mut previous = 0;
    for (index, (id, state, code, reason)) in checks.iter().enumerate() {
        if *id <= previous {
            return Err("模拟检查编号须为严格递增的正整数");
        }
        previous = *id;
        if reason.trim().is_empty()
            || !matches!(
                (state.as_str(), code),
                ("waiting" | "alert", None) | ("blocked", Some(400..=599))
            )
        {
            return Err("模拟检查状态或拦截原因无效");
        }
        if let Some(first) = start {
            let (_, old_state, old_code, old_reason) = &checks[first];
            if state == old_state && code == old_code && reason == old_reason {
                continue;
            }
            result.push((first, index - 1, Some(index)));
        }
        start = (state != "waiting").then_some(index);
    }
    if let Some(first) = start {
        result.push((first, checks.len() - 1, None));
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn row(id: u64, state: &str, reason: &str) -> Check {
        (
            id,
            state.into(),
            (state == "blocked").then_some(409),
            reason.into(),
        )
    }

    #[test]
    fn gaps_changes_and_recurrences() {
        let checks = [
            row(2, "waiting", "outside"),
            row(4, "alert", "inside"),
            row(9, "alert", "inside"),
            row(10, "blocked", "stale"),
            row(12, "blocked", "stop"),
            row(13, "waiting", "outside"),
            row(17, "alert", "inside"),
        ];
        assert_eq!(
            runs(&checks).unwrap(),
            vec![
                (1, 2, Some(3)),
                (3, 3, Some(4)),
                (4, 4, Some(5)),
                (6, 6, None)
            ]
        );
        assert_eq!(runs(&checks[..3]).unwrap(), vec![(1, 2, None)]);
        assert!(runs(&[]).unwrap().is_empty());
    }

    #[test]
    fn malformed_or_unordered_checks_never_generate_a_run() {
        let first = row(3, "alert", "hit");
        for bad in [
            row(3, "waiting", "out"),
            row(1, "alert", "hit"),
            row(5, "unknown", "bad"),
            row(7, "blocked", " "),
            (9, "blocked".into(), None, "missing code".into()),
        ] {
            assert!(runs(&[first.clone(), bad]).is_err());
        }
    }
}
