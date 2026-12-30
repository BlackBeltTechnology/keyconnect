//! Timing rules of the background session keep-alive and the start retry (never-sign-users-out D4, D6), and of
//! reloading a panel whose web process ended (easy-first-sign-in D12). Pure, so L1-testable; `shell.rs` runs them.

use std::time::{Duration, Instant, SystemTime};

/// Refresh every remembered session at least this often while the app runs (Keycloak's offline idle timeout is
/// 90 days, so a running app never reaches it).
pub const EVERY: Duration = Duration::from_secs(12 * 3600);
/// How often the keep-alive task looks.
pub const CHECK: Duration = Duration::from_secs(3600);

/// Due when never refreshed this run, or `EVERY` has passed on the wall clock (which keeps running while the
/// computer sleeps). A last refresh "in the future" (clock set back) counts as due.
pub fn due(last: Option<SystemTime>, now: SystemTime) -> bool {
    match last {
        None => true,
        Some(l) => match now.duration_since(l) {
            Ok(age) => age >= EVERY,
            Err(_) => true,
        },
    }
}

/// Wait before start retry `n` (0-based) of a session that could not resume yet: 5 s doubling, at most 5 minutes.
pub fn retry_delay(n: u32) -> Duration {
    Duration::from_secs((5u64 << n.min(16)).min(300))
}

/// Whether the panel is loaded again after its web process ended at `now`: at most 3 times a minute, so a page that
/// ends its process each time does not loop. `past`: the reloads so far.
pub fn may_reload(past: &mut Vec<Instant>, now: Instant) -> bool {
    past.retain(|t| now.duration_since(*t) < Duration::from_secs(60));
    let again = past.len() < 3;
    if again {
        past.push(now);
    }
    again
}
