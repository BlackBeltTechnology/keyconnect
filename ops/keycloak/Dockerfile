# Official Keycloak, pre-built (design D16), with the KeyConnect login theme, the keyconnect-events SPI and
# the `keyconnect` realm export (imported at start; an existing realm is kept). Secrets and URLs in the
# export are `${ENV}` placeholders resolved from the container environment at import, never baked in.
ARG KEYCLOAK_IMAGE=quay.io/keycloak/keycloak@sha256:c68e286cacd87b942ac1939a0a1481461109d6acd3a57dc496969a319a76bbf0
ARG MAVEN_IMAGE=maven@sha256:99e61abcff91a9b1333463bd8451fb18495d6eba9250ac66a338b518f8278320

# keyconnect-events SPI: built and unit-tested with Maven (3.9, Temurin 21) inside the image build.
FROM ${MAVEN_IMAGE} AS spi
WORKDIR /spi
COPY ops/keycloak/spi/pom.xml .
# Full plugin coordinates: a prefix lookup reads Maven Central group metadata, which fails intermittently on CI.
# Central also answers "could not find artifact" now and then: up to 5 tries, `-U` so a cached miss is fetched again.
RUN for i in 1 2 3 4 5; do mvn -q -B -U org.apache.maven.plugins:maven-dependency-plugin:3.8.1:go-offline && exit 0; \
      sleep $((i * 10)); done; exit 1
COPY ops/keycloak/spi/src src
RUN mvn -q -B package

FROM ${KEYCLOAK_IMAGE} AS builder
ENV KC_DB=postgres KC_HEALTH_ENABLED=true KC_HTTP_RELATIVE_PATH=/auth
COPY ops/keycloak/theme/keyconnect /opt/keycloak/themes/keyconnect
COPY --from=spi /spi/target/keyconnect-events.jar /opt/keycloak/providers/keyconnect-events.jar
RUN /opt/keycloak/bin/kc.sh build

FROM ${KEYCLOAK_IMAGE}
COPY --from=builder /opt/keycloak/ /opt/keycloak/
COPY ops/keycloak/realm/keyconnect-realm.json /opt/keycloak/data/import/keyconnect-realm.json
ENTRYPOINT ["/opt/keycloak/bin/kc.sh"]
CMD ["start", "--optimized", "--import-realm"]
