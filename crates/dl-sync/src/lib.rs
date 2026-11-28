// SPDX-License-Identifier: AGPL-3.0-or-later
//! DataLab sync service: the WebSocket endpoint through which editors of one document exchange
//! changes and presence (`FR-COLLAB-001`, `-002`, `-004`), and the store that keeps every
//! acknowledged change (`NFR-REL-001`).
//!
//! The protocol, the authorisation and the limits are written against two small interfaces, the
//! [`store::Store`] (PostgreSQL in the service, memory in the tests) and the [`clock::Clock`], so
//! that they are tested without a network. The service is configured by environment variables
//! (see [`config`]) and started by [`run`].
//!
//! Layout: [`protocol`] decodes frames; [`token`] verifies document tokens; [`presence`] checks
//! awareness states; [`limits`] holds the token bucket; [`service`] runs the connections and one
//! actor per loaded document; [`server`] speaks WebSocket and HTTP; [`postgres`] is the store.

pub mod clock;
pub mod config;
pub mod limits;
pub mod log;
pub mod memory;
pub mod metrics;
pub mod postgres;
pub mod presence;
pub mod protocol;
pub mod run;
pub mod server;
pub mod service;
pub mod store;
pub mod tls;
pub mod token;

mod actor;
mod connection;

/// The document kinds this build serves. Real kinds join the list with their work packages; the
/// test-only `scratch` kind is present only in builds with the `scratch` feature.
#[cfg(feature = "scratch")]
pub static KINDS: &[&dl_doc::Schema] = &[&dl_doc::scratch::SCRATCH];
/// The document kinds this build serves.
#[cfg(not(feature = "scratch"))]
pub static KINDS: &[&dl_doc::Schema] = &[];

#[cfg(test)]
mod fuzz;
