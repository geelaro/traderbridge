//! Revision-aware evidence quality notices. No delivery or trading decisions.
use std::collections::BTreeMap;

// Record ID, asset, source, revision, availability, reliability.
pub type Revision = (String, String, String, u32, String, String);
// Latest input index and each active issue's first input index.
pub type Notice = (usize, Vec<(&'static str, usize)>);

pub fn notices(rows: &[Revision]) -> Result<Vec<Notice>, &'static str> {
    let mut records = BTreeMap::new();
    for (index, row) in rows.iter().enumerate() {
        let (id, asset, source, version, _, _) = row;
        if [id, asset, source].iter().any(|s| s.trim().is_empty()) || *version == 0 {
            return Err("证据编号、对象、来源或版本无效");
        }
        let versions = records.entry(id).or_insert_with(BTreeMap::new);
        let prior = versions.entry(*version).or_insert(index);
        if rows[*prior] != *row {
            return Err("同一证据版本存在冲突");
        }
    }
    let mut output = Vec::new();
    for versions in records.values() {
        let mut active = BTreeMap::new();
        let mut previous: Option<&Revision> = None;
        let mut latest = 0;
        for (offset, (&version, &index)) in versions.iter().enumerate() {
            let row = &rows[index];
            if version as usize != offset + 1 {
                return Err("证据版本不连续");
            }
            if let Some(prior) = previous {
                if prior.1 != row.1 {
                    return Err("证据修订改变了研究对象");
                }
                if prior.2 != row.2 {
                    active.clear();
                }
            }
            let availability = match row.4.as_str() {
                "missing" => Some("missing"),
                "delayed" => Some("delayed"),
                "current" | "historical" => None,
                _ => return Err("未知证据状态"),
            };
            let trust = match row.5.as_str() {
                "unverified" => Some("unverified"),
                "low" => Some("low"),
                "medium" | "high" => None,
                _ => return Err("未知可信度"),
            };
            let issues = [availability, trust];
            active.retain(|key, _| issues.contains(&Some(*key)));
            for issue in issues.into_iter().flatten() {
                active.entry(issue).or_insert(index);
            }
            latest = index;
            previous = Some(row);
        }
        if !active.is_empty() {
            output.push((latest, active.into_iter().collect()));
        }
    }
    Ok(output)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn row(version: u32, state: &str, trust: &str) -> Revision {
        (
            "one".into(),
            "A".into(),
            "feed".into(),
            version,
            state.into(),
            trust.into(),
        )
    }

    #[test]
    fn unordered_retries_and_recurring_issues() {
        let rows = [
            row(3, "missing", "low"),
            row(1, "missing", "low"),
            row(2, "current", "low"),
            row(3, "missing", "low"),
        ];
        assert_eq!(
            notices(&rows).unwrap(),
            vec![(0, vec![("low", 1), ("missing", 0)])]
        );
        let mut fixed = rows.to_vec();
        fixed.push(row(4, "current", "high"));
        assert!(notices(&fixed).unwrap().is_empty());
    }

    #[test]
    fn changing_sources_restarts_the_issue() {
        let first = row(1, "delayed", "unverified");
        let mut second = row(2, "delayed", "unverified");
        second.2 = "new".into();
        assert_eq!(
            notices(&[first, second]).unwrap(),
            vec![(1, vec![("delayed", 1), ("unverified", 1)])]
        );
    }

    #[test]
    fn invalid_history_does_not_suppress_notices() {
        let first = row(1, "current", "medium");
        for next in [
            row(1, "missing", "low"),
            row(3, "missing", "low"),
            row(2, "bad", "low"),
            row(2, "current", "bad"),
        ] {
            assert!(notices(&[first.clone(), next]).is_err());
        }
    }
}
