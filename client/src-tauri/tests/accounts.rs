//! desktop-remember-servers group 2: accounts in the settings file, per-account keychain entries, migration and
//! pending revokes (design.md decisions 1, 2, 5, 7 and the Migration Plan).

use keyconnect_desktop::settings::{refresh_key, revoke_key, Account, Settings};
use keyconnect_desktop::tokens::{MemoryStore, SecretStore, StoreError};
use std::sync::Mutex;

const A: &str = "https://kc.localhost:8443";
const B: &str = "https://keyconnect.example.com";

/// Settings after the one-time conversion (a fresh install converts at its first start).
fn converted() -> Settings {
    Settings {
        accounts_v: 1,
        ..Default::default()
    }
}

fn ids() -> impl FnMut() -> String {
    let mut n = 0;
    move || {
        n += 1;
        format!("id{n}")
    }
}

fn signed_in(
    s: &mut Settings,
    server: &str,
    user: &str,
    name: &str,
    row: Option<&str>,
    now: i64,
) -> String {
    let mut next = || format!("{user}@{server}-{now}");
    s.upsert_account(server, "iss", "kc-desktop", user, name, row, now, &mut next)
        .id
}

#[test]
fn upsert_adds_accounts_per_person_and_server_and_mirrors_the_active_one() {
    let mut s = converted();
    let ben = signed_in(&mut s, A, "u-ben", "Ben Miller", None, 1);
    let ben_b = signed_in(&mut s, B, "u-ben", "Ben Miller", None, 2);
    let priya = signed_in(&mut s, A, "u-priya", "Priya Raman", None, 3);
    assert_eq!(s.accounts.len(), 3);
    assert_eq!(s.active.as_deref(), Some(priya.as_str()));
    assert_eq!(s.server.as_deref(), Some(A));
    assert_eq!(s.issuer.as_deref(), Some("iss"));
    let order: Vec<_> = s.ordered().into_iter().map(|(id, _)| id.clone()).collect();
    assert_eq!(order, vec![priya.clone(), ben_b.clone(), ben.clone()]);
    assert!(s.used_servers.contains(&A.to_string()) && s.used_servers.contains(&B.to_string()));
}

#[test]
fn same_person_same_server_replaces_the_session_of_that_account() {
    let mut s = converted();
    let first = signed_in(&mut s, A, "u-ben", "Ben", None, 1);
    let mut n = ids();
    let up = s.upsert_account(
        A,
        "iss",
        "kc-desktop",
        "u-ben",
        "Ben Miller",
        None,
        5,
        &mut n,
    );
    assert_eq!(up.id, first);
    assert!(up.existed, "the caller revokes the replaced session");
    assert_eq!(s.accounts.len(), 1);
    assert_eq!(s.accounts[&first].name.as_deref(), Some("Ben Miller"));
}

#[test]
fn a_row_with_an_unknown_person_is_filled_and_a_duplicate_merges_into_it() {
    let mut s = Settings::default();
    s.accounts.insert(
        "legacy".into(),
        Account {
            server: A.into(),
            ended: true,
            ..Default::default()
        },
    );
    let other = signed_in(&mut s, A, "u-ben", "Ben", None, 2);
    let mut n = ids();
    let up = s.upsert_account(
        A,
        "iss",
        "kc-desktop",
        "u-ben",
        "Ben",
        Some("legacy"),
        3,
        &mut n,
    );
    assert_eq!(up.id, "legacy");
    assert_eq!(up.merged.as_deref(), Some(other.as_str()));
    assert_eq!(s.accounts.len(), 1);
    assert_eq!(s.accounts["legacy"].user_id.as_deref(), Some("u-ben"));
}

#[test]
fn a_row_of_another_person_is_not_overwritten() {
    let mut s = Settings::default();
    let ben = signed_in(&mut s, A, "u-ben", "Ben", None, 1);
    let mut n = ids();
    let up = s.upsert_account(
        A,
        "iss",
        "kc-desktop",
        "u-priya",
        "Priya",
        Some(&ben),
        2,
        &mut n,
    );
    assert_ne!(up.id, ben);
    assert_eq!(s.accounts.len(), 2);
}

#[test]
fn remove_keeps_the_server_for_the_signed_out_screen() {
    let mut s = converted();
    let ben = signed_in(&mut s, A, "u-ben", "Ben", None, 1);
    s.remove_account(&ben);
    assert!(s.accounts.is_empty());
    assert_eq!(s.active, None);
    assert_eq!(s.server.as_deref(), Some(A));
}

#[test]
fn events_advance_only_their_own_account() {
    let mut s = converted();
    let a = signed_in(&mut s, A, "u-ben", "Ben", None, 1);
    let b = signed_in(&mut s, B, "u-ben", "Ben", None, 2);
    s.on_event(&a, 41);
    assert_eq!(s.accounts[&a].last_event_id, 41);
    assert_eq!(s.last_event_id, 0, "mirror follows the active account (b)");
    s.on_event(&b, 7);
    assert_eq!(s.last_event_id, 7);
    s.on_event("gone", 99);
    assert!(!s.accounts.contains_key("gone"));
}

#[test]
fn unknown_fields_and_legacy_fields_survive_a_save_before_conversion() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("settings.json");
    std::fs::write(
        &path,
        format!(r#"{{"server":"{A}","issuer":"iss","client_id":"kc-desktop","last_event_id":41,"setup_done":true}}"#),
    )
    .unwrap();
    let mut s = Settings::load(&path);
    s.theme = Some("dark".into());
    s.save(&path).unwrap();
    let back = Settings::load(&path);
    assert_eq!(back.server.as_deref(), Some(A));
    assert_eq!(back.issuer.as_deref(), Some("iss"));
    assert_eq!(back.last_event_id, 41);
    assert_eq!(back.accounts_v, 0);
}

#[test]
fn unparseable_settings_file_is_moved_aside() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("settings.json");
    std::fs::write(&path, b"{not json").unwrap();
    let s = Settings::load(&path);
    assert!(s.unreadable);
    assert!(dir.path().join("settings.json.bad").exists());
    assert!(!path.exists());
}

/* ---------- migration (design "Migration Plan") ---------- */

fn legacy(server: Option<&str>) -> Settings {
    Settings {
        server: server.map(Into::into),
        issuer: Some("iss".into()),
        client_id: Some("kc-desktop".into()),
        last_event_id: 41,
        setup_done: true,
        onboarded: true,
        ..Default::default()
    }
}

#[test]
fn migration_turns_the_legacy_sign_in_into_one_active_account_offline() {
    let store = MemoryStore::default();
    store.set(A, "rt-legacy").unwrap();
    let mut s = legacy(Some(A));
    let mut saves = 0;
    let mut n = ids();
    s.migrate(&store, &mut n, &mut |_| {
        saves += 1;
        true
    });
    assert_eq!(s.accounts_v, 1);
    let (id, acc) = s.active_account().unwrap();
    assert_eq!(acc.server, A);
    assert_eq!(acc.last_event_id, 41);
    assert_eq!(acc.issuer.as_deref(), Some("iss"));
    assert_eq!(
        store.get(&refresh_key(id)).unwrap().as_deref(),
        Some("rt-legacy")
    );
    assert_eq!(store.get(A).unwrap(), None, "legacy key deleted");
    assert!(saves >= 1, "settings saved before the keychain moves");

    // second load: nothing changes
    let before = s.clone();
    s.migrate(&store, &mut n, &mut |_| true);
    assert_eq!(s, before);
}

#[test]
fn migration_without_a_stored_session_creates_no_account() {
    let store = MemoryStore::default();
    let mut s = legacy(Some(A));
    let mut n = ids();
    s.migrate(&store, &mut n, &mut |_| true);
    assert_eq!(s.accounts_v, 1);
    assert!(s.accounts.is_empty());
    assert_eq!(s.server.as_deref(), Some(A));
}

struct Locked;
impl SecretStore for Locked {
    fn get(&self, _: &str) -> Result<Option<String>, StoreError> {
        Err(StoreError("locked".into()))
    }
    fn set(&self, _: &str, _: &str) -> Result<(), StoreError> {
        Err(StoreError("locked".into()))
    }
    fn delete(&self, _: &str) -> Result<(), StoreError> {
        Err(StoreError("locked".into()))
    }
}

#[test]
fn migration_waits_when_the_keychain_cannot_be_read() {
    let mut s = legacy(Some(A));
    let mut n = ids();
    s.migrate(&Locked, &mut n, &mut |_| true);
    assert_eq!(s.accounts_v, 0);
    assert!(s.accounts.is_empty());
    assert_eq!(s.last_event_id, 41);
}

/// Keychain whose writes fail (Linux without a secret service), reads work.
#[derive(Default)]
struct NoWrite(MemoryStore);
impl SecretStore for NoWrite {
    fn get(&self, k: &str) -> Result<Option<String>, StoreError> {
        self.0.get(k)
    }
    fn set(&self, _: &str, _: &str) -> Result<(), StoreError> {
        Err(StoreError("no secret service".into()))
    }
    fn delete(&self, k: &str) -> Result<(), StoreError> {
        self.0.delete(k)
    }
}

#[test]
fn a_failed_keychain_write_keeps_the_legacy_key_and_finishes_at_the_next_start() {
    let store = NoWrite::default();
    store.0.set(A, "rt-legacy").unwrap();
    let mut s = legacy(Some(A));
    let mut n = ids();
    s.migrate(&store, &mut n, &mut |_| true);
    let id = s.active.clone().unwrap();
    assert_eq!(
        store.get(A).unwrap().as_deref(),
        Some("rt-legacy"),
        "legacy kept"
    );
    assert_eq!(store.get(&refresh_key(&id)).unwrap(), None);
    // next start with a working keychain finishes the move
    let ok = MemoryStore::default();
    ok.set(A, "rt-legacy").unwrap();
    s.migrate(&ok, &mut n, &mut |_| true);
    assert_eq!(
        ok.get(&refresh_key(&id)).unwrap().as_deref(),
        Some("rt-legacy")
    );
    assert_eq!(ok.get(A).unwrap(), None);
}

#[test]
fn sign_out_then_restart_does_not_bring_the_account_back() {
    let store = MemoryStore::default();
    store.set(A, "rt-legacy").unwrap();
    let mut s = legacy(Some(A));
    let mut n = ids();
    s.migrate(&store, &mut n, &mut |_| true);
    let id = s.active.clone().unwrap();
    s.remove_account(&id);
    store.delete(&refresh_key(&id)).unwrap();
    s.migrate(&store, &mut n, &mut |_| true);
    assert!(s.accounts.is_empty());
}

#[test]
fn a_leftover_legacy_token_becomes_a_pending_revoke() {
    let store = MemoryStore::default();
    let mut s = legacy(Some(A));
    let mut n = ids();
    let id = signed_in(&mut s, A, "u-ben", "Ben", None, 1);
    s.accounts_v = 1;
    store.set(&refresh_key(&id), "rt-new").unwrap();
    store.set(A, "rt-old").unwrap(); // e.g. a failed delete earlier
    s.migrate(&store, &mut n, &mut |_| true);
    assert_eq!(store.get(A).unwrap(), None);
    let (r, p) = s.pending_revokes.iter().next().expect("pending revoke");
    assert_eq!(p.server, A);
    assert_eq!(
        store.get(&revoke_key(r)).unwrap().as_deref(),
        Some("rt-old")
    );
    assert_eq!(
        store.get(&refresh_key(&id)).unwrap().as_deref(),
        Some("rt-new")
    );
}

#[test]
fn downgrade_then_re_upgrade_converts_again() {
    let store = MemoryStore::default();
    store.set(A, "rt-old-app").unwrap();
    // an older app rewrote the file: accounts and accounts_v are gone, the mirror fields stay
    let mut s = legacy(Some(A));
    let mut n = ids();
    s.migrate(&store, &mut n, &mut |_| true);
    assert_eq!(s.accounts.len(), 1);
}

/* ---------- pending revokes (design 5) ---------- */

#[test]
fn queue_revoke_records_before_the_secret_and_ids_never_collide() {
    let store = MemoryStore::default();
    let mut s = Settings::default();
    let seen = Mutex::new(Vec::new());
    let mut n = ids();
    let r1 = s
        .queue_revoke(
            &store,
            A,
            "iss",
            "kc-desktop",
            "rt-1",
            1,
            &mut n,
            &mut |st: &Settings| {
                seen.lock().unwrap().push(st.pending_revokes.len());
                true
            },
        )
        .unwrap();
    let r2 = s
        .queue_revoke(
            &store,
            A,
            "iss",
            "kc-desktop",
            "rt-2",
            1,
            &mut n,
            &mut |_| true,
        )
        .unwrap();
    assert_ne!(r1, r2);
    assert_eq!(
        seen.lock().unwrap()[0],
        1,
        "record saved before the keychain write"
    );
    assert_eq!(
        store.get(&revoke_key(&r1)).unwrap().as_deref(),
        Some("rt-1")
    );
    assert_eq!(
        store.get(&revoke_key(&r2)).unwrap().as_deref(),
        Some("rt-2")
    );
}

#[test]
fn a_pending_record_without_its_secret_is_dropped_at_start() {
    let store = MemoryStore::default();
    let mut s = Settings::default();
    let mut n = ids();
    let r = s
        .queue_revoke(&store, A, "iss", "kc-desktop", "rt", 1, &mut n, &mut |_| {
            true
        })
        .unwrap();
    store.delete(&revoke_key(&r)).unwrap();
    assert!(s.drop_orphan_revokes(&store));
    assert!(s.pending_revokes.is_empty());
}

#[test]
fn queue_revoke_without_a_keychain_returns_none_and_keeps_no_record() {
    let store = NoWrite::default();
    let mut s = Settings::default();
    let mut n = ids();
    assert!(s
        .queue_revoke(&store, A, "iss", "kc-desktop", "rt", 1, &mut n, &mut |_| {
            true
        })
        .is_none());
    assert!(s.pending_revokes.is_empty());
}

#[test]
fn a_successful_switch_clears_the_sign_in_badge() {
    let mut s = converted();
    let a = signed_in(&mut s, A, "u-ben", "Ben", None, 1);
    s.mark_ended(&a);
    s.activate(&a, 2);
    assert!(!s.accounts[&a].ended);
}

#[test]
fn learning_who_a_converted_account_is_merges_a_duplicate_row() {
    let mut s = converted();
    s.accounts.insert(
        "legacy".into(),
        Account {
            server: A.into(),
            ..Default::default()
        },
    );
    let other = signed_in(&mut s, A, "u-ben", "Ben", None, 2);
    assert_eq!(
        s.learn_identity("legacy", "u-ben", "Ben Miller")
            .map(|m| m.0),
        Some(other)
    );
    assert_eq!(s.accounts.len(), 1);
    assert_eq!(s.accounts["legacy"].name.as_deref(), Some("Ben Miller"));
}

#[test]
fn a_failed_save_keeps_the_legacy_sign_in_where_it_is() {
    let store = MemoryStore::default();
    store.set(A, "rt-legacy").unwrap();
    let mut s = legacy(Some(A));
    let mut n = ids();
    s.migrate(&store, &mut n, &mut |_| false);
    assert_eq!(s.accounts_v, 0);
    assert!(s.accounts.is_empty());
    assert_eq!(store.get(A).unwrap().as_deref(), Some("rt-legacy"));
}

#[test]
fn a_sign_in_while_locked_keeps_the_legacy_values_and_its_account_active() {
    let mut s = legacy(Some(A));
    let b = signed_in(&mut s, B, "u-ben", "Ben", None, 5);
    assert_eq!(
        s.server.as_deref(),
        Some(A),
        "legacy mirror untouched before conversion"
    );
    let store = MemoryStore::default();
    store.set(A, "rt-legacy").unwrap();
    let mut n = ids();
    s.migrate(&store, &mut n, &mut |_| true);
    assert_eq!(s.active.as_deref(), Some(b.as_str()));
    assert_eq!(s.accounts.len(), 2);
}

#[test]
fn the_legacy_token_never_moves_onto_another_persons_row() {
    let store = MemoryStore::default();
    let mut s = Settings::default();
    let priya = signed_in(&mut s, A, "u-priya", "Priya", None, 1);
    s.accounts_v = 1;
    store.set(A, "rt-legacy").unwrap();
    let mut n = ids();
    s.migrate(&store, &mut n, &mut |_| true);
    assert_eq!(store.get(&refresh_key(&priya)).unwrap(), None);
    assert_eq!(s.pending_revokes.len(), 1);
}

#[test]
fn a_second_unreadable_file_keeps_the_first_copy() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("settings.json");
    std::fs::write(&path, b"{one").unwrap();
    Settings::load(&path);
    std::fs::write(&path, b"{two").unwrap();
    Settings::load(&path);
    assert_eq!(
        std::fs::read(dir.path().join("settings.json.bad")).unwrap(),
        b"{one"
    );
    assert_eq!(
        std::fs::read(dir.path().join("settings.json.bad1")).unwrap(),
        b"{two"
    );
}

#[test]
fn a_pending_record_whose_token_already_became_an_account_is_dropped_not_revoked() {
    let store = MemoryStore::default();
    let mut s = converted();
    let id = signed_in(&mut s, A, "u-ben", "Ben", None, 1);
    let mut n = ids();
    let r = s
        .queue_revoke(
            &store,
            A,
            "iss",
            "kc-desktop",
            "rt-new",
            1,
            &mut n,
            &mut |_| true,
        )
        .unwrap();
    store.set(&refresh_key(&id), "rt-new").unwrap(); // `rekey` wrote the account entry, then the app stopped
    assert!(s.drop_orphan_revokes(&store));
    assert!(!s.pending_revokes.contains_key(&r));
    assert_eq!(store.get(&revoke_key(&r)).unwrap(), None);
    assert_eq!(
        store.get(&refresh_key(&id)).unwrap().as_deref(),
        Some("rt-new")
    );
}

#[test]
fn the_active_account_is_listed_first_even_within_one_second() {
    let mut s = converted();
    let a = signed_in(&mut s, A, "u-ben", "Ben", None, 7);
    let b = signed_in(&mut s, B, "u-ben", "Ben", None, 7);
    s.activate(&a, 7);
    assert_eq!(s.ordered()[0].0, &a);
    s.activate(&b, 7);
    assert_eq!(s.ordered()[0].0, &b);
}

#[test]
fn a_live_row_of_an_unknown_person_is_not_taken_over() {
    let mut s = converted();
    s.accounts.insert(
        "legacy".into(),
        Account {
            server: A.into(),
            ..Default::default()
        },
    );
    let mut n = ids();
    let up = s.upsert_account(
        A,
        "iss",
        "kc-desktop",
        "u-priya",
        "Priya",
        Some("legacy"),
        3,
        &mut n,
    );
    assert_ne!(up.id, "legacy");
    assert_eq!(s.accounts.len(), 2);
}

#[test]
fn rows_without_a_stored_session_show_sign_in_at_start() {
    let store = MemoryStore::default();
    let mut s = converted();
    let a = signed_in(&mut s, A, "u-ben", "Ben", None, 1);
    let b = signed_in(&mut s, B, "u-ben", "Ben", None, 2);
    store.set(&refresh_key(&b), "rt").unwrap();
    assert!(s.mark_missing_ended(&store));
    assert!(s.accounts[&a].ended && !s.accounts[&b].ended);
}
