# SPDX-License-Identifier: AGPL-3.0-or-later
# The gateway (ADR-0017): TLS for browsers, refusal of addresses outside the allowed ranges,
# routing to the services. Non-root on unprivileged ports, published as 443 and 80.
FROM caddy:2.10-alpine@sha256:4c6e91c6ed0e2fa03efd5b44747b625fec79bc9cd06ac5235a779726618e530d
# The image's binary carries the capability to bind low ports; the gateway listens on high ports
# and runs with no capability, so a plain copy of the binary replaces it.
RUN cp /usr/bin/caddy /usr/bin/caddy.plain && mv -f /usr/bin/caddy.plain /usr/bin/caddy \
    && addgroup -g 10001 datalab \
    && adduser -u 10001 -G datalab -H -D -s /sbin/nologin datalab \
    && mkdir -p /run/secrets/datalab /data /config \
    && chown datalab:datalab /run/secrets/datalab /data /config \
    && chmod 0700 /run/secrets/datalab
COPY images/gateway/Caddyfile /etc/datalab/Caddyfile
COPY images/gateway/problems.caddy /etc/datalab/problems.caddy
COPY images/gateway/entrypoint.sh /usr/local/bin/datalab-gateway
ENV XDG_DATA_HOME=/data XDG_CONFIG_HOME=/config
USER 10001:10001
EXPOSE 8443 8080
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=5 \
    CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8081/healthz"]
ENTRYPOINT ["/usr/local/bin/datalab-gateway"]
