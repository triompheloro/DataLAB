// SPDX-License-Identifier: AGPL-3.0-or-later
//! The network side: the WebSocket endpoint `/sync/v1/{document_id}` (with the `Origin` check
//! of realtime.md) and the small HTTP endpoint with `/healthz`, `/readyz` and `/metrics`
//! (NFR-OPS-004). Each WebSocket connection is handed to the service as two channels, so that
//! everything the protocol does is tested without a network.

use std::sync::Arc;
use std::time::Duration;

use futures_util::{SinkExt, StreamExt};
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt};
use tokio::net::TcpListener;
use tokio::sync::mpsc;
use tokio::time::timeout;
use tokio_rustls::TlsAcceptor;
use tokio_tungstenite::tungstenite::Message;
use tokio_tungstenite::tungstenite::error::Error as SocketError;
use tokio_tungstenite::tungstenite::handshake::server::{ErrorResponse, Request, Response};
use tokio_tungstenite::tungstenite::http::{self, StatusCode};
use tokio_tungstenite::tungstenite::protocol::CloseFrame;
use tokio_tungstenite::tungstenite::protocol::WebSocketConfig;
use tokio_tungstenite::tungstenite::protocol::frame::coding::CloseCode;
use uuid::Uuid;

use crate::service::{Inbound, Io, Outbound, Service};

const HANDSHAKE_SECONDS: u64 = 5;
/// Frames read ahead of the connection: few, so that a client that sends faster than it is served
/// waits on the socket (back-pressure) instead of queueing megabytes in memory.
const INBOUND_FRAMES: usize = 8;
const REQUEST_LIMIT: usize = 4096;

fn refusal(status: StatusCode) -> ErrorResponse {
    let mut response = http::Response::new(None);
    *response.status_mut() = status;
    response
}

/// The document a WebSocket request is for, or the status to refuse it with: `Origin` must be
/// the application's and the path `/sync/v1/{document_id}`.
fn document_of(request: &Request, origin: &str) -> Result<Uuid, StatusCode> {
    let allowed = request
        .headers()
        .get(http::header::ORIGIN)
        .and_then(|value| value.to_str().ok())
        == Some(origin);
    if !allowed {
        return Err(StatusCode::FORBIDDEN);
    }
    request
        .uri()
        .path()
        .strip_prefix("/sync/v1/")
        .and_then(|id| Uuid::parse_str(id).ok())
        .ok_or(StatusCode::NOT_FOUND)
}

/// Carries one WebSocket connection until it ends.
async fn websocket<S>(service: Arc<Service>, stream: S, origin: String)
where
    S: AsyncRead + AsyncWrite + Unpin,
{
    let mut document = None;
    // The error type is the handshake callback's, imposed by the WebSocket library.
    #[allow(clippy::result_large_err)]
    let callback = |request: &Request, response: Response| match document_of(request, &origin) {
        Ok(found) => {
            document = Some(found);
            Ok(response)
        }
        Err(status) => Err(refusal(status)),
    };
    let config = WebSocketConfig::default()
        .max_message_size(Some(service.limits.message_bytes))
        .max_frame_size(Some(service.limits.message_bytes));
    let accepted = timeout(
        Duration::from_secs(HANDSHAKE_SECONDS),
        tokio_tungstenite::accept_hdr_async_with_config(stream, callback, Some(config)),
    )
    .await;
    let (Ok(Ok(mut socket)), Some(document)) = (accepted, document) else {
        return;
    };
    let (inbound_tx, inbound) = mpsc::channel(INBOUND_FRAMES);
    let (outbound, mut outbound_rx) = mpsc::channel(256);
    let serving = tokio::spawn({
        let service = service.clone();
        async move { service.serve(document, Io { inbound, outbound }).await }
    });
    let silence = Duration::from_secs(service.limits.silence_seconds);
    let mut inbound_tx = Some(inbound_tx);
    loop {
        tokio::select! {
            message = outbound_rx.recv() => {
                let Some(message) = message else { break };
                let (frame, last) = match message {
                    Outbound::Text(text) => (Message::text(text), false),
                    Outbound::Binary(bytes) => (Message::binary(bytes), false),
                    Outbound::Ping => (Message::Ping(Vec::new().into()), false),
                    Outbound::Close(code, reason) => (
                        Message::Close(Some(CloseFrame { code: CloseCode::from(code), reason: reason.into() })),
                        true,
                    ),
                };
                // A peer that does not read cannot hold the connection past the time of silence.
                if !matches!(timeout(silence, socket.send(frame)).await, Ok(Ok(()))) || last {
                    break;
                }
            }
            incoming = socket.next(), if inbound_tx.is_some() => {
                let forwarded = match incoming {
                    Some(Ok(Message::Text(text))) => Some(Inbound::Text(text.to_string())),
                    Some(Ok(Message::Binary(bytes))) => Some(Inbound::Binary(bytes.to_vec())),
                    Some(Ok(Message::Ping(_) | Message::Pong(_))) => Some(Inbound::Alive),
                    Some(Err(SocketError::Capacity(_))) => {
                        service.metrics.refusal(4413);
                        let close = Message::Close(Some(CloseFrame {
                            code: CloseCode::from(4413),
                            reason: "message too large".into(),
                        }));
                        let _ = timeout(silence, socket.send(close)).await;
                        break;
                    }
                    _ => None,
                };
                match (forwarded, &inbound_tx) {
                    (Some(message), Some(sender)) => {
                        if sender.send(message).await.is_err() {
                            inbound_tx = None;
                        }
                    }
                    _ => inbound_tx = None,
                }
            }
        }
    }
    // Both ends of the connection's channels go first, so that it ends whatever the peer does.
    drop(inbound_tx);
    drop(outbound_rx);
    let _ = timeout(silence, socket.close(None)).await;
    let _ = serving.await;
}

fn response(status: &str, content_type: &str, body: &str) -> String {
    format!(
        "HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    )
}

/// Answers one request of the health endpoint.
async fn health<S>(service: Arc<Service>, mut stream: S)
where
    S: AsyncRead + AsyncWrite + Unpin,
{
    let mut head = Vec::new();
    let mut buffer = [0_u8; 512];
    let complete = |head: &[u8]| head.windows(4).any(|window| window == b"\r\n\r\n");
    let read = timeout(Duration::from_secs(HANDSHAKE_SECONDS), async {
        while !complete(&head) && head.len() < REQUEST_LIMIT {
            match stream.read(&mut buffer).await {
                Ok(0) | Err(_) => return false,
                Ok(count) => head.extend_from_slice(&buffer[..count]),
            }
        }
        complete(&head)
    })
    .await;
    if read != Ok(true) {
        return;
    }
    let line =
        String::from_utf8_lossy(head.split(|byte| *byte == b'\r').next().unwrap_or_default())
            .into_owned();
    let answer = match line.as_str() {
        "GET /healthz HTTP/1.1" => response("200 OK", "text/plain", "ok\n"),
        "GET /readyz HTTP/1.1" => match service.store.ping().await {
            Ok(()) => response("200 OK", "text/plain", "ready\n"),
            Err(_) => response(
                "503 Service Unavailable",
                "text/plain",
                "database unreachable\n",
            ),
        },
        "GET /metrics HTTP/1.1" => response(
            "200 OK",
            "text/plain; version=0.0.4",
            &service.metrics.render(),
        ),
        _ => response("404 Not Found", "text/plain", "not found\n"),
    };
    let _ = stream.write_all(answer.as_bytes()).await;
    let _ = stream.shutdown().await;
}

/// Accepts connections on both listeners until `shutdown` completes, without TLS. A WebSocket
/// connection must come from `https://<hostname>`.
pub async fn serve(
    service: Arc<Service>,
    hostname: &str,
    sockets: TcpListener,
    probes: TcpListener,
    shutdown: impl Future<Output = ()>,
) {
    serve_with(service, hostname, sockets, probes, None, shutdown).await;
}

/// As [`serve`], with TLS on both listeners when `tls` is given: the handshake is part of each
/// connection's own task and is bounded, so a client that stalls in it holds nothing else.
pub async fn serve_with(
    service: Arc<Service>,
    hostname: &str,
    sockets: TcpListener,
    probes: TcpListener,
    tls: Option<TlsAcceptor>,
    shutdown: impl Future<Output = ()>,
) {
    let origin = format!("https://{hostname}");
    tokio::pin!(shutdown);
    loop {
        tokio::select! {
            () = &mut shutdown => return,
            accepted = sockets.accept() => {
                // A connection that fails to arrive is no one's to answer.
                if let Ok((stream, _)) = accepted {
                    let (service, origin, tls) = (service.clone(), origin.clone(), tls.clone());
                    tokio::spawn(async move {
                        match tls {
                            None => websocket(service, stream, origin).await,
                            Some(acceptor) => {
                                let secured = timeout(
                                    Duration::from_secs(HANDSHAKE_SECONDS),
                                    acceptor.accept(stream),
                                )
                                .await;
                                if let Ok(Ok(secured)) = secured {
                                    websocket(service, secured, origin).await;
                                }
                            }
                        }
                    });
                }
            }
            accepted = probes.accept() => {
                if let Ok((stream, _)) = accepted {
                    let (service, tls) = (service.clone(), tls.clone());
                    tokio::spawn(async move {
                        match tls {
                            None => health(service, stream).await,
                            Some(acceptor) => {
                                let secured = timeout(
                                    Duration::from_secs(HANDSHAKE_SECONDS),
                                    acceptor.accept(stream),
                                )
                                .await;
                                if let Ok(Ok(secured)) = secured {
                                    health(service, secured).await;
                                }
                            }
                        }
                    });
                }
            }
        }
    }
}
