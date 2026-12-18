# Official Keycloak, pre-built (design D16), with the KeyConnect login theme and the `keyconnect` realm export
# (imported at start; an existing realm is kept). No event listener: KeyConnect owns membership
# (keyconnect-owns-membership D9). Secrets and URLs in the export are `${ENV}` placeholders resolved from the container environment at import, never baked in.
ARG KEYCLOAK_IMAGE=quay.io/keycloak/keycloak@sha256:c68e286cacd87b942ac1939a0a1481461109d6acd3a57dc496969a319a76bbf0

# `kc.sh build` writes only Java files under /opt/keycloak (the JDK lives outside it), so it also runs natively;
# the final stage below is the target platform's Keycloak with that directory copied in.
FROM --platform=$BUILDPLATFORM ${KEYCLOAK_IMAGE} AS builder
ENV KC_DB=postgres KC_HEALTH_ENABLED=true KC_HTTP_RELATIVE_PATH=/auth
COPY ops/keycloak/theme/keyconnect /opt/keycloak/themes/keyconnect
RUN /opt/keycloak/bin/kc.sh build

FROM ${KEYCLOAK_IMAGE}
COPY --from=builder /opt/keycloak/ /opt/keycloak/
COPY ops/keycloak/realm/keyconnect-realm.json /opt/keycloak/data/import/keyconnect-realm.json
ENTRYPOINT ["/opt/keycloak/bin/kc.sh"]
CMD ["start", "--optimized", "--import-realm"]
