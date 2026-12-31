## ADDED Requirements

### Requirement: Limits hold on readings without headers
For an account whose usage comes only from the usage endpoint, group caps, gifts and spare limits SHALL bind as for accounts with header readings: a finished request SHALL count at once by estimate, each reading SHALL replace the estimates by dividing the measured increase among groups and people by their weighted tokens, a changed reset time without a drop in usage SHALL keep what was attributed, and a window SHALL be removed once a fully readable answer no longer lists it.

#### Scenario: Cap over several readings
- **WHEN** Z.ai sends no reset time, group "data" has a 10% cap and has used 10% over three readings
- **THEN** the group's next request is not served by the account

#### Scenario: Large request
- **WHEN** a plan was just connected at 0%, group "data" sent 90,000 and group "web" 10,000 weighted tokens, and the next reading shows 20%
- **THEN** 18% is attributed to "data" and 2% to "web"

#### Scenario: Tiny request next to outside use
- **WHEN** a small request and 5% of use outside KeyConnect were measured together, and nobody sent a request until the next reading
- **THEN** requests count 0.5% again and others are served

#### Scenario: Request finished during a reading
- **WHEN** a request finishes after the provider was asked and before its answer is stored
- **THEN** its estimate stays until the next reading

#### Scenario: Owner's limit between two readings
- **WHEN** Ben shares his Kimi plan up to 50%, the last reading says 49% and a request estimated at 2% has finished since
- **THEN** others are not served by it before the next reading

#### Scenario: Weekly limit gone
- **WHEN** a plan change makes Z.ai stop reporting the weekly limit
- **THEN** the weekly window is removed and the account keeps serving others

#### Scenario: Quiet night
- **WHEN** a Kimi plan shared with all groups served nobody for 10 hours and its token expired
- **THEN** the token is refreshed, the usage is read, and the first request in the morning is served

### Requirement: Usage read for Z.ai, Kimi and Gemini plans
Every subscription provider KeyConnect offers SHALL have a usage reading. Z.ai GLM Coding Plan, Kimi and Gemini plans SHALL be read from the provider's usage endpoint with the account's own credential, sent to the provider's fixed address only. Z.ai's tool-call limit SHALL be ignored. When a provider reports one window twice, the higher usage SHALL count. Gemini, which reports per model, SHALL count with its most used model as one daily window.

#### Scenario: Z.ai plan shared with all groups
- **WHEN** Z.ai reports 7% of the 5-hour and 53% of the weekly token limit for a plan shared with all groups
- **THEN** the account shows both windows and a member of any group with a cap is served by it

#### Scenario: Z.ai lite plan without a weekly limit
- **WHEN** Z.ai reports a 5-hour token limit and a tool-call limit only
- **THEN** the account has one 5-hour window and serves others

#### Scenario: Kimi reports the 5-hour window twice
- **WHEN** Kimi's `limits` say 100 of 100 used and `usages.limit_5h` says 0
- **THEN** the 5-hour window counts as 100% used

#### Scenario: Gemini model used up
- **WHEN** Gemini reports 0.2 remaining for one model and 0.9 for the others
- **THEN** the daily window counts as 80% used

### Requirement: Unreadable usage answers change nothing
An answer of a usage endpoint in an unknown form SHALL change no snapshot and SHALL be logged without its content.

#### Scenario: Unknown answer
- **WHEN** the usage endpoint answers a body without any known limit
- **THEN** the snapshots stay as they are and a warning names the account and provider, not the body

## MODIFIED Requirements

### Requirement: Usage endpoints polled every 15 minutes
KeyConnect SHALL poll the usage endpoint of every active account whose provider has one every 15 minutes plus a stable per-account jitter of up to 5 minutes, never more than once in 15 minutes. A new account SHALL be read once right after it connects; a failed or slow (10 s) reading MUST NOT undo the connect. An expired token SHALL be refreshed before a reading. While someone waits for an account (its unknown usage keeps them from being served), it SHALL be polled once its last poll is 15 minutes old, without the jitter; an account shared with all groups counts as waited for. An account without a usage endpoint SHALL stay closed to others until the owner's next request refreshes the snapshot.

#### Scenario: Polling while Priya waits
- **WHEN** Ben's idle Claude account has a stale 5-hour snapshot and Priya's requests skip it
- **THEN** KeyConnect reads its usage endpoint every 15 minutes and Priya is served once a fresh snapshot leaves room

#### Scenario: Idle account nobody waits for
- **WHEN** Ana's Claude account is not shared, has a fresh snapshot and serves no request for 2 hours
- **THEN** KeyConnect reads its usage endpoint every 15 minutes plus the account's jitter (at most 9 reads in the 2 hours), never twice within 15 minutes

#### Scenario: Plan shared with all groups answers at once
- **WHEN** a realm admin connects a Claude plan for all groups and its usage endpoint answers
- **THEN** a member's first request right after it is served by that plan

#### Scenario: Usage endpoint down while connecting
- **WHEN** the usage endpoint does not answer within 10 seconds of the connect
- **THEN** the account is connected with unknown usage and is read again after 15 minutes
