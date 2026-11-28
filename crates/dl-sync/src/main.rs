// SPDX-License-Identifier: AGPL-3.0-or-later
//! The `dl-sync` binary: see [`dl_sync::run`] and [`dl_sync::config`].

#[tokio::main]
async fn main() -> std::process::ExitCode {
    dl_sync::run::main().await
}
