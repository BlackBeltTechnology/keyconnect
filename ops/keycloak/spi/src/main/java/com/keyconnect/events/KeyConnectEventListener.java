package com.keyconnect.events;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.Optional;
import org.jboss.logging.Logger;
import org.keycloak.events.Event;
import org.keycloak.events.EventListenerProvider;
import org.keycloak.events.admin.AdminEvent;
import org.keycloak.models.AbstractKeycloakTransaction;
import org.keycloak.models.KeycloakSession;
import org.keycloak.models.RealmModel;

/**
 * Sends one signed POST per relevant event to keyconnect-api after the Keycloak transaction commits, so the
 * re-read on the other side sees the new state. Fire and forget: the 5-minute sync is the backstop.
 */
public class KeyConnectEventListener implements EventListenerProvider {
    private static final Logger LOG = Logger.getLogger(KeyConnectEventListener.class);

    private final KeycloakSession session;
    private final HttpClient http;
    private final URI url;
    private final String secret;
    private final String realmName;

    KeyConnectEventListener(KeycloakSession session, HttpClient http, URI url, String secret, String realmName) {
        this.session = session;
        this.http = http;
        this.url = url;
        this.secret = secret;
        this.realmName = realmName;
    }

    private String realmName(String realmId) {
        RealmModel realm = session.realms().getRealm(realmId);
        return realm == null ? null : realm.getName();
    }

    @Override
    public void onEvent(Event event) {
        String realm = realmName(event.getRealmId());
        if (!realmName.equals(realm)) return;
        sendAfterCommit(EventMapper.user(realm, event.getTime(), event.getType().name(), event.getUserId(),
                event.getClientId()));
    }

    @Override
    public void onEvent(AdminEvent event, boolean includeRepresentation) {
        String realm = realmName(event.getRealmId());
        if (!realmName.equals(realm)) return;
        sendAfterCommit(EventMapper.admin(realm, event.getTime(), event.getResourceTypeAsString(),
                event.getOperationType().name(), event.getResourcePath(),
                includeRepresentation ? event.getRepresentation() : null,
                event.getAuthDetails() == null ? null : event.getAuthDetails().getUserId()));
    }

    private void sendAfterCommit(Optional<String> body) {
        if (body.isEmpty() || url == null || secret == null || secret.isEmpty()) return;
        String json = body.get();
        session.getTransactionManager().enlistAfterCompletion(new AbstractKeycloakTransaction() {
            @Override
            protected void commitImpl() {
                send(json);
            }

            @Override
            protected void rollbackImpl() {}
        });
    }

    private void send(String json) {
        HttpRequest request = HttpRequest.newBuilder(url)
                .timeout(Duration.ofSeconds(10))
                .header("Content-Type", "application/json")
                .header(EventMapper.HEADER, EventMapper.sign(secret, json))
                .POST(HttpRequest.BodyPublishers.ofString(json))
                .build();
        http.sendAsync(request, HttpResponse.BodyHandlers.discarding()).whenComplete((r, e) -> {
            if (e != null) {
                LOG.warnf("keyconnect-events: delivery failed (%s); the 5-minute sync will apply it", e.getMessage());
            } else if (r.statusCode() >= 300) {
                LOG.warnf("keyconnect-events: keyconnect-api answered %d", r.statusCode());
            }
        });
    }

    @Override
    public void close() {}
}
