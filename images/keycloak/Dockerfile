# SPDX-License-Identifier: AGPL-3.0-or-later
# The identity server (ADR-0013; deployment.md, "Topology"): Keycloak's open-source distribution
# with DataLab's sign-in theme, the common-password list and the `datalab` realm template.
# Non-root (uid 10001), read-only root file system (NFR-SEC-032): it writes only to tmpfs mounts
# (/opt/keycloak/data: the realm file to import, the trust store, temporary files).
FROM quay.io/keycloak/keycloak:26.8.1@sha256:3f3c5f8e03c614774b4bd9173b88391fefa4153bfc010d8012d59ad825377332 AS upstream

# DataLab's extension (images/keycloak/extension): the first-administrator step, compiled
# against the server's own libraries. The compiler is used here only; it is not in the image.
FROM eclipse-temurin:21-jdk-noble@sha256:06c1f157dacf6b68198bd9a4186dd4c34ef24e65d7bbbe2a0cf8e62571ad38c9 AS extension
COPY --from=upstream /opt/keycloak/lib/lib/main /keycloak
COPY images/keycloak/extension /extension
RUN mkdir /classes \
    && javac --release 21 -Werror -Xlint:all,-processing -cp '/keycloak/*' -d /classes \
         $(find /extension/src -name '*.java') \
    && cp -r /extension/resources/. /classes/ \
    && jar --create --file /datalab-keycloak.jar -C /classes .

FROM upstream AS build
# Build-time options: fixed in the optimised server.
ENV KC_DB=postgres \
    KC_CACHE=local \
    KC_HEALTH_ENABLED=true \
    KC_HTTP_RELATIVE_PATH=/auth \
    KC_FEATURES=recovery-codes
COPY images/keycloak/theme/datalab /opt/keycloak/themes/datalab
COPY --from=extension /datalab-keycloak.jar /opt/keycloak/providers/datalab-keycloak.jar
COPY images/keycloak/password-blacklists /opt/keycloak/datalab/password-blacklists
COPY images/keycloak/realm/datalab-realm.json /opt/keycloak/datalab/datalab-realm.json
RUN /opt/keycloak/bin/kc.sh build

FROM upstream
COPY --from=build --chown=10001:10001 /opt/keycloak /opt/keycloak
COPY --chown=10001:10001 images/keycloak/entrypoint.sh /opt/keycloak/bin/datalab-keycloak
# Run-time options that hold no secret; the entry point adds those read from the secrets volume.
# TLS everywhere (NFR-SEC-001): to the gateway with the installation's certificate, to PostgreSQL
# with the service's client certificate, which PostgreSQL maps to the `keycloak` role.
ENV KC_HTTP_ENABLED=false \
    KC_HTTPS_PORT=8443 \
    KC_HTTPS_CERTIFICATE_FILE=/run/secrets/datalab/tls/cert.pem \
    KC_HTTPS_CERTIFICATE_KEY_FILE=/run/secrets/datalab/tls/key.pem \
    KC_HTTP_MANAGEMENT_SCHEME=http \
    KC_PROXY_HEADERS=xforwarded \
    KC_TRUSTSTORE_PATHS=/run/secrets/datalab/tls/ca.pem \
    KC_HOSTNAME_BACKCHANNEL_DYNAMIC=true \
    KC_DB_USERNAME=keycloak \
    KC_DB_URL="jdbc:postgresql://postgres:5432/keycloak?sslmode=verify-full&sslrootcert=/run/secrets/datalab/tls/ca.pem&sslcert=/run/secrets/datalab/tls/cert.pem&sslkey=/run/secrets/datalab/tls/key.pk8" \
    KC_SPI_PASSWORD_POLICY__PASSWORD_BLACKLIST__BLACKLISTS_PATH=/opt/keycloak/datalab/password-blacklists \
    KC_LOG_CONSOLE_OUTPUT=json \
    JAVA_OPTS_APPEND=-Djava.io.tmpdir=/tmp
USER 10001:10001
EXPOSE 8443
# The management interface (health) is plain HTTP on 9000, inside the container network only.
HEALTHCHECK --interval=10s --timeout=5s --start-period=120s --retries=5 \
    CMD ["/bin/bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/9000 && printf 'GET /auth/health/ready HTTP/1.0\\r\\n\\r\\n' >&3 && grep -q '\"UP\"' <&3"]
ENTRYPOINT ["/opt/keycloak/bin/datalab-keycloak"]
