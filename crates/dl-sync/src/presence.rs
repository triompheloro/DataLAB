// SPDX-License-Identifier: AGPL-3.0-or-later
//! Presence (`FR-COLLAB-004`; #158, decision 10): the awareness states of a document's clients,
//! validated, with the `user` part set by the server from the token.

use std::collections::BTreeMap;

use serde_json::{Map, Value, json};

use crate::protocol::Entry;

/// The largest awareness state, in bytes.
pub const MAX_STATE_BYTES: usize = 4096;
/// The largest clock accepted: Yjs clocks are integers a browser can hold exactly, and a larger
/// one could not be followed by a removal (`clock + 1`).
pub const MAX_CLOCK: u64 = 1 << 53;
/// The most Yjs client ids one connection may use, and entries one update may carry.
pub const MAX_CLIENTS_PER_CONNECTION: usize = 8;
const KEYS: [&str; 4] = ["user", "selection", "editing", "view"];
const SELECTION_KINDS: [&str; 6] = [
    "cell",
    "visual",
    "step",
    "notebook_cell",
    "measure",
    "relationship",
];

/// Why a state is refused: the close code follows.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Fault {
    /// Not a state of the specification: 4400.
    Malformed,
    /// Larger than the limit: 4413.
    TooLarge,
}

impl Fault {
    /// The WebSocket close code of the fault.
    #[must_use]
    pub fn close_code(self) -> u16 {
        match self {
            Self::Malformed => 4400,
            Self::TooLarge => 4413,
        }
    }
}

/// The colour of a user, `presence-1` to `presence-8`, from a stable hash of the user id.
#[must_use]
pub fn color(user: &str) -> String {
    // FNV-1a: stable across runs and builds, which the standard hasher does not promise.
    let hash = user.bytes().fold(0xcbf2_9ce4_8422_2325_u64, |hash, byte| {
        (hash ^ u64::from(byte)).wrapping_mul(0x0100_0000_01b3)
    });
    format!("presence-{}", hash % 8 + 1)
}

/// Checks a state and sets its `user` part. `null` (a client that left) is kept as it is.
///
/// # Errors
/// The state is too large, or is not an object of the keys and kinds of the specification.
pub fn sanitise(state: &str, user: &str) -> Result<String, Fault> {
    if state.len() > MAX_STATE_BYTES {
        return Err(Fault::TooLarge);
    }
    let parsed: Value = serde_json::from_str(state).map_err(|_| Fault::Malformed)?;
    let Value::Object(mut fields) = parsed else {
        return if parsed.is_null() {
            Ok("null".to_owned())
        } else {
            Err(Fault::Malformed)
        };
    };
    if fields.keys().any(|key| !KEYS.contains(&key.as_str())) {
        return Err(Fault::Malformed);
    }
    for key in &KEYS[1..] {
        match fields.get(*key) {
            None => {}
            Some(Value::Object(part)) => {
                if *key == "selection" && !selection_kind_is_known(part) {
                    return Err(Fault::Malformed);
                }
            }
            Some(_) => return Err(Fault::Malformed),
        }
    }
    fields.insert(
        "user".to_owned(),
        json!({ "id": user, "color": color(user) }),
    );
    Ok(Value::Object(fields).to_string())
}

fn selection_kind_is_known(selection: &Map<String, Value>) -> bool {
    selection
        .get("kind")
        .and_then(Value::as_str)
        .is_some_and(|kind| SELECTION_KINDS.contains(&kind))
}

struct Slot {
    clock: u64,
    state: Option<String>,
    owner: u64,
}

/// The awareness states of one document: which connection owns each Yjs client id, and the
/// latest state and clock of each.
#[derive(Default)]
pub struct Presence {
    slots: BTreeMap<u64, Slot>,
}

impl Presence {
    /// Takes an update from connection `connection`, whose user is `user`; the entries to relay
    /// to the others, with their states sanitised. Nothing is taken when the update is refused.
    ///
    /// # Errors
    /// A state is refused, an id belongs to another connection, or the connection would use too
    /// many ids.
    pub fn accept(
        &mut self,
        connection: u64,
        user: &str,
        entries: Vec<Entry>,
    ) -> Result<Vec<Entry>, Fault> {
        if entries.len() > MAX_CLIENTS_PER_CONNECTION {
            return Err(Fault::Malformed);
        }
        let mut checked = Vec::with_capacity(entries.len());
        let mut owned: Vec<u64> = self
            .slots
            .iter()
            .filter(|(_, slot)| slot.owner == connection)
            .map(|(client, _)| *client)
            .collect();
        for entry in entries {
            if entry.clock > MAX_CLOCK {
                return Err(Fault::Malformed);
            }
            let state = sanitise(&entry.state, user)?;
            match self.slots.get(&entry.client) {
                Some(slot) if slot.owner != connection => return Err(Fault::Malformed),
                Some(_) => {}
                None => {
                    if !owned.contains(&entry.client) {
                        owned.push(entry.client);
                    }
                }
            }
            checked.push(Entry { state, ..entry });
        }
        if owned.len() > MAX_CLIENTS_PER_CONNECTION {
            return Err(Fault::Malformed);
        }
        let mut relayed = Vec::new();
        for entry in checked {
            let removal = entry.state == "null";
            let newer = match self.slots.get(&entry.client) {
                None => !removal,
                Some(slot) => {
                    entry.clock > slot.clock
                        || (entry.clock == slot.clock && removal && slot.state.is_some())
                }
            };
            if newer {
                self.slots.insert(
                    entry.client,
                    Slot {
                        clock: entry.clock,
                        state: (!removal).then(|| entry.state.clone()),
                        owner: connection,
                    },
                );
                relayed.push(entry);
            }
        }
        Ok(relayed)
    }

    /// The states of the clients present.
    #[must_use]
    pub fn present(&self) -> Vec<Entry> {
        self.slots
            .iter()
            .filter_map(|(client, slot)| {
                Some(Entry {
                    client: *client,
                    clock: slot.clock,
                    state: slot.state.clone()?,
                })
            })
            .collect()
    }

    /// Forgets the clients of a connection that left; the removals to relay to the others.
    pub fn leave(&mut self, connection: u64) -> Vec<Entry> {
        let mut removals = Vec::new();
        self.slots.retain(|client, slot| {
            if slot.owner != connection {
                return true;
            }
            if slot.state.is_some() {
                removals.push(Entry {
                    client: *client,
                    clock: slot.clock + 1,
                    state: "null".to_owned(),
                });
            }
            false
        });
        removals
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn entry(client: u64, clock: u64, state: &str) -> Entry {
        Entry {
            client,
            clock,
            state: state.to_owned(),
        }
    }

    #[test]
    fn the_colour_of_a_user_is_one_of_eight_and_does_not_change_fr_collab_004() {
        let colours: Vec<String> = (0..200).map(|n| color(&format!("user-{n}"))).collect();
        assert!(
            colours
                .iter()
                .all(|c| (1..=8).any(|n| *c == format!("presence-{n}")))
        );
        assert_eq!(color("user-1"), color("user-1"));
        // A fixed value, so that a change of the hash is noticed.
        assert_eq!(color("a"), "presence-5");
        let distinct: std::collections::BTreeSet<_> = colours.iter().collect();
        assert_eq!(distinct.len(), 8);
    }

    #[test]
    fn sanitise_sets_the_user_and_refuses_what_the_specification_does_not_know_fr_collab_004() {
        let state = r#"{"user":{"id":"x"},"view":{"tab":"t"},"selection":{"kind":"cell"}}"#;
        let clean: Value = serde_json::from_str(&sanitise(state, "u1").unwrap()).unwrap();
        assert_eq!(clean["user"], json!({"id": "u1", "color": color("u1")}));
        assert_eq!(sanitise("null", "u1"), Ok("null".to_owned()));
        assert_eq!(sanitise("{}", "u1").map(|s| s.contains("u1")), Ok(true));
        let large = format!(
            r#"{{"editing":{{"field":"{}"}}}}"#,
            "x".repeat(MAX_STATE_BYTES)
        );
        assert_eq!(sanitise(&large, "u1"), Err(Fault::TooLarge));
        for bad in [
            "{",
            "3",
            "[]",
            r#"{"a":1}"#,
            r#"{"view":1}"#,
            r#"{"selection":{}}"#,
            r#"{"selection":{"kind":"nope"}}"#,
            r#"{"selection":{"kind":3}}"#,
        ] {
            assert_eq!(sanitise(bad, "u1"), Err(Fault::Malformed), "{bad}");
        }
        assert_eq!(Fault::Malformed.close_code(), 4400);
        assert_eq!(Fault::TooLarge.close_code(), 4413);
    }

    #[test]
    fn states_are_owned_by_one_connection_and_clocks_only_go_up_fr_collab_004() {
        let mut presence = Presence::default();
        let first = presence.accept(1, "u1", vec![entry(10, 1, "{}")]).unwrap();
        assert_eq!(first.len(), 1);
        assert_eq!(
            presence.accept(2, "u2", vec![entry(10, 2, "{}")]),
            Err(Fault::Malformed)
        );
        assert_eq!(
            presence.accept(1, "u1", vec![entry(10, 1, "{}")]).unwrap(),
            Vec::new()
        );
        assert_eq!(
            presence
                .accept(1, "u1", vec![entry(10, 2, "{}")])
                .unwrap()
                .len(),
            1
        );
        assert_eq!(
            presence
                .accept(1, "u1", vec![entry(11, 1, "null")])
                .unwrap(),
            Vec::new()
        );
        assert_eq!(presence.present().len(), 1);
        // A removal at the same clock wins; the removed slot keeps ignoring older states.
        assert_eq!(
            presence
                .accept(1, "u1", vec![entry(10, 2, "null")])
                .unwrap()
                .len(),
            1
        );
        assert_eq!(presence.present(), Vec::new());
        assert_eq!(
            presence
                .accept(1, "u1", vec![entry(10, 2, "null")])
                .unwrap(),
            Vec::new()
        );
        assert_eq!(
            presence.accept(1, "u1", vec![entry(10, 1, "{}")]).unwrap(),
            Vec::new()
        );
        // A clock a browser cannot hold is refused, and the largest one can still be removed.
        assert_eq!(
            presence.accept(5, "u5", vec![entry(40, u64::MAX, "{}")]),
            Err(Fault::Malformed)
        );
        assert_eq!(
            presence.accept(5, "u5", vec![entry(40, MAX_CLOCK + 1, "{}")]),
            Err(Fault::Malformed)
        );
        presence
            .accept(5, "u5", vec![entry(40, MAX_CLOCK, "{}")])
            .unwrap();
        assert_eq!(presence.leave(5), vec![entry(40, MAX_CLOCK + 1, "null")]);
        // An id twice in one update is one id.
        let twice = vec![entry(30, 1, "{}"), entry(30, 2, "{}")];
        assert_eq!(presence.accept(4, "u4", twice).unwrap().len(), 2);
        // Too many ids, in one update or over time, and nothing is taken from a refused update.
        let many: Vec<Entry> = (0..9).map(|n| entry(100 + n, 1, "{}")).collect();
        assert_eq!(presence.accept(3, "u3", many), Err(Fault::Malformed));
        for n in 0..8 {
            presence
                .accept(3, "u3", vec![entry(200 + n, 1, "{}")])
                .unwrap();
        }
        assert_eq!(
            presence.accept(3, "u3", vec![entry(300, 1, "{}")]),
            Err(Fault::Malformed)
        );
        let mixed = vec![entry(200, 2, "{}"), entry(201, 2, "{")];
        assert_eq!(presence.accept(3, "u3", mixed), Err(Fault::Malformed));
        assert_eq!(
            presence
                .present()
                .iter()
                .find(|e| e.client == 200)
                .unwrap()
                .clock,
            1
        );
    }

    #[test]
    fn leaving_removes_the_states_of_the_connection_fr_collab_004() {
        let mut presence = Presence::default();
        presence
            .accept(1, "u1", vec![entry(10, 4, "{}"), entry(11, 1, "{}")])
            .unwrap();
        presence
            .accept(1, "u1", vec![entry(11, 2, "null")])
            .unwrap();
        presence.accept(2, "u2", vec![entry(20, 1, "{}")]).unwrap();
        assert_eq!(presence.leave(1), vec![entry(10, 5, "null")]);
        assert_eq!(presence.present().len(), 1);
        assert_eq!(presence.leave(1), Vec::new());
    }
}
