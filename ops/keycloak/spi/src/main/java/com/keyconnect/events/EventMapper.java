package com.keyconnect.events;

import java.nio.charset.StandardCharsets;
import java.security.InvalidKeyException;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.Map;
import java.util.Optional;
import java.util.TreeMap;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/**
 * Pure mapping from Keycloak events to the keyconnect-api event body (no Keycloak runtime needed).
 * The body only names who changed; keyconnect-api re-reads the current state from the admin API.
 */
public final class EventMapper {
    public static final String HEADER = "X-KeyConnect-Signature";
    private static final Pattern USER_PATH = Pattern.compile("^users/([^/]+)(/.*)?$");
    private static final Pattern GROUP_PATH = Pattern.compile("^groups/([^/]+)(/.*)?$");

    private EventMapper() {}

    /** Admin event with the acting admin's user id (`actor_id`, the audit actor in keyconnect-api), or empty. */
    public static Optional<String> admin(String realm, long timeMs, String resourceType, String operation,
                                         String resourcePath, String representation, String actorId) {
        Optional<String> b = admin(realm, timeMs, resourceType, operation, resourcePath, representation);
        if (actorId == null || actorId.isEmpty()) return b;
        return b.map(json -> "{\"actor_id\":" + quote(actorId) + "," + json.substring(1));  // keys stay sorted
    }

    /** Admin event (resource type and operation names as Keycloak's enums) to a body, or empty. */
    public static Optional<String> admin(String realm, long timeMs, String resourceType, String operation,
                                         String resourcePath, String representation) {
        String path = resourcePath == null ? "" : resourcePath;
        Matcher user = USER_PATH.matcher(path);
        Matcher group = GROUP_PATH.matcher(path);
        switch (resourceType) {
            case "GROUP_MEMBERSHIP":
                return user.matches() ? Optional.of(body("group_membership", realm, timeMs, user.group(1), null, null))
                                      : Optional.empty();
            case "REALM_ROLE_MAPPING":
            case "CLIENT_ROLE_MAPPING":
                if (user.matches()) {
                    return Optional.of(body("role_change", realm, timeMs, user.group(1), null, null));
                }
                return group.matches() ? Optional.of(body("group_changed", realm, timeMs, null, group.group(1), null))
                                       : Optional.empty();
            case "USER":
                if (!user.matches() || user.group(2) != null) {
                    return Optional.empty();
                }
                if ("DELETE".equals(operation)) {
                    return Optional.of(body("user_deleted", realm, timeMs, user.group(1), null, null));
                }
                boolean disabled = representation != null && representation.replace(" ", "").contains("\"enabled\":false");
                return Optional.of(body(disabled ? "user_disabled" : "user_enabled", realm, timeMs, user.group(1), null, null));
            case "GROUP":
                if (!group.matches()) {
                    return Optional.empty();
                }
                String type = "DELETE".equals(operation) && group.group(2) == null ? "group_deleted" : "group_changed";
                return Optional.of(body(type, realm, timeMs, null, group.group(1), null));
            default:
                return Optional.empty();
        }
    }

    /** User event (type name as Keycloak's EventType) to a body, or empty. */
    public static Optional<String> user(String realm, long timeMs, String type, String userId, String clientId) {
        if ("LOGIN_ERROR".equals(type) || "CLIENT_LOGIN_ERROR".equals(type)) {
            return Optional.of(body("login_error", realm, timeMs, userId, null, clientId));
        }
        return Optional.empty();
    }

    static String body(String type, String realm, long timeMs, String userId, String groupId, String clientId) {
        Map<String, Object> m = new TreeMap<>();
        m.put("type", type);
        m.put("realm", realm);
        m.put("time_ms", timeMs);
        if (userId != null) m.put("user_id", userId);
        if (groupId != null) m.put("group_id", groupId);
        if (clientId != null) m.put("client_id", clientId);
        StringBuilder sb = new StringBuilder("{");
        for (Map.Entry<String, Object> e : m.entrySet()) {
            if (sb.length() > 1) sb.append(',');
            sb.append('"').append(e.getKey()).append("\":");
            Object v = e.getValue();
            sb.append(v instanceof Long ? v.toString() : quote(v.toString()));
        }
        return sb.append('}').toString();
    }

    static String quote(String s) {
        StringBuilder sb = new StringBuilder("\"");
        for (char c : s.toCharArray()) {
            switch (c) {
                case '"' -> sb.append("\\\"");
                case '\\' -> sb.append("\\\\");
                default -> {
                    if (c < 0x20) sb.append(String.format("\\u%04x", (int) c));
                    else sb.append(c);
                }
            }
        }
        return sb.append('"').toString();
    }

    /** `sha256=<hex HMAC-SHA256(body, secret)>`, the value of {@link #HEADER}. */
    public static String sign(String secret, String body) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            return "sha256=" + HexFormat.of().formatHex(mac.doFinal(body.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException | InvalidKeyException e) {
            throw new IllegalStateException(e);
        }
    }
}
