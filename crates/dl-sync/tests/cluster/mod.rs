// SPDX-License-Identifier: AGPL-3.0-or-later
//! A throwaway PostgreSQL cluster for the tests that need a real database, started from the
//! installed server binaries (no container), with the roles of production and the schema applied
//! by the project's migration command. One cluster serves a test binary; each test gets its own
//! database, copied from a migrated template. A missing server fails the tests: they are never
//! skipped (test-strategy.md, "Isolation").
//!
//! The binaries come from `DL_TEST_POSTGRES_BIN`, else the `PATH`, else the newest
//! `/usr/lib/postgresql/*/bin`. The migration command runs with the project's Python
//! (`DL_TEST_PYTHON`, else `.venv/bin/python` of the repository, which `just setup` makes).
#![allow(dead_code)] // each test file uses a part of this module
#![allow(clippy::unwrap_used, clippy::expect_used)] // helpers of tests may panic

use std::fmt::Write;
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Mutex, OnceLock};

use dl_sync::config::{DatabaseConfig, TlsFiles};
use uuid::Uuid;

const TEMPLATE: &str = "dl_template";
const OWNER: &str = "datalab_test_owner";
/// The login role of the sync service in tests, a member of `datalab_sync`.
pub const SYNC_LOGIN: &str = "datalab_test_sync";
/// A login role that must present a client certificate.
pub const SYNC_TLS_LOGIN: &str = "datalab_test_sync_tls";

pub struct Cluster {
    pub port: u16,
    bin: PathBuf,
    pub root: PathBuf,
    counter: AtomicUsize,
    creation: Mutex<()>,
}

fn binaries() -> PathBuf {
    if let Ok(configured) = std::env::var("DL_TEST_POSTGRES_BIN") {
        return PathBuf::from(configured);
    }
    if let Some(path) = std::env::var_os("PATH") {
        for folder in std::env::split_paths(&path) {
            if folder.join("pg_ctl").is_file() {
                return folder;
            }
        }
    }
    let mut installed: Vec<(u32, PathBuf)> = std::fs::read_dir("/usr/lib/postgresql")
        .into_iter()
        .flatten()
        .flatten()
        .filter_map(|entry| {
            let version = entry.file_name().to_str()?.parse().ok()?;
            Some((version, entry.path().join("bin")))
        })
        .collect();
    installed.sort();
    installed.pop().map(|(_, path)| path).expect(
        "PostgreSQL server binaries not found: install PostgreSQL or set DL_TEST_POSTGRES_BIN",
    )
}

fn run(command: &mut Command) {
    let output = command.output().expect("the command starts");
    assert!(
        output.status.success(),
        "{command:?} failed: {}",
        String::from_utf8_lossy(&output.stderr)
    );
}

fn repository() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../..")
        .canonicalize()
        .unwrap()
}

/// The certificates of the tests: an authority, a server certificate for 127.0.0.1 and client
/// certificates for the TLS-only role, one from the authority and one from another.
pub struct Certificates {
    pub files: TlsFiles,
    pub stranger: TlsFiles,
}

fn certificates(folder: &Path) -> Certificates {
    std::fs::create_dir_all(folder).unwrap();
    let openssl = |arguments: &[&str]| {
        run(Command::new("openssl").args(arguments).current_dir(folder));
    };
    for name in ["ca", "other"] {
        openssl(&[
            "req",
            "-x509",
            "-newkey",
            "ed25519",
            "-nodes",
            "-days",
            "2",
            "-subj",
            &format!("/CN={name}"),
            "-keyout",
            &format!("{name}.key"),
            "-out",
            &format!("{name}.pem"),
        ]);
    }
    let leaf = |name: &str, subject: &str, authority: &str, extension: &str| {
        openssl(&[
            "req",
            "-newkey",
            "ed25519",
            "-nodes",
            "-subj",
            subject,
            "-keyout",
            &format!("{name}.key"),
            "-out",
            &format!("{name}.csr"),
        ]);
        std::fs::write(folder.join(format!("{name}.ext")), extension).unwrap();
        openssl(&[
            "x509",
            "-req",
            "-in",
            &format!("{name}.csr"),
            "-CA",
            &format!("{authority}.pem"),
            "-CAkey",
            &format!("{authority}.key"),
            "-CAcreateserial",
            "-days",
            "2",
            "-extfile",
            &format!("{name}.ext"),
            "-out",
            &format!("{name}.pem"),
        ]);
    };
    leaf(
        "server",
        "/CN=localhost",
        "ca",
        "subjectAltName=IP:127.0.0.1\n",
    );
    leaf(
        "client",
        &format!("/CN={SYNC_TLS_LOGIN}"),
        "ca",
        "extendedKeyUsage=clientAuth\n",
    );
    leaf(
        "stranger",
        &format!("/CN={SYNC_TLS_LOGIN}"),
        "other",
        "extendedKeyUsage=clientAuth\n",
    );
    std::fs::set_permissions(
        folder.join("server.key"),
        std::os::unix::fs::PermissionsExt::from_mode(0o600),
    )
    .unwrap();
    let files = |certificate: &str, key: &str| TlsFiles {
        authority: folder.join("ca.pem"),
        certificate: folder.join(certificate),
        key: folder.join(key),
    };
    Certificates {
        files: files("client.pem", "client.key"),
        stranger: files("stranger.pem", "stranger.key"),
    }
}

impl Cluster {
    fn start() -> Self {
        let bin = binaries();
        let root = std::env::temp_dir().join(format!("dl-sync-pg-{}", std::process::id()));
        let data = root.join("data");
        std::fs::create_dir_all(&root).unwrap();
        run(Command::new(bin.join("initdb")).args([
            "-D",
            data.to_str().unwrap(),
            "-U",
            "postgres",
            "--auth=trust",
            "-E",
            "UTF8",
            "--no-sync",
            "--no-instructions",
        ]));
        certificates(&root.join("tls"));
        // The TLS-only role must present a certificate; every other connection is trusted.
        let hba = data.join("pg_hba.conf");
        let existing = std::fs::read_to_string(&hba).unwrap();
        std::fs::write(
            &hba,
            format!(
                "hostssl all {SYNC_TLS_LOGIN} 127.0.0.1/32 cert clientcert=verify-full\n\
                 host all {SYNC_TLS_LOGIN} 127.0.0.1/32 reject\n{existing}"
            ),
        )
        .unwrap();
        let port = TcpListener::bind("127.0.0.1:0")
            .unwrap()
            .local_addr()
            .unwrap()
            .port();
        let tls = root.join("tls");
        let options = format!(
            "-k '' -p {port} -c listen_addresses=127.0.0.1 -c fsync=off -c ssl=on \
             -c ssl_cert_file={0}/server.pem -c ssl_key_file={0}/server.key -c ssl_ca_file={0}/ca.pem",
            tls.display()
        );
        run(Command::new(bin.join("pg_ctl")).args([
            "-D",
            data.to_str().unwrap(),
            "-o",
            &options,
            "-w",
            "-l",
            root.join("server.log").to_str().unwrap(),
            "start",
        ]));
        // The server and its folder go when this process does.
        run(Command::new("sh").args([
            "-c",
            "(while kill -0 \"$0\" 2>/dev/null; do sleep 1; done; \"$1\" -D \"$2\" -m immediate stop >/dev/null 2>&1; rm -rf \"$3\") >/dev/null 2>&1 &",
            &std::process::id().to_string(),
            bin.join("pg_ctl").to_str().unwrap(),
            data.to_str().unwrap(),
            root.to_str().unwrap(),
        ]));
        let cluster = Self {
            port,
            bin,
            root,
            counter: AtomicUsize::new(0),
            creation: Mutex::new(()),
        };
        cluster.psql(
            "postgres",
            &format!(
                "CREATE ROLE datalab_app NOLOGIN; \
                 CREATE ROLE datalab_test_runtime LOGIN IN ROLE datalab_app; \
                 CREATE ROLE datalab_sync NOLOGIN; \
                 CREATE ROLE {SYNC_LOGIN} LOGIN IN ROLE datalab_sync; \
                 CREATE ROLE {SYNC_TLS_LOGIN} LOGIN IN ROLE datalab_sync; \
                 CREATE ROLE {OWNER} LOGIN; \
                 CREATE DATABASE {TEMPLATE} OWNER {OWNER}; \
                 REVOKE TEMPORARY ON DATABASE {TEMPLATE} FROM PUBLIC;"
            ),
        );
        cluster.migrate();
        cluster
    }

    /// Runs statements separated by `;`, each on its own (`CREATE DATABASE` cannot share a
    /// transaction).
    fn psql(&self, database: &str, sql: &str) {
        let mut command = Command::new(self.bin.join("psql"));
        command.args([
            "-h",
            "127.0.0.1",
            "-p",
            &self.port.to_string(),
            "-U",
            "postgres",
            "-d",
            database,
            "-v",
            "ON_ERROR_STOP=1",
            "-q",
        ]);
        for statement in sql
            .split(';')
            .map(str::trim)
            .filter(|statement| !statement.is_empty())
        {
            command.args(["-c", statement]);
        }
        run(&mut command);
    }

    /// Applies the project's migrations to the template with the project's command.
    fn migrate(&self) {
        let secrets = self.root.join("secrets");
        std::fs::create_dir_all(&secrets).unwrap();
        std::fs::write(
            secrets.join("database_migration_password"),
            "unused-with-trust",
        )
        .unwrap();
        let python = std::env::var("DL_TEST_PYTHON")
            .map_or_else(|_| repository().join(".venv/bin/python"), PathBuf::from);
        assert!(
            python.is_file(),
            "the project's Python is missing ({}): run `just setup`",
            python.display()
        );
        run(Command::new(python)
            .args(["-I", "-m", "datalab_api.db", "migrate"])
            .current_dir(repository())
            .env("DL_SECRETS_PATH", &secrets)
            .env("DL_INTERNAL_TLS", "off")
            .env("DL_DATABASE_HOST", "127.0.0.1")
            .env("DL_DATABASE_PORT", self.port.to_string())
            .env("DL_DATABASE_NAME", TEMPLATE)
            .env("DL_DATABASE_MIGRATION_USER", OWNER));
    }

    /// The certificates of the tests.
    pub fn certificates(&self) -> Certificates {
        let folder = self.root.join("tls");
        let files = |certificate: &str, key: &str| TlsFiles {
            authority: folder.join("ca.pem"),
            certificate: folder.join(certificate),
            key: folder.join(key),
        };
        Certificates {
            files: files("client.pem", "client.key"),
            stranger: files("stranger.pem", "stranger.key"),
        }
    }

    /// A database of its own, copied from the migrated template, holding one workspace, one
    /// user and one `scratch` document.
    pub fn database(&self) -> TestDatabase {
        let name = format!("dl_t_{}", self.counter.fetch_add(1, Ordering::SeqCst));
        {
            let _one_at_a_time = self.creation.lock().unwrap();
            self.psql(
                "postgres",
                &format!("CREATE DATABASE {name} TEMPLATE {TEMPLATE} OWNER {OWNER}"),
            );
        }
        let user = Uuid::new_v4();
        let workspace = Uuid::new_v4();
        let document = Uuid::new_v4();
        let snapshot = {
            let state = dl_doc::Document::new(&dl_doc::scratch::SCRATCH, 1)
                .encode(&dl_doc::PartId::Root)
                .unwrap();
            state.iter().fold(String::new(), |mut hex, byte| {
                let _ = write!(hex, "{byte:02x}");
                hex
            })
        };
        self.psql(
            &name,
            &format!(
                "INSERT INTO \"user\" (id, email, display_name, subject, origin) \
                   VALUES ('{user}', 'a@example.org', 'a', 'a', 'federated'); \
                 INSERT INTO workspace (id, name) VALUES ('{workspace}', 'w'); \
                 INSERT INTO object (id, workspace_id, type, name, owner_id) \
                   VALUES ('{document}', '{workspace}', 'sheet', 'd', '{user}'); \
                 INSERT INTO document (id, workspace_id, kind, schema_version, snapshot) \
                   VALUES ('{document}', '{workspace}', 'scratch', 2, '\\x{snapshot}');"
            ),
        );
        TestDatabase {
            name,
            port: self.port,
            user,
            workspace,
            document,
        }
    }

    /// Runs SQL as the superuser in `database`.
    pub fn execute(&self, database: &str, sql: &str) {
        self.psql(database, sql);
    }
}

pub fn cluster() -> &'static Cluster {
    static CLUSTER: OnceLock<Cluster> = OnceLock::new();
    CLUSTER.get_or_init(Cluster::start)
}

pub struct TestDatabase {
    pub name: String,
    pub port: u16,
    pub user: Uuid,
    pub workspace: Uuid,
    pub document: Uuid,
}

impl TestDatabase {
    /// How the sync service reaches this database in tests.
    pub fn config(&self) -> DatabaseConfig {
        DatabaseConfig {
            host: "127.0.0.1".to_owned(),
            port: self.port,
            name: self.name.clone(),
            user: SYNC_LOGIN.to_owned(),
            password: None,
            tls: None,
        }
    }

    /// The same with a login role that must present a certificate.
    pub fn tls_config(&self, files: TlsFiles) -> DatabaseConfig {
        DatabaseConfig {
            user: SYNC_TLS_LOGIN.to_owned(),
            tls: Some(files),
            ..self.config()
        }
    }

    /// A connection as the superuser, to read what the service wrote.
    pub async fn admin(&self) -> tokio_postgres::Client {
        let (client, connection) = tokio_postgres::Config::new()
            .host("127.0.0.1")
            .port(self.port)
            .user("postgres")
            .dbname(&self.name)
            .connect(tokio_postgres::NoTls)
            .await
            .unwrap();
        tokio::spawn(connection);
        client
    }
}
