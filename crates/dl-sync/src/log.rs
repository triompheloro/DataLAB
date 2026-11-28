// SPDX-License-Identifier: AGPL-3.0-or-later
//! JSON log lines (NFR-OPS-004): the time, the level, the service, the message, and the
//! identifiers the call gives. Never a token, an update or an awareness state: callers pass
//! identifiers and counts only.

use std::sync::Arc;

use serde_json::{Map, Value, json};

use crate::clock::Clock;

/// Where a finished line goes.
pub type Sink = Box<dyn Fn(String) + Send + Sync>;

/// Writes log lines.
pub struct Logger {
    clock: Arc<dyn Clock>,
    sink: Sink,
}

impl Logger {
    /// A logger that gives each line to `sink`.
    #[must_use]
    pub fn new(clock: Arc<dyn Clock>, sink: Sink) -> Self {
        Self { clock, sink }
    }

    /// A logger that writes to the standard output.
    #[must_use]
    pub fn stdout(clock: Arc<dyn Clock>) -> Self {
        Self::new(clock, Box::new(|line| println!("{line}")))
    }

    /// Writes a line at `level` with extra identifiers.
    pub fn log(&self, level: &str, message: &str, fields: &[(&str, String)]) {
        let mut line = Map::new();
        line.insert("time".to_owned(), json!(rfc3339(self.clock.unix_seconds())));
        line.insert("level".to_owned(), json!(level));
        line.insert("service".to_owned(), json!("sync"));
        line.insert("message".to_owned(), json!(message));
        for (name, value) in fields {
            line.insert((*name).to_owned(), Value::String(value.clone()));
        }
        (self.sink)(Value::Object(line).to_string());
    }

    /// An information line.
    pub fn info(&self, message: &str, fields: &[(&str, String)]) {
        self.log("info", message, fields);
    }

    /// A warning line.
    pub fn warn(&self, message: &str, fields: &[(&str, String)]) {
        self.log("warning", message, fields);
    }

    /// An error line.
    pub fn error(&self, message: &str, fields: &[(&str, String)]) {
        self.log("error", message, fields);
    }
}

/// `seconds` since the epoch as `YYYY-MM-DDTHH:MM:SSZ`.
#[must_use]
pub fn rfc3339(seconds: u64) -> String {
    let days = i64::try_from(seconds / 86_400).unwrap_or(0);
    let rest = seconds % 86_400;
    // Days since 1970-01-01 to a civil date (Howard Hinnant's algorithm).
    let shifted = days + 719_468;
    let era = shifted.div_euclid(146_097);
    let day_of_era = shifted.rem_euclid(146_097);
    let year_of_era =
        (day_of_era - day_of_era / 1_460 + day_of_era / 36_524 - day_of_era / 146_096) / 365;
    let day_of_year = day_of_era - (365 * year_of_era + year_of_era / 4 - year_of_era / 100);
    let month_index = (5 * day_of_year + 2) / 153;
    let day = day_of_year - (153 * month_index + 2) / 5 + 1;
    let month = if month_index < 10 {
        month_index + 3
    } else {
        month_index - 9
    };
    let year = year_of_era + era * 400 + i64::from(month <= 2);
    format!(
        "{year:04}-{month:02}-{day:02}T{:02}:{:02}:{:02}Z",
        rest / 3_600,
        rest % 3_600 / 60,
        rest % 60
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn times_are_written_in_utc_rfc_3339_nfr_ops_004() {
        assert_eq!(rfc3339(0), "1970-01-01T00:00:00Z");
        assert_eq!(rfc3339(951_782_400), "2000-02-29T00:00:00Z");
        assert_eq!(rfc3339(1_800_000_000), "2027-01-15T08:00:00Z");
        assert_eq!(rfc3339(1_709_251_199), "2024-02-29T23:59:59Z");
    }
}
