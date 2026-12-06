// SPDX-License-Identifier: AGPL-3.0-or-later
//! Suggestions for unknown names (`FR-EXPR-009`): the closest candidate, if one is close.

/// The optimal string alignment distance (Levenshtein with adjacent transpositions), on
/// case-folded characters.
fn distance(a: &str, b: &str) -> usize {
    let a: Vec<char> = a.chars().flat_map(char::to_lowercase).collect();
    let b: Vec<char> = b.chars().flat_map(char::to_lowercase).collect();
    let mut rows = vec![vec![0usize; b.len() + 1]; a.len() + 1];
    for (i, row) in rows.iter_mut().enumerate() {
        row[0] = i;
    }
    for (j, cell) in rows[0].iter_mut().enumerate() {
        *cell = j;
    }
    for i in 1..=a.len() {
        for j in 1..=b.len() {
            let cost = usize::from(a[i - 1] != b[j - 1]);
            let mut best = (rows[i - 1][j] + 1)
                .min(rows[i][j - 1] + 1)
                .min(rows[i - 1][j - 1] + cost);
            if i > 1 && j > 1 && a[i - 1] == b[j - 2] && a[i - 2] == b[j - 1] {
                best = best.min(rows[i - 2][j - 2] + 1);
            }
            rows[i][j] = best;
        }
    }
    rows[a.len()][b.len()]
}

/// The candidate closest to `name`, within a distance that grows with the length of the name;
/// the first one on a tie. Names of 3 characters or fewer only match another case.
#[must_use]
pub fn closest<'a>(name: &str, candidates: impl IntoIterator<Item = &'a str>) -> Option<&'a str> {
    // A long name is not compared with the matrix: it is far from every real name.
    if name.chars().count() > 64 {
        return None;
    }
    let limit = match name.chars().count() {
        0..=3 => 0,
        4..=5 => 1,
        _ => 2,
    };
    let mut best: Option<(usize, &str)> = None;
    for candidate in candidates {
        if candidate.chars().count() > 64 {
            continue;
        }
        // Too different in length to be within the limit: not worth the matrix.
        if candidate.chars().count().abs_diff(name.chars().count()) > limit {
            continue;
        }
        let found = distance(name, candidate);
        if found <= limit && best.is_none_or(|(known, _)| found < known) {
            best = Some((found, candidate));
        }
    }
    best.map(|(_, candidate)| candidate)
}
