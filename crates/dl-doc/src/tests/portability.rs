// SPDX-License-Identifier: AGPL-3.0-or-later
//! Criterion 7: the crate reaches no file, clock or network; the host passes what is needed. The
//! `wasm32-unknown-unknown` build is checked by `just lint`.

#[test]
fn the_crate_uses_no_file_clock_or_network_fr_collab_003() {
    let sources = [
        include_str!("../lib.rs"),
        include_str!("../schema.rs"),
        include_str!("../document.rs"),
        include_str!("../read.rs"),
        include_str!("../write.rs"),
        include_str!("../diff.rs"),
        include_str!("../replace.rs"),
        include_str!("../error.rs"),
        include_str!("../scratch.rs"),
        include_str!("../fuzz.rs"),
    ];
    for source in sources {
        for forbidden in [
            "std::fs",
            "std::time",
            "std::net",
            "std::env",
            "std::process",
            "SystemTime",
            "Instant",
        ] {
            assert!(!source.contains(forbidden), "{forbidden}");
        }
    }
}

#[test]
fn crate_declares_the_project_licence_nfr_mnt_004() {
    assert_eq!(env!("CARGO_PKG_LICENSE"), "AGPL-3.0-or-later");
}
