//! Regression (issue #3): keychain calls made from async code must not run on a tokio thread
//! (zbus' blocking API panics there with "Cannot start a runtime from within a runtime").

use keyconnect_desktop::tokens::{OffRuntime, SecretStore, StoreError};

/// Panics like zbus does when a call arrives on a thread that is inside a tokio runtime.
struct PanicsInRuntime;

fn guard() {
    if tokio::runtime::Handle::try_current().is_ok() {
        panic!("Cannot start a runtime from within a runtime");
    }
}

impl SecretStore for PanicsInRuntime {
    fn get(&self, _: &str) -> Result<Option<String>, StoreError> {
        guard();
        Ok(Some("v".into()))
    }
    fn set(&self, _: &str, _: &str) -> Result<(), StoreError> {
        guard();
        Ok(())
    }
    fn delete(&self, _: &str) -> Result<(), StoreError> {
        guard();
        Ok(())
    }
}

struct Panics;
impl SecretStore for Panics {
    fn get(&self, _: &str) -> Result<Option<String>, StoreError> {
        panic!("boom")
    }
    fn set(&self, _: &str, _: &str) -> Result<(), StoreError> {
        panic!("boom")
    }
    fn delete(&self, _: &str) -> Result<(), StoreError> {
        panic!("boom")
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn calls_leave_the_multi_thread_runtime() {
    let s = OffRuntime::new(PanicsInRuntime);
    assert_eq!(s.get("k").unwrap().as_deref(), Some("v"));
    s.set("k", "v").unwrap();
    s.delete("k").unwrap();
}

#[tokio::test(flavor = "current_thread")]
async fn calls_leave_the_current_thread_runtime() {
    let s = OffRuntime::new(PanicsInRuntime);
    s.set("k", "v").unwrap();
}

#[tokio::test]
async fn a_panicking_store_is_an_error_not_a_panic() {
    let s = OffRuntime::new(Panics);
    assert!(s.get("k").is_err());
    assert!(s.set("k", "v").is_err());
    assert!(s.delete("k").is_err());
}

/// A Secret Service call that never returns (unlock prompt ignored, D-Bus stalled).
struct Hangs;
impl SecretStore for Hangs {
    fn get(&self, _: &str) -> Result<Option<String>, StoreError> {
        std::thread::sleep(std::time::Duration::from_secs(3600));
        Ok(None)
    }
    fn set(&self, _: &str, _: &str) -> Result<(), StoreError> {
        std::thread::sleep(std::time::Duration::from_secs(3600));
        Ok(())
    }
    fn delete(&self, _: &str) -> Result<(), StoreError> {
        Ok(())
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_hanging_store_times_out_and_does_not_block_other_calls() {
    let hang = OffRuntime::with_timeout(Hangs, std::time::Duration::from_millis(200));
    let t = std::time::Instant::now();
    assert!(
        hang.set("k", "v").is_err(),
        "a hung call must end as an error"
    );
    assert!(t.elapsed() < std::time::Duration::from_secs(2));
    // the hung call must not hold a lock that stops the next keychain call
    let ok = OffRuntime::with_timeout(PanicsInRuntime, std::time::Duration::from_millis(500));
    assert_eq!(ok.get("k").unwrap().as_deref(), Some("v"));
}

/// The real Linux `Keychain` (Secret Service over zbus) called from a tokio worker, as the app does. Without the
/// `OffRuntime` delegation zbus panics here with "Cannot start a runtime from within a runtime" (issue #3), with or
/// without a secret service running, so this catches the delegation being lost.
#[cfg(target_os = "linux")]
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn linux_keychain_calls_from_tokio_do_not_panic() {
    use keyconnect_desktop::tokens::Keychain;
    let k = Keychain;
    let _ = k.get("kc-test-probe");
    let _ = k.delete("kc-test-probe");
}

/// Opt-in against a running gnome-keyring (`KC_KEYRING_LIVE`): `unlocked` stores, reads and deletes a token through
/// the real `Keychain` from a tokio worker; `locked` (unlock prompt never answered) ends as an error, not a panic or
/// a hang past `KEYCHAIN_TIMEOUT`.
#[cfg(target_os = "linux")]
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn linux_keychain_live() {
    use keyconnect_desktop::tokens::{Keychain, KEYCHAIN_TIMEOUT};
    let Ok(mode) = std::env::var("KC_KEYRING_LIVE") else {
        return;
    };
    let (k, key) = (Keychain, "kc-test-live");
    match mode.as_str() {
        "unlocked" => {
            k.set(key, "rt-live").unwrap();
            assert_eq!(k.get(key).unwrap().as_deref(), Some("rt-live"));
            k.delete(key).unwrap();
            assert_eq!(k.get(key).unwrap(), None);
        }
        "locked" => {
            let t = std::time::Instant::now();
            let e = k
                .set(key, "rt-live")
                .expect_err("a locked keyring must refuse");
            eprintln!("locked keyring: {} after {:?}", e.0, t.elapsed());
            assert!(t.elapsed() <= KEYCHAIN_TIMEOUT + std::time::Duration::from_secs(5));
        }
        m => panic!("KC_KEYRING_LIVE={m}: use unlocked or locked"),
    }
}
