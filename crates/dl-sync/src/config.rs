// SPDX-License-Identifier: AGPL-3.0-or-later
//! The service's configuration, read from environment variables.
//!
//! | Variable | Meaning | Default |
//! |---|---|---|
//! | `DL_HOSTNAME` | The installation's host name; `Origin` must be `https://<DL_HOSTNAME>` and tokens are issued by it | required |
//! | `DL_SYNC_LISTEN` | Address of the WebSocket endpoint | `0.0.0.0:8081` |
//! | `DL_SYNC_HEALTH_LISTEN` | Address of `/healthz`, `/readyz` and `/metrics` | `0.0.0.0:9101` |
//! | `DL_DATABASE_HOST`, `DL_DATABASE_PORT`, `DL_DATABASE_NAME` | The metadata database | `postgres`, `5432`, `datalab` |
//! | `DL_SYNC_DATABASE_USER` | The login role, a member of `datalab_sync` | `datalab_sync_login` |
//! | `DL_SYNC_DATABASE_PASSWORD_FILE` | A file holding that role's password; without it, none is sent | none |
//! | `DL_INTERNAL_TLS` | `on` or `off`: TLS to PostgreSQL with a client certificate | `on` |
//! | `DL_SECRETS_PATH` | The secrets volume; with TLS on, `tls/ca.pem`, `tls/cert.pem`, `tls/key.pem` are read from it | `/run/secrets/datalab` |
//! | `DL_INTERNAL_TLS` (listeners) | With `on`, both listeners speak TLS 1.3 and require a client certificate of the accepted callers: `tls/callers.pem` when present (the gateway and the health probe), else `tls/ca.pem` | |
//! | `DL_LOG_LEVEL` | Not read: the service logs information, warnings and errors | |

use std::net::SocketAddr;
use std::path::PathBuf;

/// The limits of realtime.md, "Limits", and the timings of its common rules.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Limits {
    /// The largest message, in bytes.
    pub message_bytes: usize,
    /// The largest text (control) message, in bytes.
    pub text_bytes: usize,
    /// Frames a second per client.
    pub frames_per_second: u32,
    /// The burst of frames.
    pub frame_burst: u32,
    /// Clients per document.
    pub clients_per_document: usize,
    /// The largest compacted document, in bytes.
    pub document_bytes: usize,
    /// Seconds to send a valid `auth`.
    pub auth_seconds: u64,
    /// Seconds between pings.
    pub ping_seconds: u64,
    /// Seconds of silence after which a client is dropped.
    pub silence_seconds: u64,
    /// Stored updates that trigger a compaction.
    pub compact_after_updates: u32,
    /// Seconds after the first uncompacted update that trigger a compaction.
    pub compact_after_seconds: u64,
    /// Seconds after the first change since the last version that trigger an automatic version
    /// (collaboration.md, "Versions and publishing").
    pub version_after_seconds: u64,
}

impl Default for Limits {
    fn default() -> Self {
        Self {
            message_bytes: 1_048_576,
            text_bytes: 65_536,
            frames_per_second: 60,
            frame_burst: 200,
            clients_per_document: 50,
            document_bytes: 20 * 1_048_576,
            auth_seconds: 5,
            ping_seconds: 20,
            silence_seconds: 45,
            compact_after_updates: 500,
            compact_after_seconds: 60,
            version_after_seconds: 600,
        }
    }
}

/// The files of the TLS connection to PostgreSQL.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TlsFiles {
    /// The installation's authority.
    pub authority: PathBuf,
    /// The service's certificate.
    pub certificate: PathBuf,
    /// The service's key.
    pub key: PathBuf,
}

/// The files of the TLS of the service's own listeners (WebSocket and probes).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ListenerTls {
    /// The service's certificate.
    pub certificate: PathBuf,
    /// The service's key.
    pub key: PathBuf,
    /// The authority whose certificates the service accepts from its callers.
    pub callers: PathBuf,
    /// The authority that verifies the service's own certificate, for the container health check.
    pub authority: PathBuf,
    /// The health check's certificate and key: `tls/probe/` when present, else the service's own.
    pub probe: (PathBuf, PathBuf),
}

/// Where the database is and how to reach it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct DatabaseConfig {
    /// The host.
    pub host: String,
    /// The port.
    pub port: u16,
    /// The database.
    pub name: String,
    /// The login role.
    pub user: String,
    /// Its password, if one is needed.
    pub password: Option<String>,
    /// TLS, when on.
    pub tls: Option<TlsFiles>,
}

/// The whole configuration.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Config {
    /// `DL_HOSTNAME`.
    pub hostname: String,
    /// The WebSocket endpoint.
    pub listen: SocketAddr,
    /// The health and metrics endpoint.
    pub health_listen: SocketAddr,
    /// The database.
    pub database: DatabaseConfig,
    /// TLS of the two listeners, when `DL_INTERNAL_TLS` is on.
    pub listeners: Option<ListenerTls>,
    /// The limits.
    pub limits: Limits,
}

/// A configuration that cannot be used.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ConfigError(pub String);

impl std::fmt::Display for ConfigError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(&self.0)
    }
}

impl std::error::Error for ConfigError {}

fn address(
    lookup: &dyn Fn(&str) -> Option<String>,
    name: &str,
    default: &str,
) -> Result<SocketAddr, ConfigError> {
    let text = lookup(name).unwrap_or_else(|| default.to_owned());
    text.parse()
        .map_err(|_| ConfigError(format!("{name} is not an address such as 0.0.0.0:8081")))
}

/// Reads the configuration with `lookup`, which gives the value of a variable.
///
/// # Errors
/// A required variable is missing, or a value cannot be read. The message names the variable,
/// never its value.
pub fn from_env(lookup: &dyn Fn(&str) -> Option<String>) -> Result<Config, ConfigError> {
    let hostname = lookup("DL_HOSTNAME")
        .filter(|name| !name.is_empty() && !name.contains(['/', ' ', ':']))
        .ok_or_else(|| ConfigError("DL_HOSTNAME is required, as a host name".to_owned()))?;
    let port = lookup("DL_DATABASE_PORT").unwrap_or_else(|| "5432".to_owned());
    let port = port
        .parse()
        .map_err(|_| ConfigError("DL_DATABASE_PORT is not a port".to_owned()))?;
    let password = match lookup("DL_SYNC_DATABASE_PASSWORD_FILE") {
        None => None,
        Some(path) => Some(
            std::fs::read_to_string(&path)
                .map_err(|_| {
                    ConfigError("DL_SYNC_DATABASE_PASSWORD_FILE cannot be read".to_owned())
                })?
                .trim_end_matches(['\n', '\r'])
                .to_owned(),
        ),
    };
    let tls = match lookup("DL_INTERNAL_TLS").as_deref() {
        Some("off") => None,
        Some("on") | None => {
            let secrets = PathBuf::from(
                lookup("DL_SECRETS_PATH").unwrap_or_else(|| "/run/secrets/datalab".to_owned()),
            );
            Some(TlsFiles {
                authority: secrets.join("tls/ca.pem"),
                certificate: secrets.join("tls/cert.pem"),
                key: secrets.join("tls/key.pem"),
            })
        }
        Some(_) => return Err(ConfigError("DL_INTERNAL_TLS is on or off".to_owned())),
    };
    let listeners = tls.as_ref().map(|files| {
        let folder = PathBuf::from(
            lookup("DL_SECRETS_PATH").unwrap_or_else(|| "/run/secrets/datalab".to_owned()),
        )
        .join("tls");
        let own_callers = folder.join("callers.pem");
        let probe = folder.join("probe");
        ListenerTls {
            certificate: files.certificate.clone(),
            key: files.key.clone(),
            callers: if own_callers.is_file() {
                own_callers
            } else {
                files.authority.clone()
            },
            authority: files.authority.clone(),
            probe: if probe.is_dir() {
                (probe.join("cert.pem"), probe.join("key.pem"))
            } else {
                (files.certificate.clone(), files.key.clone())
            },
        }
    });
    Ok(Config {
        hostname,
        listen: address(lookup, "DL_SYNC_LISTEN", "0.0.0.0:8081")?,
        health_listen: address(lookup, "DL_SYNC_HEALTH_LISTEN", "0.0.0.0:9101")?,
        database: DatabaseConfig {
            host: lookup("DL_DATABASE_HOST").unwrap_or_else(|| "postgres".to_owned()),
            port,
            name: lookup("DL_DATABASE_NAME").unwrap_or_else(|| "datalab".to_owned()),
            user: lookup("DL_SYNC_DATABASE_USER")
                .unwrap_or_else(|| "datalab_sync_login".to_owned()),
            password,
            tls,
        },
        listeners,
        limits: Limits::default(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    fn lookup(pairs: &[(&str, &str)]) -> impl Fn(&str) -> Option<String> + use<> {
        let map: HashMap<String, String> = pairs
            .iter()
            .map(|(k, v)| ((*k).to_owned(), (*v).to_owned()))
            .collect();
        move |name| map.get(name).cloned()
    }

    #[test]
    fn defaults_and_overrides_nfr_ops_004() {
        let config = from_env(&lookup(&[("DL_HOSTNAME", "datalab.example")])).unwrap();
        assert_eq!(config.listen.port(), 8081);
        assert_eq!(config.health_listen.port(), 9101);
        assert_eq!(config.database.port, 5432);
        assert_eq!(config.database.host, "postgres");
        assert_eq!(config.database.user, "datalab_sync_login");
        let tls = config.database.tls.unwrap();
        assert!(tls.certificate.ends_with("tls/cert.pem"));
        assert_eq!(config.limits, Limits::default());

        let password = std::env::temp_dir().join(format!("dl-sync-pw-{}", std::process::id()));
        std::fs::write(&password, "s3cret\n").unwrap();
        let config = from_env(&lookup(&[
            ("DL_HOSTNAME", "h"),
            ("DL_SYNC_LISTEN", "127.0.0.1:1"),
            ("DL_SYNC_HEALTH_LISTEN", "127.0.0.1:2"),
            ("DL_DATABASE_HOST", "db"),
            ("DL_DATABASE_PORT", "6543"),
            ("DL_DATABASE_NAME", "n"),
            ("DL_SYNC_DATABASE_USER", "u"),
            ("DL_SYNC_DATABASE_PASSWORD_FILE", password.to_str().unwrap()),
            ("DL_INTERNAL_TLS", "off"),
        ]))
        .unwrap();
        std::fs::remove_file(&password).unwrap();
        assert_eq!(config.listen.port(), 1);
        assert_eq!(config.database.password.as_deref(), Some("s3cret"));
        assert_eq!(config.database.tls, None);
        assert_eq!(
            (config.database.port, config.database.name.as_str()),
            (6543, "n")
        );
    }

    #[test]
    fn the_listeners_use_tls_with_the_accepted_callers_and_the_probe_certificate_t_api_15() {
        let folder = std::env::temp_dir().join(format!("dl-sync-tls-{}", std::process::id()));
        std::fs::create_dir_all(folder.join("tls")).unwrap();
        let secrets = folder.to_str().unwrap();
        let env = lookup(&[("DL_HOSTNAME", "h"), ("DL_SECRETS_PATH", secrets)]);
        // Without `callers.pem` the installation's authority is the one accepted, and without a
        // `probe` folder the probe presents the service's own certificate.
        let bare = from_env(&env).unwrap().listeners.unwrap();
        assert!(bare.callers.ends_with("tls/ca.pem"));
        assert!(bare.probe.0.ends_with("tls/cert.pem"));
        std::fs::write(folder.join("tls/callers.pem"), "x").unwrap();
        std::fs::create_dir_all(folder.join("tls/probe")).unwrap();
        let full = from_env(&env).unwrap().listeners.unwrap();
        assert!(full.callers.ends_with("tls/callers.pem"));
        assert!(full.probe.0.ends_with("tls/probe/cert.pem"));
        assert!(full.probe.1.ends_with("tls/probe/key.pem"));
        assert!(full.authority.ends_with("tls/ca.pem"));
        std::fs::remove_dir_all(&folder).unwrap();
        let off = from_env(&lookup(&[("DL_HOSTNAME", "h"), ("DL_INTERNAL_TLS", "off")])).unwrap();
        assert_eq!(off.listeners, None);
    }

    #[test]
    fn a_bad_value_is_named_without_being_shown_nfr_ops_004() {
        for (pairs, named) in [
            (vec![], "DL_HOSTNAME"),
            (vec![("DL_HOSTNAME", "https://x")], "DL_HOSTNAME"),
            (vec![("DL_HOSTNAME", "")], "DL_HOSTNAME"),
            (
                vec![("DL_HOSTNAME", "h"), ("DL_SYNC_LISTEN", "nope")],
                "DL_SYNC_LISTEN",
            ),
            (
                vec![("DL_HOSTNAME", "h"), ("DL_SYNC_HEALTH_LISTEN", "nope")],
                "DL_SYNC_HEALTH_LISTEN",
            ),
            (
                vec![("DL_HOSTNAME", "h"), ("DL_DATABASE_PORT", "x")],
                "DL_DATABASE_PORT",
            ),
            (
                vec![("DL_HOSTNAME", "h"), ("DL_INTERNAL_TLS", "maybe")],
                "DL_INTERNAL_TLS",
            ),
            (
                vec![
                    ("DL_HOSTNAME", "h"),
                    ("DL_SYNC_DATABASE_PASSWORD_FILE", "/nonexistent/pw"),
                ],
                "DL_SYNC_DATABASE_PASSWORD_FILE",
            ),
        ] {
            let error = from_env(&lookup(&pairs)).unwrap_err().to_string();
            assert!(error.contains(named), "{error}");
            assert_eq!(
                error.matches("nope").count() + error.matches("maybe").count(),
                0,
                "{error}"
            );
        }
    }
}
