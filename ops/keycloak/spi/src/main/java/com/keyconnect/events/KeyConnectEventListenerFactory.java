package com.keyconnect.events;

import java.net.URI;
import java.net.http.HttpClient;
import java.time.Duration;
import org.keycloak.Config;
import org.keycloak.events.EventListenerProvider;
import org.keycloak.events.EventListenerProviderFactory;
import org.keycloak.models.KeycloakSession;
import org.keycloak.models.KeycloakSessionFactory;

/**
 * Provider id `keyconnect-events`. Configured from the environment (never baked into the image):
 * KEYCONNECT_EVENTS_URL (default http://keyconnect-api:8000/internal/keycloak-events),
 * KEYCONNECT_EVENTS_HMAC_SECRET (no default: without it nothing is sent), KEYCLOAK_REALM (default keyconnect).
 */
public class KeyConnectEventListenerFactory implements EventListenerProviderFactory {
    public static final String ID = "keyconnect-events";
    private HttpClient http;
    private URI url;
    private String secret;
    private String realm;

    @Override
    public EventListenerProvider create(KeycloakSession session) {
        return new KeyConnectEventListener(session, http, url, secret, realm);
    }

    private static String env(String name, String fallback) {
        String v = System.getenv(name);
        return v == null || v.isEmpty() ? fallback : v;
    }

    @Override
    public void init(Config.Scope config) {
        url = URI.create(env("KEYCONNECT_EVENTS_URL", "http://keyconnect-api:8000/internal/keycloak-events"));
        secret = env("KEYCONNECT_EVENTS_HMAC_SECRET", null);
        realm = env("KEYCLOAK_REALM", "keyconnect");
        http = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).connectTimeout(Duration.ofSeconds(5)).build();
    }

    @Override
    public void postInit(KeycloakSessionFactory factory) {}

    @Override
    public void close() {}

    @Override
    public String getId() {
        return ID;
    }
}
