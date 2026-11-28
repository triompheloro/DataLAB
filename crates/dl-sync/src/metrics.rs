// SPDX-License-Identifier: AGPL-3.0-or-later
//! The service's metrics in the Prometheus text format (NFR-OPS-004): counts only, never a value
//! of a document or a user.

use std::collections::BTreeMap;
use std::fmt::Write;
use std::sync::Mutex;
use std::sync::atomic::{AtomicI64, AtomicU64, Ordering};

/// The counters and gauges of the service.
#[derive(Default)]
pub struct Metrics {
    connections: AtomicI64,
    documents: AtomicI64,
    updates_stored: AtomicU64,
    refusals: Mutex<BTreeMap<u16, u64>>,
}

impl Metrics {
    /// A connection opened (`1`) or closed (`-1`).
    pub fn connection(&self, change: i64) {
        self.connections.fetch_add(change, Ordering::SeqCst);
    }

    /// The connections open.
    #[must_use]
    pub fn connections(&self) -> i64 {
        self.connections.load(Ordering::SeqCst)
    }

    /// A document loaded (`1`) or unloaded (`-1`).
    pub fn document(&self, change: i64) {
        self.documents.fetch_add(change, Ordering::SeqCst);
    }

    /// An update was stored.
    pub fn update_stored(&self) {
        self.updates_stored.fetch_add(1, Ordering::SeqCst);
    }

    /// A connection was closed by the service with `code`.
    pub fn refusal(&self, code: u16) {
        let mut refusals = self
            .refusals
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        *refusals.entry(code).or_default() += 1;
    }

    /// The metrics as a Prometheus scrape reads them.
    #[must_use]
    pub fn render(&self) -> String {
        let mut text = String::new();
        let mut family = |name: &str, kind: &str, help: &str, rows: &str| {
            let _ = write!(text, "# HELP {name} {help}\n# TYPE {name} {kind}\n{rows}");
        };
        family(
            "dl_sync_connections",
            "gauge",
            "Open WebSocket connections.",
            &format!("dl_sync_connections {}\n", self.connections()),
        );
        family(
            "dl_sync_documents_loaded",
            "gauge",
            "Documents held in memory.",
            &format!(
                "dl_sync_documents_loaded {}\n",
                self.documents.load(Ordering::SeqCst)
            ),
        );
        family(
            "dl_sync_updates_stored_total",
            "counter",
            "Updates stored.",
            &format!(
                "dl_sync_updates_stored_total {}\n",
                self.updates_stored.load(Ordering::SeqCst)
            ),
        );
        let mut rows = String::new();
        for (code, count) in self
            .refusals
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .iter()
        {
            let _ = writeln!(rows, "dl_sync_refusals_total{{code=\"{code}\"}} {count}");
        }
        family(
            "dl_sync_refusals_total",
            "counter",
            "Connections closed by the service, by close code.",
            &rows,
        );
        text
    }
}
