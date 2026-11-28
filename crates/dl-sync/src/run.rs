// SPDX-License-Identifier: AGPL-3.0-or-later
//! The service as a process: configuration from the environment, the database, the two
//! listeners, and a shutdown on SIGTERM or SIGINT that closes the connections and waits for
//! them to end.

use std::process::ExitCode;
use std::sync::Arc;
use std::time::Duration;

use tokio::net::TcpListener;
use tokio::signal::unix::{SignalKind, signal};

use crate::clock::SystemClock;
use crate::config::{self, Config};
use crate::log::Logger;
use crate::postgres::PgStore;
use crate::server;
use crate::service::{Service, Settings};

/// Seconds the service waits for connections to end when it stops.
const DRAIN_SECONDS: u64 = 5;

/// Reads the configuration from the environment and runs until a signal asks it to stop.
///
/// `dl-sync healthcheck` probes the running service; `dl-sync kinds` lists the kinds it serves.
///
/// The exit code is 0 after a clean stop, 2 for a configuration that cannot be used and 1 when
/// the service cannot start.
pub async fn main() -> ExitCode {
    if std::env::args().nth(1).as_deref() == Some("kinds") {
        // The kinds this build serves, one a line: the image build checks that a production
        // build serves none (#158, decision 20).
        for schema in crate::KINDS {
            println!("{}", schema.kind);
        }
        return ExitCode::SUCCESS;
    }
    let probe = std::env::args().nth(1).as_deref() == Some("healthcheck");
    let clock = Arc::new(SystemClock);
    let logger = Logger::stdout(clock.clone());
    let config = match config::from_env(&|name| std::env::var(name).ok()) {
        Ok(config) => config,
        Err(error) => {
            logger.error("invalid configuration", &[("error", error.to_string())]);
            return ExitCode::from(2);
        }
    };
    if probe {
        // The container's health check: nothing is logged, only the exit code says.
        return ExitCode::from(crate::tls::healthcheck(&config).await);
    }
    match run(config, clock, logger).await {
        Ok(()) => ExitCode::SUCCESS,
        Err(message) => {
            eprintln!("{message}");
            ExitCode::from(1)
        }
    }
}

/// Runs the service until SIGTERM or SIGINT.
async fn run(config: Config, clock: Arc<SystemClock>, logger: Logger) -> Result<(), String> {
    let (mut term, mut interrupt) = (
        signal(SignalKind::terminate()).map_err(|e| format!("signals: {e}"))?,
        signal(SignalKind::interrupt()).map_err(|e| format!("signals: {e}"))?,
    );
    let store = Arc::new(PgStore::new(&config.database).map_err(|e| e.to_string())?);
    let acceptor = config
        .listeners
        .as_ref()
        .map(crate::tls::acceptor)
        .transpose()
        .map_err(|e| format!("listener TLS: {e}"))?;
    let sockets = TcpListener::bind(config.listen)
        .await
        .map_err(|e| format!("listen: {e}"))?;
    let probes = TcpListener::bind(config.health_listen)
        .await
        .map_err(|e| format!("health listen: {e}"))?;
    let service = Service::start(
        Settings {
            hostname: config.hostname.clone(),
            limits: config.limits,
            kinds: crate::KINDS,
        },
        store,
        clock.clone(),
        logger,
    )
    .await;
    service.logger.info(
        "sync service started",
        &[("listen", config.listen.to_string())],
    );
    let stop = async {
        tokio::select! {
            _ = term.recv() => {}
            _ = interrupt.recv() => {}
        }
    };
    server::serve_with(
        service.clone(),
        &config.hostname,
        sockets,
        probes,
        acceptor,
        stop,
    )
    .await;
    service.logger.info("sync service stopping", &[]);
    service.close_all();
    for _ in 0..DRAIN_SECONDS * 10 {
        if service.open_connections() == 0 {
            break;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    Ok(())
}
