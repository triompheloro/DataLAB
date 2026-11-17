// SPDX-License-Identifier: AGPL-3.0-or-later
//! Python bindings exposing dl-expr, dl-sheet and dl-doc.

#[cfg(test)]
mod tests {
    #[test]
    fn crate_declares_the_project_licence_nfr_mnt_004() {
        assert_eq!(env!("CARGO_PKG_LICENSE"), "AGPL-3.0-or-later");
    }
}
