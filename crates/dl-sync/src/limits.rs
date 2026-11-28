// SPDX-License-Identifier: AGPL-3.0-or-later
//! A token bucket: a rate and a burst (realtime.md, "Limits").

use tokio::time::Instant;

/// Allows `rate` events a second after a burst of `burst`.
#[derive(Debug)]
pub struct TokenBucket {
    burst: f64,
    rate: f64,
    tokens: f64,
    last: Instant,
}

impl TokenBucket {
    /// A full bucket.
    #[must_use]
    pub fn new(rate: u32, burst: u32, now: Instant) -> Self {
        Self {
            burst: f64::from(burst),
            rate: f64::from(rate),
            tokens: f64::from(burst),
            last: now,
        }
    }

    /// Takes one token if there is one.
    pub fn allow(&mut self, now: Instant) -> bool {
        let elapsed = now.saturating_duration_since(self.last);
        self.last = now;
        self.tokens = (self.tokens + elapsed.as_secs_f64() * self.rate).min(self.burst);
        if self.tokens >= 1.0 {
            self.tokens -= 1.0;
            true
        } else {
            false
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::time::Duration;

    #[test]
    fn a_burst_is_allowed_then_the_rate_applies_fr_collab_001() {
        let start = Instant::now();
        let mut bucket = TokenBucket::new(60, 200, start);
        assert!((0..200).all(|_| bucket.allow(start)));
        assert!(!bucket.allow(start));
        // One second gives 60 tokens back, and no more than the burst accumulates.
        let later = start + Duration::from_secs(1);
        assert!((0..60).all(|_| bucket.allow(later)));
        assert!(!bucket.allow(later));
        let much_later = later + Duration::from_secs(3_600);
        assert!((0..200).all(|_| bucket.allow(much_later)));
        assert!(!bucket.allow(much_later));
    }
}
