// SPDX-License-Identifier: AGPL-3.0-or-later
//! TLS of the service's listeners and the container's health check (WP-M1-38; #158, decision 18;
//! T-API-15, NFR-OPS-004): only a certificate of the callers' authority gets through, plain text
//! and strangers are refused, and the probe answers 0 only for a ready service.
#![allow(clippy::unwrap_used, clippy::expect_used)] // helpers of tests may panic

mod common;
mod pki;

use std::net::SocketAddr;
use std::time::Duration;

use common::{HOSTNAME, site};
use dl_sync::config::{Config, DatabaseConfig, Limits, ListenerTls};
use dl_sync::{server, tls};
use pki::Pki;
use rustls::pki_types::ServerName;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::oneshot;
use tokio_rustls::{TlsAcceptor, TlsConnector};
use tokio_tungstenite::tungstenite::client::IntoClientRequest;

struct Running {
    ws: SocketAddr,
    probes: SocketAddr,
    stop: Option<oneshot::Sender<()>>,
    task: tokio::task::JoinHandle<()>,
}

async fn running(acceptor: Option<TlsAcceptor>) -> Running {
    let site = site().await;
    let sockets = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let probes = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let (ws, health) = (sockets.local_addr().unwrap(), probes.local_addr().unwrap());
    let (stop, stopped) = oneshot::channel();
    let service = site.service.clone();
    let task = tokio::spawn(async move {
        server::serve_with(service, HOSTNAME, sockets, probes, acceptor, async {
            let _ = stopped.await;
        })
        .await;
        drop(site);
    });
    Running {
        ws,
        probes: health,
        stop: Some(stop),
        task,
    }
}

impl Running {
    async fn stop(mut self) {
        let _ = self.stop.take().unwrap().send(());
        self.task.await.unwrap();
    }
}

fn config(listeners: Option<ListenerTls>, probes: SocketAddr) -> Config {
    Config {
        hostname: HOSTNAME.to_owned(),
        listen: "127.0.0.1:0".parse().unwrap(),
        health_listen: probes,
        database: DatabaseConfig {
            host: "x".to_owned(),
            port: 1,
            name: "x".to_owned(),
            user: "x".to_owned(),
            password: None,
            tls: None,
        },
        listeners,
        limits: Limits::default(),
    }
}

async fn secured(
    pki: &Pki,
    address: SocketAddr,
    certificate: Option<&str>,
) -> std::io::Result<tokio_rustls::client::TlsStream<TcpStream>> {
    let tcp = TcpStream::connect(address).await?;
    TlsConnector::from(pki.client(certificate))
        .connect(ServerName::try_from("sync").unwrap(), tcp)
        .await
}

/// What the service answers to `GET path` over TLS, or the failure; with TLS 1.3 a refused client
/// certificate shows on the first read.
async fn get(
    pki: &Pki,
    address: SocketAddr,
    certificate: Option<&str>,
    path: &str,
) -> std::io::Result<String> {
    let mut stream = secured(pki, address, certificate).await?;
    stream
        .write_all(format!("GET {path} HTTP/1.1\r\nHost: sync\r\n\r\n").as_bytes())
        .await?;
    let mut answer = String::new();
    stream.read_to_string(&mut answer).await?;
    Ok(answer)
}

fn acceptor(pki: &Pki) -> TlsAcceptor {
    tls::acceptor(&pki.listener()).unwrap()
}

#[tokio::test]
async fn only_a_caller_certificate_is_served_on_both_listeners_t_api_15() {
    let pki = Pki::new("serve");
    let running = running(Some(acceptor(&pki))).await;
    for address in [running.probes] {
        let answer = get(&pki, address, Some("gateway"), "/healthz")
            .await
            .unwrap();
        assert!(answer.starts_with("HTTP/1.1 200"), "{answer}");
        let answer = get(&pki, address, Some("probe"), "/readyz").await.unwrap();
        assert!(answer.starts_with("HTTP/1.1 200"), "{answer}");
        // No certificate, one of another authority, and one of the installation's own authority
        // (the service's own) are refused.
        for certificate in [None, Some("stranger"), Some("service-client")] {
            assert!(
                !answer_ok(&pki, address, certificate).await,
                "{certificate:?}"
            );
        }
    }
    // Over TLS the WebSocket handshake works, and refuses a foreign origin.
    let tcp = secured(&pki, running.ws, Some("gateway")).await.unwrap();
    let mut request = format!("wss://sync/sync/v1/{}", uuid::Uuid::new_v4())
        .into_client_request()
        .unwrap();
    request
        .headers_mut()
        .insert("Origin", "https://evil.example".parse().unwrap());
    assert!(tokio_tungstenite::client_async(request, tcp).await.is_err());
    let tcp = secured(&pki, running.ws, Some("gateway")).await.unwrap();
    let mut request = format!("wss://sync/sync/v1/{}", uuid::Uuid::new_v4())
        .into_client_request()
        .unwrap();
    request
        .headers_mut()
        .insert("Origin", format!("https://{HOSTNAME}").parse().unwrap());
    let (mut socket, _) = tokio_tungstenite::client_async(request, tcp).await.unwrap();
    socket.close(None).await.unwrap();
    for certificate in [None, Some("stranger"), Some("service-client")] {
        assert!(
            !answer_ok(&pki, running.ws, certificate).await,
            "{certificate:?}"
        );
    }
    running.stop().await;
}

async fn answer_ok(pki: &Pki, address: SocketAddr, certificate: Option<&str>) -> bool {
    get(pki, address, certificate, "/healthz")
        .await
        .is_ok_and(|answer| answer.starts_with("HTTP/"))
}

#[tokio::test]
async fn plain_text_is_not_answered_and_a_stalled_handshake_is_dropped_t_api_15() {
    let pki = Pki::new("plain");
    let running = running(Some(acceptor(&pki))).await;
    for address in [running.ws, running.probes] {
        let mut plain = TcpStream::connect(address).await.unwrap();
        plain
            .write_all(b"GET /healthz HTTP/1.1\r\nHost: sync\r\n\r\n")
            .await
            .unwrap();
        let mut answer = Vec::new();
        let _ = plain.read_to_end(&mut answer).await;
        assert!(!answer.starts_with(b"HTTP/"), "{answer:?}");
        // A client that never starts the handshake is let go after its time.
        let mut silent = TcpStream::connect(address).await.unwrap();
        let mut buffer = [0_u8; 1];
        let read = tokio::time::timeout(Duration::from_secs(8), silent.read(&mut buffer)).await;
        assert!(matches!(read, Ok(Ok(0) | Err(_))), "{read:?}");
    }
    running.stop().await;
}

#[tokio::test]
async fn the_probe_answers_0_for_a_ready_service_and_1_otherwise_nfr_ops_004() {
    let pki = Pki::new("probe");
    let running = running(Some(acceptor(&pki))).await;
    let ready = config(Some(pki.listener()), running.probes);
    assert_eq!(tls::healthcheck(&ready).await, 0);
    // A certificate of another authority is refused by the service.
    let mut stranger = pki.listener();
    stranger.probe = (pki.path("stranger.pem"), pki.path("stranger.key"));
    assert_eq!(
        tls::healthcheck(&config(Some(stranger), running.probes)).await,
        1
    );
    // A service that is not the installation's is not trusted by the probe.
    let mut distrust = pki.listener();
    distrust.authority = pki.path("other.pem");
    assert_eq!(
        tls::healthcheck(&config(Some(distrust), running.probes)).await,
        1
    );
    // Unusable files of the probe.
    let broken = [
        ("nothing.pem", "probe.key"),
        ("callers.key", "probe.key"),
        ("probe.pem", "nothing.key"),
        ("probe.pem", "stranger.key"),
    ];
    for (certificate, key) in broken {
        let mut files = pki.listener();
        files.probe = (pki.path(certificate), pki.path(key));
        assert_eq!(
            tls::healthcheck(&config(Some(files), running.probes)).await,
            1,
            "{certificate}"
        );
    }
    let mut files = pki.listener();
    files.authority = pki.path("nothing.pem");
    assert_eq!(
        tls::healthcheck(&config(Some(files), running.probes)).await,
        1
    );
    std::fs::write(
        pki.path("garbage.pem"),
        "-----BEGIN CERTIFICATE-----\n!!\n-----END CERTIFICATE-----\n",
    )
    .unwrap();
    let mut files = pki.listener();
    files.authority = pki.path("garbage.pem");
    assert_eq!(
        tls::healthcheck(&config(Some(files), running.probes)).await,
        1
    );
    std::fs::write(
        pki.path("empty.pem"),
        "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n",
    )
    .unwrap();
    let mut files = pki.listener();
    files.authority = pki.path("empty.pem");
    assert_eq!(
        tls::healthcheck(&config(Some(files), running.probes)).await,
        1
    );
    running.stop().await;
    // Nothing listens any more.
    assert_eq!(tls::healthcheck(&ready).await, 1);
}

async fn reply<S: AsyncReadExt + AsyncWriteExt + Unpin>(mut stream: S, answer: Option<&str>) {
    let mut buffer = [0_u8; 512];
    let _ = stream.read(&mut buffer).await;
    match answer {
        Some(text) => {
            let _ = stream.write_all(text.as_bytes()).await;
            let _ = stream.shutdown().await;
        }
        None => tokio::time::sleep(Duration::from_secs(30)).await,
    }
}

/// A listener that answers every connection with `answer`, or never when it is `None`.
async fn fake(acceptor: Option<TlsAcceptor>, answer: Option<&'static str>) -> SocketAddr {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let address = listener.local_addr().unwrap();
    tokio::spawn(async move {
        loop {
            let (stream, _) = listener.accept().await.unwrap();
            let acceptor = acceptor.clone();
            tokio::spawn(async move {
                match acceptor {
                    Some(acceptor) => {
                        if let Ok(stream) = acceptor.accept(stream).await {
                            reply(stream, answer).await;
                        }
                    }
                    None => reply(stream, answer).await,
                }
            });
        }
    });
    address
}

const NOT_READY: &str = "HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n";

#[tokio::test]
async fn a_service_that_is_not_ready_or_does_not_answer_fails_the_probe_nfr_ops_004() {
    let pki = Pki::new("notready");
    let files = pki.listener();
    let secured = acceptor(&pki);
    let not_ready = fake(Some(secured.clone()), Some(NOT_READY)).await;
    assert_eq!(
        tls::healthcheck(&config(Some(files.clone()), not_ready)).await,
        1
    );
    let silent = fake(Some(secured), None).await;
    assert_eq!(tls::healthcheck(&config(Some(files), silent)).await, 1);
}

#[tokio::test]
async fn without_tls_the_probe_asks_in_plain_text_nfr_ops_004() {
    let running = running(None).await;
    let probes = running.probes;
    assert_eq!(tls::healthcheck(&config(None, probes)).await, 0);
    running.stop().await;
    assert_eq!(tls::healthcheck(&config(None, probes)).await, 1);
    let not_ready = fake(None, Some(NOT_READY)).await;
    assert_eq!(tls::healthcheck(&config(None, not_ready)).await, 1);
    let silent = fake(None, None).await;
    assert_eq!(tls::healthcheck(&config(None, silent)).await, 1);
}

fn refusal(files: &ListenerTls) -> String {
    match tls::acceptor(files) {
        Err(message) => message,
        Ok(_) => panic!("the files were accepted"),
    }
}

#[test]
fn unusable_files_are_refused_with_a_message_that_shows_no_content_t_api_15() {
    let pki = Pki::new("errors");
    std::fs::write(
        pki.path("garbage.pem"),
        "-----BEGIN CERTIFICATE-----\n!!\n-----END CERTIFICATE-----\n",
    )
    .unwrap();
    std::fs::write(
        pki.path("notder.pem"),
        "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n",
    )
    .unwrap();
    std::fs::write(pki.path("empty.pem"), "").unwrap();
    let with = |change: &dyn Fn(&mut ListenerTls)| {
        let mut files = pki.listener();
        change(&mut files);
        refusal(&files)
    };
    assert!(with(&|f| f.callers = pki.path("nothing.pem")).contains("authority cannot be read"));
    assert!(with(&|f| f.callers = pki.path("garbage.pem")).contains("authority is not PEM"));
    assert!(
        with(&|f| f.callers = pki.path("notder.pem")).contains("authority is not a certificate")
    );
    assert!(
        with(&|f| f.callers = pki.path("empty.pem")).contains("callers' authority cannot be used")
    );
    assert!(
        with(&|f| f.certificate = pki.path("nothing.pem")).contains("certificate cannot be read")
    );
    assert!(with(&|f| f.certificate = pki.path("garbage.pem")).contains("certificate is not PEM"));
    assert!(with(&|f| f.key = pki.path("nothing.key")).contains("key cannot be read"));
    assert!(with(&|f| f.key = pki.path("stranger.key")).contains("does not match"));
}
