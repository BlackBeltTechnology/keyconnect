//! L1 rule tests for the desktop core (tasks 12.5, 12.7, 12.8, 12.18-12.20, 12.22, 12.23, 12.26, 12.27,
//! 12.29, 12.33, 12.36, 12.37, 12.41, 12.47). Pure functions, no network.

use keyconnect_desktop::{
    address, config, deeplink, login, notify, settings, sharing, tray, updates,
};

// desktop-keep-login: the tray tooltip tells a signed-out app (a login start opens no popover).
#[test]
fn tray_tooltip() {
    assert_eq!(tray::tooltip(0, false), "KeyConnect");
    assert_eq!(tray::tooltip(2, false), "KeyConnect: 2 waiting");
    assert_eq!(tray::tooltip(0, true), "KeyConnect: sign in needed");
    assert_eq!(tray::tooltip(3, true), "KeyConnect: sign in needed");
}

// desktop-keep-login / desktop-remember-servers: a sign-in remembers server, issuer, client id on its account and
// the server as used (once); the mirror fields follow the active account; other values stay.
#[test]
fn settings_remember_after_sign_in() {
    let mut s = settings::Settings {
        theme: Some("dark".into()),
        accounts_v: 1,
        ..Default::default()
    };
    for now in 0..2 {
        s.upsert_account(
            "https://keyconnect.example.com",
            "https://keyconnect.example.com/auth/realms/keyconnect",
            "kc-desktop",
            "u-ben",
            "Ben",
            None,
            now,
            &mut || "a1".into(),
        );
    }
    assert_eq!(s.accounts.len(), 1);
    assert_eq!(s.server.as_deref(), Some("https://keyconnect.example.com"));
    assert_eq!(
        s.issuer.as_deref(),
        Some("https://keyconnect.example.com/auth/realms/keyconnect")
    );
    assert_eq!(s.client_id.as_deref(), Some("kc-desktop"));
    assert_eq!(s.used_servers, vec!["https://keyconnect.example.com"]);
    assert_eq!(s.theme.as_deref(), Some("dark"));
}

// desktop-remember-servers: another account becoming active never carries the first server's issuer.
#[test]
fn settings_switch_keeps_each_accounts_issuer() {
    let mut s = settings::Settings {
        accounts_v: 1,
        ..Default::default()
    };
    let a = s
        .upsert_account(
            "https://a.example.com",
            "https://a.example.com/auth/realms/k",
            "kc-desktop",
            "u",
            "Ben",
            None,
            1,
            &mut || "a".into(),
        )
        .id;
    s.upsert_account(
        "https://b.example.com",
        "https://b.example.com/auth/realms/k",
        "kc-desktop",
        "u",
        "Ben",
        None,
        2,
        &mut || "b".into(),
    );
    assert_eq!(
        s.issuer.as_deref(),
        Some("https://b.example.com/auth/realms/k")
    );
    s.activate(&a, 3);
    assert_eq!(
        s.issuer.as_deref(),
        Some("https://a.example.com/auth/realms/k")
    );
    assert_eq!(
        s.accounts["b"].issuer.as_deref(),
        Some("https://b.example.com/auth/realms/k")
    );
    assert_eq!(
        s.used_servers,
        vec!["https://a.example.com", "https://b.example.com"]
    );
}

// desktop-keep-login: a remembered issuer passes the same checks as the config's issuer at sign-in.
#[test]
fn remembered_issuer_checks() {
    let server = "https://keyconnect.example.com";
    assert!(
        config::check_issuer_str(server, "https://keyconnect.example.com/auth/realms/x").is_ok()
    );
    assert!(config::check_issuer_str(
        "http://127.0.0.1:8080",
        "http://127.0.0.1:8080/auth/realms/x"
    )
    .is_ok());
    for bad in [
        "https://login.other.example/auth/realms/x",
        "https://keyconnect.example.com:8443/auth/realms/x",
        "http://keyconnect.example.com/auth/realms/x",
        "https://user@keyconnect.example.com/auth/realms/x",
        "https://keyconnect.example.com/realms/x",
        "not a url",
        "",
    ] {
        assert!(
            config::check_issuer_str(server, bad).is_err(),
            "{bad} must be refused"
        );
    }
    // A plain-http server that is not loopback is never accepted.
    assert!(config::check_issuer_str(
        "http://keyconnect.example.com",
        "http://keyconnect.example.com/auth/realms/x"
    )
    .is_err());
}

// 12.41 (#E4002) Typed server address rules.
#[test]
fn typed_address_is_normalised() {
    assert_eq!(
        address::normalise("keyconnect.example.com").unwrap(),
        "https://keyconnect.example.com"
    );
    assert_eq!(
        address::normalise("KeyConnect.Example.com:8443/metrics/").unwrap(),
        "https://keyconnect.example.com:8443"
    );
    assert_eq!(
        address::normalise("https://keyconnect.example.com/").unwrap(),
        "https://keyconnect.example.com"
    );
    assert!(address::normalise("http://keyconnect.example.com").is_err());
    assert!(address::normalise("").is_err());
    assert!(address::normalise("https://user@keyconnect.example.com").is_err());
}

// 12.7 (#E441) Server discovery before sign-in: only an https issuer on the same origin under /auth/.
#[test]
fn issuer_must_be_same_origin_under_auth() {
    let server = "https://keyconnect.example.com";
    let cfg = |issuer: Option<&str>| {
        let mut v = serde_json::json!({
            "web_client_id": "kc-web", "desktop_client_id": "kc-desktop", "api_version": "1.0",
            "min_app_version": "0.0.0", "features": [], "update_manifest_url": "https://keyconnect.example.com/updates/latest.json"
        });
        if let Some(i) = issuer {
            v["issuer"] = i.into();
        }
        serde_json::to_vec(&v).unwrap()
    };
    assert!(config::check(
        server,
        &cfg(Some(
            "https://keyconnect.example.com/auth/realms/keyconnect"
        ))
    )
    .is_ok());
    for bad in [
        "http://keyconnect.example.com/auth/realms/keyconnect",
        "https://keyconnect.example.com:8443/auth/realms/keyconnect",
        "https://keyconnect.example.com.evil.test/auth/realms/keyconnect",
        "https://keyconnect.example.com/realms/keyconnect",
        "https://login.other.example/auth/realms/keyconnect",
    ] {
        assert!(
            config::check(server, &cfg(Some(bad))).is_err(),
            "{bad} must be refused"
        );
    }
    assert!(
        config::check(server, &cfg(None)).is_err(),
        "missing issuer must be refused"
    );
    assert!(config::check(server, b"not json").is_err());
}

// 12.37 (#E480) Server API compatibility.
#[test]
fn api_major_must_match() {
    use config::Compat::*;
    assert_eq!(config::compat("1.3", "1.2"), Works);
    assert_eq!(config::compat("1.2", "1.3"), Works);
    assert_eq!(config::compat("2.0", "1.4"), Mismatch);
    assert_eq!(config::compat("1.0", "2.0"), Mismatch);
    assert_eq!(
        config::VERSION_MISMATCH,
        "Your server and app versions don't match"
    );
    assert!(config::below_min("0.9.9", "0.10.0"));
    assert!(!config::below_min("0.10.0", "0.10.0"));
    assert!(!config::below_min("0.10.1", "0.10.0"));
}

// 12.8 (#E443) Open in app link: only the server is read; non-https refused; known server needs no confirmation.
#[test]
fn open_in_app_link() {
    let link = deeplink::parse(
        "keyconnect://open?server=https://keyconnect.example.com&code=abc&token=xyz",
    )
    .unwrap();
    assert_eq!(link, "https://keyconnect.example.com");
    assert!(!format!("{link:?}").contains("abc") && !format!("{link:?}").contains("xyz"));
    assert!(deeplink::parse("keyconnect://open?server=javascript:alert(1)").is_err());
    assert!(deeplink::parse("keyconnect://open?server=").is_err());
    assert!(deeplink::parse("keyconnect://open?server=http://keyconnect.example.com").is_err());
    assert!(deeplink::parse("https://open?server=https://keyconnect.example.com").is_err());

    // A short code of who is signed in on the website (the same vector in server/web/src/__tests__/pages.test.ts).
    let ben = deeplink::who_code("https://kc.test.example", "u-ana");
    assert_eq!(ben, "447f82267460");
    let q = "keyconnect://open?server=https://kc.test.example";
    assert_eq!(deeplink::who(&format!("{q}&who={ben}")), Some(ben));
    for bad in [
        "",
        "&who=",
        "&who=447f8226746",
        "&who=447f8226746z",
        "&who=<b>nora</b>",
    ] {
        assert_eq!(deeplink::who(&format!("{q}{bad}")), None, "{bad}");
    }

    use deeplink::Next::*;
    let s = "https://keyconnect.example.com";
    assert_eq!(
        deeplink::decide(s, None, &[]),
        Confirm("keyconnect.example.com".into())
    );
    assert_eq!(deeplink::decide(s, None, &[s.to_string()]), Connect);
    assert_eq!(deeplink::decide(s, Some(s), &[s.to_string()]), Nothing);
    assert_eq!(
        deeplink::decide("https://other.example.org", Some(s), &[s.to_string()]),
        Switch("other.example.org".into())
    );
}

// easy-first-sign-in D8: "Open in app" on Ben's website while Nora is the app's account there.
#[test]
fn open_in_app_for_another_person() {
    use keyconnect_desktop::settings::{Person, Settings};
    let kc = "https://kc.test.example";
    let code = |user: &str| deeplink::who_code(kc, user);
    let mut s = Settings {
        accounts_v: 1,
        ..Default::default()
    };
    let mut n = 0;
    let mut id = || {
        n += 1;
        format!("a{n}")
    };
    s.upsert_account(kc, "i", "c", "u-ben", "Ben Ito", None, 1, &mut id);
    s.upsert_account(
        "https://b.example",
        "i",
        "c",
        "u-lea",
        "Lea",
        None,
        2,
        &mut id,
    );
    s.upsert_account(kc, "i", "c", "u-nora", "Nora Park", None, 3, &mut id);
    assert_eq!(s.person(kc, &code("u-nora")), Person::Same);
    assert_eq!(s.person(kc, &code("u-ben")), Person::Known("a1".into()));
    assert_eq!(s.person(kc, &code("u-lea")), Person::Unknown); // known on another server only
                                                               // Another server is active, or the app does not know yet who its account is: nothing to compare.
    assert_eq!(s.person("https://b.example", &code("u-ben")), Person::Same);
    s.accounts.get_mut("a3").unwrap().user_id = None;
    assert_eq!(s.person(kc, &code("u-ben")), Person::Same);
}

// One notice per matter: the keychain's texts replace each other in place, a repeated text is not added again.
#[test]
fn notices_do_not_pile_up() {
    use keyconnect_desktop::notify::add_notice;
    use keyconnect_desktop::tokens::{KEYCHAIN_UNREADABLE, NOT_REMEMBERED};
    let mut n = vec![];
    add_notice(&mut n, KEYCHAIN_UNREADABLE);
    add_notice(&mut n, "Update available");
    for _ in 0..3 {
        add_notice(&mut n, KEYCHAIN_UNREADABLE);
        add_notice(&mut n, "Update available");
    }
    assert_eq!(n, [KEYCHAIN_UNREADABLE, "Update available"]);
    add_notice(&mut n, NOT_REMEMBERED);
    assert_eq!(n, [NOT_REMEMBERED, "Update available"]);
}

// "This server could not be used" says why (easy-first-sign-in D9).
#[test]
fn unusable_server_reasons() {
    use keyconnect_desktop::config::Why;
    for (text, why) in [
        ("error sending request: client error (Connect): dns error: failed to lookup address information: nodename nor servname provided, or not known", Why::NotFound),
        ("error sending request: client error (Connect): invalid peer certificate: UnknownIssuer", Why::Certificate),
        ("error sending request: client error (Connect): received corrupt message of type InvalidContentType", Why::NotKeyConnect),
        ("error sending request: client error (Connect): tcp connect error: Connection refused (os error 61)", Why::NoAnswer),
        ("error sending request: operation timed out", Why::NoAnswer),
    ] {
        assert_eq!(Why::of_network(text), why, "{text}");
    }
    assert_eq!(
        Why::NotFound.to_string(),
        "Address not found. Check the spelling and your internet connection."
    );
    assert_eq!(
        Why::Error(502).to_string(),
        "The server has a problem (error 502). Try again later."
    );
}

// 8.22 A sign-in started on a page: the server (https origin only) and the sign-in's uuid, nothing else.
#[test]
fn sign_in_link() {
    const ID: &str = "7f0c8a52-1d2e-4c55-9a51-0d5b3e3c9a10";
    let q = "server=https%3A%2F%2Fkc.example.com%3A8443";
    let link = deeplink::parse_signin(&format!("keyconnect://signin?{q}&login={ID}&code=abc"));
    assert_eq!(
        link.unwrap(),
        deeplink::SignIn {
            server: "https://kc.example.com:8443".into(),
            login: ID.into()
        }
    );
    for bad in [
        format!("keyconnect://signin?{q}"),
        format!("keyconnect://signin?{q}&login=../../accounts/7f0c8a52-1d2e-4c55-9a51"),
        format!("keyconnect://signin?server=http://kc.example.com&login={ID}"),
        format!("keyconnect://signin?login={ID}"),
        format!("keyconnect://open?{q}&login={ID}"),
    ] {
        assert!(deeplink::parse_signin(&bad).is_err(), "{bad}");
    }
    assert!(deeplink::parse(&format!("keyconnect://signin?{q}&login={ID}")).is_err());
}

// 12.5 (#E439) Tray menu model.
#[test]
fn tray_menu_has_seven_items_in_order() {
    let m = tray::menu(Some("https://kc.test.example"), 2, false, true);
    let labels: Vec<_> = m.iter().map(|i| i.label.as_str()).collect();
    assert_eq!(
        labels,
        [
            "People asking you (2)",
            "Ask for tokens…",
            "Connect an account…",
            "Open metrics",
            "API access",
            "Settings…",
            "Quit KeyConnect"
        ]
    );
    assert_eq!(m[3].url.as_deref(), Some("https://kc.test.example/metrics"));
    assert_eq!(
        m[4].url.as_deref(),
        Some("https://kc.test.example/api-access")
    );
    assert_eq!(
        tray::menu(Some("https://kc.test.example"), 0, false, true)[0].label,
        "People asking you"
    );
    // Linux (spike 2.15): the left click opens only the menu, so it also carries "Open KeyConnect".
    let linux = tray::menu(Some("https://kc.test.example"), 0, true, true);
    assert_eq!(linux.len(), 8);
    assert_eq!(linux[0].label, "Open KeyConnect");
}

// gate-tray-menu-before-setup: app items wait for setup and sign-in; web items need a stored server.
fn enabled_ids(m: &[tray::Item]) -> Vec<&'static str> {
    m.iter().filter(|i| i.enabled).map(|i| i.id).collect()
}

#[test]
fn tray_menu_before_a_server_is_stored() {
    let m = tray::menu(None, 0, false, false);
    assert_eq!(m.len(), 7);
    assert_eq!(enabled_ids(&m), ["quit"]);
    assert!(m.iter().all(|i| i.url.is_none()));
}

#[test]
fn tray_menu_with_a_server_but_setup_needed() {
    let m = tray::menu(Some("https://kc.test.example"), 0, false, false);
    assert_eq!(enabled_ids(&m), ["metrics", "api-access", "quit"]);
    assert_eq!(m[3].url.as_deref(), Some("https://kc.test.example/metrics"));
    assert_eq!(
        m[4].url.as_deref(),
        Some("https://kc.test.example/api-access")
    );
}

#[test]
fn tray_menu_when_ready_enables_everything() {
    let m = tray::menu(Some("https://kc.test.example"), 2, false, true);
    assert!(m.iter().all(|i| i.enabled));
}

#[test]
fn tray_menu_linux_open_is_always_enabled() {
    for (server, ready) in [
        (None, false),
        (Some("https://kc.test.example"), false),
        (Some("https://kc.test.example"), true),
    ] {
        let m = tray::menu(server, 0, true, ready);
        assert_eq!(m[0].id, "open");
        assert!(m[0].enabled);
    }
}

// 12.18 (#E453) slider minimum from active gift sums.
#[test]
fn slider_minimum() {
    let got: Vec<u32> = [0.0, 10.0, 11.0, 22.0, 25.0, 26.0]
        .iter()
        .map(|s| sharing::limit_min(*s))
        .collect();
    assert_eq!(got, [10, 10, 15, 25, 25, 30]);
}

// 12.19 (#E454) slider maximum and snapping.
#[test]
fn slider_maximum_and_snap() {
    assert_eq!(sharing::limit_max(80, None).unwrap(), 80);
    assert_eq!(sharing::limit_max(80, Some(60)).unwrap(), 60);
    assert_eq!(sharing::limit_max(80, Some(80)).unwrap(), 80);
    assert_eq!(sharing::limit_max(80, Some(90)).unwrap(), 80);
    assert!(sharing::limit_max(80, Some(5)).is_err());
    assert_eq!(sharing::limit_max(100, None).unwrap(), 100);
    assert_eq!(sharing::snap(72), 70);
    assert_eq!(sharing::snap(73), 75);
}

// 12.20 (#E456) gift bar style.
#[test]
fn gift_bar_style() {
    use sharing::BarStyle::*;
    let got: Vec<_> = [14.8, 15.0, 17.8, 18.0, 20.0]
        .iter()
        .map(|u| sharing::gift_bar(*u, 20.0))
        .collect();
    assert_eq!(got, [Normal, Warn, Warn, Danger, Danger]);
}

// 12.22 (#E460) ask options.
#[test]
fn ask_amount_and_duration_options() {
    let o = sharing::ask_options(50);
    assert_eq!(o, (1..=10).map(|i| i * 5).collect::<Vec<u32>>());
    assert_eq!(sharing::ask_options(5), [5]);
    assert_eq!(
        sharing::DURATIONS,
        [
            ("1d", "1 day"),
            ("1w", "1 week"),
            ("until_stopped", "Until stopped")
        ]
    );
}

// 12.23 (#E462) dollar plan options.
#[test]
fn dollar_options() {
    assert_eq!(
        sharing::dollar_options(100, 50),
        (1..=10).map(|i| i * 5).collect::<Vec<u32>>()
    );
    assert_eq!(
        sharing::dollar_options(200, 50),
        (1..=20).map(|i| i * 5).collect::<Vec<u32>>()
    );
    assert_eq!(sharing::DOLLAR_LABEL, "every week");
}

// 12.26 (#E466) Give range.
#[test]
fn give_range() {
    for ((limit, given, biggest), max) in [
        ((80, 10, 50), 50),
        ((80, 40, 50), 40),
        ((60, 25, 50), 35),
        ((60, 55, 50), 5),
    ] {
        let r = sharing::give_range(limit as f64, given as f64, biggest as f64).unwrap();
        assert_eq!((r.min, r.max), (5, max), "{limit},{given},{biggest}");
    }
}

// 12.27 (#E467) Not enough room to give.
#[test]
fn not_enough_room() {
    assert!(sharing::give_range(60.0, 55.0, 50.0).is_some());
    assert!(sharing::give_range(60.0, 56.0, 50.0).is_none());
    assert!(sharing::give_range(60.0, 57.0, 50.0).is_none());
    assert_eq!(sharing::NO_ROOM, "Not enough room left to give");
}

// 12.47 (#E4008) Slider maximums round down.
#[test]
fn slider_maximums_round_down() {
    let got: Vec<_> = [65.0, 68.0, 69.0, 70.0, 7.0, 4.0, 47.5, 4.5]
        .iter()
        .map(|m| sharing::round_max(*m))
        .collect();
    assert_eq!(
        got,
        [
            Some(65),
            Some(65),
            Some(65),
            Some(70),
            Some(5),
            None,
            Some(45),
            None
        ]
    );
}

// 12.29 (#E470) Checks on server-provided login data.
#[test]
fn authorize_url_must_be_https() {
    assert!(login::check_authorize_url("https://claude.ai/oauth/authorize").is_ok());
    for bad in [
        "http://auth.example.com/authorize",
        "claude://authorize",
        "file:///etc/passwd",
        "javascript:alert(1)",
    ] {
        assert!(login::check_authorize_url(bad).is_err(), "{bad}");
    }
}

// 12.33 (#E474) System notifications per type.
#[test]
fn notification_switches() {
    use notify::Kind;
    let kinds = [
        Kind::Asks,
        Kind::Answers,
        Kind::LoginExpiry,
        Kind::GiftAlmostGone,
        Kind::RunningLow,
    ];
    let events = [
        "ask.received",
        "ask.answered",
        "login.expiring",
        "gift.almost_gone",
        "queue.low",
        "queue.out",
    ];
    for off in kinds {
        let prefs = notify::Prefs {
            asks: off != Kind::Asks,
            answers: off != Kind::Answers,
            login_expiry: off != Kind::LoginExpiry,
            gift_almost_gone: off != Kind::GiftAlmostGone,
            running_low: off != Kind::RunningLow,
        };
        let raised: Vec<_> = events
            .iter()
            .filter(|e| notify::should_notify(&prefs, e))
            .collect();
        let silenced = if off == Kind::RunningLow { 2 } else { 1 };
        assert_eq!(raised.len(), events.len() - silenced, "{off:?} off");
        assert!(!events
            .iter()
            .any(|e| notify::kind_of(e) == Some(off) && notify::should_notify(&prefs, e)));
    }
    // Non-notification events never raise one.
    assert!(!notify::should_notify(
        &notify::Prefs::default(),
        "queue.changed"
    ));
}

// 12.36 (#E479) No downgrade through the updater; numeric compare.
#[test]
fn updater_never_downgrades() {
    use updates::Decision::*;
    assert_eq!(updates::evaluate("0.9.1", "0.9.0"), Refuse);
    assert_eq!(updates::evaluate("0.9.1", "0.9.1"), Nothing);
    assert_eq!(updates::evaluate("0.9.9", "0.10.0"), Install);
    assert_eq!(updates::evaluate("0.10.0", "0.9.9"), Refuse);
    assert!(!updates::self_update("deb") && !updates::self_update("rpm"));
    assert!(
        updates::self_update("app")
            && updates::self_update("msi")
            && updates::self_update("appimage")
    );
}

// ask-in-app: "Running low notifications" (on by default) texts.
#[test]
fn running_low_notifications() {
    assert!(notify::Prefs::default().running_low);
    let low = serde_json::json!({"kind": "low", "left_pct": 8, "window_label": "week", "group_name": "platform"});
    assert_eq!(
        notify::running_low_text("queue.low", &low),
        Some((
            "8% left this week".into(),
            "Ask someone in platform?".into()
        ))
    );
    let out = serde_json::json!({"kind": "out", "left_pct": 0, "window_label": "week"});
    assert_eq!(
        notify::running_low_text("queue.out", &out),
        Some((
            "Out of tokens".into(),
            "Using the group's spare tokens.".into()
        ))
    );
    let no_group = serde_json::json!({"left_pct": 12, "window_label": "5-hour window"});
    assert_eq!(
        notify::running_low_text("queue.low", &no_group),
        Some((
            "12% left this 5-hour window".into(),
            "Ask someone in your group?".into()
        ))
    );
    assert_eq!(notify::running_low_text("ask.received", &low), None);
}
