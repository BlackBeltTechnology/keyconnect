## MODIFIED Requirements

### Requirement: Stream heartbeat and resync
The server SHALL send a heartbeat comment on `/api/app/events` every 30 seconds. After 90 seconds without any data the app MUST treat the stream as down, poll every 60 seconds and keep trying to reconnect. When the resume id is older than the kept events, the server SHALL send a `resync` event and the app MUST reload all its state.

#### Scenario: Silent stream
- **WHEN** the stream stays open but no data arrives for 90 seconds
- **THEN** the app starts polling `/api/app/events?since=<last id>` every 60 seconds and retries the stream

#### Scenario: Resume past retention
- **WHEN** the app reconnects with `Last-Event-ID: 41` and event 41 is older than 14 days
- **THEN** the server sends a `resync` event and the app reloads accounts, gifts, queue and asks

#### Scenario: Stream behind a correctly configured edge
- **WHEN** the app is signed in to a server whose edge passes the stream unbuffered and stays idle for 10 minutes
- **THEN** the footer reads "Connected · <host>" the whole time
