// SPDX-License-Identifier: AGPL-3.0-or-later
#[test]
#[ignore]
fn without_an_issue() {}

#[test]
#[ignore = "slow, #42"]
fn with_an_issue() {}
