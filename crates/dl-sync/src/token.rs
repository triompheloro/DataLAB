// SPDX-License-Identifier: AGPL-3.0-or-later
//! Document tokens (authentication.md, "Tokens", signed token details): JWT in compact form,
//! signed with Ed25519, verified here with the public keys of `token_key`.
//!
//! The algorithm is fixed: a token whose header names any other is malformed, and the header is
//! never used to choose how to verify. The service's clock decides expiry, with no leeway. The
//! checks and their order are those of `datalab_api.auth.signed`, so that the same token gets the
//! same refusal reason on both sides.

use std::collections::HashMap;

use base64::Engine;
use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use ed25519_dalek::{Signature, VerifyingKey};
use serde_json::Value;
use uuid::Uuid;

/// The longest token accepted.
pub const MAX_TOKEN_BYTES: usize = 8192;
/// The longest lifetime of a signed token, in seconds.
pub const MAX_LIFETIME: u64 = 15 * 60;

/// The access a token grants.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Access {
    /// Receive updates, send presence.
    Read,
    /// Also send updates.
    Write,
}

impl Access {
    /// The word of the API.
    #[must_use]
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Read => "read",
            Self::Write => "write",
        }
    }
}

/// Why a token is refused: the vocabulary of the audit event `document.token_refused`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Refusal {
    /// Not a token of the form, or a claim is missing or of the wrong type.
    Malformed,
    /// Signed by a key the service does not know.
    Key,
    /// The signature does not verify.
    Signature,
    /// Issued for another endpoint family.
    Audience,
    /// Issued by another server.
    Issuer,
    /// Past its expiry.
    Expired,
    /// For another document.
    Document,
    /// The permission it carries is not the connection's.
    Permission,
}

impl Refusal {
    /// The reason as the inbox records it.
    #[must_use]
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Malformed => "malformed",
            Self::Key => "key",
            Self::Signature => "signature",
            Self::Audience => "audience",
            Self::Issuer => "issuer",
            Self::Expired => "expired",
            Self::Document => "document",
            Self::Permission => "permission",
        }
    }
}

/// What a verified document token says.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Claims {
    /// The user.
    pub user: Uuid,
    /// The document.
    pub document: Uuid,
    /// The access.
    pub access: Access,
    /// The second it expires, which is no longer valid.
    pub expires: u64,
}

/// The public keys that verify tokens, by identifier.
#[derive(Debug, Default)]
pub struct Keys {
    by_id: HashMap<String, VerifyingKey>,
}

impl Keys {
    /// Keys from the rows of `token_key`; a row that is not a valid key is skipped.
    #[must_use]
    pub fn from_rows(rows: &[(String, Vec<u8>)]) -> Self {
        let by_id = rows
            .iter()
            .filter_map(|(id, bytes)| {
                let raw: [u8; 32] = bytes.as_slice().try_into().ok()?;
                Some((id.clone(), VerifyingKey::from_bytes(&raw).ok()?))
            })
            .collect();
        Self { by_id }
    }

    /// Whether a key of this identifier is held.
    #[must_use]
    pub fn contains(&self, id: &str) -> bool {
        self.by_id.contains_key(id)
    }
}

/// The identifier a token names, if it can be read at all (for the cache of keys).
#[must_use]
pub fn key_id(token: &str) -> Option<String> {
    let header = header_of(token.split('.').next()?)?;
    header.get("kid")?.as_str().map(str::to_owned)
}

fn json_of(segment: &str) -> Option<Value> {
    serde_json::from_slice(&URL_SAFE_NO_PAD.decode(segment).ok()?).ok()
}

fn header_of(segment: &str) -> Option<serde_json::Map<String, Value>> {
    match json_of(segment)? {
        Value::Object(header) => Some(header),
        _ => None,
    }
}

fn whole_number(value: &Value) -> Option<u64> {
    value.as_u64()
}

/// Verifies a document token against the keys, the issuer and the time `now`.
///
/// # Errors
/// The reason the token is refused.
pub fn verify(keys: &Keys, token: &str, issuer: &str, now: u64) -> Result<Claims, Refusal> {
    if token.len() > MAX_TOKEN_BYTES {
        return Err(Refusal::Malformed);
    }
    let parts: Vec<&str> = token.split('.').collect();
    let [header, payload, signature] = parts[..] else {
        return Err(Refusal::Malformed);
    };
    let header = header_of(header).ok_or(Refusal::Malformed)?;
    if header.get("alg").and_then(Value::as_str) != Some("EdDSA") {
        return Err(Refusal::Malformed);
    }
    let kid = header
        .get("kid")
        .and_then(Value::as_str)
        .unwrap_or_default();
    let key = keys.by_id.get(kid).ok_or(Refusal::Key)?;
    let signature = URL_SAFE_NO_PAD
        .decode(signature)
        .ok()
        .and_then(|bytes| Signature::from_slice(&bytes).ok())
        .ok_or(Refusal::Signature)?;
    let signed = &token[..token.len() - parts[2].len() - 1];
    key.verify_strict(signed.as_bytes(), &signature)
        .map_err(|_| Refusal::Signature)?;
    let Some(Value::Object(claims)) = json_of(payload) else {
        return Err(Refusal::Malformed);
    };
    for required in ["iss", "aud", "sub", "iat", "exp", "jti"] {
        if !claims.contains_key(required) {
            return Err(Refusal::Malformed);
        }
    }
    if claims["aud"].as_str() != Some("sync") {
        return Err(Refusal::Audience);
    }
    if claims["iss"].as_str() != Some(issuer) {
        return Err(Refusal::Issuer);
    }
    let (Some(expires), Some(issued_at)) =
        (whole_number(&claims["exp"]), whole_number(&claims["iat"]))
    else {
        return Err(Refusal::Malformed);
    };
    if claims["jti"]
        .as_str()
        .and_then(|id| Uuid::parse_str(id).ok())
        .is_none()
    {
        return Err(Refusal::Malformed);
    }
    if expires <= now {
        return Err(Refusal::Expired);
    }
    // Only this server signs: a token it could not have issued is refused all the same.
    if issued_at > now || expires.saturating_sub(issued_at) > MAX_LIFETIME {
        return Err(Refusal::Malformed);
    }
    let uuid = |name: &str| {
        claims
            .get(name)?
            .as_str()
            .and_then(|id| Uuid::parse_str(id).ok())
    };
    let access = match claims.get("access").and_then(Value::as_str) {
        Some("read") => Access::Read,
        Some("write") => Access::Write,
        _ => return Err(Refusal::Malformed),
    };
    match (uuid("sub"), uuid("doc")) {
        (Some(user), Some(document)) => Ok(Claims {
            user,
            document,
            access,
            expires,
        }),
        _ => Err(Refusal::Malformed),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rows_that_are_not_keys_are_skipped_and_ids_are_read_from_tokens_t_api_08() {
        let signing = ed25519_dalek::SigningKey::from_bytes(&[1; 32]);
        let rows = vec![
            (
                "good".to_owned(),
                signing.verifying_key().to_bytes().to_vec(),
            ),
            ("short".to_owned(), vec![1, 2, 3]),
        ];
        let keys = Keys::from_rows(&rows);
        assert!(keys.contains("good"));
        assert!(!keys.contains("short"));
        let header = URL_SAFE_NO_PAD.encode(br#"{"alg":"EdDSA","kid":"abc"}"#);
        assert_eq!(key_id(&format!("{header}.x.y")), Some("abc".to_owned()));
        assert_eq!(key_id("nonsense"), None);
        assert_eq!(
            key_id(&format!("{}.x.y", URL_SAFE_NO_PAD.encode(b"[]"))),
            None
        );
        assert_eq!(
            key_id(&format!("{}.x.y", URL_SAFE_NO_PAD.encode(br#"{"kid":3}"#))),
            None
        );
        assert_eq!(Access::Read.as_str(), "read");
        assert_eq!(Access::Write.as_str(), "write");
        assert_eq!(Refusal::Document.as_str(), "document");
    }
}
