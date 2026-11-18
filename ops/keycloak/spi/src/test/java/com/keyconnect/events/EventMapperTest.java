package com.keyconnect.events;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.Optional;
import org.junit.jupiter.api.Test;

class EventMapperTest {
    @Test
    void adminEventCarriesTheActingAdmin() {
        assertEquals(Optional.of("{\"actor_id\":\"adm1\",\"realm\":\"keyconnect\",\"time_ms\":5,\"type\":\"group_membership\",\"user_id\":\"u1\"}"),
                EventMapper.admin("keyconnect", 5, "GROUP_MEMBERSHIP", "CREATE", "users/u1/groups/g1", null, "adm1"));
        assertEquals(EventMapper.admin("r", 1, "GROUP", "DELETE", "groups/g1", null),
                EventMapper.admin("r", 1, "GROUP", "DELETE", "groups/g1", null, null));
        assertTrue(EventMapper.admin("r", 1, "USER", "ACTION", "users/u1/reset-password", null, "adm1").isEmpty());
    }

    @Test
    void groupMembershipNamesTheUser() {
        assertEquals(Optional.of("{\"realm\":\"keyconnect\",\"time_ms\":5,\"type\":\"group_membership\",\"user_id\":\"u1\"}"),
                EventMapper.admin("keyconnect", 5, "GROUP_MEMBERSHIP", "CREATE", "users/u1/groups/g1", null));
    }

    @Test
    void roleMappingOnUserAndGroup() {
        assertTrue(EventMapper.admin("r", 1, "REALM_ROLE_MAPPING", "CREATE", "users/u1/role-mappings/realm", null)
                .orElseThrow().contains("\"type\":\"role_change\""));
        assertTrue(EventMapper.admin("r", 1, "REALM_ROLE_MAPPING", "CREATE", "groups/g1/role-mappings/realm", null)
                .orElseThrow().contains("\"group_id\":\"g1\""));
    }

    @Test
    void userUpdateDisabledEnabledDeleted() {
        assertTrue(EventMapper.admin("r", 1, "USER", "UPDATE", "users/u1", "{\"id\":\"u1\", \"enabled\": false}")
                .orElseThrow().contains("user_disabled"));
        assertTrue(EventMapper.admin("r", 1, "USER", "UPDATE", "users/u1", "{\"enabled\":true}")
                .orElseThrow().contains("user_enabled"));
        assertTrue(EventMapper.admin("r", 1, "USER", "DELETE", "users/u1", null).orElseThrow().contains("user_deleted"));
        assertTrue(EventMapper.admin("r", 1, "USER", "ACTION", "users/u1/reset-password", null).isEmpty());
    }

    @Test
    void groupDeleteAndChange() {
        assertTrue(EventMapper.admin("r", 1, "GROUP", "DELETE", "groups/g1", null).orElseThrow().contains("group_deleted"));
        assertTrue(EventMapper.admin("r", 1, "GROUP", "UPDATE", "groups/g1", null).orElseThrow().contains("group_changed"));
        assertTrue(EventMapper.admin("r", 1, "GROUP", "CREATE", "groups/g1/children", null).orElseThrow().contains("group_changed"));
    }

    @Test
    void otherEventsIgnoredAndLoginErrorsKept() {
        assertTrue(EventMapper.admin("r", 1, "CLIENT", "UPDATE", "clients/c1", null).isEmpty());
        assertTrue(EventMapper.user("r", 1, "LOGIN", "u1", "kc-web").isEmpty());
        assertTrue(EventMapper.user("r", 1, "LOGIN_ERROR", null, "kc-gate").orElseThrow().contains("\"client_id\":\"kc-gate\""));
    }

    @Test
    void quotingAndSignature() {
        assertEquals("\"a\\\"b\\\\c\\u000a\"", EventMapper.quote("a\"b\\c\n"));
        // Same vector as keyconnect_api.identity.signature.sign(b"k", b"{}").
        assertEquals("sha256=add853b103fbcc936a194f9eb15e29c4ff08af6e47d5d1bca4f20218e31e4fff", EventMapper.sign("k", "{}"));
    }
}
