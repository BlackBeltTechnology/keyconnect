## MODIFIED Requirements

### Requirement: Connection state in the footer
The popover footer SHALL read "Connected · <host>" while the app reached the server in the last 60 seconds, by the event stream or by a poll, "Reconnecting… · <host>" when neither worked for 60 seconds, and "Signed out" when the app has no session.

#### Scenario: Stream down, polling works
- **WHEN** the SSE stream to keyconnect.example.com is down and polling succeeds
- **THEN** the footer reads "Connected · keyconnect.example.com"

#### Scenario: Server unreachable
- **WHEN** neither the stream nor polling has reached keyconnect.example.com for 60 seconds
- **THEN** the footer reads "Reconnecting… · keyconnect.example.com"

### Requirement: Stream heartbeat and resync
The server SHALL send a heartbeat comment on `/api/app/events` every 30 seconds. After 90 seconds without any data the app MUST treat the stream as down, poll every 60 seconds and keep trying to reconnect quietly, waiting 1 second after a drop and doubling the wait for each stream that ended within 60 seconds of opening, up to 60 seconds. The app MUST log each stream drop with its reason and duration, without tokens or payloads. When the resume id is older than the kept events, the server SHALL send a `resync` event and the app MUST reload all its state.

#### Scenario: Silent stream
- **WHEN** the stream stays open but no data arrives for 90 seconds
- **THEN** the app starts polling `/api/app/events?since=<last id>` every 60 seconds and retries the stream

#### Scenario: Stream closed at once
- **WHEN** a proxy closes every stream right after it opens
- **THEN** the app retries after 1, 2, 4 … seconds, at most every 60 seconds, and the footer stays "Connected" while polls succeed

#### Scenario: Resume past retention
- **WHEN** the app reconnects with `Last-Event-ID: 41` and event 41 is older than 14 days
- **THEN** the server sends a `resync` event and the app reloads accounts, gifts, queue and asks

#### Scenario: Stream behind a correctly configured edge
- **WHEN** the app is signed in to a server whose edge passes the stream unbuffered and stays idle for 10 minutes
- **THEN** the footer reads "Connected · <host>" the whole time
