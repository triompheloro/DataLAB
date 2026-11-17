# SPDX-License-Identifier: AGPL-3.0-or-later
# Valkey for disposable state (ADR-0005): no persistence, TLS only, as the DataLab user.
FROM valkey/valkey:8.1-bookworm@sha256:fea8b3e67b15729d4bb70589eb03367bab9ad1ee89c876f54327fc7c6e618571
RUN groupadd --gid 10001 datalab \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin datalab \
    && mkdir -p /run/secrets/datalab \
    && chown datalab:datalab /run/secrets/datalab \
    && chmod 0700 /run/secrets/datalab
USER 10001:10001
# The configuration, with the password, is written at install on the secrets volume.
HEALTHCHECK --interval=5s --timeout=5s --start-period=10s --retries=5 \
    CMD ["sh", "-c", "REDISCLI_AUTH=\"$(cat /run/secrets/datalab/password)\" valkey-cli --tls --cacert /run/secrets/datalab/tls/ca.pem --cert /run/secrets/datalab/tls/cert.pem --key /run/secrets/datalab/tls/key.pem --sni valkey -h 127.0.0.1 ping | grep -q PONG"]
ENTRYPOINT ["valkey-server", "/run/secrets/datalab/valkey.conf"]
