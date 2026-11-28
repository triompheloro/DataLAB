// SPDX-License-Identifier: AGPL-3.0-or-later
//! Certificates made at test time with the `openssl` command, as the installer makes them: an
//! installation authority that issues the service's certificate, an authority of the callers that
//! issues the gateway's and the probe's, and a third one that no one trusts.
#![allow(dead_code)] // each test file uses a part of these helpers
#![allow(clippy::unwrap_used, clippy::expect_used)] // helpers of tests may panic

use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::Arc;

use dl_sync::config::ListenerTls;
use rustls::pki_types::pem::PemObject;
use rustls::pki_types::{CertificateDer, PrivateKeyDer};
use rustls::{ClientConfig, RootCertStore};

pub struct Pki {
    pub folder: PathBuf,
}

fn openssl(arguments: &[&str]) {
    let output = Command::new("openssl").args(arguments).output().unwrap();
    assert!(
        output.status.success(),
        "openssl {arguments:?}: {}",
        String::from_utf8_lossy(&output.stderr)
    );
}

fn text(path: &Path) -> &str {
    path.to_str().unwrap()
}

impl Pki {
    pub fn new(name: &str) -> Self {
        let folder =
            std::env::temp_dir().join(format!("dl-sync-pki-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&folder);
        std::fs::create_dir_all(&folder).unwrap();
        let pki = Self { folder };
        for authority in ["root", "callers", "other"] {
            pki.authority(authority);
        }
        pki.leaf("server", "root");
        pki.leaf("gateway", "callers");
        pki.leaf("probe", "callers");
        pki.leaf("stranger", "other");
        pki.leaf("service-client", "root");
        pki
    }

    pub fn path(&self, name: &str) -> PathBuf {
        self.folder.join(name)
    }

    fn authority(&self, name: &str) {
        let (key, cert) = (
            self.path(&format!("{name}.key")),
            self.path(&format!("{name}.pem")),
        );
        openssl(&[
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-nodes",
            "-keyout",
            text(&key),
            "-out",
            text(&cert),
            "-days",
            "2",
            "-subj",
            &format!("/CN={name}"),
            "-addext",
            "basicConstraints=critical,CA:TRUE",
            "-addext",
            "keyUsage=critical,keyCertSign,cRLSign",
        ]);
    }

    /// `name`.pem and `name`.key, issued by `authority`, valid for the server name `sync` and as a
    /// client.
    pub fn leaf(&self, name: &str, authority: &str) {
        let (key, cert) = (
            self.path(&format!("{name}.key")),
            self.path(&format!("{name}.pem")),
        );
        let (request, extensions) = (
            self.path(&format!("{name}.csr")),
            self.path(&format!("{name}.cnf")),
        );
        std::fs::write(
            &extensions,
            "subjectAltName=DNS:sync\nextendedKeyUsage=serverAuth,clientAuth\n\
             basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n",
        )
        .unwrap();
        openssl(&[
            "req",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-nodes",
            "-keyout",
            text(&key),
            "-out",
            text(&request),
            "-subj",
            &format!("/CN={name}"),
        ]);
        openssl(&[
            "x509",
            "-req",
            "-in",
            text(&request),
            "-CA",
            text(&self.path(&format!("{authority}.pem"))),
            "-CAkey",
            text(&self.path(&format!("{authority}.key"))),
            "-CAcreateserial",
            "-out",
            text(&cert),
            "-days",
            "2",
            "-extfile",
            text(&extensions),
        ]);
    }

    /// The service's listener files, laid out as the installer does.
    pub fn listener(&self) -> ListenerTls {
        ListenerTls {
            certificate: self.path("server.pem"),
            key: self.path("server.key"),
            callers: self.path("callers.pem"),
            authority: self.path("root.pem"),
            probe: (self.path("probe.pem"), self.path("probe.key")),
        }
    }

    /// A secrets folder (`tls/ca.pem`, `cert.pem`, `key.pem`, `callers.pem`, `probe/`).
    pub fn secrets(&self) -> PathBuf {
        let secrets = self.path("secrets");
        let tls = secrets.join("tls");
        std::fs::create_dir_all(tls.join("probe")).unwrap();
        for (from, to) in [
            ("root.pem", "tls/ca.pem"),
            ("server.pem", "tls/cert.pem"),
            ("server.key", "tls/key.pem"),
            ("callers.pem", "tls/callers.pem"),
            ("probe.pem", "tls/probe/cert.pem"),
            ("probe.key", "tls/probe/key.pem"),
        ] {
            std::fs::copy(self.path(from), secrets.join(to)).unwrap();
        }
        secrets
    }

    /// A TLS client that trusts `root` and, when given, presents the certificate `name`.
    pub fn client(&self, name: Option<&str>) -> Arc<ClientConfig> {
        let mut roots = RootCertStore::empty();
        for certificate in CertificateDer::pem_file_iter(self.path("root.pem")).unwrap() {
            roots.add(certificate.unwrap()).unwrap();
        }
        let provider = Arc::new(rustls::crypto::ring::default_provider());
        let builder = ClientConfig::builder_with_provider(provider)
            .with_protocol_versions(&[&rustls::version::TLS13])
            .unwrap()
            .with_root_certificates(roots);
        Arc::new(match name {
            None => builder.with_no_client_auth(),
            Some(name) => {
                let chain = CertificateDer::pem_file_iter(self.path(&format!("{name}.pem")))
                    .unwrap()
                    .map(Result::unwrap)
                    .collect();
                let key = PrivateKeyDer::from_pem_file(self.path(&format!("{name}.key"))).unwrap();
                builder.with_client_auth_cert(chain, key).unwrap()
            }
        })
    }
}
