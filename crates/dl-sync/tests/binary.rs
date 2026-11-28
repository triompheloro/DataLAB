// SPDX-License-Identifier: AGPL-3.0-or-later
//! The `dl-sync` process: configuration errors, start against a real database, the probes, a
//! refusal over a WebSocket, and a clean stop on SIGTERM (NFR-OPS-004, T-API-08, FR-COLLAB-001).
#![allow(clippy::unwrap_used, clippy::expect_used)] // helpers of tests may panic

mod cluster;
mod common;
mod pki;

use std::net::TcpListener;
use std::process::Stdio;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use cluster::cluster;
use common::{KID, Token, signing_key};
use futures_util::{SinkExt, StreamExt};
use pki::Pki;
use rustls::pki_types::ServerName;
use serde_json::{Value, json};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::TcpStream;
use tokio::process::{Child, Command};
use tokio_rustls::TlsConnector;
use tokio_tungstenite::tungstenite::Message;
use tokio_tungstenite::tungstenite::client::IntoClientRequest;
use uuid::Uuid;

fn free_port() -> u16 {
    TcpListener::bind("127.0.0.1:0")
        .unwrap()
        .local_addr()
        .unwrap()
        .port()
}

fn command(variables: &[(&str, String)]) -> Command {
    let mut command = Command::new(env!("CARGO_BIN_EXE_dl-sync"));
    command
        .env_clear()
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .kill_on_drop(true);
    // The coverage measurement follows the process it starts.
    if let Some(profile) = std::env::var_os("LLVM_PROFILE_FILE") {
        command.env("LLVM_PROFILE_FILE", profile);
    }
    for (name, value) in variables {
        command.env(name, value);
    }
    command
}

struct Service {
    child: Child,
    ws: u16,
    probes: u16,
}

fn variables(database_port: u16, name: &str) -> (Vec<(&'static str, String)>, u16, u16) {
    let (ws, probes) = (free_port(), free_port());
    let variables = vec![
        ("DL_HOSTNAME", "datalab.test".to_owned()),
        ("DL_SYNC_LISTEN", format!("127.0.0.1:{ws}")),
        ("DL_SYNC_HEALTH_LISTEN", format!("127.0.0.1:{probes}")),
        ("DL_DATABASE_HOST", "127.0.0.1".to_owned()),
        ("DL_DATABASE_PORT", database_port.to_string()),
        ("DL_DATABASE_NAME", name.to_owned()),
        ("DL_SYNC_DATABASE_USER", cluster::SYNC_LOGIN.to_owned()),
        ("DL_INTERNAL_TLS", "off".to_owned()),
    ];
    (variables, ws, probes)
}

async fn probe(port: u16, path: &str) -> Option<String> {
    let mut stream = TcpStream::connect(("127.0.0.1", port)).await.ok()?;
    stream
        .write_all(format!("GET {path} HTTP/1.1\r\nHost: x\r\n\r\n").as_bytes())
        .await
        .ok()?;
    let mut answer = String::new();
    stream.read_to_string(&mut answer).await.ok()?;
    Some(answer)
}

async fn started(variables: &[(&str, String)], ws: u16, probes: u16) -> Service {
    let child = command(variables).spawn().unwrap();
    for _ in 0..100 {
        if probe(probes, "/healthz")
            .await
            .is_some_and(|answer| answer.contains("200 OK"))
        {
            return Service { child, ws, probes };
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    panic!("the service does not start");
}

async fn stop(mut service: Service) -> (std::process::ExitStatus, String) {
    let pid = service.child.id().unwrap().to_string();
    let killed = std::process::Command::new("kill")
        .args(["-TERM", &pid])
        .status()
        .unwrap();
    assert!(killed.success());
    let mut stdout = service.child.stdout.take().unwrap();
    let status = tokio::time::timeout(Duration::from_secs(10), service.child.wait())
        .await
        .expect("the service stops")
        .unwrap();
    let mut log = String::new();
    stdout.read_to_string(&mut log).await.unwrap();
    (status, log)
}

fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs()
}

#[tokio::test]
async fn an_unusable_configuration_exits_with_2_and_names_the_variable_nfr_ops_004() {
    let output = command(&[]).output().await.unwrap();
    assert_eq!(output.status.code(), Some(2));
    let log = String::from_utf8(output.stdout).unwrap();
    let line: Value = serde_json::from_str(log.lines().next().unwrap()).unwrap();
    assert_eq!(line["level"], "error");
    assert_eq!(line["service"], "sync");
    assert!(line["error"].as_str().unwrap().contains("DL_HOSTNAME"));
}

#[tokio::test]
async fn an_address_in_use_or_unusable_tls_files_stop_the_service_with_1_nfr_ops_004() {
    let taken = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = taken.local_addr().unwrap().port();
    let (mut found, _, _) = variables(1, "none");
    found.retain(|(name, _)| *name != "DL_SYNC_LISTEN");
    found.push(("DL_SYNC_LISTEN", format!("127.0.0.1:{port}")));
    let output = command(&found).output().await.unwrap();
    assert_eq!(output.status.code(), Some(1));
    assert!(String::from_utf8_lossy(&output.stderr).contains("listen"));

    let (mut found, _, _) = variables(1, "none");
    found.retain(|(name, _)| *name != "DL_INTERNAL_TLS");
    found.push(("DL_SECRETS_PATH", "/nonexistent".to_owned()));
    let output = command(&found).output().await.unwrap();
    assert_eq!(output.status.code(), Some(1));
    assert!(String::from_utf8_lossy(&output.stderr).contains("TLS files"));

    let (mut found, _, _) = variables(1, "none");
    found.retain(|(name, _)| *name != "DL_SYNC_HEALTH_LISTEN");
    found.push(("DL_SYNC_HEALTH_LISTEN", format!("127.0.0.1:{port}")));
    let output = command(&found).output().await.unwrap();
    assert_eq!(output.status.code(), Some(1));
    assert!(String::from_utf8_lossy(&output.stderr).contains("health listen"));
}

#[tokio::test]
async fn the_service_is_alive_but_not_ready_without_its_database_nfr_ops_004() {
    let (found, ws, probes) = variables(1, "none");
    let service = started(&found, ws, probes).await;
    let ready = probe(service.probes, "/readyz").await.unwrap();
    assert!(ready.starts_with("HTTP/1.1 503"), "{ready}");
    // The container's health check says the same, by its exit code.
    let check = command(&found).arg("healthcheck").output().await.unwrap();
    assert_eq!(check.status.code(), Some(1));
    let (status, log) = stop(service).await;
    assert!(status.success());
    assert!(log.contains("sync service stopping"), "{log}");
}

#[tokio::test]
async fn the_service_starts_answers_refuses_and_stops_on_sigterm_nfr_ops_004() {
    let database = cluster().database();
    let admin = database.admin().await;
    let key = signing_key().verifying_key().to_bytes().to_vec();
    admin
        .execute(
            "INSERT INTO token_key (kid, public_key) VALUES ($1, $2)",
            &[&KID, &key],
        )
        .await
        .unwrap();
    let (found, ws, probes) = variables(database.port, &database.name);
    let service = started(&found, ws, probes).await;
    let ready = probe(service.probes, "/readyz").await.unwrap();
    assert!(ready.starts_with("HTTP/1.1 200"), "{ready}");
    let check = command(&found).arg("healthcheck").output().await.unwrap();
    assert_eq!(check.status.code(), Some(0));

    let unknown = Uuid::new_v4();
    let valid = Token::new(database.user, unknown, "write", now(), 300).sign();
    let mut request = format!("ws://127.0.0.1:{}/sync/v1/{unknown}", service.ws)
        .into_client_request()
        .unwrap();
    request
        .headers_mut()
        .insert("Origin", "https://datalab.test".parse().unwrap());
    let (mut socket, _) = tokio_tungstenite::connect_async(request).await.unwrap();
    socket
        .send(Message::text(
            json!({"type": "auth", "token": valid}).to_string(),
        ))
        .await
        .unwrap();
    let code = loop {
        match socket.next().await {
            Some(Ok(Message::Close(Some(frame)))) => break u16::from(frame.code),
            Some(Ok(_)) => {}
            other => panic!("{other:?}"),
        }
    };
    assert_eq!(
        code, 4404,
        "a valid token for a document that does not exist"
    );

    let metrics = probe(service.probes, "/metrics").await.unwrap();
    assert!(
        metrics.contains("dl_sync_refusals_total{code=\"4404\"} 1"),
        "{metrics}"
    );
    let (status, log) = stop(service).await;
    assert_eq!(status.code(), Some(0));
    assert!(!log.contains(&valid), "a token is never logged");
    for line in log.lines() {
        let entry: Value = serde_json::from_str(line).unwrap();
        assert_eq!(entry["service"], "sync");
    }
}

#[tokio::test]
async fn a_stop_waits_for_open_connections_to_end_fr_collab_001() {
    let (found, ws, probes) = variables(1, "none");
    let service = started(&found, ws, probes).await;
    // A client that connected and has not said who it is yet.
    let mut request = format!("ws://127.0.0.1:{}/sync/v1/{}", service.ws, Uuid::new_v4())
        .into_client_request()
        .unwrap();
    request
        .headers_mut()
        .insert("Origin", "https://datalab.test".parse().unwrap());
    let (mut socket, _) = tokio_tungstenite::connect_async(request).await.unwrap();
    tokio::time::sleep(Duration::from_millis(300)).await;
    let (status, _) = stop(service).await;
    assert!(status.success());
    // The service waited, then the connection ended for lack of `auth`.
    let mut code = None;
    while let Some(Ok(message)) = socket.next().await {
        if let Message::Close(Some(frame)) = message {
            code = Some(u16::from(frame.code));
        }
    }
    assert_eq!(code, Some(4401));
}

#[tokio::test]
async fn the_kinds_subcommand_lists_what_the_build_serves_t_api_08() {
    let output = command(&[]).arg("kinds").output().await.unwrap();
    assert!(output.status.success());
    let expected = if cfg!(feature = "scratch") {
        "scratch\n"
    } else {
        ""
    };
    assert_eq!(String::from_utf8(output.stdout).unwrap(), expected);
}

#[tokio::test]
async fn the_health_check_of_an_unusable_configuration_exits_with_2_nfr_ops_004() {
    let output = command(&[]).arg("healthcheck").output().await.unwrap();
    assert_eq!(output.status.code(), Some(2));
}

#[tokio::test]
async fn with_tls_on_the_listeners_serve_callers_and_unusable_files_stop_the_service_t_api_15() {
    let pki = Pki::new("binary");
    let secrets = pki.secrets();
    let (mut found, ws, probes) = variables(1, "none");
    found.retain(|(name, _)| *name != "DL_INTERNAL_TLS");
    found.push(("DL_SECRETS_PATH", secrets.to_str().unwrap().to_owned()));
    let child = command(&found).spawn().unwrap();
    let service = Service { child, ws, probes };
    let mut answered = false;
    for _ in 0..100 {
        if let Ok(tcp) = TcpStream::connect(("127.0.0.1", probes)).await
            && let Ok(mut stream) = TlsConnector::from(pki.client(Some("gateway")))
                .connect(ServerName::try_from("sync").unwrap(), tcp)
                .await
        {
            stream
                .write_all(b"GET /healthz HTTP/1.1\r\nHost: sync\r\n\r\n")
                .await
                .unwrap();
            let mut answer = String::new();
            let _ = stream.read_to_string(&mut answer).await;
            answered = answer.starts_with("HTTP/1.1 200");
            break;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    assert!(answered);
    // Not ready without its database, which the probe's exit code says.
    let check = command(&found).arg("healthcheck").output().await.unwrap();
    assert_eq!(check.status.code(), Some(1));
    let (status, _) = stop(service).await;
    assert!(status.success());

    std::fs::write(secrets.join("tls/callers.pem"), "").unwrap();
    let output = command(&found).output().await.unwrap();
    assert_eq!(output.status.code(), Some(1));
    assert!(String::from_utf8_lossy(&output.stderr).contains("listener TLS"));
}
