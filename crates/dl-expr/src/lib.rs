// SPDX-License-Identifier: AGPL-3.0-or-later
//! DataLab expression language.

#[cfg(test)]
mod tests {
    #[test]
    fn crate_declares_the_project_licence_nfr_mnt_004() {
        assert_eq!(env!("CARGO_PKG_LICENSE"), "AGPL-3.0-or-later");
    }
}
