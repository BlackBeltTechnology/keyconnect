## MODIFIED Requirements

### Requirement: Admin delete detection
KeyConnect SHALL detect a deployment deleted outside KeyConnect by comparing its desired-state record and its own write log with LiteLLM: a deployment missing after a successful KeyConnect write is treated as an admin disable, never as a disconnect. Reconcile SHALL recreate the deployment, mark the account paused by an admin (as "Admin disable detection" does, audited `account.admin_delete_paused`) and keep its stored login alive; only the owner, a group admin or a realm admin disconnects it in KeyConnect. When at least 2 and more than 20% of KeyConnect deployments vanish at once (a restore or crash), reconcile SHALL recreate them unchanged and raise an operator alert instead of pausing them.

#### Scenario: One deployment missing
- **WHEN** 1 of 10 KeyConnect deployments is missing after KeyConnect's last successful write to it
- **THEN** reconcile recreates it, the account shows "Paused by an admin", and its stored tokens are kept and refreshed

#### Scenario: The only deployment is missing
- **WHEN** an install has 1 KeyConnect deployment and an admin deletes it in LiteLLM
- **THEN** reconcile recreates it, the account shows "Paused by an admin", and no mass-disappearance alert is raised

#### Scenario: Mass disappearance
- **WHEN** 3 of 10 KeyConnect deployments vanish between two reconciles
- **THEN** reconcile recreates all 3 and raises an operator alert, and no account is paused or marked "removed by admin"

### Requirement: Admin deletes an account
When an admin deletes an account deployment in the LiteLLM admin site, KeyConnect SHALL NOT disconnect the account: reconcile recreates the deployment paused by an admin ("Admin delete detection"), routing stops, gifts on it pause and the owner is notified that it is paused by an admin. The stored login SHALL stay alive. It returns when an admin re-enables it ("Admin disables an account"); the owner may disconnect it. An account marked "removed by admin" by an older release SHALL return only when the owner explicitly reconnects it.

#### Scenario: Admin deletes an account
- **WHEN** an admin deletes Ana's Claude deployment that carries one active gift
- **THEN** the next reconcile recreates it paused by an admin, the gift pauses, token refresh continues and Ana is notified

#### Scenario: Owner reconnects
- **WHEN** Ana reconnects an account an older release marked "removed by admin"
- **THEN** a new deployment is created and the "removed by admin" mark is cleared
