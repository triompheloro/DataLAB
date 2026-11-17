# SPDX-License-Identifier: AGPL-3.0-or-later
# PostgreSQL for DataLab's metadata (ADR-0005), as the DataLab user (NFR-SEC-032), TLS only
# (NFR-SEC-001), with the database roles of data-model.md created at first start.
FROM postgres:17-bookworm@sha256:40865bc877a289da75963d97d72b59633f639fc5af7a4e856bfa3714cae5b536
RUN groupadd --gid 10001 datalab \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin datalab \
    && mkdir -p /run/secrets/datalab /etc/datalab \
    && chown -R datalab:datalab /var/lib/postgresql /var/run/postgresql /run/secrets/datalab \
    && chmod 0700 /run/secrets/datalab
COPY images/postgres/pg_hba.conf /etc/datalab/pg_hba.conf
COPY images/postgres/initdb/ /docker-entrypoint-initdb.d/
USER 10001:10001
HEALTHCHECK --interval=5s --timeout=5s --start-period=60s --retries=5 \
    CMD ["pg_isready", "--host=/var/run/postgresql", "--username=postgres"]
CMD ["postgres", \
     "-c", "hba_file=/etc/datalab/pg_hba.conf", \
     "-c", "listen_addresses=*", \
     "-c", "ssl=on", \
     "-c", "ssl_min_protocol_version=TLSv1.3", \
     "-c", "ssl_ca_file=/run/secrets/datalab/tls/ca.pem", \
     "-c", "ssl_cert_file=/run/secrets/datalab/tls/cert.pem", \
     "-c", "ssl_key_file=/run/secrets/datalab/tls/key.pem", \
     "-c", "password_encryption=scram-sha-256"]
