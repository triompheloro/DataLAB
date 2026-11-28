// SPDX-License-Identifier: AGPL-3.0-or-later
//! The wall clock, which decides when a token expires. Timers use the runtime's own clock.

use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

/// Seconds since the Unix epoch.
pub trait Clock: Send + Sync + 'static {
    /// The current time.
    fn unix_seconds(&self) -> u64;

    /// The current time in milliseconds, for deadlines that must not be late by a second.
    fn unix_millis(&self) -> u64 {
        self.unix_seconds().saturating_mul(1000)
    }
}

/// The system's clock.
#[derive(Debug, Default)]
pub struct SystemClock;

impl Clock for SystemClock {
    fn unix_seconds(&self) -> u64 {
        self.unix_millis() / 1000
    }

    fn unix_millis(&self) -> u64 {
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_or(0, |elapsed| {
                u64::try_from(elapsed.as_millis()).unwrap_or(u64::MAX)
            })
    }
}

/// A clock that only moves when told to, for tests.
#[derive(Debug)]
pub struct ManualClock(AtomicU64);

// Milliseconds inside; `unix_seconds` is the whole seconds.

impl ManualClock {
    /// A clock showing `start`.
    #[must_use]
    pub fn new(start: u64) -> Self {
        Self(AtomicU64::new(start.saturating_mul(1000)))
    }

    /// Moves the clock forward.
    pub fn advance(&self, seconds: u64) {
        self.advance_millis(seconds.saturating_mul(1000));
    }

    /// Moves the clock forward by milliseconds.
    pub fn advance_millis(&self, milliseconds: u64) {
        self.0.fetch_add(milliseconds, Ordering::SeqCst);
    }
}

impl Clock for ManualClock {
    fn unix_seconds(&self) -> u64 {
        self.unix_millis() / 1000
    }

    fn unix_millis(&self) -> u64 {
        self.0.load(Ordering::SeqCst)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_system_clock_is_after_2024_and_the_manual_clock_moves_only_when_told_nfr_rel_001() {
        assert!(SystemClock.unix_seconds() > 1_700_000_000);
        let clock = ManualClock::new(10);
        assert_eq!(clock.unix_seconds(), 10);
        clock.advance(5);
        assert_eq!(clock.unix_seconds(), 15);
    }
}
