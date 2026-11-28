// SPDX-License-Identifier: AGPL-3.0-or-later
//! The service through real web sockets on the loopback interface (WP-M1-20, acceptance criterion
//! 1; FR-COLLAB-002; T-API-08 for the `Origin` check; NFR-OPS-004 for the probes).
#![allow(clippy::unwrap_used, clippy::expect_used)] // helpers of tests may panic

mod common;

use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use common::{HOSTNAME, ISSUER, Site, token, user};
use dl_sync::protocol;
use dl_sync::server;
use futures_util::{SinkExt, StreamExt};
use serde_json::{Value, json};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::oneshot;
use tokio_tungstenite::tungstenite::Message;
use tokio_tungstenite::tungstenite::client::IntoClientRequest;
use tokio_tungstenite::{MaybeTlsStream, WebSocketStream};
use uuid::Uuid;
use yrs::updates::decoder::Decode;
use yrs::{Doc, ReadTxn, Transact, Update};

type Socket = WebSocketStream<MaybeTlsStream<TcpStream>>;

struct Running {
    site: Site,
    ws: std::net::SocketAddr,
    probes: std::net::SocketAddr,
    stop: Option<oneshot::Sender<()>>,
    task: tokio::task::JoinHandle<()>,
}

async fn running() -> Running {
    running_with(dl_sync::config::Limits::default()).await
}

async fn running_with(limits: dl_sync::config::Limits) -> Running {
    let site = common::site_with(limits).await;
    let sockets = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let probes = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let (ws, health) = (sockets.local_addr().unwrap(), probes.local_addr().unwrap());
    let (stop, stopped) = oneshot::channel();
    let service = site.service.clone();
    let task = tokio::spawn(async move {
        server::serve(service, HOSTNAME, sockets, probes, async {
            let _ = stopped.await;
        })
        .await;
    });
    Running {
        site,
        ws,
        probes: health,
        stop: Some(stop),
        task,
    }
}

async fn connect(
    address: std::net::SocketAddr,
    document: Uuid,
    origin: Option<&str>,
) -> Result<Socket, tokio_tungstenite::tungstenite::Error> {
    let mut request = format!("ws://{address}/sync/v1/{document}")
        .into_client_request()
        .unwrap();
    if let Some(origin) = origin {
        request
            .headers_mut()
            .insert("Origin", origin.parse().unwrap());
    }
    tokio_tungstenite::connect_async(request)
        .await
        .map(|(socket, _)| socket)
}

async fn next_json(socket: &mut Socket) -> Value {
    loop {
        match tokio::time::timeout(Duration::from_secs(5), socket.next())
            .await
            .unwrap()
            .unwrap()
            .unwrap()
        {
            Message::Text(text) => return serde_json::from_str(text.as_str()).unwrap(),
            Message::Ping(_) | Message::Pong(_) => {}
            other => panic!("unexpected {other:?}"),
        }
    }
}

async fn next_binary(socket: &mut Socket) -> Vec<u8> {
    loop {
        match tokio::time::timeout(Duration::from_secs(5), socket.next())
            .await
            .unwrap()
            .unwrap()
            .unwrap()
        {
            Message::Binary(bytes) => return bytes.to_vec(),
            Message::Ping(_) | Message::Pong(_) => {}
            other => panic!("unexpected {other:?}"),
        }
    }
}

async fn close_code(socket: &mut Socket) -> u16 {
    loop {
        match tokio::time::timeout(Duration::from_secs(5), socket.next())
            .await
            .unwrap()
        {
            Some(Ok(Message::Close(Some(frame)))) => return frame.code.into(),
            Some(Ok(_)) => {}
            other => panic!("the connection ended without a close code: {other:?}"),
        }
    }
}

fn origin() -> String {
    ISSUER.to_owned()
}

async fn authenticated(running: &Running, who: u8, access: &str) -> Socket {
    let mut socket = connect(running.ws, running.site.document, Some(&origin()))
        .await
        .unwrap();
    let message = json!({"type": "auth", "token": token(user(who), running.site.document, access), "client_schema": 2});
    socket
        .send(Message::text(message.to_string()))
        .await
        .unwrap();
    assert_eq!(next_json(&mut socket).await["type"], "ready");
    socket
}

async fn http(address: std::net::SocketAddr, request: &str) -> String {
    let mut stream = TcpStream::connect(address).await.unwrap();
    stream.write_all(request.as_bytes()).await.unwrap();
    let mut answer = String::new();
    stream.read_to_string(&mut answer).await.unwrap();
    answer
}

#[tokio::test]
async fn only_the_applications_origin_may_open_a_connection_t_api_08() {
    let running = running().await;
    let document = running.site.document;
    for origin in [
        None,
        Some("https://evil.example"),
        Some("http://datalab.test"),
        Some("https://datalab.test:8443"),
        Some(""),
    ] {
        let error = connect(running.ws, document, origin).await.unwrap_err();
        assert!(error.to_string().contains("403"), "{origin:?}: {error}");
    }
    let error = connect(running.ws, document, Some("https://datalab.test")).await;
    assert!(error.is_ok());
    // Another path is unknown, and so is a path that is not a document.
    for path in [
        "/sync/v1/not-a-uuid",
        "/elsewhere",
        &format!("/sync/v2/{document}"),
    ] {
        let mut request = format!("ws://{}{path}", running.ws)
            .into_client_request()
            .unwrap();
        request
            .headers_mut()
            .insert("Origin", origin().parse().unwrap());
        let error = tokio_tungstenite::connect_async(request).await.unwrap_err();
        assert!(error.to_string().contains("404"), "{path}: {error}");
    }
}

#[tokio::test]
async fn an_update_that_breaks_the_schema_is_rejected_over_a_socket_fr_collab_001() {
    let running = running().await;
    let mut ann = authenticated(&running, 1, "write").await;
    let mut bob = authenticated(&running, 2, "write").await;
    let doc = Doc::with_client_id(31);
    let update = {
        let before = doc.transact().state_vector();
        {
            let mut txn = doc.transact_mut();
            let content = yrs::WriteTxn::get_or_insert_map(&mut txn, "elsewhere");
            yrs::Map::insert(&content, &mut txn, "x", true);
        }
        doc.transact().encode_state_as_update_v1(&before)
    };
    ann.send(Message::binary(protocol::encode_sync(
        protocol::SyncKind::Update,
        &update,
    )))
    .await
    .unwrap();
    // The service tells Ann why, then closes with 4409.
    loop {
        let message = tokio::time::timeout(Duration::from_secs(5), ann.next())
            .await
            .unwrap()
            .unwrap()
            .unwrap();
        if let Message::Text(text) = message {
            let found: Value = serde_json::from_str(text.as_str()).unwrap();
            if found["type"] == "reject" {
                assert_eq!(found["reason"], "unknown_field");
                break;
            }
        }
    }
    assert_eq!(close_code(&mut ann).await, 4409);
    // Bob only got the service's own first frame, and nothing is stored.
    let _ = next_binary(&mut bob).await;
    assert_eq!(running.site.store.stored(running.site.document).1.len(), 0);
}

#[tokio::test]
async fn a_message_over_the_limit_closes_with_4413_whatever_the_transport_t_api_08() {
    let running = running().await;
    let mut ann = authenticated(&running, 1, "write").await;
    ann.send(Message::binary(vec![0_u8; 2_000_000]))
        .await
        .unwrap();
    assert_eq!(close_code(&mut ann).await, 4413);
    let metrics = running.site.service.metrics().render();
    assert!(
        metrics.contains("dl_sync_refusals_total{code=\"4413\"} 1"),
        "{metrics}"
    );
}

#[tokio::test]
async fn an_invalid_token_over_a_socket_closes_with_4401_t_api_08() {
    let running = running().await;
    let mut socket = connect(running.ws, running.site.document, Some(&origin()))
        .await
        .unwrap();
    socket
        .send(Message::text(
            json!({"type": "auth", "token": "a.b.c"}).to_string(),
        ))
        .await
        .unwrap();
    assert_eq!(close_code(&mut socket).await, 4401);
    // A client that closes at once leaves nothing behind.
    let mut leaving = authenticated(&running, 1, "read").await;
    leaving.close(None).await.unwrap();
    tokio::time::sleep(Duration::from_millis(200)).await;
    assert_eq!(running.site.store.sessions(), []);
    assert_eq!(running.site.service.open_connections(), 0);
}

#[tokio::test]
async fn pings_and_pongs_are_signs_of_life_fr_collab_001() {
    let running = running().await;
    let mut ann = authenticated(&running, 1, "write").await;
    ann.send(Message::Ping(vec![1].into())).await.unwrap();
    ann.send(Message::Pong(vec![].into())).await.unwrap();
    let vector =
        yrs::updates::encoder::Encode::encode_v1(&Doc::with_client_id(1).transact().state_vector());
    ann.send(Message::binary(protocol::encode_sync(
        protocol::SyncKind::Step1,
        &vector,
    )))
    .await
    .unwrap();
    // The answer to the ping and the service's frames arrive; the connection is open.
    let mut pong = false;
    for _ in 0..6 {
        match tokio::time::timeout(Duration::from_secs(5), ann.next())
            .await
            .unwrap()
            .unwrap()
            .unwrap()
        {
            Message::Pong(_) => {
                pong = true;
                break;
            }
            Message::Binary(_) | Message::Text(_) => {}
            other => panic!("{other:?}"),
        }
    }
    assert!(pong, "the library answers a ping");
}

#[tokio::test]
async fn the_probes_and_metrics_answer_over_http_nfr_ops_004() {
    let running = running().await;
    let health = http(running.probes, "GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n").await;
    assert!(health.starts_with("HTTP/1.1 200 OK"), "{health}");
    let ready = http(running.probes, "GET /readyz HTTP/1.1\r\nHost: x\r\n\r\n").await;
    assert!(ready.starts_with("HTTP/1.1 200 OK"), "{ready}");
    running.site.store.set_failing(true);
    let unready = http(running.probes, "GET /readyz HTTP/1.1\r\nHost: x\r\n\r\n").await;
    assert!(unready.starts_with("HTTP/1.1 503"), "{unready}");
    running.site.store.set_failing(false);
    let _socket = authenticated(&running, 1, "write").await;
    let metrics = http(running.probes, "GET /metrics HTTP/1.1\r\nHost: x\r\n\r\n").await;
    assert!(metrics.starts_with("HTTP/1.1 200 OK"), "{metrics}");
    assert!(metrics.contains("text/plain; version=0.0.4"));
    assert!(metrics.contains("dl_sync_connections 1"), "{metrics}");
    assert!(metrics.contains("dl_sync_documents_loaded 1"), "{metrics}");
    let missing = http(running.probes, "GET /nothing HTTP/1.1\r\nHost: x\r\n\r\n").await;
    assert!(missing.starts_with("HTTP/1.1 404"), "{missing}");
    let post = http(running.probes, "POST /healthz HTTP/1.1\r\nHost: x\r\n\r\n").await;
    assert!(post.starts_with("HTTP/1.1 404"), "{post}");
    // A client that sends half a request and leaves does not hold anything.
    let mut half = TcpStream::connect(running.probes).await.unwrap();
    half.write_all(b"GET /healthz").await.unwrap();
    drop(half);
    // Neither does a request that never ends: it is cut after its time.
    let mut endless = TcpStream::connect(running.probes).await.unwrap();
    endless.write_all(&vec![b'a'; 5_000]).await.unwrap();
    let mut rest = Vec::new();
    // The server closes the connection, with or without a reset, and sends nothing.
    let _ = tokio::time::timeout(Duration::from_secs(10), endless.read_to_end(&mut rest))
        .await
        .unwrap();
    assert_eq!(rest, Vec::<u8>::new());
}

#[tokio::test]
async fn shutdown_ends_the_accept_loop_and_closes_connections_with_1001_fr_collab_001() {
    let mut running = running().await;
    let mut ann = authenticated(&running, 1, "write").await;
    let _ = running.stop.take().unwrap().send(());
    running.task.await.unwrap();
    running.site.service.close_all();
    assert_eq!(close_code(&mut ann).await, 1001);
}

type Started = Arc<Mutex<HashMap<Vec<u8>, Instant>>>;

/// One of the ten clients: handshake, wait for the others, send ten changes and note when the
/// changes of the others arrive.
async fn client_of_the_load(
    socket: Socket,
    n: u8,
    started: Started,
    latencies: Arc<Mutex<Vec<Duration>>>,
    ready: Arc<tokio::sync::Barrier>,
) {
    let (mut sink, mut stream) = socket.split();
    let doc = Doc::with_client_id(100 + u64::from(n));
    let vector = yrs::updates::encoder::Encode::encode_v1(&doc.transact().state_vector());
    sink.send(Message::binary(protocol::encode_sync(
        protocol::SyncKind::Step1,
        &vector,
    )))
    .await
    .unwrap();
    // The handshake: the service's step 1 (answered) and step 2, and the acknowledgement
    // of our answer; then everyone starts together.
    let (mut step1, mut step2, mut acked) = (false, false, false);
    while !(step1 && step2 && acked) {
        match stream.next().await.unwrap().unwrap() {
            Message::Binary(frame) => match protocol::decode(&frame).unwrap().message {
                protocol::Message::Sync(protocol::Sync::Step2(update)) => {
                    doc.transact_mut()
                        .apply_update(Update::decode_v1(update).unwrap())
                        .unwrap();
                    step2 = true;
                }
                protocol::Message::Sync(protocol::Sync::Step1(vector)) => {
                    let vector = yrs::StateVector::decode_v1(vector).unwrap();
                    let reply = doc.transact().encode_state_as_update_v1(&vector);
                    sink.send(Message::binary(protocol::encode_sync(
                        protocol::SyncKind::Step2,
                        &reply,
                    )))
                    .await
                    .unwrap();
                    step1 = true;
                }
                _ => {}
            },
            Message::Text(text) => {
                assert!(text.as_str().contains("\"ack\""), "{text}");
                acked = true;
            }
            _ => {}
        }
    }
    ready.wait().await;
    let reader = {
        let (started, latencies) = (started.clone(), latencies.clone());
        tokio::spawn(async move {
            while let Some(Ok(message)) = stream.next().await {
                if let Message::Binary(frame) = message
                    && let Ok(protocol::Frame {
                        message: protocol::Message::Sync(protocol::Sync::Update(update)),
                        ..
                    }) = protocol::decode(&frame)
                    && let Some(sent) = started.lock().unwrap().get(update).copied()
                {
                    latencies.lock().unwrap().push(sent.elapsed());
                }
            }
        })
    };
    for round in 0..10_u32 {
        let update = {
            let before = doc.transact().state_vector();
            {
                let mut txn = doc.transact_mut();
                let content = yrs::WriteTxn::get_or_insert_map(&mut txn, "content");
                let settings = common::map(&txn, &content, "settings");
                yrs::Map::insert(
                    &settings,
                    &mut txn,
                    "seed",
                    f64::from(u32::from(n) * 100 + round),
                );
            }
            doc.transact().encode_state_as_update_v1(&before)
        };
        started
            .lock()
            .unwrap()
            .insert(update.clone(), Instant::now());
        sink.send(Message::binary(protocol::encode_sync(
            protocol::SyncKind::Update,
            &update,
        )))
        .await
        .unwrap();
        tokio::time::sleep(Duration::from_millis(40)).await;
    }
    tokio::time::sleep(Duration::from_millis(500)).await;
    let _ = sink.close().await;
    reader.abort();
}

#[tokio::test]
async fn under_ten_clients_the_95th_percentile_of_delivery_is_under_a_second_fr_collab_002() {
    let running = running().await;
    let started = Arc::new(Mutex::new(HashMap::<Vec<u8>, Instant>::new()));
    let latencies = Arc::new(Mutex::new(Vec::<Duration>::new()));
    let mut tasks = Vec::new();
    let ready = Arc::new(tokio::sync::Barrier::new(10));
    for n in 0..10_u8 {
        let socket = authenticated(&running, n + 1, "write").await;
        let (started, latencies, ready) = (started.clone(), latencies.clone(), ready.clone());
        tasks.push(tokio::spawn(client_of_the_load(
            socket, n, started, latencies, ready,
        )));
    }
    for task in tasks {
        task.await.unwrap();
    }
    let mut latencies = latencies.lock().unwrap().clone();
    // Each of 100 updates reaches the 9 others.
    assert!(latencies.len() >= 800, "{} receipts", latencies.len());
    latencies.sort();
    let p95 = latencies[latencies.len() * 95 / 100];
    assert!(p95 < Duration::from_secs(1), "p95 = {p95:?}");
    assert_eq!(
        running.site.store.stored(running.site.document).1.len(),
        100
    );
}

#[tokio::test]
async fn the_service_pings_a_websocket_client_fr_collab_001() {
    let running = running_with(dl_sync::config::Limits {
        ping_seconds: 1,
        ..dl_sync::config::Limits::default()
    })
    .await;
    let mut ann = authenticated(&running, 1, "write").await;
    let mut pinged = false;
    for _ in 0..6 {
        let message = tokio::time::timeout(Duration::from_secs(5), ann.next())
            .await
            .unwrap()
            .unwrap()
            .unwrap();
        if let Message::Ping(_) = message {
            pinged = true;
            break;
        }
    }
    assert!(pinged, "a ping arrives");
}

#[tokio::test]
async fn a_peer_that_never_reads_is_closed_and_leaves_nothing_behind_fr_collab_001() {
    let running = running_with(dl_sync::config::Limits {
        silence_seconds: 2,
        ..dl_sync::config::Limits::default()
    })
    .await;
    // The peer connects, says who it is, and then never reads a byte again.
    let stalled = authenticated(&running, 1, "write").await;
    let metrics = || running.site.service.metrics().render();
    assert!(metrics().contains("dl_sync_connections 1"));

    // Ten busy clients make the document send it megabytes of presence.
    let mut flooders = Vec::new();
    for n in 0..10_u8 {
        let socket = authenticated(&running, n + 2, "write").await;
        flooders.push(tokio::spawn(async move {
            let (mut sink, mut stream) = socket.split();
            tokio::spawn(async move { while stream.next().await.is_some() {} });
            let field = "x".repeat(3_900);
            for round in 0..10_u64 {
                for step in 0..150_u64 {
                    let frame = protocol::encode_awareness(&[protocol::Entry {
                        client: 100 + u64::from(n),
                        clock: round * 150 + step + 1,
                        state: json!({"editing": {"field": field}}).to_string(),
                    }]);
                    if sink.send(Message::binary(frame)).await.is_err() {
                        return sink;
                    }
                }
                tokio::time::sleep(Duration::from_millis(1_100)).await;
            }
            sink
        }));
    }
    // Its connection ends by itself, and its session with it.
    let mut closed = false;
    for _ in 0..300 {
        let held = running.site.store.sessions();
        if held.iter().all(|session| session.user != user(1)) {
            closed = true;
            break;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    assert!(closed, "the connection of a peer that does not read ends");
    assert!(
        metrics().contains("dl_sync_refusals_total{code=\"4500\"}"),
        "{}",
        metrics()
    );
    // The others are unaffected: a new editor joins and has its update acknowledged.
    let mut other = running.site.editor(user(30), "write", 300).await;
    other.add_item("i_aaaaaa", "still served");
    assert!(other.acked().await > 0);
    drop(other);
    for flooder in flooders {
        flooder.abort();
    }
    // When everyone is gone the document unloads and no session is left.
    let mut empty = false;
    for _ in 0..300 {
        let text = metrics();
        if text.contains("dl_sync_connections 0") && text.contains("dl_sync_documents_loaded 0") {
            empty = true;
            break;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    drop(stalled);
    assert!(empty, "{}", metrics());
    assert_eq!(running.site.store.sessions(), []);
}
