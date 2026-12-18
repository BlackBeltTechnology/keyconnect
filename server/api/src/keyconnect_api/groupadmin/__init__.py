"""Group administration (group-administration, design D2-D5, D17): the group admin's scope, invites (ask-only and
email invites with a personal join link), invite links and their realm-wide maximum lifetime, and the join path.

Every write is a membership-service call or one audited row change after the scope check; nothing goes to Keycloak.
`links` is also mounted by the KeyConnect plugin (realm admins, any group).
"""
