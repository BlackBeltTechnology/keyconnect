## ADDED Requirements

### Requirement: Event stream passes through unbuffered
Every edge SHALL pass `/api/app/events` and `/api/public/stream-check` to the client as they are written, without
response buffering or compression, and SHALL keep them open for at least 10 minutes while data flows. The conformance
suite and `deploy.sh verify` SHALL check the edge with `/api/public/stream-check` (a deploy check has no user token).

#### Scenario: Desktop stream through the shipped edge
- **WHEN** the desktop app holds `/api/app/events` open through the shipped Caddy edge for 10 minutes
- **THEN** every 30-second heartbeat reaches the app as it is sent

### Requirement: Public stream check
keyconnect-api SHALL serve `GET /api/public/stream-check`: a public event stream that sends only comments, one every 2
seconds for 20 seconds, rate-limited to 6 per minute per address.

#### Scenario: Stream check carries nothing
- **WHEN** anyone opens `/api/public/stream-check` 7 times in a minute
- **THEN** the 7th gets 429, and no stream ever carries data other than comments

### Requirement: Event stream check through the edge
The edge check SHALL pass only when the first comment of `/api/public/stream-check` arrives within 5 seconds.

#### Scenario: Heartbeat arrives through the edge
- **WHEN** `deploy.sh verify` opens `/api/public/stream-check` through the edge
- **THEN** the first comment arrives within 5 seconds and comments keep arriving about every 2 seconds until the end

#### Scenario: Buffering proxy found
- **WHEN** an operator's proxy buffers responses and no comment arrives within 5 seconds
- **THEN** the check fails with "The event stream is buffered by a proxy: turn response buffering off for /api/app/events"
