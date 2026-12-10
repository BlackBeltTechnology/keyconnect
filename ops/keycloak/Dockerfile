# Official Keycloak, pre-built (design D16), with the KeyConnect login theme, the keyconnect-events SPI and
# the `keyconnect` realm export (imported at start; an existing realm is kept). Secrets and URLs in the
# export are `${ENV}` placeholders resolved from the container environment at import, never baked in.
ARG KEYCLOAK_IMAGE=quay.io/keycloak/keycloak@sha256:c68e286cacd87b942ac1939a0a1481461109d6acd3a57dc496969a319a76bbf0
ARG MAVEN_IMAGE=maven@sha256:99e61abcff91a9b1333463bd8451fb18495d6eba9250ac66a338b518f8278320

# keyconnect-events SPI: built and unit-tested with Maven (3.9, Temurin 21) inside the image build. The jar is
# platform-independent, so this stage runs on the build machine's own platform (no emulation for the arm64 image).
FROM --platform=$BUILDPLATFORM ${MAVEN_IMAGE} AS spi
WORKDIR /spi
COPY ops/keycloak/spi/pom.xml .
# Full plugin coordinates: a prefix lookup reads Maven Central group metadata, which fails intermittently on CI.
# Central also answers "could not find artifact" now and then, and rate-limits CI runners (429): Maven's own retry
# (429/503 honouring Retry-After, 10 tries) inside each attempt, then up to 6 attempts with exponential pauses of
# 30 s to 5 min (about 15 minutes at most), `-U` so a cached miss is fetched again.
RUN for pause in 30 60 120 240 300 0; do \
      mvn -q -B -U -Daether.connector.http.retryHandler.count=10 \
        org.apache.maven.plugins:maven-dependency-plugin:3.8.1:go-offline && exit 0; \
      sleep "$pause"; done; exit 1
COPY ops/keycloak/spi/src src
RUN mvn -q -B package

# `kc.sh build` writes only Java files under /opt/keycloak (the JDK lives outside it), so it also runs natively;
# the final stage below is the target platform's Keycloak with that directory copied in.
FROM --platform=$BUILDPLATFORM ${KEYCLOAK_IMAGE} AS builder
ENV KC_DB=postgres KC_HEALTH_ENABLED=true KC_HTTP_RELATIVE_PATH=/auth
COPY ops/keycloak/theme/keyconnect /opt/keycloak/themes/keyconnect
COPY --from=spi /spi/target/keyconnect-events.jar /opt/keycloak/providers/keyconnect-events.jar
RUN /opt/keycloak/bin/kc.sh build

FROM ${KEYCLOAK_IMAGE}
COPY --from=builder /opt/keycloak/ /opt/keycloak/
COPY ops/keycloak/realm/keyconnect-realm.json /opt/keycloak/data/import/keyconnect-realm.json
ENTRYPOINT ["/opt/keycloak/bin/kc.sh"]
CMD ["start", "--optimized", "--import-realm"]
