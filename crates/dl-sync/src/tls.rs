// SPDX-License-Identifier: AGPL-3.0-or-later
//! TLS of the service's own listeners (#158, decision 18; secrets-and-crypto.md, "TLS"): TLS 1.3
//! only, and a client certificate of the accepted callers (the gateway, and the container's health
//! probe) required, so that a call without TLS or with any other certificate is refused during
//! the handshake. The same module is the health probe the container runs against itself.

use std::sync::Arc;
use std::time::Duration;

use rustls::pki_types::pem::PemObject;
use rustls::pki_types::{CertificateDer, PrivateKeyDer, ServerName};
use rustls::server::WebPkiClientVerifier;
use rustls::{ClientConfig, RootCertStore, ServerConfig};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::TcpStream;
use tokio::time::timeout;
use tokio_rustls::{TlsAcceptor, TlsConnector};

use crate::config::{Config, ListenerTls};

fn roots(path: &std::path::Path) -> Result<RootCertStore, String> {
    let mut roots = RootCertStore::empty();
    for certificate in
        CertificateDer::pem_file_iter(path).map_err(|_| "an authority cannot be read".to_owned())?
    {
        roots
            .add(certificate.map_err(|_| "an authority is not PEM".to_owned())?)
            .map_err(|_| "an authority is not a certificate".to_owned())?;
    }
    Ok(roots)
}

fn identity(
    certificate: &std::path::Path,
    key: &std::path::Path,
) -> Result<(Vec<CertificateDer<'static>>, PrivateKeyDer<'static>), String> {
    let chain = CertificateDer::pem_file_iter(certificate)
        .map_err(|_| "the certificate cannot be read".to_owned())?
        .collect::<Result<Vec<_>, _>>()
        .map_err(|_| "the certificate is not PEM".to_owned())?;
    let key = PrivateKeyDer::from_pem_file(key).map_err(|_| "the key cannot be read".to_owned())?;
    Ok((chain, key))
}

/// The acceptor of both listeners.
///
/// # Errors
/// A file cannot be read or does not fit the others. The message never shows a file's content.
pub fn acceptor(files: &ListenerTls) -> Result<TlsAcceptor, String> {
    let provider = Arc::new(rustls::crypto::ring::default_provider());
    let verifier = WebPkiClientVerifier::builder_with_provider(
        Arc::new(roots(&files.callers)?),
        provider.clone(),
    )
    .build()
    .map_err(|_| "the callers' authority cannot be used".to_owned())?;
    let (chain, key) = identity(&files.certificate, &files.key)?;
    let config = ServerConfig::builder_with_provider(provider)
        .with_protocol_versions(&[&rustls::version::TLS13])
        .map_err(|_| "no protocol version".to_owned())?
        .with_client_cert_verifier(verifier)
        .with_single_cert(chain, key)
        .map_err(|_| "the key does not match the certificate".to_owned())?;
    Ok(TlsAcceptor::from(Arc::new(config)))
}

async fn probe_once(files: &ListenerTls, port: u16) -> Result<bool, String> {
    let provider = Arc::new(rustls::crypto::ring::default_provider());
    let (chain, key) = identity(&files.probe.0, &files.probe.1)?;
    let config = ClientConfig::builder_with_provider(provider)
        .with_protocol_versions(&[&rustls::version::TLS13])
        .map_err(|_| "no protocol version".to_owned())?
        .with_root_certificates(roots(&files.authority)?)
        .with_client_auth_cert(chain, key)
        .map_err(|_| "the key does not match the certificate".to_owned())?;
    let tcp = TcpStream::connect(("127.0.0.1", port))
        .await
        .map_err(|_| "no connection".to_owned())?;
    // The certificate names the service, not the loopback address it is reached on here.
    let name = ServerName::try_from("sync").map_err(|_| "name".to_owned())?;
    let mut stream = TlsConnector::from(Arc::new(config))
        .connect(name, tcp)
        .await
        .map_err(|_| "TLS handshake refused".to_owned())?;
    stream
        .write_all(b"GET /readyz HTTP/1.1\r\nHost: sync\r\nConnection: close\r\n\r\n")
        .await
        .map_err(|_| "no request".to_owned())?;
    let mut answer = Vec::new();
    let _ = stream.read_to_end(&mut answer).await;
    Ok(answer.starts_with(b"HTTP/1.1 200"))
}

/// The container's health check: `GET /readyz` on the service's own probe listener, as any caller
/// would make it. Returns the process exit code: 0 when the service answers 200.
pub async fn healthcheck(config: &Config) -> u8 {
    let port = config.health_listen.port();
    let result = match &config.listeners {
        Some(files) => timeout(Duration::from_secs(5), probe_once(files, port)).await,
        None => return plain_probe(port).await,
    };
    u8::from(!matches!(result, Ok(Ok(true))))
}

async fn plain_probe(port: u16) -> u8 {
    let attempt = async {
        let mut stream = TcpStream::connect(("127.0.0.1", port)).await.ok()?;
        stream
            .write_all(b"GET /readyz HTTP/1.1\r\nHost: sync\r\nConnection: close\r\n\r\n")
            .await
            .ok()?;
        let mut answer = Vec::new();
        let _ = stream.read_to_end(&mut answer).await;
        Some(answer.starts_with(b"HTTP/1.1 200"))
    };
    u8::from(!matches!(
        timeout(Duration::from_secs(5), attempt).await,
        Ok(Some(true))
    ))
}
